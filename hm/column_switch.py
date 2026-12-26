"""栏目投影。仅管理栏目配置和经核验的成稿视图，不读写创作记录。"""
import argparse
import json
from urllib.parse import quote

from . import columns, layout, views
from .feishu import Feishu

TABLE = layout.NAMES["知识库"]
TOPICS = layout.NAMES["作品库"]
RESERVED = set("表格 今日待处理 选题素材 选题会 稿件历史 继续创作 存稿库 栏目看板 写作看板".split())


def catalog():
    entries = columns._catalog()
    active = {}
    for e in entries:
        if not e.default:
            continue
        if (e.name in RESERVED or e.name in active or e.slug in {c.slug for c in active.values()}
                or e.path.parent.name != e.slug or len(e.name) > 60 or "/" in e.name):
            raise ValueError("栏目名保留、重复或目录与编号不符")
        root = columns.ROOT / ".agents/skills" / ("write-" + e.slug)
        for name in ("SKILL.md", "references/" + e.name + ".md", "example.md"):
            file = root / name
            if name == "example.md" and not file.exists():
                file = root / "references/example.md"
            if not file.is_file() or not file.read_text("utf8").strip():
                raise ValueError("缺少独立写作技能、栏目规范或样例")
        from .desk import account_for
        for platform in e.platforms:
            columns.load_desktop(None, e.name, platform, account_for(platform, e.name), brand=e.brand)
        active[e.name] = e
    if not active:
        raise ValueError("活动目录为空，停止同步")
    return active, {e.key: e for e in entries}


def _rows(api, known):
    records = {}
    for r in api.read(TABLE):
        key = r.get("编号")
        if key not in known:
            continue
        if (key in records or r.get("分类") != "栏目" or not r.get("_rid")
                or r.get("标题") != known[key].name):
            raise ValueError("栏目编号重复或归属冲突")
        records[key] = r
    return records


def _desired(e, view_id):
    skill = "write-" + e.slug
    return {"编号": e.key, "标题": e.name, "版本": e.version, "分类": "栏目",
            "品牌": e.brand, "载体平台": "、".join(e.platforms), "关联编号": e.slug,
            "启用": True, "写作技能": skill, "成稿视图": view_id,
            "链接": "https://github.com/zbwnrepyd/huangmao-studio/tree/main/.agents/skills/" + skill}


def sync(api, apply=False):
    active, known = catalog()
    if not {TABLE, TOPICS} <= api.tables().keys():
        raise ValueError("缺少栏目或创作表")
    records = _rows(api, known)
    path = api._table_path(TOPICS)
    fields = api._fields(path)
    if any(fields.get(k, {}).get("type") != v for k, v in layout.FIELDS["作品库"].items()):
        raise ValueError("请先核对创作字段")
    base = path + "/views"
    listed = list(api._pages(base))
    specs = views.daily_specs()["作品库"]
    wanted, existing, retire = {}, {}, {}
    for name, e in active.items():
        wanted[name] = views.desired_properties("作品库", name, fields, specs[name])
        matches = [v for v in listed if v["view_name"] == name]
        if len(matches) > 1:
            raise ValueError("成稿视图重名")
        if matches:
            vid = matches[0]["view_id"]
            view = api._call("GET", base + "/" + quote(vid, safe=""))["view"]
            if not views._matches(view, name, wanted[name]):
                raise ValueError("同名视图有自定义设置，未接管")
            bound = {r["成稿视图"] for r in records.values() if r.get("启用") and r.get("标题") == name and r.get("成稿视图")}
            if bound and bound != {vid}:
                raise ValueError("同名视图标识不匹配")
            existing[name] = vid
    obsolete = []
    for key, row in records.items():
        e = known[key]
        if e.default or not row.get("启用"):
            continue
        obsolete.append(row)
        vid = row.get("成稿视图")
        if not vid or e.name in active or not any(v["view_id"] == vid for v in listed):
            continue
        # 只移除上次登记过、名称与完整配置仍吻合的视图。
        url = base + "/" + quote(vid, safe="")
        view = api._call("GET", url)["view"]
        sample = specs[next(iter(active))]
        sample = (sample[0], sample[1], e.name, sample[3])
        prop = views.desired_properties("作品库", e.name, fields, sample)
        if not views._strict_matches(view, e.name, prop):
            raise ValueError("已停栏目视图被改动，保留并停止")
        retire[url] = (e.name, prop)
    result = {"活动栏目": len(active), "新增视图": len(active)-len(existing),
              "撤下视图": len(retire), "停用旧配置": len(obsolete)}
    if not apply:
        return result
    created = []
    try:
        for name, prop in wanted.items():
            if name in existing:
                continue
            vid = api._call("POST", base, {"view_name": name, "view_type": "grid"})["view"]["view_id"]
            url = base + "/" + quote(vid, safe="")
            created.append(url)
            api._call("PATCH", url, {"property": prop})
            if not views._matches(api._call("GET", url)["view"], name, prop):
                raise ValueError("新成稿视图配置回读不符")
            existing[name] = vid
    except Exception:
        for url in reversed(created):
            api._call("DELETE", url)
        raise
    patches = []
    for name, entry in active.items():
        old = records.get(entry.key, {})
        desired = _desired(entry, existing[name])
        delta = {k:v for k,v in desired.items() if old.get(k) != v}
        if delta:
            if old:
                delta["_rid"] = old["_rid"]
            patches.append(delta)
    if patches:
        api.write(TABLE, patches)
    after = _rows(api, known)
    for name, entry in active.items():
        if not _desired(entry, existing[name]).items() <= after[entry.key].items():
            raise ValueError("栏目登记回读不符")
    for url, (name, prop) in retire.items():
        if not views._strict_matches(api._call("GET", url)["view"], name, prop):
            raise ValueError("停用前视图发生变化")
        api._call("DELETE", url)
    if obsolete:
        api.write(TABLE, [{"_rid": r["_rid"], "启用": False} for r in obsolete])
    live_views = {v["view_id"]: v["view_name"] for v in api._pages(base)}
    if (any(live_views.get(vid) != name for name, vid in existing.items())
            or any(base + "/" + quote(vid, safe="") in retire for vid in live_views)):
        raise ValueError("成稿视图增删回读不符")
    enabled = {k for k,r in _rows(api, known).items() if r.get("启用")}
    if enabled != {e.key for e in active.values()}:
        raise ValueError("启用栏目回读不符")
    result["更新配置"] = len(patches)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(sync(Feishu(), args.apply), ensure_ascii=False))
    except Exception as exc:
        # 飞书接口错误可能包含物理标识或日志编号，公开任务不输出原文。
        raise SystemExit("栏目同步未完成 " + type(exc).__name__) from None
