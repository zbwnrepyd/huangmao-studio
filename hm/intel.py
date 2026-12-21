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
    if source.get("role") == "访谈媒体":
        return KINDS[3]
    if source.get("role") == "社区讨论":
        return KINDS[4]
    if DATA.search(title):
        return KINDS[0]
    if RESEARCH.search(title):
        return KINDS[1]
    if RELEASE.search(title) and (not source or source.get("role") == "二手媒体"):
        return KINDS[2]
    if row.get("评测") and not source and not row.get("备注"):
        return "待归类"
    return source.get("category") or ("观点解读" if row.get("备注") else "待归类")


# 对象优先看标题，标题没有线索时再看公开摘要首段。
OBJECTS = {
    "模型": re.compile(r"模型|大语言模型|大模型|\b(?:models?|llms?|language models?|foundation models?)\b", re.I),
    "产品": re.compile(r"产品|应用|助手|聊天机器人|智能体|浏览器|编程工具|\b(?:products?|apps?|chatbots?|chatgpt|copilot|coding agents?|ai agents?|browsers?)\b", re.I),
    "公司": re.compile(r"公司|企业|初创|融资|收购|营收|裁员|\b(?:compan(?:y|ies)|startups?|funding|revenue|acquisition|layoffs?|valuation)\b", re.I),
    "评测": re.compile(r"评测方法|评测框架|基准测试|评测集|数据集|排行榜|基准|\b(?:benchmarks?|datasets?|leaderboards?|evals?|evaluation frameworks?|methodology|[a-z0-9-]+bench)\b", re.I),
}
OPINION = re.compile(r"观点|看法|评论|解读|认为|\b(?:opinion|commentary|perspective|i think|we believe|interview|podcast|conversation|why we|my take)\b", re.I)
DYNAMIC = re.compile(r"发布|上线|开源|推出|融资|收购|降价|更新|进展|报道|\b(?:launch(?:es|ed)?|releas(?:e|es|ed)|announc(?:e|es|ed)|introducing|rais(?:es|ed)|funding|acquisition|updates?|unveils?|rolls? out|report(?:s|ed)?|new|introduces?)\b", re.I)
CLAIM = re.compile(r"声称|宣称|据称|自称|号称|\b(?:claims?|claimed|according to|says?|said)\b", re.I)
MEASURED = re.compile(r"(?:得分|成绩|准确率|解决率|排名)\s*[:：为达]?\s*\d|\b(?:score|accuracy|rank(?:ed)?)\s*(?:of|is|:)?\s*\d", re.I)


def labels(row, source):
    """给出两个独立标签；无法判断或线索冲突时留空。"""
    title = row.get("标题") or ""
    summary = re.split(r"\n\s*\n", row.get("摘要") or "", maxsplit=1)[0]
    kind = source.get("kind", "")
    role = source.get("role") or row.get("信源角色", "")
    if not row.get("跑分编号") and (kind == "models" or str(source.get("url", "")).startswith(("https://github.com/", "https://api.github.com/"))):
        if kind == "models":
            return {"研究对象": "模型", "内容性质": "动态"}
        if role in ("产品开发方", "评测组织方"):
            return {"研究对象": "产品" if role == "产品开发方" else "评测", "内容性质": "动态"}
    if row.get("跑分编号"):
        subject = "模型" if row.get("模型") or MODEL.search(title) else "评测"
    else:
        def subjects(text):
            found = {name for name, pattern in OBJECTS.items() if pattern.search(text)}
            if not found and MODEL.search(text):
                found.add("模型")
            return found
        found = subjects(title)
        if not found:
            found = subjects(summary)
        subject = next(iter(found)) if len(found) == 1 else ""

    if row.get("跑分编号"):
        nature = "数据"
    elif OPINION.search(title) or kind == "rss_opinion":
        nature = "观点"
    elif DYNAMIC.search(title):
        nature = "动态"
    elif role != "厂商" and not CLAIM.search(title + " " + summary) and MEASURED.search(title):
        nature = "数据"
    elif OPINION.search(summary) or role in ("独立分析", "访谈媒体", "社区讨论"):
        nature = "观点"
    elif DYNAMIC.search(summary) or role in ("二手媒体", "评测工具", "论文索引"):
        nature = "动态"
    else:
        nature = ""
    return {"研究对象": subject, "内容性质": nature}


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


LAUNCH = re.compile(
    r"^(?:Meet|Introducing|Announcing|(?:Google|OpenAI|Anthropic|Meta|DeepSeek|Microsoft) (?:launches|unveils|introduces)) ([A-Z][a-zA-Z]{4,})(?=$|[,.:!—])"
)
COMPANY = re.compile(
    r"\b(?:OpenAI|Google|DeepMind|Anthropic|Meta|DeepSeek|Microsoft)\b", re.I
)
COMMON = set(
    "agent agents model models claude gemini openai google deepmind microsoft anthropic deepseek llama chatgpt".split()
)


def _launch_links(entries):
    """只关联同厂商、三天内、标题明确出现同一新产品专名的报道。"""
    launches = defaultdict(list)
    results = {}

    def company(row):
        names = {m.lower() for m in COMPANY.findall(row["标题"])}
        if row.get("信源编号") in ("openai", "deepmind-blog"):
            names.add("openai" if row["信源编号"] == "openai" else "google")
        names = {"google" if x == "deepmind" else x for x in names}
        return next(iter(names)) if len(names) == 1 else ""

    for k, row in entries.items():
        match = LAUNCH.match(row["标题"])
        owner = company(row)
        if (
            match
            and owner
            and match[1].lower() not in COMMON
            and not row.get("跑分编号")
        ):
            launches[owner, match[1]].append(k)
    for k, row in entries.items():
        if row.get("跑分编号"):
            continue
        owner = company(row)
        if not owner:
            continue
        matches = set()
        for word in re.findall(r"\b[A-Z][a-zA-Z]{4,}\b", row["标题"]):
            for candidate in launches.get((owner, word), []):
                a, b = events._day(row), events._day(entries[candidate])
                if a and b and abs((a - b).days) <= 3:
                    matches.add(candidate)
        if len(matches) == 1 and k not in matches:
            results[k] = matches.pop()
    return results


def clusters(rows):
    """阅读层只并排展示，编号、成绩、复测记录均不合并。"""
    by_id = {r.get("事件编号") or r["编号"]: r for r in rows}
    by_url = defaultdict(set)
    for key, r in by_id.items():
        link = events._url(r.get("原始链接", ""))
        if link:
            by_url[link].add(key)
    launches = _launch_links(by_id)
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
        parent = r.get("关联事件") or launches.get(key)
        if parent in by_id:
            left, right = (
                set(MODEL.findall(x["标题"].lower())) for x in (r, by_id[parent])
            )
            if left and right and left.isdisjoint(right):
                parent = None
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
