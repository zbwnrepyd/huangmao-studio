"""只标注有文本证据的评测主题。方法标签不代表正式榜单名称。"""

import re

# 只有明确的评测场景才标类型；多个不同场景同时出现时交给人工判断。
ASSESSMENT_TYPES = {
    "标准化评测": r"标准化评测|标准化基准|standardized (?:benchmark|evaluation|test)|\b(?:SWE[- ]bench|MMLU(?:-Pro)?|GPQA|HumanEval)\b",
    "人类竞赛": r"人类竞赛|人类比赛|数学奥林匹克|国际数学奥赛|\b(?:international mathematical olympiad|math olympiad|human competition|IMO (?:20[0-9]{2}|gold|results?)|ICPC|IOI finals?)\b",
    "AI 专项挑战赛": r"AI *专项挑战赛|人工智能挑战赛|AI挑战赛|\b(?:AI challenge|AI competition|ARC Prize|AIMO(?: Prize)?|AI Mathematical Olympiad)\b",
    "能力边界测试": r"边界测试|能力极限测试|能力边界|\b(?:corner[- ](?:case )?tests?|edge[- ]case tests?|VLMs Are Blind|GSM-Symbolic|capability boundaries|capability limits|frontier capability evaluation|time horizons?)\b",
    "游戏与开放实验": r"游戏评测|游戏实验|开放式实验|\b(?:game-based evaluation|open-ended experiment|minecraft benchmark|Vending[- ]Bench(?:-\d+)?|Project Vend)\b",
    "真实工作与人机协作": r"真实工作评测|人机协作实验|生产力实验|真实工作任务|人机协作评测|\b(?:GDPval|enterprise (?:work|workflows|tasks)|developer productivity (?:study|experiment)|real-world work evaluation|human-AI collaboration evaluation|workplace tasks? benchmark)\b",
    "工程与物理性能": r"机器人半程马拉松|机器人马拉松|工程性能评测|物理性能评测|推理吞吐量测试|\b(?:inference throughput benchmark|humanoid (?:half[- ])?marathon|hardware performance benchmark|physical performance evaluation|MLPerf)\b",
    "评测方法与争议": r"评测方法|评测争议|数据污染|测试集泄漏|\b(?:evaluation methodology|benchmark methodology|benchmark contamination|benchmark leakage|evaluation controversy)\b",
}


def assessment_type(row):
    """识别单一且明确的类型，不覆盖人工填写的结果。"""
    if row.get("评测类型"):
        return row["评测类型"]
    text = " ".join(str(row.get(key) or "") for key in ("标题", "摘要", "备注"))
    if row.get("评测") and row["评测"] != "评测方法":
        text += " " + str(row["评测"])
    found = [name for name, pattern in ASSESSMENT_TYPES.items() if re.search(pattern, text, re.I)]
    return found[0] if len(found) == 1 else ""

NAMED = re.compile(
    r"(?<![a-z0-9])(?:SWE[- ]bench(?: Verified| Pro| Lite)?|ARC-AGI(?:-\d+)?|OSWorld(?:-V2)?|GPQA(?: Diamond)?|LiveBench|HLE|MMLU(?:-Pro)?|GDPval|Terminal-Bench|[a-z][a-z0-9]+[-_]?Bench|time horizons?|MLPerf|LMArena|OpenCompass|SuperCLUE|HumanEval|MathArena|PersonalAgentEval|DeepRSI|CADFlow)(?![a-z0-9])",
    re.I,
)
METHODS = [
    (r"eval(?:uation)? tells|evaluation awareness|识别评测|评测感知", "评测感知"),
    (r"data contamination|benchmark leakage|数据污染|测试集泄漏", "评测数据污染"),
    (r"measuring .*uplift|生产力提升评估", "任务增益评测"),
    (r"measur.*off.task actions|偏离任务行为", "偏离任务行为评测"),
    (r"agents? behave.*adversaries", "智能体对抗评测"),
    (r"predeployment evaluation|部署前评测", "部署前评测"),
    (r"llm.as.a.judge|模型裁判", "模型裁判"),
    (
        r"\b(?:benchmarking|benchmarks?|evaluat(?:e|ing|ion|ions)|evals?|measuring|capability measurements?)\b|评测|基准测试|测评",
        "评测方法",
    ),
]


# 主题与动作同时出现，避免把普通视频、音乐或办公报道当作 AI 能力线索。
TOPICS = (
    ("办公表格", r"\b(?:spreadsheetbench|spreadsheet|excel|spreadsheets)\b|电子表格|表格任务"),
    ("视频生成", r"\b(?:text.to.video|image.to.video|video generation|video.generat(?:ion|or)|generat(?:e|ing|ive) video)\b|文生视频|图生视频|视频生成|生成视频"),
    ("音频生成", r"\b(?:music generation|music.generat(?:ion|or)|generat(?:e|ing|ive) music|speech synthesis|text.to.speech|voice synthesis|audio generation)\b|音乐生成|生成音乐|语音合成|声音合成|音频生成"),
)
TOPIC_SIGNAL = re.compile(
    r"\b(?:spreadsheetbench|ai|model|models|tool|tools|benchmark\w*|evaluat\w*|test(?:ed|ing|s)?|releas\w*|launch\w*|announc\w*|introduc\w*|synthesi[sz]\w*)\b|人工智能|模型|工具|评测|测评|基准|实测|测试|发布|上线|开源", re.I
)


def topic(text):
    if not TOPIC_SIGNAL.search(text):
        return ""
    return next((name for name, pattern in TOPICS if re.search(pattern, text, re.I)), "")


def identify(row):
    if row.get("评测") and row["评测"] not in {
        "-",
        "无",
        "未知",
        "未填写",
        "待补",
        "评测方法",
    }:
        return row["评测"]
    generic = "评测方法" if row.get("评测") == "评测方法" else ""
    for key in ("标题", "备注", "摘要"):
        text = row.get(key, "")
        if not text or text.startswith(("http://", "https://")):
            continue
        hit = NAMED.search(text)
        if hit:
            return hit[0]
        named = re.search(r"\b([A-Z][A-Za-z0-9_-]{2,40})\s*[:,]\s*(?:(?:a|an|new|the)\s+)*(?:benchmark|evaluation)\b", text)
        if named:
            return named[1]
        for pattern, label in METHODS[:-1] if key == "摘要" else METHODS:
            if re.search(pattern, text, re.I):
                if label == "评测方法":
                    generic = label
                    break
                return label
    return generic


def enrich(row, source):
    role = source.get("role", "人工线索" if row.get("收件编号") else "待核实")
    return {
        **row,
        **({"评测类型": kind} if (kind := assessment_type(row)) else {}),
        "评测": identify(row),
        "信源角色": role,
        "独立性": source.get("independence", "待核实"),
    }
