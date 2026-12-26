"""一次性迁移。只在明确切换工作室时执行，不进入日常栏目拔插。"""
from datetime import datetime
from urllib.parse import quote

from . import column_switch, intake, layout, views, workspace
from .review import BEIJING

OLD = {"情报库": {"白天读报", "晚上聊", "随手记", "接着看"},
       "选题库": {"稿件历史", "继续创作", "存稿库", "栏目看板", "写作看板"}}
COMPANY = "04 研究档案 · 公司"


def _grids(api, table, specs):
    path = api._table_path(layout.NAMES[table])
    fields = api._fields(path)
    base = path + "/views"
    current = list(api._pages(base))
    for name, spec in specs.items():
        prop = views.desired_properties(table, name, fields, spec)
        hits = [v for v in current if v["view_name"] == name]
        if len(hits) > 1 or hits and hits[0]["view_type"] != "grid":
            raise ValueError("视图冲突")
        item = hits[0] if hits else api._call("POST", base, {"view_name": name, "view_type": "grid"})["view"]
        url = base + "/" + quote(item["view_id"], safe="")
        if not hits or not views._matches(api._call("GET", url)["view"], name, prop):
            api._call("PATCH", url, {"property": prop})
        if not views._matches(api._call("GET", url)["view"], name, prop):
            raise ValueError("工作视图回读不符")


def _sources(api):
    table = layout.NAMES["信源库"]
    text = {s["id"]: s["intro"] for s in intake.config()} | {"manual": intake.MANUAL_INTRO}
    rows = api.read(table)
    if not all(50 <= len(t) <= 70 for t in text.values()):
        raise ValueError("目录简介长度异常")
    state = lambda items: {r["_rid"]: (r.get("编号"), r.get("启用"), r.get("间隔小时")) for r in items}
    patches = [{"_rid": r["_rid"], "信源简介": text[r["编号"]]} for r in rows
               if not r.get("信源简介") and r.get("编号") in text]
    if patches:
        api.write(table, patches)
    after = api.read(table)
    if state(rows) != state(after) or not all(50 <= len(r.get("信源简介", "")) <= 70 for r in after):
        raise ValueError("信源回读不符")
    print("信源简介全部合规，开关及间隔不变", len(after), flush=True)


def _retire(api, table, names):
    base = api._table_path(layout.NAMES[table]) + "/views"
    current = list(api._pages(base))
    if table == "情报库":
        if not any(v["view_name"] == "丢一条灵感" and v["view_type"] == "form" for v in current):
            raise ValueError("缺少新表单")
    removed = 0
    for name in sorted(names):
        hits = [v for v in current if v["view_name"] == name]
        if not hits:
            continue
        if len(hits) != 1 or hits[0]["view_type"] != ("form" if name == "随手记" else "grid"):
            raise ValueError("旧入口重名或类型不符")
        url = base + "/" + quote(hits[0]["view_id"], safe="")
        api._call("DELETE", url)
        removed += 1
    print(table, "撤下旧视图", removed, flush=True)
    if any(v["view_name"] in names for v in api._pages(base)):
        raise ValueError("旧入口残留")


def _snapshot(api, table):
    """忽略附件临时下载地址，以及新增空字段与未勾选字段的表示差异。"""
    def normalize(k, value):
        if k in {"附件", "插图", "截图"} and isinstance(value, list):
            return [(f.get("file_token"), f.get("name"), f.get("size")) for f in value]
        return value
    return {r["_rid"]: {k: normalize(k, v) for k, v in r.items()
                        if k != "接着看" and v is not False and v not in (None, "", [])}
            for r in api.read(table)}


def launch(api):
    tables = api.tables()
    if not set(layout.ACTIVE.values()) <= tables.keys():
        raise ValueError("工作室表不全")
    if COMPANY in tables and api.read(COMPANY):
        raise ValueError("公司表已非空")
    intel = layout.NAMES["情报库"]
    topics = layout.NAMES["选题库"]
    sources = layout.NAMES["信源库"]
    knowledge = layout.NAMES["知识库"]
    # 保存完整记录而非仅保存编号，以发现正文、私有标记或其他项目被改动。
    before = {t: _snapshot(api, t) for t in (intel, topics)}
    source_before = {r["_rid"]: r for r in api.read(sources)}
    knowledge_before = {r["_rid"]: r for r in api.read(knowledge)}
    _, known = column_switch.catalog()
    if any(r.get("接着看") for r in api.read(intel)):
        raise ValueError("接着看已有内容，未执行迁移")
    if not any(v["view_name"] == "丢一条灵感" and v["view_type"] == "form"
               for v in api._pages(api._table_path(intel) + "/views")):
        raise ValueError("未找到新版表单")
    print("核对业务字段", flush=True)
    api.setup({layout.NAMES[t]: layout.FIELDS[t] for t in ("选题库", "信源库", "知识库")})
    _sources(api)
    print("栏目配置", column_switch.sync(api, True), flush=True)
    specs = views.daily_specs()
    for table in ("知识库", "选题库", "信源库", "情报库"):
        print("核对视图", table, flush=True)
        subset = {n:s for n,s in specs[table].items() if s[2] != "稿件"}
        _grids(api, table, subset)
    for table, names in OLD.items():
        _retire(api, table, names)
    path = api._table_path(intel)
    field = api._fields(path).get("接着看")
    if field:
        if field["type"] != 7 or any(r.get("接着看") for r in api.read(intel)):
            raise ValueError("接着看已有内容")
        api._call("DELETE", path + "/fields/" + quote(field["field_id"], safe=""))
    if "接着看" in api._fields(path):
        raise ValueError("旧字段残留")
    print("核对空公司表与总览", flush=True)
    if COMPANY in tables:
        if api.tables().get(COMPANY) != tables[COMPANY] or api.read(COMPANY):
            raise ValueError("公司表变化")
        api._call("DELETE", api._table_path(COMPANY))
    if COMPANY in api.tables():
        raise ValueError("公司表仍在")
    if workspace.TABLE in tables:
        owner = workspace.manifest()["id"]
        old = workspace._existing(api, owner).get(owner + "/data/companies")
        if old:
            if old.get("人工备注"):
                api.write(workspace.TABLE, [{"_rid":old["_rid"],"状态":"已停用"}])
            else:
                api._call("DELETE", api._table_path(workspace.TABLE) + "/records/" + quote(old["_rid"], safe=""))
        workspace.sync(api, datetime.now(BEIJING))
    for t, rows in before.items():
        after = _snapshot(api, t)
        if rows != after:
            raise ValueError("业务记录发生变化")
    source_after = {r["_rid"]: r for r in api.read(sources)}
    if set(source_before) != set(source_after) or any(
        {k: v for k, v in row.items() if k != "信源简介"} !=
        {k: v for k, v in source_after[rid].items() if k != "信源简介"}
        or (row.get("信源简介") and row["信源简介"] != source_after[rid].get("信源简介"))
        for rid, row in source_before.items()
    ):
        raise ValueError("信源记录发生变化")
    knowledge_after = {r["_rid"]: r for r in api.read(knowledge)}
    managed = {"编号", "标题", "版本", "分类", "品牌", "载体平台", "关联编号",
               "启用", "写作技能", "成稿视图", "链接"}
    for rid, row in knowledge_before.items():
        if rid not in knowledge_after:
            raise ValueError("知识库记录丢失")
        entry = known.get(row.get("编号"))
        allowed = managed if entry and entry.default else ({"启用"} if entry else set())
        if {k: v for k, v in row.items() if k not in allowed} != {
            k: v for k, v in knowledge_after[rid].items() if k not in allowed
        }:
            raise ValueError("知识库记录发生变化")
    check = column_switch.sync(api)
    if any(check[k] for k in ("新增视图", "撤下视图", "停用旧配置")):
        raise ValueError("栏目同步未收敛")
    print("保留情报", len(before[intel]), "创作", len(before[topics]), "启用栏目", check["活动栏目"])
    status = views.rollout(api)
    relevant = {name for table in ("知识库", "选题库", "信源库", "情报库")
                for name in specs[table]}
    failures = sum(status["各视图"].get(name) != "回读通过" for name in relevant)
    other_differences = sum(value != "回读通过" for name, value in status["各视图"].items()
                            if name not in relevant)
    print("业务记录核验数量", sum(map(len, before.values())), flush=True)
    print("迁移视图异常数量", failures, "其他视图差异数量", other_differences, flush=True)
    return int(bool(failures))
