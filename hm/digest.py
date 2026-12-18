"""原始材料只作证据。完整句、来源限制和榜单说明由本地规则处理。"""

import re


def sentences(raw):
    """保留可原样定位的完整句，丢弃截断的句尾和订阅提示。"""
    text = re.split(r"\.{3,}|…|Full show notes and links", raw, maxsplit=1)[0]
    for part in re.split(r'(?<=[。！？])|(?<=[.!?])\s+', text):
        s = part.strip()
        if (len(s) >= 8 and s.endswith((".", "!", "?", "。", "！", "？"))
                and not re.search(r"\b(?:Dr|Mr|Mrs|Ms|Prof|e\.g|i\.e|[A-Z])\.$", s)):
            yield s


def caution(raw):
    if not raw.strip():
        return "信源未提供正文，请查看原文。"
    if len(raw) >= 4000 or re.search(r"\.{3,}|…|Full show notes", raw):
        return "仅据来源片段整理，完整上下文请查看原文。"
    return ""


def structured(row):
    if row.get("采集方式") != "自动":
        return {}
    raw = row.get("摘要", "")
    if row.get("信源编号") in ("qwen-hf", "deepseek") and raw.startswith("公开模型仓库新建。") and raw.endswith("正式发布日。"):
        return dict(中文标题=row["标题"], 中文摘要=raw, 摘要状态="模型卡元数据，待核实")
    return score(row)


def score(row):
    if row.get("采集方式") != "自动" or not row.get("跑分编号"):
        return {}
    raw = row.get("摘要", "")
    match = re.match(r"(.+?) · (解决率|(?:50|80)% 成功率任务时长) ([\d.]+)(%|分钟)。", raw)
    if not match:
        return {}
    model, metric, value, unit = match.groups()
    if row.get("信源编号") == "swe-verified" and metric == "解决率" and unit == "%":
        title = f"SWE-bench Verified · {model} 的问题解决率"
        summary = f"{model} 在这次 SWE-bench Verified 提交中解决了 {value}% 的测试问题。成绩受代理和工具配置影响，不能直接换算成日常开发效率。"
    elif row.get("信源编号") == "metr-horizon" and unit == "分钟" and metric.endswith("任务时长"):
        title = f"METR · {model} 的任务时长"
        summary = f"按 METR 估计，{model} 达到 {metric.split()[0]} 成功率时，对应任务需要人类专家用时 {value} 分钟。这个时长衡量任务难度，不能当作模型连续运行时间。"
    else:
        return {}
    prior = re.search(r"前次记录 ([\d.]+(?:%|分钟))，", raw)
    if prior and prior[1] != value + unit:
        summary += f"前次记录为 {prior[1]}，比较前请核对版本与条件。"
    return dict(中文标题=title, 中文摘要=summary, 摘要状态="榜单字段整理，待核实")


def display(row):
    raw = row.get("摘要", "")
    summary = row.get("中文摘要") or ""
    if summary:
        return "\n".join(filter(None, [summary, caution(raw) if not row.get("跑分编号") else ""]))
    if not raw.strip():
        return caution(raw)
    return "待补中文摘要。原文片段请展开「原文摘要」或打开原始链接。"
