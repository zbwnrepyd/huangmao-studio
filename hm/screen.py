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
