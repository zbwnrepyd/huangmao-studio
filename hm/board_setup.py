"""给既有表按创作顺序编号。不删表、不搬稿、不碰手工视图。"""
from . import board_sync, layout


def rename(api):
    before = api.tables()
    if not set(layout.ACTIVE.values()) <= before.keys():
        raise ValueError("工作室表不完整")
    entries = list(api._pages(api._tables_path))
    physical = {r["name"]: r["table_id"] for r in entries}
    plan = []
    for old, new in layout.LEGACY_NAMES.items():
        if old in physical:
            if new in physical or before[new] != physical[old]:
                raise ValueError("原表标识冲突")
            plan.append((api._table_path(new), old, new))
    done = []
    try:
        for path, old, new in plan:
            api._call("PATCH", path, {"name":new})
            done.append((path, old))
        after = {r["name"]: r["table_id"] for r in api._pages(api._tables_path)}
        if any(after.get(n) != before[n] for n in layout.ACTIVE.values()):
            raise ValueError("改名后表标识不匹配")
    except Exception:
        for path, old in reversed(done):
            api._call("PATCH", path, {"name":old})
        raise
    return len(done)


def views(api):
    works = layout.NAMES["作品库"]
    visible = set("编号 短编号 标题 目标平台 品牌 状态 创作交接 下一步 来源情报 阶段附件 摘要 封面 正文 插图 文案 出处 缺口自白 图片状态 栏目".split())
    count = 0
    for name in [*board_sync.TABLES.values(), works]:
        path = api._table_path(name)
        fields = api._fields(path)
        if name == works:
            desired = "创作接力"
            existing = list(api._pages(path+"/views"))
            if any(v["view_name"] == desired for v in existing):
                continue
            view = api._call("POST", path+"/views", {"view_name":desired,"view_type":"grid"})["view"]
            hide = [v["field_id"] for k,v in fields.items() if k not in visible and not v.get("is_primary")]
        else:
            view = next(v for v in api._pages(path+"/views") if v["view_type"]=="grid")
            hide = [fields["调度"]["field_id"]]
        url = path+"/views/"+view["view_id"]
        prop = api._call("GET",url)["view"].get("property") or {}
        hidden = set(prop.get("hidden_fields") or []) | set(hide)
        api._call("PATCH", url, {"property":{"hidden_fields":sorted(hidden)}})
        if not hidden <= set(api._call("GET",url)["view"]["property"]["hidden_fields"]):
            raise ValueError("视图字段回读不符")
        count += 1
    return count


def run(api):
    print("BOARD 原榜抓取及回读", flush=True)
    summary = board_sync.sync(api, setup=True)
    print("BOARD", summary, flush=True)
    changed = rename(api)
    print("BOARD 原表标识已核对", changed, flush=True)
    return {"通过":True, "改名":changed, "视图":views(api), **summary}
