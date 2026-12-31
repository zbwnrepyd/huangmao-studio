"""读报巡检。仅汇报已登记的信源名和统计数字。"""
from datetime import timedelta

from . import intake, reading


def gap_due(api, *, now=None):
    """补查任务只看启用新闻源的最近成功时间，不把空跑或某条更新失败计作整轮失败。"""
    from .layout import NAMES
    now = now or reading._time(intake.now())
    feeds = {s["id"] for s in intake.config() if not intake.board_only(s)}
    latest = max((t for row in api.read(NAMES["信源库"])
                  if row.get("启用") is True and row.get("编号") in feeds
                  and (t := reading._time(row.get("最近成功"))) and t <= now), default=None)
    return latest is None or now - latest >= timedelta(hours=4)


def report(audit, run, candidates, *, now=None):
    """先按采集日统计逐条去向，再按同题聚合。输出不带原文、链接或记录编号。"""
    from collections import Counter, defaultdict
    from . import intel, public_feed, translation

    now = now or reading._time(intake.now())
    catalog = {s["id"]: s for s in intake.config() if not intake.board_only(s)}
    feeds, days = defaultdict(Counter), defaultdict(Counter)
    causes = Counter()
    ready, captured = [], {row["编号"] for row in candidates}
    for row in audit.rows("情报库"):
        sid = row.get("信源编号")
        stamp = reading._collected(row)
        if (sid not in catalog or row.get("采集方式") != "自动" or not stamp
                or not timedelta(0) <= now - stamp <= timedelta(days=7)
                or row.get("状态") in ("合并", "忽略") or row.get("筛选反馈") == "不相关"
                or not reading._public(row)):
            continue
        source = feeds[sid]
        daily = days[stamp.astimezone(intake.CN).date().isoformat()]
        source["入库"] += 1
        daily["入库"] += 1
        decision = reading.news_decision(row, catalog[sid])
        if decision.get("decision") != "ready":
            continue
        source["符合"] += 1
        daily["符合"] += 1
        if reading.comparison_ready(row, catalog=catalog, decision=decision):
            ready.append(row)
            source["中文"] += 1
            daily["中文"] += 1
            continue
        published = reading._time(row.get("发布时间")) or stamp
        if not timedelta(0) <= now - published <= timedelta(days=7):
            reason = "不在补译期"
        elif translation.retryable(row.get("摘要状态")):
            reason = "校验未过" if row["摘要状态"].startswith("中文") else "服务异常"
        elif any(row.get(k) for k in translation.BLOCKED):
            reason = "保护字段"
        elif not translation.matches(row, row, catalog):
            reason = "无可用公开载荷"
        elif row["编号"] not in captured:
            reason = "本轮未取到对应代表稿"
        else:
            reason = "已取回未完成"
        causes[reason] += 1
    stages = public_feed.audit_ready_rows(ready, now)
    public = []
    for row in ready:
        stage = stages[row["编号"]]
        if stage == "public":
            public.append(row)
            feeds[row["信源编号"]]["可公开"] += 1
            days[reading._collected(row).astimezone(intake.CN).date().isoformat()]["可公开"] += 1
        else:
            causes[stage] += 1
    total = Counter()
    for day, counts in sorted(days.items()):
        total.update(counts)
        print("采集日", day, dict(counts))
    confirmed = sum(bool((note := reading._reading_note(r)) and note.get("原文指纹")
                         and r.get("中文标题") == note["标题"] and r.get("中文摘要") == note["正文"]
                         and r.get("事实摘录")) for r in public)
    print("七日可公开且校订已保存", confirmed)
    print("七日自动稿", dict(total), "可公开事件", len(intel.clusters(public)), "未通过原因", dict(causes))
    flash = getattr(run, "_flash_stats", {})
    print("本轮翻译", {k: v for k, v in flash.items() if k != "按源"})
    checked = getattr(run, "_checked_sources", set())
    for sid in sorted(catalog):
        poll = getattr(run, "_intake_stats", {}).get(sid, {})
        gen = flash.get("按源", {}).get(sid, {})
        if sid in checked or poll.get("失败") or gen:
            print("本轮信源", sid, {k: v for k, v in poll.items() if v}, gen)
        if sid in feeds or (audit.get("信源库", sid) or {}).get("启用") is True:
            print("七日信源", sid, dict(feeds[sid]) or {"入库": 0})
    return total, causes
