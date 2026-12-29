"""内容类型、阅读时的事件归并。保留每条证据自己的编号和口径。"""

import re
from datetime import date, timedelta
from difflib import SequenceMatcher
from urllib.parse import urlsplit
from collections import defaultdict

from . import events, screen, digest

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



def origin(row):
    """返回已确认的信源身份；其他信源保持原编号。"""
    sid = row.get("信源编号") or ""
    return "latent-main" if sid in ("latent-main", "latent-blog") else sid


def article_key(row):
    """保留原地址，仅消除已确认的 Latent Space 文章末尾斜杠差异。"""
    link = row.get("原始链接") or ""
    try:
        url = urlsplit(link)
    except ValueError:
        return link
    if (url.hostname and url.hostname.casefold() == "latent.space"
            and re.fullmatch(r"/p/[^/]+/", url.path)):
        end = len(url.scheme) + 3 + len(url.netloc) + len(url.path)
        return link[:end - 1] + link[end:]
    return link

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


def _labels(row, source):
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


def labels(row, source):
    result = _labels(row, source)
    if kind := screen.assessment_type(row):
        result["评测类型"] = kind
    return result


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


# 自动归并要求明确对象、动作和时间；保留原文各自的编号与观点。
_VERSION = re.compile(
    r"(?<![a-z0-9])(?:gpt|claude(?:[ -]?(?:opus|sonnet|haiku))?|deepseek|qwen|gemini|llama|grok|kimi)[ -]?v?\d+(?:\.\d+)*(?:[ -]?(?:pro|flash|mini|opus|sonnet|haiku|lite|max))?(?![a-z0-9])", re.I
)
_ACTIONS = {
    "release": re.compile(r"发布|推出|上线|开源|(?:launch|releas|announc|unveil|introduc|open.sourc)", re.I),
    "outage": re.compile(r"故障|宕机|中断|outage|down|incident", re.I),
    "update": re.compile(r"更新|升级|修复|回应|后续|update|upgrad|fix|respond|follow.up", re.I),
    "acquire": re.compile(r"收购|并购|acquir(?:e|es|ed|ing|sition)|buys?", re.I),
    "price_up": re.compile(r"涨价|提价|上调.{0,12}价格|price (?:increase|rise|hike)|raises? prices?", re.I),
    "price_down": re.compile(r"降价|下调.{0,12}价格|price (?:cut|decrease|drop)|cuts? prices?", re.I),
    "test": re.compile(r"评测|测试|跑分|成绩|results?|evaluat|benchmark|scores?", re.I),
}
_PROGRESS = re.compile(r"复测|重测|复现|后续|回应|更正|新进展|retest|replicat|follow.up|correction|respond", re.I)
_NUMBERS = re.compile(r"(?<![a-z0-9.])\d+(?:\.\d+)?%?(?![a-z0-9.])", re.I)
_ISSUE = re.compile(r"(?:issue|incident|故障单|问题单)\s*#?\s*(\d+)|#(\d+)", re.I)


def _versions(row):
    return {re.sub(r"[ -]", "", x.casefold()) for x in _VERSION.findall(row.get("标题", ""))}


def _numbers(title):
    # 版本号已经单独比较；其他数字可能是成绩、指标或测试条件。
    return set(_NUMBERS.findall(_VERSION.sub(" ", title).casefold()))


_COMMON_WORDS = frozenset("the and for with from announces announced launches launch introduces introducing releases release new reports report company product benchmark acquisition acquires acquired pricing prices price increase raises".split())


def _title_keys(title):
    text = events._normal(title)
    words = {w for w in re.findall(r"[a-z][a-z0-9-]{3,}", text) if w not in _COMMON_WORDS}
    chinese = set()
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        chinese.update(run[i:i + 4] for i in range(len(run) - 3))
    return words | chinese


def _similar_titles(a, b, actions_a, actions_b):
    # 同类动作、可识别专名/片段以及高度相近的标题缺一不可。
    meaningful = {"acquire", "price_up", "price_down", "release"}
    if not (actions_a & actions_b & meaningful):
        return False
    if {"price_up", "price_down"} <= (actions_a | actions_b):
        return False
    # 收购对象不能只凭公司名和相同模板判断。
    if "acquire" in actions_a & actions_b:
        def target(title):
            match = re.search(r"(?:收购|并购)([\u4e00-\u9fffA-Za-z0-9]+?)(?:交易|正式|已经|完成|公司|$)", title)
            return match.group(1).casefold() if match else ""
        ta, tb = target(a), target(b)
        if ta and tb and ta != tb:
            return False
    # 英文专名不同通常代表不同产品或被收购对象。
    names_a = set(re.findall(r"\b[A-Z][A-Za-z0-9-]{2,}\b", a))
    names_b = set(re.findall(r"\b[A-Z][A-Za-z0-9-]{2,}\b", b))
    if names_a and names_b and names_a != names_b:
        return False
    common = _title_keys(a) & _title_keys(b)
    if not common:
        return False
    norm = lambda value: re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", events._normal(value))
    matcher = SequenceMatcher(None, norm(a), norm(b), autojunk=False)
    return matcher.ratio() >= 0.8 and all(tag != "replace" for tag, *_ in matcher.get_opcodes())


def _issue_url(row):
    try:
        url = urlsplit(row.get("原始链接") or "")
    except ValueError:
        return ""
    if url.hostname and url.hostname.casefold() == "github.com":
        match = re.match(r"^/([^/]+)/([^/]+)/issues/(\d+)(?:/|$)", url.path, re.I)
        if match:
            return "/".join(match.groups()).casefold()
    return ""


def _automatic_match(left, right, *, launch=False):
    """仅在两篇报道有足够共同事实时推断为同一事件。"""
    if left.get("跑分编号") or right.get("跑分编号"):
        return False
    a, b = (row.get("标题", "") for row in (left, right))
    issue_a, issue_b = _issue_url(left), _issue_url(right)
    if (issue_a or issue_b) and issue_a != issue_b:
        return False
    if _PROGRESS.search(a) or _PROGRESS.search(b):
        return False
    source_a, source_b = (row.get("信源编号") for row in (left, right))
    if source_a and source_a == source_b and events._normal(a) != events._normal(b):
        return False
    days = [events._day(row) for row in (left, right)]
    if not all(days) or abs((days[0] - days[1]).days) > 3:
        return False
    for field in events._FACT_FIELDS:
        x, y = (events._normal(str(row.get(field) or "")) for row in (left, right))
        if x and y and x != y:
            return False
    av, bv = _versions(left), _versions(right)
    if av and bv and av != bv:
        return False
    if _numbers(a) != _numbers(b):
        return False
    issues_a = {x or y for x, y in _ISSUE.findall(a)}
    issues_b = {x or y for x, y in _ISSUE.findall(b)}
    if issues_a != issues_b:
        return False
    actions_a = {name for name, pattern in _ACTIONS.items() if pattern.search(a)}
    actions_b = {name for name, pattern in _ACTIONS.items() if pattern.search(b)}
    if {"price_up", "price_down"} <= (actions_a | actions_b):
        return False
    if {"outage", "update"} & (actions_a | actions_b):
        return False
    if actions_a and actions_b and actions_a.isdisjoint(actions_b):
        return False
    bench_a, bench_b = (events._normal(row.get("评测") or "") for row in (left, right))
    if bench_a and bench_b and bench_a != bench_b:
        return False
    if _similar_titles(a, b, actions_a, actions_b):
        return True
    if set(_anchors(left)) & set(_anchors(right)) or launch:
        return True
    if av and av == bv:
        if "release" in actions_a and "release" in actions_b:
            return True
        if bench_a and bench_a != "评测方法" and bench_a == bench_b and bench_a in events._normal(a) and bench_b in events._normal(b):
            return actions_a == actions_b or actions_a <= {"test"} and actions_b <= {"test"}
    return False


def _candidate_keys(row):
    for anchor in _anchors(row):
        yield anchor
    title = row.get("标题", "")
    for action in ("acquire", "price_up", "price_down", "release"):
        if _ACTIONS[action].search(title):
            for token in _title_keys(title):
                yield ("similar", action, token)
    bench = events._normal(row.get("评测") or "")
    for version in _versions(row):
        if _ACTIONS["release"].search(title):
            yield ("release", version)
        if bench and bench != "评测方法" and bench in events._normal(title):
            yield ("benchmark", version, bench)


def representative(group):
    """同题先复用已整理的中文，再优先原始报告和完整证据。"""
    def rank(row):
        return (
            digest.ready(row.get("中文标题"), row.get("中文摘要"))
            and digest.meaningful_news(row.get("中文摘要", "")),
            row.get("证据角色") in {"一手", "复测"},
            not row.get("引用链接"),
            bool(row.get("摘要")),
            row.get("采集时间") or "",
            row.get("编号") or "",
        )

    return max(group, key=rank)


def _compatible(left, right):
    """防止已有编号、引用或地址将后续事实和不同测试条件折叠。"""
    a, b = events._role(left), events._role(right)
    followups = {label for label, _ in events._FOLLOWUP}
    if a in followups or b in followups:
        if a != b or not events._same_event((left, a), (right, b)):
            return False
    if events.revision(left) != events.revision(right):
        return False
    for field in (*events._FACT_FIELDS, "评测", "跑分编号"):
        x, y = (events._normal(str(row.get(field) or "")) for row in (left, right))
        if x and y and x != y:
            return False
    av, bv = _versions(left), _versions(right)
    if av and bv and av != bv:
        return False
    return not any(x and y and x != y for x, y in zip(
        events._title_conditions(left), events._title_conditions(right)))


def clusters(rows):
    """阅读层并排展示原记录；明确引用可关联，自动匹配须两两一致。"""
    by_id = dict(enumerate(rows))
    by_url = defaultdict(set)
    for key, row in by_id.items():
        link = events._url(row.get("原始链接", ""))
        if link:
            by_url[link].add(key)
    launches = _launch_links(by_id)
    parents = {key: key for key in by_id}
    members = {key: {key} for key in by_id}

    def root(key):
        while key != parents[key]:
            key = parents[key]
        return key

    def merge(a, b):
        a, b = root(a), root(b)
        if a != b:
            parents[a] = b
            members[b].update(members.pop(a))

    order = sorted(by_id, key=lambda k: (events._day(by_id[k]) or date.max, k))
    def safe_merge(a, b):
        a, b = root(a), root(b)
        if a != b and all(_compatible(by_id[x], by_id[y])
                          for x in members[a] for y in members[b]):
            merge(a, b)

    existing = defaultdict(list)
    for key in order:
        event = by_id[key].get("事件编号")
        if event:
            for other in existing[event]:
                safe_merge(key, other)
            existing[event].append(key)
    index = defaultdict(list)
    for key in order:
        row = by_id[key]
        day = events._day(row)
        if not day:
            continue
        candidates = set()
        keys = set(_candidate_keys(row))
        for anchor in keys:
            for offset in range(-3, 4):
                candidates.update(index.get((anchor, day + timedelta(days=offset)), ()))
        if launches.get(key) in by_id:
            candidates.add(launches[key])
        for other in sorted(candidates, key=lambda k: (events._day(by_id[k]) or date.max, k)):
            if root(key) == root(other):
                continue
            if all(_compatible(by_id[x], by_id[y]) and _automatic_match(by_id[x], by_id[y],
                    launch=launches.get(x) == y or launches.get(y) == x)
                   for x in members[root(key)] for y in members[root(other)]):
                merge(key, other)
        for anchor in keys:
            index[anchor, day].append(key)
    # 已确认的同一原文是明确关系，不依赖标题或日期；跑分保持独立。
    articles = {}
    for key in order:
        row = by_id[key]
        link = article_key(row)
        if (not link or row.get("跑分编号")
                or origin(row) != "latent-main"):
            continue
        if link in articles:
            safe_merge(key, articles[link])
        else:
            articles[link] = key
    # 即使首发暂未采到，指向同一原文的转述仍只算一件。
    citations = defaultdict(list)
    for key in order:
        row = by_id[key]
        ref = events._url(row.get("引用链接", ""))
        if not ref:
            continue
        urls = by_url.get(ref, set()) - {key}
        if len(urls) == 1:
            safe_merge(key, next(iter(urls)))
        if events._role(row) in ("转载", "二手报道", "待核实"):
            for peer in citations[ref]:
                safe_merge(key, peer)
            citations[ref].append(key)

    result = defaultdict(list)
    for key, row in by_id.items():
        result[root(key)].append(row)
    return list(result.values())
