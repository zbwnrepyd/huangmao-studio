"""从已有公开证据中选取一条事实，不调用模型。"""
import re
from decimal import Decimal

from . import editor, events

AAC_URL = "https://arxiv.org/abs/2612.40235"
AAC_OLD_TITLE = "把文字提示换成环境声，两款语音助手的分数都降了"
AAC_OLD_SUMMARY = "【背景】语音助手听到环境声后，能按现场情况改变行动吗？【过程】研究者推出 AAC-Bench 评测，比较两款模型听取环境声与阅读同一场景文字说明时的表现。【结果】作者报告，MiMo-V2.6-Flash 的 AAC-F1 得分从 79.7 降到 55.6，Gemini 3.8 Live 从 82.9 降到 45.8。有些模型即便识别出声音，也没采取合适的行动。"
AAC_TITLE = "同一段用户语音搭配不同场景输入，两款模型领先位置互换"
AAC_SUMMARY = "【背景】AAC-Bench 评测语音助手根据环境调整回应的能力。【过程】论文表4比较同一用户语音搭配文字场景描述与完整音频场景时的 AAC-F1。【结果】文字场景下 Gemini 3.8 Live 得82.5分，MiMo-V2.6-Flash 得79.6分；完整音频下两者分别得45.8分和55.6分。"
# 论文表 4 同一用户语音的 C 与 A 两组。模型顺序均为 Gemini、MiMo。
AAC_C = Decimal("82.5"), Decimal("79.6")
AAC_A = Decimal("45.8"), Decimal("55.6")
AAC_REASON = (f"同一段用户语音，场景用文字描述时 Gemini 领先 {AAC_C[0]-AAC_C[1]} 分，"
              f"换成合成环境声后 MiMo 领先 {AAC_A[1]-AAC_A[0]} 分。")

_BAD = re.compile(r"建议|值得|关注|需要注意|应当|应该|必须|不宜|不应|不能|不可|无法|尚不|未说明|未披露|不足以|可能|或许|意味着|表明|说明了|重要|领先优势|最好|显著|优势|劣势|值得注意|切勿|务必|仅供|须结合|需结合|还需|仍需|请(?:看|查|注意|自行|核实|核对|确认|先|勿)|局限|缺乏|不代表|未提供|未给出|并非|不意味着|避坑|谨慎|原文片段|[?？!！…]|https?://|www\.")
# “没有犯错”是观测结果。“没有报告结果”是缺项，留在摘要。
_MISSING = re.compile(
    r"(?:未(?:曾|予|再)?|没有|未能)(?:公布|发布|公开|列出|给出|说明|披露|提供|交代|报告|提及|展示|包含|附上|验证)"
    r"|尚待(?:检验|验证|确认)|暂无|未测(?:试|量|节省)|有待(?:检验|验证|确认)|以原文为准|不等于|不足以"
    r"|仅限于|只适用于|不能据此|未见(?:成绩|分数|排名)|选用前|是否更|先看 [A-Za-z]"
)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*%?")
# 不能独立阅读的指代，以及只有评价或测试动作、缺少具体信息的句子。
_DANGLING = re.compile(r"^(?:这(?:个|些|项|一|种|次|款|两|三)|该(?:模型|系统|方法|结果|研究|测试|评测)|它们?|他们|其(?:中|余)|两者|三者|另一(?:款|个|项|种)|分别|此外|同时|因此|不过|而且|结果限于)")
_GENERIC = re.compile(r"(?:开展|进行|完成|展开)了?(?:多项|一系列|相关|多个)?(?:测试|评测|研究|实验)[。]$")
_FACT = re.compile(r"\d|得分|成绩|排名|分数|错误|失败|通过|判错|识别|检查|修正|修改|增加|减少|支持|限制|规则|评分|成本|发布|更新|提交|对比|比较|评测|测试")


def _sentences(text):
    return [s.strip() + "。" for s in re.split(r"[。\n]+", text or "") if s.strip()]


def _valid(sentence, summary, evidence, title=""):
    if not isinstance(sentence, str) or not 12 <= len(sentence) <= 105:
        return False
    if not sentence.endswith("。") or len(_sentences(sentence)) != 1 or sentence not in summary:
        return False
    if any(pattern.search(sentence) for pattern in
           (_BAD, _MISSING, _DANGLING, _GENERIC, editor.PRIVATE)) or "【" in sentence:
        return False
    if sentence.rstrip("。 ") == (title or "").rstrip("。 "):
        return False
    return bool(re.search(r"[\u4e00-\u9fff]{2}", sentence) and
                set(_NUMBER.findall(sentence)) <= set(_NUMBER.findall(evidence)))


def aac_correction(row):
    """仅修复与旧编译稿逐字一致的自动行；返回可写入字段，其他情况为空。"""
    if (row.get("原始链接") == AAC_URL and row.get("信源编号") == "arxiv-evals"
            and row.get("采集方式") == "自动" and not events.revision(row)
            and row.get("摘要状态") in ("本地编译，待核实", "机器摘录，待核实")
            and (row.get("中文标题"), row.get("中文摘要")) == (AAC_OLD_TITLE, AAC_OLD_SUMMARY)):
        return {"中文标题": AAC_TITLE, "中文摘要": AAC_SUMMARY}
    return {}


def for_row(row):
    """从自动新闻行取一条有已有摘录支撑的事实，未找到返回空串。"""
    if row.get("采集方式") != "自动" or events.revision(row):
        return ""
    from . import reading
    note = reading._reading_note(row)
    if (row.get("原始链接") == AAC_URL and row.get("信源编号") == "arxiv-evals"
            and (aac_correction(row) or (note and note.get("正文") == AAC_SUMMARY))):
        return AAC_REASON
    summary, evidence = row.get("中文摘要") or "", row.get("事实摘录") or ""
    title, candidate = row.get("中文标题") or "", row.get("推荐理由") or ""
    # 校订稿只能使用已匹配的正文；机器摘要须有同条事实摘录支持。
    if note:
        summary, title, evidence = note["正文"], note["标题"], note["正文"]
    elif (row.get("摘要状态") != "机器摘录，待核实" or not isinstance(summary, str)
            or not isinstance(evidence, str) or not evidence):
        return ""

    # 原句择优，优先结果和规则变化；长度只是偏好，不为凑字数拼接或补写。
    candidates = []
    sections = re.split(r"【(背景|过程|结果)】", summary)
    section = ""
    for part in sections:
        if part in ("背景", "过程", "结果"):
            section = part
            continue
        for sentence in _sentences(part):
            # 只取已有、独立成句的事实。分号前的铺垫包含局限时，可取后半句完整结论。
            if "；" in sentence and not _valid(sentence, summary, evidence, title):
                sentence = sentence.rsplit("；", 1)[-1].strip()
            if _valid(sentence, summary, evidence, title) and _FACT.search(sentence):
                score = (3 if section == "结果" else 1 if section == "过程" else 0)
                score += 2 if 30 <= len(sentence) <= 65 else 0
                score += 2 if _NUMBER.search(sentence) else 0
                score += 1 if re.search(r"判错|通过|识别|评分器|规则|错误|失败|得分|成绩|排名", sentence) else 0
                score += 1 if sentence == candidate else 0
                score += 2 if re.search(r"修正|补测|新增|覆盖|收录|判错|每次|中位数", sentence) else 0
                score -= 3 if re.search(r"(?:作了|进行)(?:了)?比较。$|此次|该命令|该提交", sentence) else 0
                candidates.append((score, sentence))
    return max(candidates, key=lambda item: item[0])[1] if candidates else ""
