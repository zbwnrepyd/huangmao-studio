#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""feishu-sync：V2.1 唯一飞书同步器（Phase 1 实现）。

所有创作类 Skill 对飞书的读写必须经由本模块。底层复用仓库现有
`hm/feishu.py`，绝不另写飞书 HTTP 客户端。

公共契约（tests/test_feishu_sync_v2.py 以此为唯一依据）：
- 异常：SyncError / ConflictError / SchemaError / ReadbackError
- 模块函数：normalize_auto_id / canonical_rev / parse_published_at
- 类 Sync：tables / table_id / schema / auto_number_field / attachment_field
  / find_record / intel_list / pull / create / update / publish
- CLI：schema | intel-list | pull [--id ID] | create --payload JSON
  | update --id ID --expected-rev HASH --payload JSON [--images F ...] [--force]
  | publish --id ID --title S --url U --published-at ISO8601|MS [--account A]
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

BEIJING = timezone(timedelta(hours=8))


def _repo_root() -> Path:
    cur = Path(__file__).resolve().parent
    for p in [cur, *cur.parents]:
        if (p / "hm" / "feishu.py").is_file():
            return p
    raise FileNotFoundError("未找到仓库根目录（hm/feishu.py）")


REPO_ROOT = _repo_root()
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# 底层复用：仓库现有飞书客户端与稳定编号生成（均为纯 stdlib 模块）
from hm.feishu import Feishu, FeishuError, MediaUploadError  # noqa: E402
from hm.store import uid  # noqa: E402

# 逻辑表 -> 物理表名候选（按优先级匹配，works 另支持 FEISHU_TABLE_WORKS 直接指定 table_id）
TABLE_NAMES: dict[str, tuple[str, ...]] = {
    "works": ("04 成稿库", "02 成稿库", "成稿库", "作品库"),
    "posts": ("05 运营复盘", "03 运营中心", "运营中心", "发布记录"),
    "intel": ("01 情报中心", "情报中心", "情报库"),
}

# 自动编号字段候选名（在 works 表头中按序发现；找不到时回退文本「编号」字段）
AUTO_NUMBER_CANDIDATES: tuple[str, ...] = ("短编号",)
# 附件逻辑名「成图附件」对应的物理字段名候选（必须 type == 17）
ATTACHMENT_CANDIDATES: tuple[str, ...] = ("成图附件", "插图")

# intel-list 判定为「已处理」的状态值
DONE_STATUSES: tuple[str, ...] = ("已处理", "已归档", "忽略", "合并")


class SyncError(RuntimeError):
    """feishu-sync 通用错误。"""


class ConflictError(SyncError):
    """云端版本与 expected_rev 不一致，中止写入，等待用户确认合并或 --force。"""


class SchemaError(SyncError):
    """payload 中存在飞书表头未命中的字段（字段被改名），严禁静默丢弃。"""


class ReadbackError(SyncError):
    """写入后回读复核发现落库值与预期不一致。"""


def normalize_auto_id(value) -> str:
    """只转换约定的 HM 编号。W-... 等业务主键不得误投另一行。"""
    m = re.fullmatch(r"(?:HM-)?(\d+)", str(value), re.I)
    return str(int(m[1])) if m else str(value)


def canonical_rev(record: dict, last_modified: str) -> str:
    """基于纯净当前态字段与 last_modified_time 生成稳定内容指纹（sha256 hex）。

    record 为 {"fields": {...}} 或直接字段 dict；结果作为 expected_rev 使用。
    """
    if isinstance(record, dict) and isinstance(record.get("fields"), dict):
        fields = record["fields"]
    else:
        fields = record
    # 飞书临时附件地址会轮换，仅把有序的文件标识计入版本。
    fields = {k: [i.get("file_token") if isinstance(i, dict) and i.get("file_token") else i
                  for i in v] if isinstance(v, list) else v for k, v in fields.items()}
    payload = (
        json.dumps(fields, sort_keys=True, ensure_ascii=False, default=str)
        + "|"
        + str(last_modified)
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def parse_published_at(value) -> str:
    """把 iso8601 或毫秒时间戳统一转为北京时间 ISO 分钟精度字符串。

    输出示例：'2025-12-27T20:00+08:00'（可直接写入 posts「实际时间」文本字段）。
    """
    if isinstance(value, bool):
        raise SyncError(f"无法解析发布时间：{value!r}")
    if isinstance(value, (int, float)):
        ms = value
    elif isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"\d{10,16}", text):
            ms = int(text)
        else:
            try:
                dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError as exc:
                raise SyncError(f"无法解析发布时间：{value!r}") from exc
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=BEIJING)
            return dt.astimezone(BEIJING).isoformat(timespec="minutes")
    else:
        raise SyncError(f"无法解析发布时间：{value!r}")
    return datetime.fromtimestamp(ms / 1000, tz=BEIJING).isoformat(timespec="minutes")


def _norm_option(value) -> str:
    """选项归一化：小写并去掉所有空白。"""
    return re.sub(r"\s+", "", str(value)).lower()


def _load_env_module():
    """加载 scripts/env_loader.py 并回填凭证到 os.environ（零依赖）。"""
    path = REPO_ROOT / "scripts" / "env_loader.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("hm_env_loader", str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Sync:
    """唯一同步器。client 默认 Feishu()，测试注入同签名 FakeFeishu。"""

    def __init__(self, client=None, trash_dir=None):
        self.client = client if client is not None else Feishu()
        self.trash_dir = Path(
            trash_dir or os.environ.get("HM_TRASH_DIR", str(Path.home() / ".hm-trash"))
        )

    # ---- 表定位与表头 ----

    def tables(self) -> dict:
        """client.tables() 的 {物理表名: table_id} 映射。"""
        return self.client.tables()

    def _physical_name(self, logical: str) -> str:
        candidates = TABLE_NAMES.get(logical, (logical,))
        tables = self.tables()
        exact = [name for name in candidates if name in tables]
        override = os.getenv("FEISHU_TABLE_WORKS", "").strip() if logical == "works" else ""
        if override:
            exact = [name for name in exact if tables[name] == override]
        if len(exact) != 1:
            raise SyncError(f"{logical} 表名缺失、重名或绑定不符，请核对表标识")
        return exact[0]

    def _path(self, logical: str) -> str:
        return self.client._table_path(self._physical_name(logical))

    def table_id(self, logical: str) -> str:
        if logical == "works":
            override = os.environ.get("FEISHU_TABLE_WORKS", "").strip()
            if override:
                return override
        return self.tables()[self._physical_name(logical)]

    def schema(self, logical: str = "works") -> dict:
        """实时读取目标表头：{"table": 物理表名, "table_id": ..., "fields": {字段名: {"type": int, "options": [...]}}}"""
        name = self._physical_name(logical)
        raw = self.client._fields(self._path(logical))
        fields = {
            field_name: {
                "type": row.get("type"),
                "options": [
                    option.get("name")
                    for option in (row.get("property") or {}).get("options") or []
                    if isinstance(option, dict) and option.get("name")
                ],
            }
            for field_name, row in raw.items()
        }
        return {"table": name, "table_id": self.table_id(logical), "fields": fields}

    def _raw_fields(self, logical: str):
        return self.client._fields(self._path(logical))

    def auto_number_field(self, logical: str = "works") -> str | None:
        """返回自动编号字段名（仅短编号列），无则 None。"""
        raw = self._raw_fields(logical)
        for name in AUTO_NUMBER_CANDIDATES:
            if name in raw and (
                raw[name].get("type") == 1005
                or (raw[name].get("property") or {}).get("auto_serial")
            ):
                return name
        return None

    def attachment_field(self, logical: str = "works") -> str | None:
        """返回「成图附件」逻辑名对应的物理附件字段名（type==17），无则 None。"""
        raw = self._raw_fields(logical)
        for name in ATTACHMENT_CANDIDATES:
            if name in raw and raw[name].get("type") == 17:
                return name
        return None

    # ---- 记录读写 ----

    def _list_records(self, path: str, field: str, value: str) -> list[dict]:
        data = self.client._call(
            "GET",
            path + "/records",
            query={"filter": f'CurrentValue.[{field}]="{value}"', "page_size": 50},
        )
        return data.get("items") or []

    @staticmethod
    def _text_fields(fields, schema):
        return {name: "".join(x.get("text", "") for x in value)
                if schema.get(name, {}).get("type") == 1 and isinstance(value, list)
                else value for name, value in fields.items()}

    def _mtime_of(self, path: str, item: dict) -> str:
        if item.get("last_modified_time"):
            return str(item["last_modified_time"])
        rid = item.get("record_id")
        if not rid:
            return ""
        data = self.client._call("GET", path + f"/records/{rid}")
        record = data.get("record") or {}
        return str(record.get("last_modified_time") or "")

    def find_record(self, logical: str, key: str) -> dict:
        """按显示编号查记录（自动编号剥离前缀匹配），返回：
        {"record_id", "display_id", "fields", "rev_hash", "last_modified"}；找不到抛 SyncError。"""
        path = self._path(logical)
        raw = self._raw_fields(logical)
        auto = self.auto_number_field(logical)
        items: list[dict] = []
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", str(key)):
            raise SyncError("作品编号格式错误")
        if auto and re.fullmatch(r"(?:HM-)?\d+", str(key), re.I):
            items = self._list_records(path, auto, normalize_auto_id(key))
        if not items and "编号" in raw:
            items = self._list_records(path, "编号", str(key))
        if not items:
            raise SyncError(f"未找到「{logical}」中编号为 {key} 的记录")
        if len(items) > 1:
            raise SyncError(f"编号 {key} 命中多条记录，请核对数据表")
        item = items[0]
        fields = self._text_fields(item.get("fields") or {}, raw)
        last_modified = self._mtime_of(path, item)
        display = fields.get(auto) if auto else None
        display = display or fields.get("编号") or str(key)
        return {
            "record_id": item["record_id"],
            "display_id": display,
            "fields": fields,
            "last_modified": last_modified,
            "rev_hash": canonical_rev(fields, last_modified),
        }

    # ---- 情报 ----

    def intel_list(self) -> list[dict]:
        """所有尚未处理的标记情报：晚上聊=True 或 我的想法非空，且状态非已处理/已归档/忽略。
        不限当天。返回记录列表（含 _rid 与原始字段）。"""
        rows = self.client.read(self._physical_name("intel"))
        out = []
        for row in rows:
            if row.get("状态") in DONE_STATUSES or row.get("筛选反馈") == "不相关":
                continue
            if row.get("晚上聊") is True or (
                row.get("我的想法") and str(row.get("我的想法")).strip()
                and uid("N", str(row["我的想法"]).strip()) != row.get("已聊指纹")
            ):
                out.append(row)
        return out

    def pull(self, key: str | None = None) -> dict:
        """带 key：返回 {"id", "record_id", "rev_hash", "last_modified", "fields"}（纯净当前态）。
        不带 key：返回 {"items": 最近 10 条活跃作品摘要}。"""
        if key:
            rec = self.find_record("works", key)
            return {
                "id": rec["display_id"],
                "record_id": rec["record_id"],
                "rev_hash": rec["rev_hash"],
                "last_modified": rec["last_modified"],
                "fields": rec["fields"],
            }
        path = self._path("works")
        auto = self.auto_number_field("works")
        raw = self._raw_fields("works")
        items = list(self.client._pages(path + "/records", page_size=500))
        items.sort(key=lambda item: int(item.get("last_modified_time") or item.get("created_time") or 0))
        summaries = []
        for item in items:
            fields = self._text_fields(item.get("fields") or {}, raw)
            if fields.get("状态") in ("弃稿", "已发布", "已归档") or fields.get("是否发布"):
                continue
            summaries.append(
                {
                    "id": fields.get(auto) or fields.get("编号"),
                    "标题": fields.get("标题", ""),
                    "状态": fields.get("状态", ""),
                    "品牌": fields.get("品牌", ""),
                    "目标平台": fields.get("目标平台", ""),
                    "下一步": fields.get("下一步", ""),
                    "rev_hash": canonical_rev(
                        fields, item.get("last_modified_time") or ""
                    ),
                }
            )
        return {"items": summaries[-10:]}

    # ---- 选项防分裂 ----

    @staticmethod
    def _ensure_options(raw, payload):
        """只规范本行的值，禁止修改全表的选项定义、颜色与顺序。"""
        for name, value in payload.items():
            spec = raw[name]
            kind = spec.get("type")
            if kind not in (3, 4):
                continue
            known = {_norm_option(o["name"]): o["name"] for o in
                     (spec.get("property") or {}).get("options", []) if o.get("name")}
            values = [value] if isinstance(value, str) else value
            if not isinstance(values, list) or (kind == 3 and len(values) != 1):
                raise SchemaError(f"请检查「{name}」的选项格式")
            result = {}
            for v in values:
                if not isinstance(v, str) or not v.strip():
                    raise SchemaError(f"「{name}」存在空选项")
                key = _norm_option(v)
                if kind == 3 and known and key not in known:
                    raise SchemaError(f"「{name}」选项不存在，请核对飞书")
                result.setdefault(key, known.get(key, v.strip()))
            payload[name] = list(result.values()) if kind == 4 else next(iter(result.values()))

    @staticmethod
    def _guard_fields(raw, payload):
        for field in payload:
            if field in ("编号", "短编号", "是否发布", "图片状态") or raw[field]["type"] not in (1, 2, 3, 4, 7, 15):
                raise SchemaError(f"不可直接覆盖「{field}」，附件请用上传操作或在飞书手动维护")

    # ---- 新建 / 更新 ----

    def create(self, payload: dict) -> dict:
        """明确新建一条 works 记录（严格表头校验），返回 {"id": 显示编号, "record_id": ...}。"""
        payload = dict(payload)
        path = self._path("works")
        raw = self._raw_fields("works")
        missing = [k for k in payload if k not in raw]
        if missing:
            raise SchemaError(
                f"以下字段不在「作品库」表头中（可能被改名，已中止且未写入）：{'、'.join(missing)}；请用 schema 核对表头"
            )
        auto = self.auto_number_field("works")
        self._guard_fields(raw, payload)
        if "编号" in raw and raw["编号"]["type"] == 1:
            payload["编号"] = uid("W", datetime.now(BEIJING).isoformat())
        self._ensure_options(raw, payload)
        response = self.client._call("POST", path + "/records", {"fields": payload})
        record = response.get("record") or {}
        record_id = record.get("record_id")
        if not record_id:
            raise SyncError("新建作品后未返回 record_id")
        fields = self._text_fields(record.get("fields") or {}, raw)
        if not fields or (auto and not fields.get(auto)):
            saved = self.client._call("GET", path + f"/records/{record_id}")["record"]
            fields = self._text_fields(saved["fields"], raw)
        self._verify_writeback(fields, payload, raw)
        display = fields.get(auto) if auto else None
        display = display or fields.get("编号") or payload.get("编号")
        return {"id": display, "record_id": record_id}

    def _snapshot_and_cleanup(self, key: str, old_fields: dict) -> None:
        """覆盖前把旧云端字段快照写入 trash_dir，并清理 30 天以上的备份。"""
        try:
            self.trash_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise SyncError(f"无法创建本地留底目录 {self.trash_dir}：{exc}") from None
        safe = re.sub(r"[^0-9A-Za-z_-]", "_", str(key))
        ts = datetime.now(BEIJING).strftime("%Y%m%d-%H%M%S-%f")
        snapshot = self.trash_dir / f"{safe}_{ts}.json"
        snapshot.write_text(
            json.dumps(
                {"id": key, "saved_at": ts, "fields": old_fields},
                ensure_ascii=False,
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )
        cutoff = time.time() - 30 * 24 * 3600
        for old in self.trash_dir.glob("*.json"):
            if not re.fullmatch(r"[A-Za-z0-9_-]+_\d{8}-\d{6}(-\d{6})?\.json", old.name):
                continue
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
            except OSError:
                continue

    def update(
        self,
        key: str,
        expected_rev: str,
        payload: dict,
        images=(),
        force: bool = False,
    ) -> dict:
        """明确更新指定编号记录，6 项防丢稿保护全量生效：
        严格表头校验 -> 写前冲突检测 -> 多图原子上传 -> 传图后二次冲突检测
        -> 原子写入（附件走 _call PUT，复用 write() 会丢 type17）-> 写后回读复核。
        正文变更且未传新图且原记录有附件 -> 自动置 图片状态=图片需更新；
        传新图 -> 图片状态=已同步。覆盖前旧文本落 ~/.hm-trash/ 并清理 30 天以上备份。
        返回 {"id", "record_id", "rev_hash"}。"""
        payload = dict(payload)
        rec = self.find_record("works", key)
        path = self._path("works")
        raw = self._raw_fields("works")

        # ② 严格表头校验：payload 含表头未命名字段立即报错，绝不静默丢弃
        missing = [k for k in payload if k not in raw]
        if missing:
            raise SchemaError(
                f"以下字段不在「作品库」表头中（可能被改名，已中止且未写入）：{'、'.join(missing)}；请用 schema 核对表头"
            )

        self._guard_fields(raw, payload)
        # ① 写前冲突检测
        if not force and expected_rev != rec["rev_hash"]:
            raise ConflictError(
                f"云端已变更，中止写入。期望版本 {expected_rev[:12]}…，云端版本 {rec['rev_hash'][:12]}…。"
                f"请重新 pull 确认后合并，或加 --force 覆盖。"
            )

        # ⑥ 本地静默留底（仅文本列将发生变化时快照全部旧字段）
        text_changed = {
            k: rec["fields"].get(k)
            for k, v in payload.items()
            if raw.get(k, {}).get("type") in (1, 15)
            and rec["fields"].get(k)
            and rec["fields"].get(k) != v
        }
        if text_changed or images:
            self._snapshot_and_cleanup(key, rec["fields"])

        # ③ 多图原子上传：全部拿到 file_token 后才一次性替换附件列
        tokens: list[str] = []
        for index, image in enumerate(images, 1):
            try:
                content = Path(image).read_bytes()
            except OSError as exc:
                raise SyncError(
                    f"读取第 {index} 张图失败（{exc}），已中止，未修改云端旧附件"
                ) from None
            try:
                tokens.append(self.client.upload_illustration(content))
            except MediaUploadError as exc:
                raise SyncError(
                    f"第 {index} 张图上传失败，已中止，云端旧附件保持不变（{exc}）"
                ) from None
        fields_to_write = dict(payload)
        att_field = self.attachment_field("works")
        status_field = "图片状态" if "图片状态" in raw else None
        body_changed = (
            "正文" in fields_to_write
            and rec["fields"].get("正文") != fields_to_write["正文"]
        )
        has_old_images = bool(att_field and rec["fields"].get(att_field))

        # ④ 正文变更标旧图 / 传新图标已同步
        if tokens or (body_changed and has_old_images):
            if status_field is None:
                raise SchemaError(
                    "作品库缺少「图片状态」字段，无法标记图片状态；请先运行 scripts/setup_v2_fields.py"
                )
        if tokens:
            fields_to_write[status_field] = "已同步"
        elif body_changed and has_old_images:
            fields_to_write[status_field] = "图片需更新"

        # ⑤ 多选/单选实体防分裂：复用已有选项，新词先追加
        self._ensure_options(raw, fields_to_write)

        # 附件整套替换（若本次传图）
        if tokens:
            if att_field is None:
                raise SyncError("作品库缺少附件字段（成图附件/插图），无法写入图片")
            fields_to_write[att_field] = [{"file_token": token} for token in tokens]

        if not fields_to_write:
            return {
                "id": rec["display_id"],
                "record_id": rec["record_id"],
                "rev_hash": rec["rev_hash"],
            }

        # 仅缩小并发窗口。即使用户选择以当前稿为准，也不得覆盖传图期间的新修改。
        again = self.find_record("works", key)
        if again["record_id"] != rec["record_id"] or again["rev_hash"] != rec["rev_hash"]:
            raise ConflictError("保存期间云端发生变更，请重新拉取。")
        # 一次写入整套引用，上传失败不更改记录。
        self.client._call(
            "PUT", path + f"/records/{rec['record_id']}", {"fields": fields_to_write}
        )

        # ① 写后回读复核
        after = self.find_record("works", key)
        self._verify_writeback(after["fields"], fields_to_write, raw)
        return {
            "id": after["display_id"],
            "record_id": after["record_id"],
            "rev_hash": after["rev_hash"],
        }

    def _verify_writeback(self, stored: dict, wanted: dict, raw: dict) -> None:
        for name, value in wanted.items():
            ftype = raw.get(name, {}).get("type")
            actual = stored.get(name)
            if ftype == 4:
                want = sorted(str(v) for v in value)
                got = sorted(str(v) for v in (actual or []))
                if want != got:
                    raise ReadbackError(
                        f"回读复核失败：多选「{name}」落库 {got}，期望 {want}"
                    )
            elif ftype == 17:
                want = [v.get("file_token") for v in value]
                got = [v.get("file_token") for v in (actual or []) if isinstance(v, dict)]
                if want != got:
                    raise ReadbackError(f"回读复核失败：附件「{name}」落库与上传不一致")
            elif value in ("", None):
                if actual:
                    raise ReadbackError(f"回读复核失败：字段「{name}」应为空，落库为 {actual!r}")
            elif ftype == 7:
                if bool(actual) != bool(value):
                    raise ReadbackError(
                        f"回读复核失败：勾选「{name}」落库 {actual!r}，期望 {value!r}"
                    )
            else:
                if str(actual) != str(value):
                    raise ReadbackError(
                        f"回读复核失败：字段「{name}」落库 {actual!r}，期望 {value!r}"
                    )

    # ---- 发布登记 ----

    def _accounts(self) -> list[dict]:
        path = REPO_ROOT / "accounts" / "config.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SyncError(f"无法读取 accounts/config.json：{exc}") from None
        if not isinstance(data, list):
            raise SyncError("accounts/config.json 格式错误，应为数组")
        return [a for a in data if isinstance(a, dict) and a.get("启用", True)]

    def publish(
        self, key: str, title: str, url: str, published_at, account: str | None = None
    ) -> dict:
        """登记发布：映射 posts 现有字段（最终发布标题->稿件标题，发布链接->链接，
        实际发布时间->实际时间，支持 ms），自动带入作品编号/平台/账号（按 accounts 配置），
        works 状态置为已发布。幂等：按（作品编号,平台,链接）命中已有 posts 行则更新而非重复建。
        返回 {"post_record_id", "work_id", "account"}。"""
        rec = self.find_record("works", key)
        work_fields = rec["fields"]
        work_raw = self._raw_fields("works")
        work_updates = {"状态": "已发布"}
        if "状态" not in work_raw:
            raise SchemaError("成稿库缺状态列")
        self._ensure_options(work_raw, work_updates)
        if "是否发布" in work_raw:
            work_updates["是否发布"] = True
        work_no = work_fields.get("编号")
        if not work_no:
            # 手机直接建稿只有短编号。稳定地从行 ID 补业务编号，失败重试不多建发布记录。
            if work_raw.get("编号", {}).get("type") != 1:
                raise SchemaError("成稿库缺少文本编号列")
            work_no = work_updates["编号"] = uid("W", rec["record_id"])
        platform = (
            work_fields.get("目标平台")
            or work_fields.get("载体平台")
            or work_fields.get("平台")
        )
        if not platform:
            raise SyncError("作品缺少平台信息（目标平台/载体平台/平台），无法登记发布")

        accounts = self._accounts()
        if account:
            entry = next((a for a in accounts if a["编号"] == account), None)
            if entry is None:
                raise SyncError(
                    f"账号 {account} 不在 accounts/config.json（可用：{', '.join(a['编号'] for a in accounts)}）"
                )
        else:
            brand = work_fields.get("品牌")
            entry = next(
                (a for a in accounts if a["名称"] == brand and a["平台"] == platform),
                None,
            )
            if entry is None:
                raise SyncError(
                    f"未找到匹配账号（品牌={brand!r}，平台={platform!r}），请用 --account xhs|wx|mirror 指定"
                )
        if entry["平台"] != platform or (work_fields.get("品牌") and entry["名称"] != work_fields["品牌"]):
            raise SyncError("指定账号不符合本篇平台或品牌")
        account_id = entry["编号"]
        actual = parse_published_at(published_at)

        posts_name = self._physical_name("posts")
        path = self._path("posts")
        raw = self._raw_fields("posts")

        def platform_matches(row_platform) -> bool:
            value = str(row_platform or "")
            return value == entry["平台"] or (
                entry["平台"] == "公众号" and value == "微信公众号"
            )

        rows = self.client.read(posts_name)
        pid = uid("P", work_no, account_id)
        matching = [row for row in rows if row.get("编号") == pid or (
            row.get("作品编号") == work_no and platform_matches(row.get("平台"))
            and row.get("链接") == url)]
        if len(matching) > 1:
            raise ConflictError("发布记录不唯一，请先核对")
        target = matching[0] if matching else None
        if target and (target.get("链接") not in (url, "", None)
                       or target.get("作品编号") != work_no or not platform_matches(target.get("平台"))
                       or target.get("账号") not in (entry["名称"],account_id)):
            raise ConflictError("已有其他发布记录，保留原链接与回填数据")

        update_fields = {
            "稿件标题": title,
            "实际时间": actual,
            "账号": entry["名称"],
            "平台": entry["平台"],
            "状态": "已发布",
        }
        # posts 表头校验 + 选项复用
        missing = [k for k in update_fields if k not in raw] + (
            ["作品编号", "链接", "编号"] if target is None else ["链接"]
        )
        missing = [k for k in missing if k not in raw]
        if missing:
            raise SchemaError(
                f"以下字段不在「发布记录」表头中（可能被改名，已中止）：{'、'.join(set(missing))}"
            )
        self._ensure_options(raw, update_fields)

        if target:
            record_id = target["_rid"]
            self.client._call(
                "PUT",
                path + f"/records/{record_id}",
                {"fields": {**update_fields, "链接": url}},
            )
            post_record_id = record_id
        else:
            response = self.client._call(
                "POST",
                path + "/records",
                {"fields": {"编号": pid, "作品编号": work_no, "链接": url, **update_fields}},
            )
            post_record_id = (response.get("record") or {}).get("record_id")
            if not post_record_id:
                raise SyncError("登记发布后未返回发布记录 ID")

        post = self.client._call("GET", path + f"/records/{post_record_id}")["record"]
        self._verify_writeback(self._text_fields(post["fields"], raw),
                               {**update_fields, "作品编号":work_no, "链接":url}, raw)
        if self.find_record("works", key)["rev_hash"] != rec["rev_hash"]:
            raise ConflictError("发布已登记，作品已变更，请核对后重试")
        # works 状态 -> 已发布（回读复核）
        work_path = self._path("works")
        self.client._call(
            "PUT", work_path + f"/records/{rec['record_id']}", {"fields": work_updates}
        )
        after = self.find_record("works", key)
        self._verify_writeback(after["fields"], work_updates, work_raw)
        if after["fields"].get("状态") != "已发布":
            raise ReadbackError(
                f"作品状态复核失败：云端为 {after['fields'].get('状态')!r}，期望 已发布"
            )
        return {
            "post_record_id": post_record_id,
            "work_id": after["display_id"],
            "account": account_id,
        }


def main(argv=None) -> int:
    """argparse CLI 入口：schema | intel-list | pull [--id ID] | create --payload JSON
    | update --id ID --expected-rev HASH --payload JSON [--images F ...] [--force]
    | publish --id ID --title S --url U --published-at ISO8601|MS [--account A]
    stdout 输出 JSON；错误 stderr + exit 1。"""
    env_module = _load_env_module()
    if env_module:
        env_module.load(setenv=True)

    parser = argparse.ArgumentParser(
        prog="feishu-sync",
        description="黄毛编辑部唯一飞书同步器（复用 hm/feishu.py）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_schema = sub.add_parser("schema", help="实时读取目标表头字段与选项")
    p_schema.add_argument("--table", default="works", choices=("works", "posts", "intel"))

    sub.add_parser("intel-list", help="所有尚未处理的标记情报（不限当天）")

    p_pull = sub.add_parser("pull", help="拉取作品当前态（带 --id）或最近活跃作品摘要")
    p_pull.add_argument("--id", default=None)

    p_create = sub.add_parser("create", help="明确新建一条作品记录")
    p_create.add_argument("--payload", required=True, help='JSON，如 \'{"标题":"…","品牌":"黄毛 Benchmark"}\'')

    p_update = sub.add_parser("update", help="明确更新指定编号记录（带防丢稿保护）")
    p_update.add_argument("--id", required=True)
    p_update.add_argument("--expected-rev", required=True, help="pull 返回的 rev_hash")
    p_update.add_argument("--payload", required=True)
    p_update.add_argument("--images", nargs="*", default=[], help="要整套替换的图卡文件路径")
    p_update.add_argument("--force", action="store_true", help="跳过冲突检测强制覆盖（危险）")

    p_publish = sub.add_parser("publish", help="幂等登记发布到 posts 并把作品置为已发布")
    p_publish.add_argument("--id", required=True)
    p_publish.add_argument("--title", required=True, help="最终发布标题")
    p_publish.add_argument("--url", required=True, help="发布链接")
    p_publish.add_argument("--published-at", required=True, help="iso8601 或毫秒时间戳")
    p_publish.add_argument("--account", default=None, help="xhs|wx|mirror，缺省按品牌与平台自动匹配")

    args = parser.parse_args(argv)
    try:
        sync = Sync()
        if args.command == "schema":
            result = sync.schema(args.table)
        elif args.command == "intel-list":
            result = sync.intel_list()
        elif args.command == "pull":
            result = sync.pull(args.id)
        elif args.command == "create":
            result = sync.create(json.loads(args.payload))
        elif args.command == "update":
            result = sync.update(
                args.id,
                args.expected_rev,
                json.loads(args.payload),
                args.images,
                force=args.force,
            )
        else:  # publish
            result = sync.publish(
                args.id, args.title, args.url, args.published_at, args.account
            )
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    except (SyncError, FeishuError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

