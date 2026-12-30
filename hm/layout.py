"""飞书物理布局。保留业务编号和命令，日常流程不访问封存表。"""

import json
import ipaddress
import re
from urllib.parse import urlsplit
from pathlib import Path

from .review import METRICS, PERIODS
from .operations import POST_FIELDS
from .store import SCHEMA

LEGACY_NAMES = {
    "02 选题库": "97 旧选题库",
    "02 素材库": "98 旧素材库",
    "02 成稿库": "04 成稿库",
    "03 运营中心": "05 运营复盘",
    "04 研究档案 · 跑分": "99 历史跑分",
    "90 设置 · 栏目": "92 栏目设置",
    "90 系统 · 信源": "90 信源管理",
    "90 系统 · 预算": "91 预算账本"
}
NAMES = {
    "情报库": "01 情报中心",
    "选题库": "97 旧选题库",
    "选题素材": "98 旧素材库",
    "作品库": "04 成稿库",
    "发布记录": "05 运营复盘",
    "跑分档案": "99 历史跑分",
    "知识库": "92 栏目设置",
    "信源库": "90 信源管理",
    "工作台": "91 预算账本",
}
ARCHIVE = {t: "99 封存 · " + t for t in SCHEMA if t not in NAMES}
FIELDS = {k: SCHEMA[k].copy() for k in NAMES}
FIELDS["情报库"].update(附件=17, 原文摘要=1, 阅读链接=15, 关联榜单=1, 各方回应=1, 选型参考=1, 新榜线索=7, 推荐理由=1, 入榜记录=1)
for table in ("选题库", "选题素材", "作品库"):
    FIELDS[table]["记录类型"] = 1
FIELDS["发布记录"].update(SCHEMA["复盘"], 记录类型=1)
for period in PERIODS:
    for metric in (*METRICS, "备注"):
        FIELDS["发布记录"][period + metric] = SCHEMA["运营快照"][metric]
FIELDS["发布记录"].update(POST_FIELDS)
# 栏目表仅投影仓库配置，写入由栏目拔插命令单独管理。
ACTIVE = NAMES.copy()
PHYSICAL = {v: FIELDS[k] for k, v in ACTIVE.items()}
TYPES = {"选题素材": "素材", "选题库": "选题", "作品库": "稿件", "发布记录": "发布", "复盘": "复盘"}
PARENT = {"运营快照": "发布记录", "复盘": "发布记录"}


def accounts():
    return json.loads(
        (Path(__file__).resolve().parents[1] / "accounts/config.json").read_text("utf8")
    )


def snapshots(posts):
    for post in posts:
        if not post.get("编号"):
            continue
        for period in PERIODS:
            values = {
                k: post[period + k]
                for k in (*METRICS, "备注")
                if post.get(period + k) not in (None, "")
            }
            if values:
                yield {
                    "编号": post["编号"] + "-" + period,
                    "发布编号": post["编号"],
                    "观察期": period,
                    **values,
                }


def public_link(value):
    """只投影完整的公开 HTTPS 地址，原始链接本身不做改写。"""
    if not isinstance(value, str) or not value or re.search(r"[\s\x00-\x1f\x7f\\]", value):
        return None
    try:
        parts = urlsplit(value)
        host = parts.hostname
        if parts.scheme != "https" or not host or parts.username is not None or parts.password is not None:
            return None
        if parts.port not in (None, 443):
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            domain = host.encode("idna").decode("ascii").lower()
            labels = domain.split(".")
            if len(labels) < 2 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels):
                return None
            if labels[-1] in {"local", "localhost", "internal", "test", "example", "invalid"} or not re.fullmatch(r"[a-z][a-z0-9-]*", labels[-1]):
                return None
        return {"text": "查看原文", "link": value}
    except (ValueError, UnicodeError):
        return None


class Remote:
    """一个命令内复用创作和运营行，写入后失效。预算账本始终实时读。"""

    compact = True

    def __init__(self, api):
        self.api = api
        self.cache = {}
        self.sources = {}
        self.source_ready = False

    def _call(self, *args, **kwargs):
        return self.api._call(*args, **kwargs)

    def _shared_rows(self, table):
        if table not in self.cache:
            self.cache[table] = self.api.read(NAMES[table])
        return self.cache[table]

    def read(self, name):
        if name == "账号库":
            return accounts()
        if name == "运营快照":
            return list(
                snapshots(
                    row
                    for row in self._shared_rows("发布记录")
                    if (row.get("记录类型") or "发布") == "发布"
                )
            )
        table = PARENT.get(name, name)
        if table not in NAMES:
            raise ValueError("该表已停用，当前工作室不再读取此表")
        if name == "情报库":
            # 保持采集、查重和核稿的逻辑字段「摘要」始终指向原文。
            rows = self.api.read(NAMES[table])
            self.sources = {}
            for row in rows:
                if row.get("原文摘要"):
                    row["摘要"] = row.pop("原文摘要")
                if row.get("编号"):
                    self.sources[row["编号"]] = row.copy()
            return rows
        if name not in TYPES:
            return self.api.read(NAMES[table])
        return [
            {k: v for k, v in row.items() if k == "_rid" or k in SCHEMA[name]}
            for row in self._shared_rows(table)
            if (row.get("记录类型") or TYPES[table]) == TYPES[name]
        ]

    def read_one(self, name, rid):
        if name not in ("情报库", "工作台"):
            raise ValueError("该表不支持单条回读")
        row = self.api.read_one(NAMES[name], rid)
        if name == "情报库":
            if row.get("原文摘要"):
                row["摘要"] = row.pop("原文摘要")
            if row.get("编号"):
                self.sources[row["编号"]] = row.copy()
        return row

    def _project(self, patch):
        if "手机速读" in patch:
            row = {**self.sources.get(patch.get("编号"), {}), **patch}
            patch = {**patch, "阅读链接": public_link(row.get("原始链接"))}
        if "摘要" not in patch and "中文摘要" not in patch:
            return patch
        row = {**self.sources.get(patch["编号"], {}), **patch}
        if row.get("采集方式") != "自动":
            return patch
        # 同一次写入保存原文与展示值。无正文时不将中文当作下一轮原始证据。
        raw = row.get("摘要", "")
        return {**patch, "原文摘要": raw, "摘要": (row.get("中文摘要") or "") if raw else ""}

    def write(self, name, rows):
        table = PARENT.get(name, name)
        if table not in ACTIVE or table == "知识库":
            raise ValueError("已封存表禁止写入")
        if name == "情报库":
            rows = [self._project(r) for r in rows]
            if not self.source_ready and any("原文摘要" in r for r in rows):
                self.api.setup({NAMES[name]: {"编号": 1, "原文摘要": 1}})
                self.source_ready = True
        if name == "运营快照":
            posts = {r["编号"]: r for r in self.read("发布记录") if r.get("编号")}
            updates = {}
            for patch in rows:
                post, sep, period = patch["编号"].rpartition("-")
                if (
                    not sep
                    or period not in PERIODS
                    or post not in posts
                    or patch.get("发布编号", post) != post
                    or patch.get("观察期", period) != period
                ):
                    raise ValueError("快照与发布记录不匹配")
                update = updates.setdefault(post, {"_rid": posts[post]["_rid"]})
                update.update(
                    {period + k: patch[k] for k in (*METRICS, "备注") if k in patch}
                )
            rows = list(updates.values())
        elif name in TYPES:
            rows = [{**r, "记录类型": TYPES[name]} for r in rows]
            for row in rows:
                if name in ("作品库", "选题库") and row.get("平台"):
                    row.setdefault("载体平台", row["平台"])
        self.cache.pop(table, None)
        self.api.write(NAMES[table], rows)


def check_write_table(api):
    if "工作台" in api.tables():
        raise ValueError("请先执行 upgrade 迁移旧工作台，避免重复建立账本")
    api.setup({NAMES["工作台"]: FIELDS["工作台"]})


def _index(rows):
    result = {r["编号"]: r for r in rows if r.get("编号")}
    if len(result) != len(rows):
        raise ValueError("有重复或缺失编号，停止迁移")
    return result


def migrate(api):
    """原位升级，先补字段、复制与比对，再改名。旧表保留，重复运行不重放封存数据。"""
    tables = api.tables()
    if "02 创作中心" in tables:
        raise ValueError("请先迁移旧创作中心，避免分流写入")
    # 已经使用当前结构的共享底座中，旧版同名表也可能属于其他项目。
    if set(ACTIVE.values()) <= tables.keys():
        api.setup(PHYSICAL)
        return
    targets = NAMES | ARCHIVE
    if any(old in tables and new in tables for old, new in targets.items()):
        raise ValueError("检测到新旧表重名，暂停以免分流写入")
    current = {k: k if k in tables else v for k, v in NAMES.items()}
    if not any(k in tables for k in targets):
        api.setup(PHYSICAL)
        return
    if "人工收件箱" in tables and any(
        r.get("状态") not in ("已处理", "忽略") for r in api.read("人工收件箱")
    ):
        raise ValueError("旧收件箱仍有未处理投稿，请先处理")
    if "账号库" in tables and _index(
        [
            {k: v for k, v in r.items() if k in SCHEMA["账号库"]}
            for r in api.read("账号库")
        ]
    ) != _index(accounts()):
        raise ValueError("账号配置与旧表不同，保留旧表，需先核对账号")
    api.setup({current[k]: FIELDS[k] for k in ACTIVE})
    for name in ("选题库", "发布记录"):
        rows = api.read(current[name])
        patches = [
            {"_rid": r["_rid"], "记录类型": TYPES[name]}
            for r in rows
            if not r.get("记录类型") and r.get("编号")
        ]
        if patches:
            api.write(current[name], patches)
    for source in ("复盘", "运营快照"):
        if source not in tables:
            continue
        src = _index(api.read(source))
        if not src:
            continue
        dest = current[PARENT[source]]
        existing = _index(api.read(dest))
        changes = {}
        if source == "运营快照":
            for r in src.values():
                period = r["观察期"]
                post = r["发布编号"]
                if (
                    period not in PERIODS
                    or post not in existing
                    or existing[post].get("记录类型") != "发布"
                ):
                    raise ValueError("旧快照无对应发布记录")
                update = changes.setdefault(post, {"_rid": existing[post]["_rid"]})
                for k in (*METRICS, "备注"):
                    if r.get(k) in (None, ""):
                        continue
                    field = period + k
                    if update.get(field, existing[post].get(field)) not in (
                        None,
                        "",
                        r[k],
                    ):
                        raise ValueError("旧快照与已有指标冲突")
                    update[field] = r[k]
            expected = changes
        else:
            expected = {
                k: {
                    **{f: v for f, v in r.items() if f in SCHEMA[source]},
                    "记录类型": TYPES[source],
                }
                for k, r in src.items()
            }
            changes = {k: r for k, r in expected.items() if k not in existing}
        if changes:
            api.write(dest, list(changes.values()))
        after = _index(api.read(dest))
        if any(
            after.get(k, {}).get(f) != v
            for k, row in expected.items()
            for f, v in row.items()
            if v != ""
        ):
            raise ValueError("历史数据回读不符，原表保留")
    changed = []
    try:
        for old, new in targets.items():
            if old in tables:
                path = api._table_path(old)
                api._call("PATCH", path, {"name": new})
                changed.append((path, old))
        after = api.tables()
        if not PHYSICAL.keys() <= after.keys() or any(
            after.get(new) != tables[old]
            for old, new in targets.items()
            if old in tables
        ):
            raise ValueError("表标识发生变化")
    except Exception:
        for path, old in reversed(changed):
            api._call("PATCH", path, {"name": old})
        api.tables()
        raise

