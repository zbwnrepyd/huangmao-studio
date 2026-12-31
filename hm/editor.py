"""黄毛选题和稿件的本地规则。"""

import re
from .screen import identify
from ipaddress import ip_address
from urllib.parse import urlsplit

SHORT_COLUMNS = (
    "跑分周榜",
    "机器人与AR跑分",
    "黄毛实测",
    "Benchmark词典",
    "榜单打假",
    "跑分选购",
    "本周跑分热议",
)
LONG_COLUMNS = ("榜单与命运", "跑分背后的钱", "出题人访谈", "考卷经济学")
TOPIC_FIELDS = (
    "题目",
    "评测",
    "情报编号",
    "栏目",
    "理由",
    "黄毛切入角度",
    "亮点",
    "视觉抓手",
    "推荐平台",
)
ANSWERS = ("测什么", "谁测的", "和谁比", "现实里等于什么", "可信吗")
DRAFT_FIELDS = ("标题", "备选标题", *ANSWERS, "正文", "出处")
PRIVATE = re.compile(
    r"私密|保密|仅内部|内部资料|未公开|未经授权|confidential|api[_ -]?key", re.I
)
# pass@1、pass@k 是评测指标。带域名、前缀或其他后缀的邮箱仍然拦截。
EMAIL_PATTERN = r"(?<![\w.+-])(?!pass@(?:[1-9]\d*|k)(?![\w-]|\.[\w.-]))[\w.+-]+@[\w.-]+"
PUBLIC_FIELDS = ("编号", "标题", "摘要", "类型", "评测", "原始链接", "发布时间")


def _value(row, key):
    return str(row.get(key) or "").strip()


def _feedback_score(row, feedback):
    """Use exact terms in feedback as ranking signals, without assuming sentiment."""
    return sum(
        term in f"{_value(row, '评测')} {_value(row, '标题')}"
        for term in re.findall(r"[\w\u4e00-\u9fff]{2,30}", feedback)[:12]
    )


def _topic(row):
    benchmark = identify(row)
    title = _value(row, "标题")
    if benchmark in {"-", "无", "未知", "未填写", "待补"}:
        benchmark = ""
    if not (benchmark and _value(row, "编号")):
        return None

    description = f"{title} {_value(row, '类型')} {_value(row, '摘要')} {_value(row, '备注')}".lower()
    comparison = bool(
        re.search(
            r"对比|超过|修订|新增|comparison|versus|反超|领先|\bvs\.?|outperform|compared|第[一二三123]名",
            description,
            re.I,
        )
    )
    use_case = bool(
        re.search(
            r"手机|办公|推理|编程|coding|code|agents?\b|reasoning|robot|latency|cost|pricing|research task|productivity|time horizon|swe-bench|解决率|成本|价格|机器人|驾驶|日常|选购",
            description,
        )
    )
    column = "跑分周榜"
    for pattern, label in (
        (r"刷榜|作弊|造假|污染|contaminat|cheating|leakage", "榜单打假"),
        (r"黄毛实测|自测记录", "黄毛实测"),
        (r"机器人|robot|\bar\b", "机器人与AR跑分"),
        (r"选购|购买", "跑分选购"),
        (r"术语|词典|定义|eval tells|methodology", "Benchmark词典"),
        (r"争议|热议|controvers", "本周跑分热议"),
    ):
        if re.search(pattern, description, re.I):
            column = label
            break
    questions = {
        "偏离任务行为评测": "偏离任务行为评测，怎样判断 AI 在隐藏行为？",
        "评测感知": "评测感知，怎么判断模型知道自己在考试？",
        "任务增益评测": "任务增益评测，怎样分清工具贡献和人的能力？",
        "部署前评测": "部署前评测，哪些风险要在上线前验证？",
        "智能体对抗评测": "智能体对抗评测，对手换成人，结果还能比较吗？",
        "评测数据污染": "评测数据污染，怎么识别模型见过考题？",
        "模型裁判": "模型裁判，怎么判断打分有没有偏差？",
    }
    if row.get("跑分编号") or comparison:
        angle = (
            f"公平比较｜对照 {benchmark} 两次测试的版本和条件，读者能否直接比较结果？"
        )
        visual = "自制条件对照表"
        highlight = "强反差" if comparison else "强知识"
    elif use_case:
        angle = f"能力边界｜用 {benchmark} 的实际任务，判断哪些日常工作还需要另测。"
        visual, highlight = "任务与应用对照表", "强实用"
    else:
        angle = f"指标解释｜从 {benchmark} 的一道样题解释评分口径，指出容易误读之处。"
        visual, highlight = "需查原始样题", "强知识"
    if column in ("榜单打假", "本周跑分热议"):
        highlight = "强争议"
    return dict(
        题目=questions.get(benchmark, f"{benchmark} 怎样衡量这项能力？")
        if not comparison
        else f"{benchmark} 这次的变化，能说明实际能力提升吗？",
        评测=benchmark,
        情报编号=_value(row, "编号"),
        栏目=column,
        理由=f"线索《{title or benchmark}》。需核实原文、知识增量和适用边界。",
        黄毛切入角度=angle,
        亮点=highlight,
        视觉抓手=visual,
        推荐平台="公众号" if visual == "需查原始样题" else "小红书",
    )


def _public_items(items):
    """Drop rows explicitly marked private and never send notes or URL parameters."""
    public = []
    for row in items:
        if row.get("收件编号") or row.get("采集方式") in ("人工", "自动+人工"):
            continue
        if PRIVATE.search(
            " ".join(_value(row, key) for key in (*PUBLIC_FIELDS, "备注"))
        ):
            continue
        try:
            link = urlsplit(_value(row, "原始链接"))
        except ValueError:
            continue
        host = (link.hostname or "").rstrip(".")
        if (
            link.scheme != "https"
            or link.username is not None
            or "." not in host
            or host.endswith((".local", ".internal", ".localhost", ".home.arpa"))
        ):
            continue
        try:
            address = ip_address(host)
        except ValueError:
            pass
        else:
            if not address.is_global:
                continue
        selected = {key: _value(row, key) for key in PUBLIC_FIELDS}
        selected["原始链接"] = link._replace(query="", fragment="").geturl()
        public.append(selected)
    return public


def _valid_topic(topic, ids, extra_columns=()):
    if not isinstance(topic, dict) or set(topic) - set(TOPIC_FIELDS) - set("HKR"):
        return False
    if any(
        not isinstance(topic.get(k), str) or not topic[k].strip()
        for k in ("题目", "评测", "情报编号", "理由")
    ):
        return False
    if any(not isinstance(v, str) for k, v in topic.items() if k not in "HKR"):
        return False
    if any(k in topic for k in "HKR") and not all(
        type(topic.get(k)) is int and 1 <= topic[k] <= 3 for k in "HKR"
    ):
        return False
    references = {x.strip() for x in topic["情报编号"].split(",")}
    return (
        references <= ids
        and topic["评测"] in topic["题目"]
        and topic.get("栏目", "") in ("", *SHORT_COLUMNS, *LONG_COLUMNS, *extra_columns)
        and topic.get("推荐平台", "") in ("", "小红书", "公众号")
        and topic.get("亮点", "")
        in ("", "强争议", "强实用", "强反差", "强知识", "强洞察")
    )


def _eligible(row):
    if row.get("信源角色") in ("社区讨论", "评测工具", "访谈媒体", "研究通讯"):
        return False
    if row.get("情报分类") in (
        "商业信号",
        "观点解读",
        "厂商发布",
        "实测与争议",
    ) and identify(row) in ("", "评测方法"):
        return False
    if (
        not identify(row)
        or not row.get("原始链接")
        or not (row.get("摘要") or row.get("备注") or row.get("跑分编号"))
    ):
        return False
    if row.get("证据角色") in ("转载", "独立解读") or row.get("信源角色") == "二手媒体":
        return False
    return bool(
        row.get("跑分编号")
        or re.search(
            r"评测|指标|对比|测量|样本|方法|测试|任务|基准|基线|数据集|研究|benchmark|eval|measur|dataset|method|task|metric|baseline|%|accuracy",
            " ".join(_value(row, k) for k in ("标题", "摘要", "备注")),
            re.I,
        )
    )


def shortlist(items, feedback=""):
    """按评测线索和证据角色选择每个事件的代表，保留待补资料供人工查阅。"""

    def rank(row):
        return (
            _eligible(row),
            bool(row.get("收件编号")),
            _feedback_score(row, feedback),
            row.get("信源角色") in ("评测组织方", "研究机构"),
            row.get("采集时间", ""),
            row.get("发布时间", ""),
        )

    unique = {}
    for row in sorted(items, key=rank, reverse=True):
        unique.setdefault(row.get("事件编号") or row["编号"], row)
    return list(unique.values())[:40]


def propose(items: list[dict], feedback: str = "") -> list[dict]:
    return [
        t for row in shortlist(items, feedback) if _eligible(row) and (t := _topic(row))
    ][:5]


def _valid_draft(result, benchmark, platform):
    if not isinstance(result, dict) or set(result) != set(DRAFT_FIELDS):
        return False
    if not all(isinstance(value, str) and value.strip() for value in result.values()):
        return False
    alternatives = result["备选标题"].splitlines()
    if len(alternatives) != 2 or len({result["标题"], *alternatives}) != 3:
        return False
    if benchmark and benchmark not in result["标题"]:
        return False
    return platform != "小红书" or all(len(result[key]) <= 150 for key in ANSWERS)


def draft(topic: dict, items: list[dict], platform: str) -> dict:
    """Write a platform draft, or a skeleton explicitly marked incomplete."""
    if platform not in {"小红书", "公众号"}:
        raise ValueError("平台须为小红书或公众号")
    ids = {
        identifier.strip() for identifier in _value(topic, "情报编号").split(",")
    } - {""}
    sources = [row for row in items if _value(row, "编号") in ids]
    benchmark = _value(topic, "评测")
    name = benchmark or "【待补】评测名称"
    result = {
        "标题": f"{name} 跑分怎么看？",
        "备选标题": f"{name} 到底测了什么？\n看懂 {name} 跑分前，先看这五个问题",
        "测什么": "【待补】原始任务、指标、计分规则与适用范围。",
        "谁测的": "【待补】出题方、执行方及与被测方的关系。",
        "和谁比": "【待补】对照对象、版本、测试条件和可比数据。",
        "现实里等于什么": "【待补】指标与实际使用场景的对应关系。",
        "可信吗": "【待补】样本、重复测试、公开材料和利益关系。",
        "正文": "【待补】核对出处并补齐五问后撰写。",
        "出处": "\n".join(
            dict.fromkeys(
                _value(row, "原始链接") for row in sources if _value(row, "原始链接")
            )
        )
        or "【待补】原始链接。",
    }
    return result
