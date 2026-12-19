"""只标注有文本证据的评测主题。方法标签不代表正式榜单名称。"""

import re

NAMED = re.compile(
    r"(?<![a-z0-9])(?:SWE[- ]bench(?: Verified| Pro| Lite)?|ARC-AGI(?:-\d+)?|OSWorld|GPQA(?: Diamond)?|LiveBench|HLE|MMLU(?:-Pro)?|GDPval|Terminal-Bench|[a-z][a-z0-9]+Bench|time horizons?|MLPerf|LMArena|OpenCompass|SuperCLUE|HumanEval)(?![a-z0-9])",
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
        "评测": identify(row),
        "信源角色": role,
        "独立性": source.get("independence", "待核实"),
    }
