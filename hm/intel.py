"""内容类型、阅读时的事件归并。保留每条证据自己的编号和口径。"""

import re
from datetime import date
from collections import defaultdict

from . import events

KINDS = ("跑分数据", "评测研究", "厂商发布", "观点解读", "实测与争议", "商业信号")
TRIAL = re.compile(
    r"复测|复现|实测|质疑|争议|刷榜|污染|作弊|泄漏|翻车|\b(?:retest|replicat\w*|reproduc\w*|contamination|cheat\w*|gaming|leakage|critique|hands.on|i tested|we tested)\b",
    re.I,
)
BUSINESS = re.compile(
    r"融资|收购|营收|用量|定价|降价|利润|商业化|创业公司|\b(?:raises?|raised|raises?\s+\$|series [a-f]|funding|startups?|pricing|price cuts?|valuation|acquir\w+|acquisition|revenue|usage share|market share|profits?|arr|ipo|bankruptcy)\b",
    re.I,
)
DATA = re.compile(
    r"跑分|排名|榜单更新|解决率|得分|\b(?:leaderboard|rankings?|scores? \d+|ranks? first)\b",
    re.I,
)
RESEARCH = re.compile(
    r"评测方法|基准测试|数据集|评测集|评测框架|\b(?:new benchmark|evaluation framework|introducing .{0,36}bench|dataset|methodology)\b",
    re.I,
)
RELEASE = re.compile(
    r"发布|上线|开源|\b(?:launches|releases|announces|introducing)\b", re.I
)


def category(row, source):
    title = row.get("标题", "")
    if row.get("跑分编号"):
        return KINDS[0]
    if row.get("收件编号"):
        match = re.match(
            r"^【(" + "|".join(KINDS) + r")】", row.get("备注", "").strip()
        )
        if match:
            return match[1]
    if source.get("kind") in ("papers", "models") or source.get("role") == "评测工具":
        return source["category"]
    if TRIAL.search(title) or row.get("证据角色") in ("质疑", "复测"):
        return KINDS[4]
    if BUSINESS.search(title):
        return KINDS[5]
    if source.get("role") == "厂商":
        return KINDS[1] if RESEARCH.search(title) else KINDS[2]
    if DATA.search(title):
        return KINDS[0]
    if RESEARCH.search(title):
        return KINDS[1]
    if RELEASE.search(title) and not source:
        return KINDS[2]
    if row.get("评测") and not source and not row.get("备注"):
        return "待归类"
    return source.get("category") or ("观点解读" if row.get("备注") else "待归类")


MODEL = re.compile(
    r"\b(?:gpt|claude(?:[ -](?:opus|sonnet|haiku))?|deepseek|qwen|gemini|llama|grok|kimi)[ -]?v?\d+(?:\.\d+)*(?:[ -](?:pro|flash|mini|opus|sonnet|haiku|lite|max))?\b",
    re.I,
)


def _anchors(r):
    title = events._normal(events._REPOST.sub("", r.get("标题", "")))
    bench = events._normal(r.get("评测", ""))
    if len(title) >= 22 and len(set(title)) >= 10:
        yield ("title", title)
    models = MODEL.findall(title)
    if bench and bench != "评测方法" and bench in title and len(models) == 1:
        yield ("model", bench, re.sub(r"[- ]", "", models[0]))


def clusters(rows):
    """阅读层只并排展示，编号、成绩、复测记录均不合并。"""
    by_id = {r.get("事件编号") or r["编号"]: r for r in rows}
    by_url = defaultdict(set)
    for key, r in by_id.items():
        link = events._url(r.get("原始链接", ""))
        if link:
            by_url[link].add(key)
    parents = {k: k for k in by_id}

    def root(k):
        while k != parents[k]:
            k = parents[k]
        return k

    # 已识别的复测、纠错和指向原文的讨论优先。共享榜单地址不作为对应依据。
    anchors = defaultdict(list)
    for key, r in sorted(
        by_id.items(), key=lambda p: (events._day(p[1]) or date.max, p[0])
    ):
        parent = r.get("关联事件")
        urls = by_url.get(events._url(r.get("引用链接", "")), set()) - {key}
        if len(urls) == 1:
            parent = next(iter(urls))
        if parent in by_id and parent != key and root(parent) != key:
            parents[key] = root(parent)
        if r.get("跑分编号"):
            continue
        for anchor in _anchors(r):
            for other in anchors[anchor]:
                a, b = root(key), root(other)
                if a == b:
                    break
                first, second = by_id[a], by_id[b]
                if (
                    first.get("跑分编号")
                    or second.get("跑分编号")
                    or events._facts(first) != events._facts(second)
                ):
                    continue
                if events._near(events._day(first), events._day(second)):
                    parents[a] = b
                    break
            else:
                anchors[anchor].append(key)
    result = defaultdict(list)
    for r in rows:
        result[root(r.get("事件编号") or r["编号"])].append(r)
    return list(result.values())
