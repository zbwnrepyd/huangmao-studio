# -*- coding: utf-8 -*-
"""feishu-sync V2.1 契约测试（TDD，离线单测）。

被测模块：.agents/skills/feishu-sync/scripts/sync.py。本文件是契约的
唯一可执行编码：编写时被测模块为 NotImplementedError 骨架（RED），
运行前模块已被并行实现的版本替换，故当前运行结果以「契约断言」为准——
通过=实现符合契约，失败=实现违反契约（不修改 sync.py，只如实报告）。

约定：
- 只用 stdlib；不联网、不读钥匙串。
- sync 模块用 importlib 按路径加载（不依赖 PYTHONPATH）。
- 测试文件内自带 FakeFeishu（内存三表：02 成稿库 / 03 运营中心 / 01 情报中心），
  构造签名 Feishu(app_id=None, app_secret=None, token=None, base_id=None)。
- Fake 抛出的异常直接复用 sync 命名空间里 hm.feishu 的 FeishuError / MediaUploadError，
  保证真实实现 catch 同源基类时行为一致。
- Fake 的 property.options 用真实飞书 API 形状（{"name": ...} 字典列表）。

测试内对契约未钉死的形状做了最小钉死（在报告中一并说明）：
- intel_list() / pull() 不带 key 的摘要条目为 dict，且含「标题」键。
- update 的 images 按 CLI 语义为本地图片文件路径（--images F ...）。
- publish 的 account 为 accounts/config.json 中的账号「编号」（xhs/wx/mirror）。
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SYNC_PATH = REPO_ROOT / ".agents" / "skills" / "feishu-sync" / "scripts" / "sync.py"

_spec = importlib.util.spec_from_file_location("hm_sync", SYNC_PATH)
sync_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync_mod)

Sync = sync_mod.Sync
SyncError = sync_mod.SyncError
ConflictError = sync_mod.ConflictError
SchemaError = sync_mod.SchemaError
ReadbackError = sync_mod.ReadbackError
FeishuError = sync_mod.FeishuError
MediaUploadError = sync_mod.MediaUploadError
normalize_auto_id = sync_mod.normalize_auto_id
canonical_rev = sync_mod.canonical_rev
parse_published_at = sync_mod.parse_published_at


def _field(field_name, ftype, **prop):
    prop = dict(prop)
    # 真实飞书 _fields 返回的 property.options 是 {"name": ...} 字典列表；
    # sync 的实现按真实 API 形状读取，Fake 必须保持一致。
    if "options" in prop:
        prop["options"] = [{"name": name} for name in prop["options"]]
    return {
        "field_name": field_name,
        "type": ftype,
        "property": prop,
        "field_id": f"fld_{field_name}",
    }


WORKS_FIELDS = {
    "编号": _field("编号", 1),
    "标题": _field("标题", 1),
    "正文": _field("正文", 1),
    "状态": _field("状态", 3, options=["待定题", "创作中", "待发布", "已发布", "弃稿"]),
    "目标平台": _field("目标平台", 3, options=["小红书", "公众号"]),
    "关联母稿": _field("关联母稿", 1),
    "实体标签": _field("实体标签", 4, options=["实体A"]),
    "创作交接": _field("创作交接", 1),
    "下一步": _field("下一步", 1),
    "缺口自白": _field("缺口自白", 1),
    "图片状态": _field("图片状态", 3, options=["已同步", "图片需更新"]),
    "来源情报": _field("来源情报", 1),
    "出处与依据": _field("出处与依据", 1),
    "是否发布": _field("是否发布", 7),
    "短编号": _field("短编号", 1005, auto_number={"type": "custom"}),
    "插图": _field("插图", 17),
}

POSTS_FIELDS = {
    "编号": _field("编号", 1),
    "作品编号": _field("作品编号", 1),
    "稿件标题": _field("稿件标题", 1),
    "账号": _field("账号", 1),
    "平台": _field("平台", 3),
    "实际时间": _field("实际时间", 1),
    "链接": _field("链接", 1),
    "状态": _field("状态", 3),
    "24小时缺测": _field("24小时缺测", 7),
    "7天缺测": _field("7天缺测", 7),
}

INTEL_FIELDS = {
    "编号": _field("编号", 1),
    "标题": _field("标题", 1),
    "我的想法": _field("我的想法", 1),
    "晚上聊": _field("晚上聊", 7),
    "状态": _field("状态", 3),
    "采集时间": _field("采集时间", 1),
}

TABLE_IDS = {
    "02 成稿库": "tblWorks",
    "03 运营中心": "tblPosts",
    "01 情报中心": "tblIntel",
}


class FakeFeishu:
    """内存版飞书多维表格：行为对齐 hm/feishu.py 中被 Sync 使用的子集。"""

    def __init__(self, app_id=None, app_secret=None, token=None, base_id=None):
        self._tables_path = "/bitable/v1/apps/appXXX/tables"
        self._table_ids = dict(TABLE_IDS)
        # 深拷贝表头，保证每个实例独立（测试间禁止共享可变状态）。
        self._fields_by_tid = {
            "tblWorks": copy.deepcopy(WORKS_FIELDS),
            "tblPosts": copy.deepcopy(POSTS_FIELDS),
            "tblIntel": copy.deepcopy(INTEL_FIELDS),
        }
        self._records = {tid: {} for tid in self._table_ids.values()}
        self._seq = 1
        self._clock = 1735300000000  # 毫秒时间戳，每次写递增
        self._auto_num = 43           # 短编号自动编号起点（HM-043）
        self._upload_count = 0
        self._focus_rid = None
        self.fail_upload_at = None      # int：第 N 次上传抛 MediaUploadError
        self.rev_bump_on_upload = None  # 真值：每次上传时偷偷改正文并刷新 last_modified（模拟手机并发改稿）
        self.rev_bump_rid = None        # 并发修改目标行；缺省用最近读取/筛选命中的行

    # ---- 与 hm/feishu.py 同签名的基础接口 ----

    def tables(self):
        return dict(self._table_ids)

    def _table_path(self, table):
        if table not in self._table_ids:
            raise FeishuError(f"飞书缺少数据表「{table}」，请先初始化")
        return f"{self._tables_path}/{self._table_ids[table]}"

    def _fields(self, table_path):
        tid = table_path.rsplit("/", 1)[-1]
        return {name: dict(field) for name, field in self._fields_by_tid[tid].items()}

    def read(self, table):
        """行列表，每行含 _rid 与各字段（type1 字符串 / type7 bool / type4 list / type17 附件 dict list）。"""
        tid = self._table_ids[table]
        rows = []
        for record in self._records[tid].values():
            row = dict(record["fields"])
            row["_rid"] = record["record_id"]
            rows.append(row)
        return rows

    def write(self, table, rows):
        """对齐 hm/feishu.py：过滤 type==17 附件字段后批量写入内存。"""
        tid = self._table_ids[table]
        for row in rows:
            values = {
                name: value
                for name, value in row.items()
                if not name.startswith("_")
                and self._fields_by_tid[tid].get(name, {}).get("type") != 17
            }
            if not values:
                continue
            if row.get("_rid"):
                self._merge(tid, row["_rid"], values)
            else:
                self._create(tid, values)

    def upload_illustration(self, content):
        """依次返回 file_token_1 / file_token_2 / ...；可注入第 N 次失败与并发改稿。"""
        self._upload_count += 1
        if self.fail_upload_at == self._upload_count:
            raise MediaUploadError(f"模拟素材上传失败（第 {self._upload_count} 张）")
        if self.rev_bump_on_upload:
            rid = self.rev_bump_rid or self._focus_rid
            if rid:
                for tid in self._records:
                    if rid in self._records[tid]:
                        self._merge(tid, rid, {"正文": f"并发修改v{self._upload_count}"})
                        break
        return f"file_token_{self._upload_count}"

    # ---- 记录 API（_call 模拟） ----

    def _pages(self, path, *, page_size=100):
        yield from self._call("GET", path, query={"page_size": page_size})["items"]

    def _call(self, method, path, body=None, query=None):
        query = query or {}
        body = body or {}
        if method == "GET":
            if path.endswith("/fields"):
                tid = self._tid_of(path[: -len("/fields")])
                items = [dict(f) for f in self._fields_by_tid[tid].values()]
                return {"items": items, "has_more": False}
            match = re.fullmatch(r"(.*)/records/([^/]+)", path)
            if match:
                tid = self._tid_of(match.group(1))
                record = self._records[tid].get(match.group(2))
                if record is None:
                    raise FeishuError(f"记录不存在 {path}")
                self._focus_rid = match.group(2)
                return {"record": self._snapshot(record)}
            if path.endswith("/records"):
                tid = self._tid_of(path[: -len("/records")])
                items = [
                    self._snapshot(record)
                    for record in self._records[tid].values()
                    if self._match(tid, record, query)
                ]
                if items:
                    self._focus_rid = items[0]["record_id"]
                return {"items": items, "has_more": False}
            raise FeishuError(f"未实现的 GET {path}")
        if method == "POST":
            if path.endswith("/records/batch_create"):
                tid = self._tid_of(path[: -len("/records/batch_create")])
                created = [
                    self._create(tid, rec.get("fields") or {})
                    for rec in body.get("records") or []
                ]
                return {"records": [self._snapshot(r) for r in created]}
            if path.endswith("/records/batch_update"):
                tid = self._tid_of(path[: -len("/records/batch_update")])
                updated = [
                    self._merge(tid, rec["record_id"], rec.get("fields") or {})
                    for rec in body.get("records") or []
                ]
                return {"records": [self._snapshot(r) for r in updated]}
            if path.endswith("/records"):
                tid = self._tid_of(path[: -len("/records")])
                return {"record": self._snapshot(self._create(tid, body.get("fields") or {}))}
            raise FeishuError(f"未实现的 POST {path}")
        if method == "PUT":
            match = re.fullmatch(r"(.*)/fields/([^/]+)", path)
            if match:
                self._append_options(self._tid_of(match.group(1)), match.group(2), body)
                return {"field": {}}
            match = re.fullmatch(r"(.*)/records/([^/]+)", path)
            if match:
                tid = self._tid_of(match.group(1))
                rid = match.group(2)
                if rid not in self._records[tid]:
                    raise FeishuError(f"记录不存在 {path}")
                self._focus_rid = rid
                return {"record": self._snapshot(self._merge(tid, rid, body.get("fields") or {}))}
            raise FeishuError(f"未实现的 PUT {path}")
        raise FeishuError(f"未实现的方法 {method} {path}")

    def _tid_of(self, base_path):
        return base_path.rsplit("/", 1)[-1]

    def _match(self, tid, record, query):
        """filter=CurrentValue.[字段]="值"（支持 AND(...) 多条件）。

        type==1005 自动编号：只按数字部分数值比较——记录存 'HM-042'，
        查询 '42' 命中、查询 'HM-042' 不命中（复刻真实飞书前缀坑）。
        """
        flt = query.get("filter") or ""
        if not flt:
            return True
        wrapped = re.fullmatch(r"AND\((.*)\)", flt, flags=re.S)
        parts = [p.strip() for p in (wrapped.group(1).split(",") if wrapped else [flt])]
        for part in parts:
            cond = re.fullmatch(r'CurrentValue\.\[(.+?)\]="(.*)"', part, flags=re.S)
            if not cond:
                return False
            name, wanted = cond.group(1), cond.group(2)
            field = self._fields_by_tid[tid].get(name)
            stored = record["fields"].get(name)
            if field is not None and field["type"] == 1005:
                digits = "".join(ch for ch in str(stored) if ch.isdigit())
                if not digits or not wanted.isdigit() or int(digits) != int(wanted):
                    return False
            elif isinstance(stored, bool):
                if (wanted == "true") != stored:
                    return False
            elif isinstance(stored, list):
                if wanted not in stored:
                    return False
            elif stored != wanted:
                return False
        return True

    def _create(self, tid, fields):
        rid = f"rec{self._seq}"
        self._seq += 1
        values = dict(fields)
        names = set(self._fields_by_tid[tid])
        if "短编号" in names and "短编号" not in values:
            values["短编号"] = f"HM-{self._auto_num:03d}"
            self._auto_num += 1
        if "编号" in names and "编号" not in values:
            prefix = {"tblWorks": "W", "tblPosts": "P", "tblIntel": "I"}.get(tid, "R")
            values["编号"] = f"{prefix}-{self._seq:03d}"
        self._clock += 60_000
        record = {"record_id": rid, "fields": values, "last_modified_time": self._clock}
        self._records[tid][rid] = record
        return record

    def _merge(self, tid, rid, fields):
        record = self._records[tid].get(rid)
        if record is None:
            raise FeishuError(f"记录不存在 {rid}")
        record["fields"].update(fields)
        self._clock += 60_000
        record["last_modified_time"] = self._clock
        return record

    def _snapshot(self, record):
        return {
            "record_id": record["record_id"],
            "fields": dict(record["fields"]),
            "last_modified_time": record["last_modified_time"],
        }

    def _append_options(self, tid, field_id, body):
        # 真实飞书 API：PUT /fields/{field_id} body 为
        # {"field": {"type": 3|4, "property": {"options": [{"name": ...}]}}}
        inner = (body or {}).get("field") or body
        prop = inner.get("property") or {}
        options = prop.get("options") or []
        for field in self._fields_by_tid[tid].values():
            if field["field_id"] == field_id:
                existing = field["property"].setdefault("options", [])
                for option in options:
                    name = option.get("name") if isinstance(option, dict) else option
                    if not any(
                        (isinstance(o, dict) and o.get("name") == name) or o == name
                        for o in existing
                    ):
                        existing.append({"name": name})
                return
        raise FeishuError(f"字段不存在 {field_id}")

    # ---- 测试辅助 ----

    def seed(self, table, fields):
        """测试专用：直接落一行（短编号/编号缺省自动补），返回 rid。"""
        return self._create(self._table_ids[table], fields)["record_id"]

    def record(self, table, rid):
        tid = self._table_ids[table]
        record = self._records[tid].get(rid)
        if record is None:
            raise KeyError(rid)
        return self._snapshot(record)

    def options(self, table, name):
        tid = self._table_ids[table]
        return [
            o["name"] if isinstance(o, dict) else o
            for o in self._fields_by_tid[tid][name]["property"].get("options", [])
        ]


class FeishuSyncV2Tests(unittest.TestCase):
    """9 项红线测试 + 扩展契约测试。断言即契约：通过=符合，失败=实现违反契约。"""

    def setUp(self):
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        for name in ("FEISHU_TABLE_WORKS", "HM_TRASH_DIR"):
            os.environ.pop(name, None)
        self.fake = FakeFeishu()
        self._tmp = tempfile.TemporaryDirectory(prefix="hm_sync_v2_")
        self.sync = Sync(client=self.fake, trash_dir=self._tmp.name)
        # update(images=...) 按 CLI 语义接收本地图片文件路径
        self._imgs = []
        for name in ("img1.bin", "img2.bin", "img3.bin"):
            p = Path(self._tmp.name) / name
            p.write_bytes(name.encode("utf-8"))
            self._imgs.append(str(p))

    def tearDown(self):
        self._tmp.cleanup()
        self._env.stop()

    def seed_work(self, **fields):
        base = {
            "编号": "W-001",
            "短编号": "HM-042",
            "标题": "测试稿件",
            "正文": "旧文",
            "状态": "创作中",
            "目标平台": "小红书",
            "图片状态": "已同步",
            "是否发布": False,
        }
        base.update(fields)
        return self.fake.seed("02 成稿库", base)

    def work_record(self, rid):
        return self.fake.record("02 成稿库", rid)

    # ======================== 9 项红线测试 ========================

    def test_01_normalize_auto_id_前缀剥离(self):
        """'HM-042'→'42'；'042'→'42'；'42'→'42'；'HM-100'→'100'；无数字原样返回。"""
        self.assertEqual(normalize_auto_id("HM-042"), "42")
        self.assertEqual(normalize_auto_id("042"), "42")
        self.assertEqual(normalize_auto_id("42"), "42")
        self.assertEqual(normalize_auto_id("HM-100"), "100")
        self.assertEqual(normalize_auto_id("ABC"), "ABC")

    def test_02_intel_list_跨天未处理(self):
        """昨晚 晚上聊=True 状态空、三天前 我的想法非空 状态空 → 返回；
        今天 晚上聊=True 状态=已处理 → 排除（不限当天）。"""
        self.fake.seed("01 情报中心", {
            "编号": "I-1", "标题": "昨天晚聊", "晚上聊": True,
            "我的想法": "", "状态": "", "采集时间": "2025-12-26T10:00+08:00",
        })
        self.fake.seed("01 情报中心", {
            "编号": "I-2", "标题": "三天前想法", "晚上聊": False,
            "我的想法": "有戏", "状态": "", "采集时间": "2025-12-24T10:00+08:00",
        })
        self.fake.seed("01 情报中心", {
            "编号": "I-3", "标题": "今天已处理", "晚上聊": True,
            "我的想法": "", "状态": "已处理", "采集时间": "2025-12-27T10:00+08:00",
        })
        result = self.sync.intel_list()
        self.assertIsInstance(result, list)
        titles = {item["标题"] for item in result}
        self.assertEqual(titles, {"昨天晚聊", "三天前想法"})

    def test_03_create_关联母稿_与_多选实体复用(self):
        """关联母稿落库；实体标签大小写/空格复用已有词，新词交给记录接口，禁止改全表选项。"""
        created = self.sync.create({
            "标题": "新稿",
            "关联母稿": "W-001",
            "实体标签": ["实体A", "实体 a", "新实体"],
        })
        record = self.work_record(created["record_id"])
        self.assertEqual(record["fields"]["关联母稿"], "W-001")
        self.assertEqual(record["fields"]["实体标签"], ["实体A", "新实体"])
        self.assertEqual(self.fake.options("02 成稿库", "实体标签"), ["实体A"])
        self.assertEqual(created["id"], record["fields"]["短编号"])

    def test_04_update_字段改名硬报错(self):
        """payload 含表头没有的字段 → SchemaError，云端记录一字未动。"""
        rid = self.seed_work(正文="原正文")
        rev = self.sync.pull("HM-042")["rev_hash"]
        before = json.dumps(self.work_record(rid), sort_keys=True, ensure_ascii=False)
        with self.assertRaises(SchemaError):
            self.sync.update("HM-042", rev, {"旧字段名": "改错了", "正文": "新正文"})
        self.assertEqual(
            json.dumps(self.work_record(rid), sort_keys=True, ensure_ascii=False), before
        )

    def test_05_update_写前冲突拦截(self):
        """外部改云端后 update(expected_rev=旧 rev) → ConflictError，云端未被 payload 覆盖。"""
        rid = self.seed_work(正文="旧文")
        rev = self.sync.pull("HM-042")["rev_hash"]
        path = self.fake._table_path("02 成稿库") + f"/records/{rid}"
        self.fake._call("PUT", path, {"fields": {"正文": "外部新文"}})
        with self.assertRaises(ConflictError):
            self.sync.update("HM-042", rev, {"正文": "我的新文"})
        self.assertEqual(self.work_record(rid)["fields"]["正文"], "外部新文")

    def test_06_update_传图期间并发二次拦截(self):
        """全部图上传成功后、正式写入前再读 rev；上传期间手机并发改稿
        → ConflictError，且「插图」仍是旧附件（原子性：新图未写入）。"""
        old = [{"file_token": "old_1", "name": "old.png"}]
        rid = self.seed_work(正文="旧文", 插图=old)
        rev = self.sync.pull("HM-042")["rev_hash"]
        self.fake.rev_bump_on_upload = True
        with self.assertRaises(ConflictError):
            self.sync.update(
                "HM-042", rev, {"正文": "新文"},
                images=(self._imgs[0], self._imgs[1]),
            )
        record = self.work_record(rid)
        self.assertEqual(record["fields"]["插图"], old)
        self.assertTrue(record["fields"]["正文"].startswith("并发修改"))

    def test_07_update_第三张图失败原子回滚(self):
        """第 3 张上传失败 → 抛异常且云端「插图」仍是旧附件、其余文本字段未被覆盖。"""
        old = [{"file_token": "old_1", "name": "old.png"}]
        rid = self.seed_work(正文="旧文", 插图=old)
        rev = self.sync.pull("HM-042")["rev_hash"]
        self.fake.fail_upload_at = 3
        with self.assertRaises((SyncError, FeishuError)):
            self.sync.update(
                "HM-042", rev, {"正文": "新文"},
                images=(self._imgs[0], self._imgs[1], self._imgs[2]),
            )
        record = self.work_record(rid)
        self.assertEqual(record["fields"]["插图"], old)
        self.assertEqual(record["fields"]["正文"], "旧文")
        self.assertEqual(self.fake._upload_count, 3)

    def test_08_update_正文变更标图片需更新_加_trash留底清理(self):
        """改正文不传图 → 图片状态=图片需更新；旧文本快照入 trash_dir；
        31 天前备份被清理、30 天内备份保留。"""
        old = [{"file_token": "old_1", "name": "old.png"}]
        rid = self.seed_work(正文="旧文", 插图=old, 图片状态="已同步")
        trash = Path(self._tmp.name)
        old_file = trash / "HM-042_20260101-100000.json"
        old_file.write_text('{"旧": "过期备份"}', encoding="utf-8")
        keep_file = trash / "keep_1d.json"
        keep_file.write_text('{"旧": "近期备份"}', encoding="utf-8")
        now = time.time()
        os.utime(old_file, (now - 31 * 86400, now - 31 * 86400))
        os.utime(keep_file, (now - 1 * 86400, now - 1 * 86400))

        rev = self.sync.pull("HM-042")["rev_hash"]
        result = self.sync.update("HM-042", rev, {"正文": "新文"})
        self.assertEqual(result["record_id"], rid)

        record = self.work_record(rid)
        self.assertEqual(record["fields"]["正文"], "新文")
        self.assertEqual(record["fields"]["图片状态"], "图片需更新")
        self.assertEqual(record["fields"]["插图"], old)

        self.assertFalse(old_file.exists(), "31 天前的备份应被清理")
        self.assertTrue(keep_file.exists(), "30 天内的备份应保留")
        snapshots = [p for p in trash.glob("*.json") if p.name != keep_file.name]
        self.assertTrue(snapshots, "应生成一份旧正文快照")
        self.assertTrue(any("旧文" in p.read_text(encoding="utf-8") for p in snapshots))

    def test_manual_work_without_internal_id(self):
        self.seed_work(编号="", 品牌="黄毛 Benchmark")
        for _ in range(2):
            self.sync.publish("HM-042","手工稿","https://example.org/post",1766836800000)
        posts = self.fake.read("03 运营中心")
        self.assertEqual(len(posts),1)
        self.assertRegex(posts[0]["作品编号"], r"^W-[0-9a-f]{20}$")
        self.assertEqual(self.sync.pull("HM-042")["fields"]["编号"], posts[0]["作品编号"])

    def test_09_publish_字段映射_与_重试幂等(self):
        """posts 字段映射（稿件标题/链接/实际时间/作品编号/平台/账号）；
        同（作品编号,平台,链接）重试命中更新不新建；works 行置已发布。"""
        rid = self.seed_work(编号="W-001", 标题="母稿标题", 目标平台="小红书")
        url = "https://example.com/p/1"
        # 1766836800000 = 2025-12-27T20:00+08:00（契约期望字符串对应的毫秒值）
        first = self.sync.publish("HM-042", "标题一", url, 1766836800000, account="xhs")
        second = self.sync.publish("HM-042", "标题二", url, 1766836800000, account="xhs")

        posts = self.fake.read("03 运营中心")
        self.assertEqual(len(posts), 1)
        row = posts[0]
        self.assertEqual(row["稿件标题"], "标题二")
        self.assertEqual(row["链接"], url)
        self.assertEqual(row["实际时间"], "2025-12-27T20:00+08:00")
        self.assertEqual(row["作品编号"], "W-001")
        self.assertEqual(row["平台"], "小红书")
        # 账号按 accounts/config.json 带入：xhs → 名称「黄毛 Benchmark」
        self.assertEqual(row["账号"], "黄毛 Benchmark")
        self.assertEqual(first["post_record_id"], row["_rid"])
        self.assertEqual(second["post_record_id"], row["_rid"])
        self.assertEqual(set(first), {"post_record_id", "work_id", "account"})
        self.assertEqual(second["account"], "xhs")

        work = self.work_record(rid)
        self.assertEqual(work["fields"]["状态"], "已发布")
        self.assertIs(work["fields"]["是否发布"], True)

    # ======================== 扩展契约测试 ========================

    def test_10_schema_实时读表头(self):
        """schema('works') 返回物理表名 / table_id / 字段（名、type、options 与 Fake 表头一致）。"""
        schema = self.sync.schema()
        self.assertEqual(set(schema), {"table", "table_id", "fields"})
        self.assertEqual(schema["table"], "02 成稿库")
        self.assertEqual(schema["table_id"], "tblWorks")
        fields = schema["fields"]
        self.assertEqual(fields["编号"]["type"], 1)
        self.assertEqual(fields["短编号"]["type"], 1005)
        self.assertEqual(fields["插图"]["type"], 17)
        self.assertEqual(fields["状态"]["options"], ["待定题", "创作中", "待发布", "已发布", "弃稿"])
        self.assertEqual(fields["实体标签"]["options"], ["实体A"])
        self.assertEqual(fields["目标平台"]["options"], ["小红书", "公众号"])

    def test_11_auto_number_field_与_attachment_field(self):
        """自动编号字段=短编号；附件字段=候选名中 type==17 的「插图」。"""
        self.assertEqual(self.sync.auto_number_field(), "短编号")
        self.assertEqual(self.sync.attachment_field(), "插图")

    def test_12_find_record_前缀坑(self):
        """find_record('HM-042') 服务端按剥离后的 '42' 筛选命中；'042' 亦命中；
        不存在的编号抛 SyncError。"""
        rid = self.seed_work()
        found = self.sync.find_record("works", "HM-042")
        self.assertEqual(
            set(found), {"record_id", "display_id", "fields", "rev_hash", "last_modified"}
        )
        self.assertEqual(found["record_id"], rid)
        self.assertEqual(found["display_id"], "HM-042")
        self.assertEqual(found["fields"]["标题"], "测试稿件")
        self.assertEqual(found["rev_hash"], self.sync.pull("HM-042")["rev_hash"])
        self.assertEqual(self.sync.find_record("works", "042")["record_id"], rid)
        with self.assertRaises(SyncError):
            self.sync.find_record("works", "HM-999")

    def test_13_pull_不带_key_最近10条活跃摘要(self):
        """seed 12 条（最新区含 1 条弃稿）→ 恰好 10 条活跃摘要，弃稿不出现。"""
        for i in range(12):
            self.fake.seed("02 成稿库", {
                "编号": f"W-{i:03d}",
                "短编号": f"HM-{100 + i}",
                "标题": f"作品{i}",
                "状态": "弃稿" if i == 10 else "创作中",
            })
        result = self.sync.pull()
        self.assertIsInstance(result, dict)
        items = result["items"]
        self.assertEqual(len(items), 10)
        titles = {item["标题"] for item in items}
        self.assertNotIn("作品10", titles)
        self.assertEqual(titles, {f"作品{i}" for i in (1, 2, 3, 4, 5, 6, 7, 8, 9, 11)})

    def test_14_create_未知字段硬报错(self):
        """create payload 含表头未命名字段 → SchemaError 且不建行。"""
        with self.assertRaises(SchemaError):
            self.sync.create({"标题": "新稿", "幽灵字段": "x"})
        self.assertEqual(len(self.fake.read("02 成稿库")), 0)

    def test_15_create_返回带前缀显示编号(self):
        """create 返回 {"id": 'HM-…', "record_id": ...}，id 即云端短编号。"""
        created = self.sync.create({"标题": "新稿"})
        self.assertTrue(created["id"].startswith("HM-"))
        self.assertTrue(created["record_id"])
        self.assertEqual(
            self.work_record(created["record_id"])["fields"]["短编号"], created["id"]
        )

    def test_16_update_传图成功整套替换并置已同步(self):
        """旧 1 图 → 新 2 图：附件整套替换，图片状态=已同步。"""
        old = [{"file_token": "old_1", "name": "old.png"}]
        rid = self.seed_work(插图=old, 图片状态="图片需更新")
        rev = self.sync.pull("HM-042")["rev_hash"]
        self.sync.update(
            "HM-042", rev, {"正文": "新文"},
            images=(self._imgs[0], self._imgs[1]),
        )
        record = self.work_record(rid)
        tokens = [attachment["file_token"] for attachment in record["fields"]["插图"]]
        self.assertEqual(tokens, ["file_token_1", "file_token_2"])
        self.assertEqual(record["fields"]["图片状态"], "已同步")

    def test_17_update_expected_rev正确返回新rev(self):
        """expected_rev 正确 → 成功返回新 rev_hash（与再 pull 一致、与旧 rev 不同）。"""
        rid = self.seed_work(正文="旧文")
        rev0 = self.sync.pull("HM-042")["rev_hash"]
        result = self.sync.update("HM-042", rev0, {"正文": "新正文"})
        rev1 = self.sync.pull("HM-042")["rev_hash"]
        self.assertEqual(result["record_id"], rid)
        self.assertEqual(result["rev_hash"], rev1)
        self.assertNotEqual(rev1, rev0)

    def test_18_parse_published_at_iso与毫秒等价(self):
        """iso 与 ms（int/float/数字字符串）等价；输出北京时间 ISO 分钟精度。"""
        expected = "2024-12-27T20:00+08:00"
        for value in ("2024-12-27T12:00:00Z", 1735300800000, 1735300800000.0, "1735300800000"):
            self.assertEqual(parse_published_at(value), expected)
        self.assertEqual(parse_published_at("2024-12-27T20:00:00+08:00"), expected)
        self.assertRegex(parse_published_at("2025-12-27T20:00+08:00"),
                         r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}\+08:00$")

    def test_19_canonical_rev_内容指纹(self):
        """同一内容稳定；内容或 last_modified 变化 → 不同；输出 64 位 sha256 hex。"""
        record = {"fields": {"标题": "A", "正文": "B"}}
        h1 = canonical_rev(record, "1700000000000")
        h2 = canonical_rev(record, "1700000000000")
        h3 = canonical_rev({"fields": {"标题": "A", "正文": "C"}}, "1700000000000")
        h4 = canonical_rev(record, "1700000000001")
        self.assertEqual(h1, h2)
        self.assertNotEqual(h1, h3)
        self.assertNotEqual(h1, h4)
        self.assertRegex(h1, r"^[0-9a-f]{64}$")

    def test_other_number_cannot_match_auto(self):
        self.seed_work(编号="W-002")
        with self.assertRaises(SyncError):
            self.sync.pull("W-042")

    def test_unrelated_table_does_not_match(self):
        self.fake._table_ids = {"99 封存 · 成稿库":"tblWorks"}
        with self.assertRaises(SyncError):
            self.sync.schema("works")

    def test_text_id_and_publish_on_realistic_fields(self):
        schema = self.fake._fields_by_tid["tblWorks"]
        schema.pop("短编号")
        for key in ("状态","品牌","摘要"):
            schema[key] = _field(key, 1)
        for key in ("封面","阶段附件"):
            schema[key] = _field(key, 17)
        created = self.sync.create(dict(标题="草稿",品牌="AI Startups",摘要="简述",目标平台="公众号"))
        key = created["id"]
        self.assertRegex(key,r"^W-[0-9a-f]{20}$")
        rev = self.sync.pull(key)["rev_hash"]
        with self.assertRaises(SchemaError):
            self.sync.update(key,rev,{"插图":[]})
        with self.assertRaises(SchemaError):
            self.sync.update(key,rev,{"编号":"W-002"})
        self.sync.publish(key,"定稿","https://example.org/a","2026-12-17T14:00:00+08:00")
        self.assertEqual(self.sync.pull()["items"],[])
        with self.assertRaises(ConflictError):
            self.sync.publish(key,"不同稿","https://example.org/b","2026-12-18T14:00:00+08:00")
        self.assertEqual(self.fake.read("03 运营中心")[0]["链接"],"https://example.org/a")

    def test_attachments_are_ordered_and_links_are_ephemeral(self):
        def att(tokens):
            return [{"file_token":v, "tmp_url":"example"} for v in tokens]
        self.assertEqual(canonical_rev({"插图":att("a")},"1"),
                         canonical_rev({"插图":[{"file_token":"a"}]},"1"))
        with self.assertRaises(ReadbackError):
            self.sync._verify_writeback({"插图":att("ab")},{"插图":att("ba")},WORKS_FIELDS)

    def test_do_not_rediscuss_unchanged_notes(self):
        self.fake.seed("01 情报中心",{"编号":"I-2","我的想法":"看完","已聊指纹":sync_mod.uid("N","看完")})
        self.assertEqual(self.sync.intel_list(),[])

    def test_20_table_id_映射与环境变量优先(self):
        """默认按候选名匹配三张表；works 优先环境变量 FEISHU_TABLE_WORKS。"""
        self.assertEqual(self.sync.table_id("works"), "tblWorks")
        self.assertEqual(self.sync.table_id("posts"), "tblPosts")
        self.assertEqual(self.sync.table_id("intel"), "tblIntel")
        os.environ["FEISHU_TABLE_WORKS"] = "tblCustomWorks"
        self.assertEqual(self.sync.table_id("works"), "tblCustomWorks")


if __name__ == "__main__":
    unittest.main()

