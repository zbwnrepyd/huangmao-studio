"""只从发布行生成回填提醒。不更新主编填写的原始数字。"""

from .review import PERIODS, _beijing, _count, post_platform

POST_FIELDS = {"待填数据": 7, "回填提示": 1, "24小时缺测": 7, "7天缺测": 7}


def missing(post, period, snapshot):
    if post.get(period + "缺测") is True:
        return []
    fields = ("阅读", "分享", "涨粉") if post_platform(post) == "公众号" else ("阅读", "收藏", "涨粉")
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

    post_table = NAMES["发布记录"]
    updates = []
    for post in api.read(post_table):
        if (post.get("记录类型") or "发布") != "发布" or not post.get("编号"):
            continue
        snapshots = {p: {k[len(p) :]: v for k, v in post.items() if k.startswith(p)} for p in PERIODS}
        needs = due(post, snapshots, now)
        hint = "；".join(f"{p}缺{'、'.join(keys)}" for p, keys in needs.items())
        if post.get("状态") == "已发布" and not _beijing(post.get("实际时间")):
            hint = "请核对实际发布时间"
        if bool(post.get("待填数据")) != bool(hint) or (post.get("回填提示") or "") != hint:
            updates.append({"_rid": post["_rid"], "待填数据": bool(hint), "回填提示": hint})
    if updates:
        api.write(post_table, updates)
    return {"回填更新": len(updates)}
