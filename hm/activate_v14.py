"""V1.4 的受限上线入口。只写栏目开关、读报视图和两个学习字段。"""
import json
import re
from datetime import date
from urllib.parse import quote

from . import columns, desk, flash, intake, layout, learning, reading, views
from .feishu import FeishuError
from .store import Store

TARGETS = {"04-benchmark-glossary": "解释型", "01-weekly-rankings": "数据型",
           columns.PILOT: "判断型"}
INTEL = layout.NAMES["情报库"]


def _store(api):
    return Store(remote=layout.Remote(api))


def _targets(db):
    targets = [e for e in columns._catalog() if e.slug in TARGETS and e.version == "2"]
    if len(targets) != len(TARGETS):
        raise ValueError("模板缺失")
    for e in targets:
        for platform in e.platforms:
            snap = columns._desktop_entry(e, platform, desk.account_for(platform))
            columns.validate_snapshot(snap, e.brand, e.name, platform)
            if snap["协作方式"] != TARGETS[e.slug]:
                raise ValueError("协作方式不符")
        known = {columns.uid("COL", e.slug, v) for v in ("1", "2")}
        for row in db.rows(columns.TABLE):
            if row["编号"] in known:
                if (row.get("分类") != columns.CATEGORY or row.get("标题") != e.name
                        or row.get("关联编号") != e.slug
                        or row["编号"] != columns.uid("COL", e.slug, str(row.get("版本")))
                        or not row.get("_rid")):
                    raise ValueError("栏目元数据冲突")
            elif (row.get("标题") == e.name or row.get("关联编号") == e.slug) and row.get("启用"):
                raise ValueError("未知的启用版")
    return targets


def activate_columns(api):
    db = _store(api)
    targets = _targets(db)
    for e in targets:
        if not db.get(columns.TABLE, e.key):
            db.put(columns.TABLE, e.key, 标题=e.name, 分类=columns.CATEGORY, 版本=e.version,
                   链接=e.path.relative_to(columns.ROOT).as_posix(), 关联编号=e.slug, 启用=False)
    db.save()
    db = _store(api)
    _targets(db)
    original = []
    for e in targets:
        db.require(columns.TABLE, e.key)
        for version in ("1", "2"):
            key = columns.uid("COL", e.slug, version)
            row = db.get(columns.TABLE, key)
            if row is None:
                continue
            enabled = row.get("启用") is True
            if enabled != (version == "2"):
                original.append((key, enabled))
                db.put(columns.TABLE, key, 启用=not enabled)
    # 一次 batch_update 切换，避免逐个停用时出现空窗。
    try:
        db.save()
        check = _store(api)
        for e in targets:
            for platform in e.platforms:
                snap = columns.load_desktop(check, e.name, platform, desk.account_for(platform), brand=e.brand)
                if snap["版本"] != "2" or snap["协作方式"] != TARGETS[e.slug]:
                    raise ValueError("启用版回读不符")
    except Exception:
        # 写入结果不确定时先复读，未生效的项不重复写入。
        rollback = _store(api)
        _targets(rollback)
        for key, enabled in original:
            if (rollback.require(columns.TABLE, key).get("启用") is True) != enabled:
                rollback.put(columns.TABLE, key, 启用=enabled)
        rollback.save()
        raise
    return {e.name: "V2 " + TARGETS[e.slug] for e in targets}


def _grid(api, name):
    path = api._table_path(INTEL) + "/views"
    hits = [v for v in api._pages(path) if v["view_name"] == name]
    if not hits:
        return None, None
    if len(hits) != 1 or hits[0]["view_type"] != "grid":
        raise ValueError("视图冲突")
    path += "/" + quote(hits[0]["view_id"], safe="")
    return path, api._call("GET", path)["view"]


def _ids(api, view_id):
    path = api._table_path(INTEL) + "/records"
    result = set()
    query = {"page_size": 500, "view_id": view_id, "field_names": json.dumps(["编号"], ensure_ascii=False)}
    while True:
        data = api._call("GET", path, query=query)
        before = len(result)
        result.update(row["record_id"] for row in data.get("items") or [])
        if not data.get("has_more"):
            return result
        if not data.get("page_token") or before == len(result):
            raise ValueError("视图分页异常")
        query["page_token"] = data["page_token"]


def _filters_match(view, desired):
    prop = view.get("property") or {}
    return views._matches(view, "晚上聊", {**desired, "hidden_fields": prop.get("hidden_fields", [])})


def evening(api):
    fields = api._fields(api._table_path(INTEL))
    spec = views._compact_specs()["情报库"]["晚上聊"]
    desired = views._evening_properties(fields, views._properties(fields, *spec))
    path, view = _grid(api, "晚上聊")
    if not view:
        views.rollout(api, apply=True, evening_only=True)
        path, view = _grid(api, "晚上聊")
    if not view:
        raise ValueError("缺少晚间视图")
    if not _filters_match(view, desired):
        if not _filters_match(view, views._legacy_evening(fields, desired)):
            raise ValueError("保留自定义筛选")
        # 只替换旧版约定的筛选，保留其余列设置。
        api._call("PATCH", path, {"property": {"filter_info": desired["filter_info"]}})
    current = api._call("GET", path)["view"]
    if not _filters_match(current, desired):
        raise ValueError("筛选回读不符")
    rows = api.read(INTEL)
    expected = {r["_rid"] for r in rows if reading.flagged(r)}
    actual = _ids(api, current["view_id"])
    if expected != actual:
        print("V14 晚间视图差异", json.dumps({"遗漏": len(expected-actual), "额外": len(actual-expected)}))
        raise ValueError("记录不一致")
    return "筛选与实际记录一致"


def hide_learning_fields(api):
    # 新字段默认可能出现在既有视图。只追加隐藏这两列，不更改用户原有列顺序及筛选。
    fields = api._fields(api._table_path(INTEL))
    extra = {fields[n]["field_id"] for n in ("学习内容", "接着看")}
    for name in ("白天读报", "晚上聊", "全部情报"):
        path, view = _grid(api, name)
        if not view:
            raise ValueError("缺少读报视图")
        hidden = view["property"].get("hidden_fields") or []
        if not extra.issubset(hidden):
            updated = [*hidden, *sorted(extra.difference(hidden))]
            api._call("PATCH", path, {"property": {"hidden_fields": updated}})
            after = api._call("GET", path)["view"]["property"]
            if set(after.get("hidden_fields") or []) != set(updated):
                raise ValueError("学习字段展示差异")
    return "普通视图保留，学习字段独立"


def check_learning(api):
    if views.learning_view(api, apply=True)["状态"] != "回读通过":
        raise ValueError("学习视图配置不一致")
    _, view = _grid(api, "接着看")
    if _ids(api, view["view_id"]) != {r["_rid"] for r in api.read(INTEL) if r.get("接着看") is True}:
        raise ValueError("学习列表不一致")
    return "视图与实际记录一致"


def check_desk(api):
    db = _store(api)
    result = desk.today(db, with_columns=True)
    if "启用栏目" not in result or result["标记总数"] != sum(map(reading.flagged, db.rows("情报库"))):
        raise ValueError("开工检查失败")
    return {"开工": True, "启用信源": sum(r.get("启用") is True for r in db.rows("信源库")),
            "读报数": sum(r.get("阅读中") is True for r in db.rows("情报库"))}


def check_budget(api):
    db = _store(api)
    db.require("工作台", flash.LEDGER + "-guard")
    flash._read(db.require("工作台", flash.LEDGER), date.fromisoformat(intake.now()[:10]))
    return "预算账本有效"


def launch(api):
    failed = False
    def fields(api):
        if learning.learning_fields(api, apply=True)["缺少"]:
            raise ValueError("未补齐学习字段")
        return "已回读"
    def preflight(api):
        db = _store(api)
        _targets(db)
        reading.prior_notes(db)
        learning.learning_fields(api)
        for name in ("白天读报", "晚上聊", "全部情报", "接着看"):
            _grid(api, name)
        return "已清点，保留笔记和原稿"
    for label, action in [("预检", preflight), ("字段", fields), ("视图列", hide_learning_fields),
                          ("晚上聊", evening), ("接着看", check_learning), ("栏目", activate_columns),
                          ("开工", check_desk), ("预算", check_budget)]:
        try:
            result = action(api)
        except Exception as exc:
            # 公开日志不记录原始报错、接口路径、编号、笔记和作品。
            code = re.search(r"业务码 (\d+)", str(exc)) if isinstance(exc, FeishuError) else None
            result = {"失败": type(exc).__name__, "业务码": code[1] if code else None}
            failed = True
        print("V14", label, json.dumps(result, ensure_ascii=False), flush=True)
        if label == "预检" and failed:
            return 1
    return int(failed)
