"""公开新闻准入、分类及证据归属。

只读取传入的公开标题、摘要与来源元数据。完整正文可由调用方先整理到摘要中。
"""
import json
import re
import unicodedata
from pathlib import Path

from . import comparison

LABELS = {
    "B01": "新榜与更新", "B02": "新榜与更新",
    "B03": "模型跑分", "B04": "模型跑分",
    "B05": "评测争议", "B06": "评测争议",
    "B07": "复测纠错", "B08": "评测研究",
    "B09": "评测研究", "B10": "评测研究",
}
BASES = frozenset({"厂商自报", "独立实测", "主办方公告", "作者报告", "质疑待核", "转述", "待核实"})
BOARD_ONLY = frozenset({"swe-verified", "metr-horizon", "arena-image", "drb-unified", "matharena"})

# 新闻源配置在进程启动时读取一次；同一编号在采集和补译阶段使用相同属性。
try:
    _SOURCES = {s["id"]: s for s in json.loads((Path(__file__).resolve().parent.parent / "sources.json").read_text("utf8"))}
except (OSError, ValueError, KeyError, TypeError):
    _SOURCES = {}

# 这些判断不依赖已收录的榜单目录，允许首次出现的任务。
_AB_TEST = re.compile(r"\bA/B tests?\b|A/B 测试", re.I)
_BENCH = re.compile(
    r"(?<![a-z0-9])[\w-]*bench(?:mark)?s?\b|\b(?:GPQA|MMLU|HLE|HumanEval|"
    r"ARC[- ]AGI|OSWorld|LiveBench|MLPerf|LMArena|GDPval)\b|"
    r"评测|测评|跑分|基准测试|排行榜|榜单|测试集|题集|计分规则|评分规则|"
    r"\b(?:coding|agent|intelligence|ai)\s+(?:agent\s+)?index\b|"
    r"\b(?:leaderboards?|evaluat(?:e|es|ed|ion|ions|ing)|judg(?:e|es|ing))\b", re.I
)
_AI = re.compile(
    r"(?<![a-z])(?:ai|llms?|vlms?)(?![a-z])|模型|人工智能|智能体|大模型|模型裁判|"
    r"\b(?:models?|agents?|chatgpt|claude|gemini|gpt(?:-\d+)?|mistral|openai|"
    r"deepseek|llama|qwen|coding|language|generative|generation)\b|"
    r"(?<![a-z0-9])(?:[\w-]+bench|mmlu|gpqa|hle|humaneval|arc[- ]agi|osworld|mlperf)\b", re.I
)
_TASK = re.compile(
    r"任务|测试|评测|工单|计分|评分|分诊|制图|代码|编程|运镜|镜头|视频|推理|"
    r"\b(?:tasks?|test(?:ed|ing|s)?|scor(?:e|es|ed|ing)|judg(?:e|es|ing)|"
    r"evaluation|evaluat(?:e|ed|ing)|accuracy|coding|results?|tool|workflow|leaderboard|"
    r"reasoning|video|invoices?|charts?|dataset|measure[sd]?)\b", re.I
)
_NEW = re.compile(
    r"(?:首次|新(?:的|版)?(?:榜单|评测|测试|基准|任务集|题集)|发布|推出|提出|"
    r"上线|发布了|引入|设计了)|"
    r"\b(?:introduc(?:e|es|ed|ing)|present(?:s|ed)?|propos(?:e|es|ed)|"
    r"launch(?:es|ed)?|releas(?:e|es|ed)|new benchmark|announc(?:e|es|ed))\b", re.I
)
_UPDATE = re.compile(
    r"更新.{0,35}(?:规则|计分|评分|题集|测试集|任务|版本)|"
    r"(?:计分|评分|规则|题集|任务).{0,25}(?:更新|改为|调整|变化)|"
    r"\b(?:add(?:s|ed)?|update[sd]?|chang(?:e|ed|es)|revis(?:e|ed))\b.{0,70}\b(?:rules?|"
    r"scoring|metrics?|tasks?|datasets?|evaluation|benchmark)\b", re.I
)
_SCORE = re.compile(
    r"跑分|得分|排名|成绩|解决率|通过率|准确率|排行|排第|排倒数|超过|登顶|夺冠|涨分|分数|\d+(?:\.\d+)?\s*%|"
    r"\b(?:scor(?:e|es|ed|ing)|rank(?:s|ed|ing)?|pass(?:es|ed)?|solve rate|"
    r"success rate|accuracy|results?|achiev(?:e|es|ed)|outperform(?:s|ed)?|"
    r"beats?|record|top(?:s|ped)?|first place|\d+(?:\.\d+)?\s*%)\b", re.I
)
_RECORD = re.compile(
    r"刷新.{0,15}(?:纪录|记录)|(?:首个|首次).{0,20}(?:完成|达到|突破|超过|越过)|"
    r"最高纪录|打破.{0,12}(?:纪录|记录)|\b(?:new record|sets? (?:a |the )?(?:new )?record|"
    r"first (?:model|agent|system|time) to|record.high)\b", re.I
)
_CLAIM = re.compile(
    r"质疑|指控|怀疑|涉嫌|作弊|泄题|数据污染|泄漏|泄露|污染|"
    r"\b(?:alleg(?:e|es|ed|ation)|questions?|questioned|accus(?:e|es|ed)|"
    r"cheat(?:ing)?|contaminat\w*|leak(?:age|ed|ing)?)\b", re.I
)
_DEFECT = re.compile(
    r"漏洞|缺陷|错误|走错|走反|方向.{0,10}错|判错|误判|错判|失真|造假|"
    r"错误.{0,20}高分|高分.{0,20}错误|"
    r"\b(?:bugs?|flaws?|broken|incorrect|wrong|fail(?:s|ed|ing)?|"
    r"reversed|incorrectly|invalid score)\b", re.I
)
_CORRECT = re.compile(
    r"撤回|撤榜|撤稿|更正|纠错|复测|重测|复现|未能复现|重新验证|回应|"
    r"\b(?:retest(?:s|ed|ing)?|(?:failed to|not|unable to) reproduc(?:e|ed)|"
    r"replicat(?:e|ed|ion) (?:of |the )?(?:results?|findings?|scores?)|"
    r"withdraw(?:n|s|al)?|retract(?:ed|ion)?|correct(?:s|ed|ion) (?:the |a )?(?:results?|scores?|rankings?)|"
    r"respond(?:s|ed)? to (?:the |a )?(?:allegation|criticism|claim)|response to (?:the |a )?(?:allegation|criticism|claim)|regrad(?:e|ed)|fix(?:ed|es)? scoring)\b", re.I
)
_ENV = re.compile(
    r"工具.{0,20}(?:版本|更改|改了|更新|变化)|工具.{0,20}(?:跑分|分数)|"
    r"(?:超时|算力|提示词|脚手架|运行配置|测试条件).{0,30}(?:提高|降低|影响|变化|不同|改变)|"
    r"\b(?:tool|timeout|scaffold|harness|prompt|sampling|inference|runner|"
    r"environment|configuration|compute|temperature|cost)\b.{0,95}"
    r"\b(?:chang(?:e|ed|es)|rais(?:e|ed)|affect(?:s|ed)?|increas\w*|"
    r"reduc\w*|impact\w*|from|score|result|success|rate)\b", re.I
)
_METHOD = re.compile(
    r"方法|指标|测试方式|测量|评判标准|评测方式|评估方式|对照|实验|"
    r"\b(?:method(?:s|ology)?|measure\w*|metric\w*|controlled|randomi[sz]\w*|"
    r"evaluat(?:ion|ing)|tests? whether|study|experiment|judge)\b", re.I
)
_LIMIT = re.compile(
    r"局限|边界|仅含|不代表|不能.{0,20}(?:判断|推断)|适用范围|"
    r"\b(?:limitation|does not (?:mean|imply)|cannot (?:conclude|infer)|"
    r"only (?:includes|covers)|scope|caveat)\b", re.I
)
_RESULT = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|分|题|项|个|例|秒|分钟|小时)|"
    r"结果|发现|显示|发现|撤回|撤榜|撤稿|更正|修复|"
    r"错误|走错|走反|质疑|争议|成功|失败|完成全部任务|(?:支持|推翻).{0,12}结论|"
    r"\b(?:scor(?:e|es|ed)\s+\d+(?:\.\d+)?|\d+(?:\.\d+)?\s*%|results?|found|discover(?:ed|y)|"
    r"evidence|published|pass(?:es|ed)?|failed|accept(?:ed|s)?|"
    r"show(?:s|ed)?|not reproduc(?:ed|ible)|withdrawn|retracted|"
    r"regraded|does not|disappeared|revealed|first place|tops|leads)\b", re.I
)
_STRONG_EVIDENCE = re.compile(
    r"公开|证据|样例|实例|案例|题目|文件|原文|(?:附|提供|给出).{0,12}(?:记录|链接|结果|方法)|"
    r"\b(?:evidence|examples?|samples?|traces?|released|published|provide[sd]?|"
    r"files?|records?|dataset|reproduc(?:e|ed))\b|\d+", re.I
)
_HANDWAVE = re.compile(
    r"(?:没有|未)(?:提供|公开|给出).{0,25}(?:证据|题目|记录|实验|复现)|"
    r"\b(?:without evidence|no (?:evidence|examples?|tests?))\b", re.I
)
_NON_NEWS = re.compile(
    r"^(?:chore|docs?)(?:\([^)]*\))?:|"
    r"(?:文档|字体|配色|界面|链接).{0,15}(?:更新|调整|修正|更换)|"
    r"(?:更新|调整|修改).{0,15}(?:字体|配色|界面|文档)|"
    r"\b(?:documentation change only|update readme|fix benchmark links|"
    r"future work should|may include|will host a workshop|joint workshop)\b|"
    r"商业地产|房贷|利率|收益率|mortgage benchmark|"
    r"\b(?:benchmark rates?|interest rates?)\b", re.I
)
_FUTURE = re.compile(r"\b(?:will|may|plans? to|promises? to)\b.{0,70}\b(?:launch|release|include|publish|benchmark)\b|(?:计划|将于|预计).{0,30}(?:发布|上线|推出)", re.I)
_RSS_ROLE = re.compile(r"评测组织方|主办方|组织方|official|organizer|publisher", re.I)
_VENDOR_ROLE = re.compile(r"厂商|vendor|company", re.I)
_AUTHOR_ROLE = re.compile(r"论文|paper|研究机构|research", re.I)
_REPOST_ROLE = re.compile(r"转载|转述|编译|二手|社区|媒体|\b(?:repost|reported|community|media|hn)\b", re.I)
_INDEPENDENT = re.compile(r"独立于被测|自行.{0,15}(?:测试|实测)|independent(?:ly)? (?:tested|evaluated)|independent of", re.I)


def _text(raw, key):
    return str(raw.get(key) or "").strip()


def _sentences(raw):
    # 小数和版本号中的句点不拆分，保留原文以供下游逐句查验。
    parts = []
    for key in ("标题", "摘要"):
        for part in re.split(r"(?<=[。！？!?])\s*|(?<=\.)\s+|\n+", _text(raw, key)):
            part = part.strip()
            if part and part not in parts:
                parts.append(part)
    return parts


def suspect(raw):
    """宽松的采集预筛。缺上下文的标题可进入后续补抓。"""
    if not isinstance(raw, dict):
        return False
    text = " ".join(_text(raw, k) for k in ("标题", "摘要", "评测"))
    if not text:
        return False
    source = _SOURCES.get(str(raw.get("信源编号") or ""), {})
    return bool(comparison.comparable(raw) or _BENCH.search(text)
                or _repo_event(_text(raw, "标题"), _text(raw, "摘要"), source)
                or (_AI.search(text) and _TASK.search(text)))


def _basis(raw, source, code, text):
    source = source or {}
    role = " ".join(str(x or "") for x in (
        source.get("role") or source.get("source_class"), source.get("kind"), source.get("id"),
        raw.get("信源角色"), raw.get("类型"), raw.get("信源编号"),
    ))
    if code == "B05":
        return "质疑待核"
    if re.search(r"厂商.{0,20}(?:自测|自己.{0,5}测试)|(?:vendor|company).{0,35}(?:own (?:test|evaluation)|self.report)", text, re.I):
        return "厂商自报"
    if re.search(r"论文作者|作者报告|研究者报告|\b(?:the )?(?:paper )?authors? (?:report|found|show|propos|introduc)", text, re.I):
        return "作者报告"
    if _INDEPENDENT.search(text):
        return "独立实测"
    if re.search(r"转述|转载|repost", text[:120], re.I):
        return "转述"
    if _REPOST_ROLE.search(role):
        return "转述"
    if _VENDOR_ROLE.search(role):
        return "厂商自报"
    if _AUTHOR_ROLE.search(role):
        return "作者报告"
    if _RSS_ROLE.search(role):
        return "主办方公告"
    return "待核实"



def _scoring_defect(text):
    # 模型答错或软件缺陷不是评测器缺陷，须有判分、指标或裁判的上下文。
    for sentence in re.split(r"(?<=[。！？!?])|(?<=\.)\s+|\n", text):
        if re.search(r"\b(?:give[sn]? incorrect answers? (?:no|zero) credit|"
                     r"incorrect answers? (?:receive|get|earn) (?:no|zero) credit)\b", sentence, re.I):
            continue
        if re.search(r"\b(?:grad(?:ing|er)|verifier)\w* (?:rejects? .{0,20}valid (?:answers?|solutions?)|"
                     r"accepts? .{0,20}invalid (?:answers?|solutions?))\b", sentence, re.I):
            return True
        if (_DEFECT.search(sentence) and re.search(
                r"评分|判分|打分|指标|裁判|高分|评判|\b(?:scor(?:e|es|ed|ing)|"
                r"grad(?:e|er|ing)|judge|judging|metric|evaluator|reward(?:s|ed)?)\b", sentence, re.I)):
            return True
    return False


def _repo_event(title, body, source):
    # 仅可信代码来源的评测器、计分或题集实质改动，不把例行工程维护当新闻。
    if not (source.get("benchmark") and re.search(r"github\.com/.+/commits/", str(source.get("url") or ""), re.I)):
        return ""
    if _NON_NEWS.search(title):
        return ""
    if re.search(r"\b(?:fix|correct|repair|regrad|修复|纠正|重评)\w*\b", title, re.I) and re.search(
            r"(?:evaluator|grader|verifier|metrics?|scoring|计分|评分|评测器)", title, re.I):
        return "B07"
    if re.search(r"\b(?:add|remove|update|change|revise)\w*\b.{0,65}\b(?:scoring|grading|rules?|tasks?|dataset)\b|(?:新增|移除|修改).{0,30}(?:题集|任务集|评分规则)", title, re.I):
        return "B02"
    return ""


def _assess_b(raw, source, title, text):
    # 只针对正文或标题的事件。上下文不足时留下线索。
    named_bench = re.search(r"[\w-]+bench\b|\b(?:GPQA|MMLU|HLE|HumanEval|OSWorld|MLPerf)\b", text, re.I)
    is_test = _BENCH.search(text) or (re.search(r"测试|实测|test(?:ed|ing)?", text, re.I) and _AI.search(text))
    new_task = re.search(
        r"(?:发布|提出|推出).{0,35}(?:任务|测试|评测|评分)|"
        r"(?:发布|提出|推出)\s*[\w-]+.{0,100}(?:任务|测试|评分)|"
        r"(?:introduc|present|propos|launch|releas)\w*\s+"
        r"(?:(?:a|an|our|the|new)\s+)*(?:benchmark|evaluation|[\w-]+bench\b|"
        r"[\w-]+\s*[:,]\s*(?:(?:a|an|the|new)\s+)*(?:benchmark|evaluation|test)|"
        r"[\w-]+(?:\s+[\w-]+){0,4}\s+leaderboard\b)", text, re.I | re.S)
    new_task = (new_task or re.search(r"(?:introduc|present|propos|launch|releas)\w*\s+[\w-]+\s*[,,:]\s*(?:a|an|the|our)\s+(?:new\s+)?(?:[\w-]+\s+){0,3}(?:benchmark|evaluation)\b", text, re.I)
                or re.search(r"\bbenchmark\s+(?:for|to|of)\b|^[^\n:]{1,100}:\s*(?:a|an|the|new)\s+(?:[\w-]+\s+){0,3}(?:benchmark|evaluation)\b", title, re.I))
    new_task = new_task or re.search(r"\bbuild(?:ing|s|t)?\b.{0,65}\bbench(?:mark)?\b", title, re.I)
    repo_code = _repo_event(title, _text(raw, "摘要"), source)
    if repo_code:
        return repo_code, "ready"
    if not (is_test or new_task):
        return "", ""
    organizer = _RSS_ROLE.search(str((source or {}).get("role") or raw.get("信源角色") or ""))
    if not _AI.search(text) and not named_bench and not (organizer and _BENCH.search(text)):
        return "", ""
    if (_NON_NEWS.search(title) or _NON_NEWS.search(_text(raw, "摘要"))) and not re.search(
            r"(?:regrad|withdraw|retract|撤回|撤榜|纠错|score.+bug)", title, re.I):
        return "", ""
    if _FUTURE.search(title) and not _RESULT.search(title):
        return "", ""

    # 标题优先体现新事件，摘要提供条件和支持。
    if _CORRECT.search(title) and not re.search(r"没有.{0,8}(?:复测|重测)|\bno (?:independent )?(?:retest|replication)\b", title, re.I):
        return "B07", "ready" if _RESULT.search(text) or _TASK.search(text) else "archive"
    if _CLAIM.search(title) and not re.search(r"open question", title, re.I):
        if not named_bench and not re.search(r"(?:具体|某次).{0,8}(?:测试|提交)|[A-Z][\w-]+(?:榜|测试)", text):
            return "", ""
        if _CORRECT.search(text) and re.search(r"回应|撤回|更正|纠错|\b(?:response|responded|withdrawn|retracted)\b", title, re.I):
            return "B07", "ready"
        return "B05", "archive" if _HANDWAVE.search(text) or not _STRONG_EVIDENCE.search(_text(raw, "摘要")) else "ready"
    if _scoring_defect(title):
        return "B06", "ready" if _RESULT.search(text) or _STRONG_EVIDENCE.search(text) else "archive"
    if _UPDATE.search(title):
        return "B02", "ready" if _TASK.search(text) else "archive"
    if _ENV.search(title) or (_ENV.search(text) and re.search(r"工具.{0,12}(?:变化|更新|改)|runner|timeout|环境", title, re.I)):
        return "B09", "archive" if _HANDWAVE.search(text) or re.search(r"争议|尚未.{0,8}确认|未.{0,8}确认|具体版本仍有争议", text) else "ready"
    if _RECORD.search(title):
        return "B04", "ready" if _RESULT.search(text) else "archive"
    if re.search(r"\b(?:progress|scores?|gains?|results?)\b.{0,45}\b(?:certifiable|generalize(?:s)? (?:to|beyond))\b", title, re.I) and _RESULT.search(text):
        return "B10", "ready"
    if new_task and _TASK.search(text) and not re.search(r"测试功能|test(?:ing)? feature", title, re.I):
        return "B01", "ready"
    if _LIMIT.search(title) or (_LIMIT.search(text) and re.search(r"说明什么|局限|边界|\blimitations?\b", title, re.I)):
        return "B10", "ready" if _RESULT.search(text) or _TASK.search(text) else "archive"
    if _SCORE.search(title) and is_test:
        uncertain = re.search(r"\b(?:may|might|could|unconfirmed|unverified)\b.{0,60}\b(?:score|achieve|reach|improve)|尚未(?:测试|验证)|可能.{0,15}(?:得分|达到|提升)|\bno tests? (?:have )?(?:yet )?been (?:run|conducted)\b", text, re.I)
        return "B03", "archive" if uncertain else "ready" if _RESULT.search(text) or _SCORE.search(_text(raw, "摘要")) else "archive"
    if _METHOD.search(title) and _TASK.search(text) and _RESULT.search(text):
        return "B08", "ready"

    # 论文或发布题目较短时，优先分析摘要的主要事实。
    body = _text(raw, "摘要")
    if new_task and _TASK.search(body):
        return "B01", "ready"
    if _CORRECT.search(body) and _RESULT.search(body) and not re.search(r"没有.{0,8}(?:复测|重测)|\bno (?:independent )?(?:retest|replication)\b", body, re.I):
        return "B07", "ready"
    if _scoring_defect(body) and _RESULT.search(body):
        return "B06", "ready"
    if (_AB_TEST.search(body) and re.search(r"\d+(?:\.\d+)?%\s*(?:fewer|more|less)\s+(?:tokens|tool calls)\b", body, re.I)
            and re.search(r"\b(?:agents?|LLMs?|models?|Claude|GPT|Gemini)\b", text, re.I)):
        return "B03", "ready"
    if _SCORE.search(body) and _BENCH.search(body) and _RESULT.search(body):
        # 研究论文的普通结果表不是独立的评测新闻。
        if ((source or {}).get("kind") == "papers" or (source or {}).get("id") == "papers" or raw.get("信源编号") == "papers") and not _BENCH.search(title):
            return "", ""
        return "B03", "ready"
    if _METHOD.search(body) and _TASK.search(body) and _RESULT.search(body) and _BENCH.search(title):
        return "B08", "ready"
    return "", ""


def decide(raw, source=None):
    """判断原始公开材料。所有返回项可供采集、翻译、展示层共同使用。"""
    raw = raw if isinstance(raw, dict) else {}
    source = source if isinstance(source, dict) else {}
    sid = str(source.get("id") or raw.get("信源编号") or "")
    source = {**_SOURCES.get(sid, {}), **source}
    title = _text(raw, "标题")
    body = _text(raw, "摘要")
    text = unicodedata.normalize("NFKC", title + "\n" + body)
    if sid in BOARD_ONLY or source.get("board_only") or source.get("kind") in {"swe_bench", "metr_horizon"}:
        return dict(decision="drop", scope="none", code="", label="", basis="待核实", evidence=[], tier="")
    a = comparison.comparable({"标题": title, "摘要": body})
    code, state = _assess_b(raw, source, title, text)
    if a:
        decision = "ready"
        scope = "both" if code and state == "ready" else "compare"
        if scope == "compare":
            code = ""
    else:
        decision = state or "drop"
        scope = "benchmark" if code else "none"
    if decision == "drop":
        return dict(decision="drop", scope="none", code="", label="", basis="待核实", evidence=[], tier="")

    basis = _basis(raw, source, code, text)
    tier = ""
    if decision == "ready":
        tier = "P0" if code in {"B05", "B06", "B07"} else "P1" if (a or code in {"B01", "B02", "B04", "B09"}) else "P2"
        if code == "B03" and _INDEPENDENT.search(text) and re.search(r"真实|任务|工作|workflow|task", text, re.I):
            tier = "P1"
    sentences = _sentences(raw)
    selected = [s for s in sentences if (_BENCH.search(s) or comparison.comparable({"摘要": s}) or _TASK.search(s) or _RESULT.search(s))]
    return dict(decision=decision, scope=scope, code=code, label=LABELS.get(code, ""),
                basis=basis, evidence=(selected or sentences)[:6], tier=tier)
