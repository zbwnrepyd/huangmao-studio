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
    if (row.get("信源编号") == "deepseek" or str(row.get("信源编号")).endswith("-hf")) and raw.startswith("公开模型仓库新建。") and raw.endswith("正式发布日。"):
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
    peer = re.search(r"同口径对比：([^。]{1,130})。", raw)
    if peer:
        scope = raw[match.end():peer.start()].rstrip("。 ")
        scope = scope if 0 < len(scope) <= 65 else "其余条件见原始榜单"
        context = "SWE-bench Verified 编程任务" if metric == "解决率" else "METR 任务时长"
        limit = "不等于日常开发效率" if metric == "解决率" else "不等于模型连续运行时间"
        summary = (f"【背景】{context}。 【过程】同批次比较{metric}，{scope}。 "
                   f"【结果】{model} {value}{unit}，{peer[1]}。{limit}。")
    prior = re.search(r"前次记录 ([\d.]+(?:%|分钟))，", raw)
    if prior and prior[1] != value + unit:
        summary += f"前次记录为 {prior[1]}，比较前请核对版本与条件。"
    return dict(中文标题=title, 中文摘要=summary, 摘要状态="榜单字段整理，待核实")


def chinese(value):
    text = str(value or "").strip()
    return bool(re.search(r"[\u4e00-\u9fff]", text)) and text not in ("待译", "待翻译", "待补中文摘要", "待补中文摘要。", "待补中文标题", "待补中文标题。")


def meaningful_comparison(summary):
    parts = re.fullmatch(r"【背景】([^【】]+)【过程】([^【】]+)【结果】([^【】]+)", summary)
    if not parts:
        return False
    def missing(part):
        part = re.sub(r"[\s。！.，、：；]", "", part)
        return not part or bool(re.fullmatch(
            r"(?:原文|片段|文中|官方|暂无|尚|暂|未|没有|无|不|提供|明确|说明|交代|披露|提及|给出|公布|详|信息|背景|过程|结果|方法|数据|具体)+", part))
    return any(not missing(part) for part in parts.groups())


# 摘要器在解释所给片段缺了什么。保留作者对评测证据的质疑。
_FRAGMENT_NOTICE = re.compile(
    r"^(?:原文|所给|来源)?片段(?:中)?(?:仅|只)(?:提到|提及|包含|介绍|说明)"
    r"[^。！？]*(?:未提供|未提及|未涉及|无法确认|证据不足)"
)


def meaningful_news(summary, *, evidence=""):
    """新快讯须有对应的原文摘录。旧卡继续按原格式校验。"""
    if _FRAGMENT_NOTICE.match(summary):
        return False
    if "【" not in summary:
        return bool(isinstance(evidence, str) and evidence.strip() and chinese(summary)
                    and summary.endswith("。") and not re.search(
                        r"[?？]|(?:原文(?:片段)?|片段|文中)未(?:说明|披露|提供|给出|报告)"
                        r"|^(?:暂无|未提供|未披露|未说明|无正文)", summary))
    if not meaningful_comparison(summary):
        return False
    process, outcome = summary.split("【过程】", 1)[1].split("【结果】", 1)
    # 有背景但过程和结果都只是占位语的旧卡，留在原始情报。
    return not all(re.match(r"\s*(?:原文(?:片段)?|片段|文中)?未(?:说明|披露|提供|给出)", text)
                   for text in (process, outcome))


def original_brief(row):
    """中文原句能独立交代评测或比较时，保留原文，不请求翻译。"""
    from . import comparison, news_policy
    title, raw = row.get("标题"), str(row.get("摘要") or "").strip()
    if not ready(title, raw):
        return ""
    if meaningful_news(raw) and len(raw) <= 220:
        return raw
    if row.get("采集方式") != "自动" or "【" in raw:
        return ""
    if comparison.comparable(row):
        return comparison.native(title, raw)
    if (len(raw) <= 180 and meaningful_news(raw, evidence=raw)
            and news_policy._RESULT.search(raw) and news_policy.decide(row)["decision"] == "ready"):
        return raw
    return ""


def compiled_news(row):
    """原始中文片段和手写备注不能充当自动快讯的摘录。"""
    evidence = row.get("事实摘录") if row.get("摘要状态") in ("机器摘录，待核实", "本地编译，待核实") else ""
    return meaningful_news(row.get("中文摘要") or "", evidence=evidence)


def ready(title, summary):
    """公开卡片需有独立的中文标题和内容，未完成的条目保留在情报库。"""
    title, summary = (str(x or "").strip() for x in (title, summary))
    if not chinese(title) or not chinese(summary) or _FRAGMENT_NOTICE.match(summary):
        return False
    if len(re.findall("[一-龥]", title)) < 2 or len(re.findall("[一-龥]", summary)) < 4:
        return False
    if re.match(r"^(?:待译|待翻译|待补|暂无|无正文|无摘要|未取得|信源未提供|来源未提供|请查看原文|原文片段|摘要较长|占位)", summary):
        return False
    if re.match(r"^(?:待译|待补|未命名|暂无标题)", title):
        return False
    if not re.search(r"[。！？.!?][\"”’）)]*$", summary) or re.search(r"(?:\.{3,}|…|待译|待补|请查看原文)", summary):
        return False
    if summary.startswith("【背景】"):
        # 有三个段名并不代表有内容。只有标题和热度时，保留原始线索，不公开空卡。
        if not meaningful_comparison(summary):
            return False
    normalize = lambda text: re.sub(r"[\W_]+", "", text).casefold()
    return normalize(title) != normalize(summary)


def display(row):
    raw = row.get("摘要", "")
    summary = row.get("中文摘要") or ""
    if chinese(summary):
        return "\n".join(filter(None, [summary.strip(), caution(raw) if not row.get("跑分编号") else ""]))
    if not raw.strip():
        return caution(raw)
    excerpt = " ".join(raw.split())[:300]
    if re.search(r"[\u4e00-\u9fff]", excerpt) and not re.search(r"[A-Za-z]{3,}", excerpt):
        return excerpt
    return f"待译 · 原文片段：{excerpt}"


def pending(db):
    """仅供本地助手编译。按需读取新材料，不向任何外部接口提交。"""
    from . import editor, intake
    from .store import uid

    known = {s["id"] for s in intake.config()}
    rows = []
    for row in db.rows("情报库"):
        if (row.get("采集方式") != "自动" or row.get("信源编号") not in known
                or not row.get("摘要") or row.get("筛选反馈") == "不相关"
                or any(row.get(k) for k in ("中文摘要", "中文标题", "事实摘录", "收件编号", "附件", "备注"))
                or not editor._public_items([row])):
            continue
        data = {k: row.get(k, "") for k in ("编号", "标题", "信源编号", "摘要", "发布时间", "采集时间")}
        data["指纹"] = uid("D", data)
        rows.append(data)
    return sorted(rows, key=lambda r: r["发布时间"] or r["采集时间"], reverse=True)


def apply(db, items):
    from . import flash

    if not isinstance(items, list) or not 1 <= len(items) <= 20:
        raise ValueError("一次只处理 1 至 20 条中文摘要")
    current = {r["编号"]: r for r in pending(db)}
    updates = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("摘要格式错误")
        key = item.get("编号")
        src = current.get(key)
        if not src or key in updates or item.get("指纹") != src["指纹"]:
            raise ValueError("材料有变化、已处理或编号重复，请重新读取")
        lines = list(sentences(src["摘要"]))
        out = flash.validate(item, {"标题": src["标题"], "片段": "\n".join(lines)})
        updates[key] = {**out, "摘要状态": "本地编译，待核实"}
    for k, v in updates.items():
        db.put("情报库", k, **v)
    return len(updates)

