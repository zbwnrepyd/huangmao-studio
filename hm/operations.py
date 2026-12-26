"""用已有的发布行生成可重算的看板字段。不更新主编填写的原始数字。"""

from collections import defaultdict

from .review import PERIODS, _beijing, _count

POST_FIELDS = {"待填数据": 7, "回填提示": 1, "24小时缺测": 7, "7天缺测": 7}
TOPIC_FIELDS = {"写作阶段": 1, "发布进度": 1}


def missing(post, period, snapshot):
    if post.get(period + "缺测") is True:
        return []
    fields = ("阅读", "分享", "涨粉") if post.get("平台") == "公众号" else ("阅读", "收藏", "涨粉")
    result = []
    for key in fields:
        try:
            if _count(snapshot.get(key), key) is not None:
                continue
        except ValueError:
            pass
        result.append(key)
    return result


def due(post, snapshots, now):
    at = _beijing(post.get("实际时间"))
    if post.get("状态") != "已发布" or at is None:
        return {}
    return {
        period: fields
        for period, delay in PERIODS.items()
        if now >= at + delay and (fields := missing(post, period, snapshots.get(period, {})))
    }


def refresh(api, now):
    from .layout import NAMES

    post_table, topic_table = NAMES["发布记录"], NAMES["选题库"]
    groups = defaultdict(list)
    updates = []
    for post in api.read(post_table):
        if (post.get("记录类型") or "发布") != "发布" or not post.get("编号"):
            continue
        if post.get("选题编号"):
            groups[post["选题编号"]].append(post)
        snapshots = {p: {k[len(p) :]: v for k, v in post.items() if k.startswith(p)} for p in PERIODS}
        needs = due(post, snapshots, now)
        hint = "；".join(f"{p}缺{'、'.join(keys)}" for p, keys in needs.items())
        if post.get("状态") == "已发布" and not _beijing(post.get("实际时间")):
            hint = "请核对实际发布时间"
        if bool(post.get("待填数据")) != bool(hint) or (post.get("回填提示") or "") != hint:
            updates.append({"_rid": post["_rid"], "待填数据": bool(hint), "回填提示": hint})
    if updates:
        api.write(post_table, updates)
    board = []
    for item in api.read(topic_table):
        if (item.get("记录类型") or "选题") != "选题" or not item.get("编号"):
            continue
        posts = groups[item["编号"]]
        done = sum(p.get("状态") == "已发布" for p in posts)
        pending = sum(p.get("状态") == "待发布" for p in posts)
        stage = {
            "待处理": "想写",
            "选题会": "想写",
            "已选": "想写",
            "写作中": "正在写",
            "已发布": "已发布",
            "待发布": "待发布",
        }.get(item.get("状态"), "")
        if pending or item.get("可发存稿") or (item.get("已核实") and stage == "正在写"):
            stage = "待发布"
        progress = f"已发 {done} · 待发 {pending}"
        if item.get("写作阶段", "") != stage or item.get("发布进度") != progress:
            board.append({"_rid": item["_rid"], "写作阶段": stage, "发布进度": progress})
    if board:
        api.write(topic_table, board)
    return {"回填更新": len(updates), "看板更新": len(board)}
