"""把创作中心拆成三张物理表。默认只读，全部数据和视图核对成功后移除旧表。"""
from datetime import datetime
from hashlib import sha256
from urllib.parse import quote

from . import column_switch, layout, views, workspace
from .review import BEIJING
from .store import uid

OLD = "02 创作中心"
RETIRING = "98 待核验 · 创作中心"
GROUPS = ("选题库", "选题素材", "作品库")
LIVE = {k: layout.NAMES[k] for k in GROUPS}


def _clean(row):
    out = {}
    for k, v in row.items():
        if k == "_rid" or v is False or v in (None, "", []):
            continue
        if isinstance(v, list) and all(isinstance(f, dict) and f.get("file_token") for f in v):
            v = [{"file_token": f["file_token"]} for f in v]
        out[k] = v
    return out


def split(rows):
    result = {k: {} for k in GROUPS}
    kinds = {layout.TYPES[k]: k for k in GROUPS}
    extras = {k: set() for k in GROUPS}
    for row in rows:
        clean = _clean(row)
        if not clean:
            continue
        kind = clean.get("记录类型", "选题")
        if kind not in kinds:
            raise ValueError("未知记录类型")
        group = kinds[kind]
        key = clean.get("编号") or uid("R", group, row["_rid"])
        if key in result[group]:
            raise ValueError("重复编号")
        extras[group].update(clean.keys() - layout.FIELDS[group].keys())
        result[group][key] = dict(clean, 编号=key, 记录类型=kind)
    return result, extras


def _existing(api, table):
    return layout._index([_clean(r) for r in api.read(table) if _clean(r)])


def _copy(api, table, expected):
    rows = _existing(api, table)
    if any(expected.get(k) != v for k, v in rows.items()):
        raise ValueError("暂存数据发生变化")
    missing = [r for k, r in expected.items() if k not in rows]
    ordinary = [r for r in missing if not any(isinstance(v, list) for v in r.values())]
    if ordinary:
        api.write(table, ordinary)
    for row in missing:
        if row not in ordinary:
            api._call("POST", api._table_path(table) + "/records", {"fields": row})
    if _existing(api, table) != expected:
        raise ValueError("复制后回读不一致")


def _grids(api, table):
    path = api._table_path(table) + "/views"
    result = {}
    for v in api._pages(path):
        name = v["view_name"]
        if name in result:
            raise ValueError("视图重名")
        result[name] = v["view_id"]
    return result


def operations_diff(api):
    """只报告受管字段名和差异类型，不公开人工列名或筛选值。"""
    logical = "发布记录"
    table = layout.NAMES[logical]
    base = api._table_path(table)
    fields = api._fields(base)
    public = {f["field_id"]: k for k, f in fields.items() if k in layout.FIELDS[logical]}
    ids = _grids(api, table)
    differences = {}
    for name, spec in views.daily_specs()[logical].items():
        if name not in ids:
            differences[name] = ["缺失"]
            continue
        view = api._call("GET", base + "/views/" + quote(ids[name], safe=""))["view"]
        target = views.desired_properties(logical, name, fields, spec)
        if views._matches(view, name, target):
            continue
        actual = (view.get("property") or {}).get("hidden_fields") or []
        issues = []
        for label, diff in (("多隐藏", set(actual) - set(target["hidden_fields"])),
                            ("多显示", set(target["hidden_fields"]) - set(actual))):
            if diff:
                issues.append(label + " " + "、".join(sorted(public.get(x, "自定义列") for x in diff)))
        if not views._matches(view, name, {**target, "hidden_fields": actual}):
            issues.append("筛选或视图类型不同")
        differences[name] = issues
    return differences


def _bindings(api, original, dest=None):
    active, known = column_switch.catalog()
    previous = _grids(api, original)
    records = column_switch._rows(api, known)
    current = _grids(api, dest) if dest else {}
    patches = []
    for name, entry in active.items():
        row = records.get(entry.key, {})
        if (not row.get("启用") or not row.get("成稿视图")
                or row["成稿视图"] not in {previous.get(name), current.get(name)}):
            raise ValueError("原栏目绑定不符")
        if dest and current[name] != row["成稿视图"]:
            patches.append({"_rid": row["_rid"], "成稿视图": current[name]})
    return patches


def _cutover(api, staged, ids):
    changed = []
    try:
        for old, new in [*((staged[k], LIVE[k]) for k in GROUPS), (OLD, RETIRING)]:
            tables = api.tables()
            if new in tables or tables.get(old) != ids[old]:
                raise ValueError("切换时表标识冲突")
            path = api._table_path(old)
            api._call("PATCH", path, {"name": new})
            changed.append((path, old, new))
            if api.tables().get(new) != ids[old]:
                raise ValueError("改名回读失败")
    except Exception:
        for path, old, new in reversed(changed):
            tables = api.tables()
            if old not in tables and tables.get(new) == ids[old]:
                api._call("PATCH", path, {"name": old})
        api.tables()
        raise


def launch(api, apply=False):
    upload_failed = False
    tables = api.tables()
    print("运营视图差异（只读）", operations_diff(api), flush=True)
    if OLD in tables:
        if RETIRING in tables or set(LIVE.values()) & tables.keys():
            raise ValueError("新旧表同时存在，停止")
        fields = api._fields(api._table_path(OLD))
        if not {"编号", "记录类型", "题目", "正文", "takeaways", "插图"} <= fields.keys():
            raise ValueError("未找到原创作表")
        _bindings(api, OLD)
        before = {r["_rid"]: _clean(r) for r in api.read(OLD)}
        data, extras = split([dict(v, _rid=k) for k, v in before.items()])
        schema = {k: layout.FIELDS[k].copy() for k in GROUPS}
        for k, extra in extras.items():
            for f in extra:
                schema[k][f] = fields[f]["type"]
        print("迁移预检", {k: len(v) for k,v in data.items()}, "随记录迁移的额外字段", sum(map(len, extras.values())), flush=True)
        if not apply:
            return 0
        suffix = sha256(tables[OLD].encode()).hexdigest()[:12]
        staged = {k: "98 演练 · " + name[3:] + " " + suffix for k,name in LIVE.items()}
        for k, name in staged.items():
            if name in tables:
                actual = {f: d["type"] for f,d in api._fields(api._table_path(name)).items()}
                if actual != schema[k]:
                    raise ValueError("暂存表结构异常")
        api.setup({staged[k]: schema[k] for k in GROUPS})
        ids = api.tables()
        if ids.get(OLD) != tables[OLD]:
            raise ValueError("源表变化")
        specs = views.daily_specs()
        check = views.setup(api, True, specs_override={k: specs[k] for k in GROUPS}, names=staged)
        print("暂存视图", check["verified"], check["failed"], check["conflicts"], flush=True)
        if check["failed"] or check["conflicts"]:
            print([d["message"] for d in check["details"] if d["status"] != "verified"])
            raise ValueError("暂存视图异常")
        from .rehearse import recover, run
        if any(name in tables for name in staged.values()):
            recover(api, staged)
        if not any(_existing(api, name) for name in staged.values()):
            from .feishu import MediaUploadError
            try:
                run(api, staged)
                print("独立栏目合成样例全流程回读通过，演练行已清理", flush=True)
            except MediaUploadError as exc:
                # 上传能力和迁移数据分别验收。旧表有附件时不允许降级。
                print("飞书附件上传未通过", views._api_error(exc), flush=True)
                if any(row.get("插图") for row in data["作品库"].values()):
                    raise
                upload_failed = True
        for k in GROUPS:
            _copy(api, staged[k], data[k])
        if {r["_rid"]: _clean(r) for r in api.read(OLD)} != before:
            raise ValueError("原表发生变化，停止切换")
        _bindings(api, OLD)
        _cutover(api, staged, ids)
        if any(_existing(api, LIVE[k]) != data[k] for k in GROUPS):
            raise ValueError("成表回读不一致")
        print("已逐行核验", sum(map(len, data.values())), "等待最终核验", flush=True)
    elif not set(LIVE.values()) <= tables.keys():
        raise ValueError("缺少原表或拆分表")
    # 断点恢复只补齐栏目绑定和总览，不重放旧记录。
    current = api.tables()
    if apply and RETIRING in current:
        changes = _bindings(api, RETIRING, LIVE["作品库"])
        if changes:
            api.write(column_switch.TABLE, changes)
        if _bindings(api, RETIRING, LIVE["作品库"]):
            raise ValueError("栏目绑定回读失败")
        if workspace.TABLE in tables:
            workspace.sync(api, datetime.now(BEIJING))
    plan = column_switch.sync(api)
    status = views.rollout(api)
    wanted = [n for k in GROUPS for n in views.daily_specs()[k]]
    failures = sum(status["各视图"].get(n) != "回读通过" for n in wanted)
    print("正式表行数", {k: len(api.read(v)) for k,v in LIVE.items()}, flush=True)
    print("创作视图", len(wanted), "异常", failures, "栏目预检", plan, flush=True)
    if failures or any(plan[k] for k in ("新增视图", "撤下视图", "停用旧配置")):
        return 1
    if RETIRING in current:
        if not apply:
            print("旧表仍在等待核验")
            return 1
        _retire(api, current)
    return int(upload_failed)


def _retire(api, current):
    # 删除前再次独立读取全部源行及目标，发生并发编辑时停止。
    if OLD in current or not {"记录类型", "takeaways", "题目", "正文"} <= api._fields(api._table_path(RETIRING)).keys():
        raise ValueError("原表身份异常")
    if workspace.TABLE in current:
        spec = workspace.manifest()
        entries = workspace._existing(api, spec["id"])
        if not all(entries.get(item["稳定标识"], {}).get("名称") == item["名称"]
                   for item in workspace.catalog(spec) if item["类型"] == "数据表"):
            raise ValueError("总览未同步")
    target = {k: _existing(api, LIVE[k]) for k in GROUPS}
    if split(api.read(RETIRING))[0] != target:
        raise ValueError("原表或目标发生变化")
    latest = api.tables()
    if any(current[name] != latest.get(name) for name in (*LIVE.values(), RETIRING)):
        raise ValueError("表标识变化")
    api._call("DELETE", api._table_path(RETIRING))
    latest = api.tables()
    if RETIRING in latest or OLD in latest or current[RETIRING] in latest.values():
        raise ValueError("旧表仍存在")
    print("旧创作中心已移除，保留三张正式表", flush=True)
