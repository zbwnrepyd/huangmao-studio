"""核对稿件中的事实依据，供人工审稿。"""

import json
import re

from .intake import canonical
from .store import QUESTIONS

FIELDS = ("标题", "备选标题", *QUESTIONS, "正文")
FACT_FIELDS = {"结论", "情报编号", "原文摘录"}
PUBLIC_TEXT = ("标题", "摘要", "评测", "发布时间")
SCORE_TEXT = ("评测", "版本", "模型", "公司", "测试方", "条件", "指标", "日期")
URL = re.compile(r"https?://[^\s<>\])，。；]+")
NUMBER = re.compile(
    r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][+-]?\d+)?(?:\s*[%％]|个百分点|万|亿)?"
)
ENTITY = re.compile(
    r"(?<![A-Za-z0-9])(?:GPT|Claude|Gemini|Llama|Qwen|DeepSeek|Grok|"
    r"Mistral|Mixtral|Phi|Command R|Nova|ERNIE|GLM|Kimi|MiniMax|"
    r"OpenAI o[1-9]|o[1-9])(?:[- ]?(?:\d[\w.\-]*|R\d[\w.\-]*|V\d[\w.\-]*|"
    r"Sonnet|Opus|Haiku|Pro|Flash|Ultra|Mini|Max|Coder|Instruct|Thinking|"
    r"Preview|Turbo|Lite))*(?![A-Za-z0-9])",
    re.I | re.ASCII,
)
OTHER_ENTITY = re.compile(
    r"(?<![A-Za-z0-9])[A-Z][A-Za-z]+(?:[- ]?v?\d+(?:\.\d+)*"
    r"(?:-[A-Za-z0-9]+)*)(?![A-Za-z0-9])"
)


def _plain(value):
    return " ".join(str(value or "").split())


def _links(text):
    result = set()
    for link in URL.findall(text or ""):
        try:
            result.add(canonical(link))
        except ValueError:
            continue
    return result


def _texts(row):
    texts = [_plain(row.get(field)) for field in PUBLIC_TEXT]
    score = row.get("跑分记录")
    if isinstance(score, dict):
        texts.extend(_plain(score.get(field)) for field in SCORE_TEXT)
        if score.get("得分") is not None:
            texts.append(_plain(f"{score['得分']}{score.get('单位') or ''}"))
        if score.get("排名") is not None:
            texts.append(f"第{score['排名']}名")
    return texts


def pack(copy, sources):
    """把可选的 facts 数组校验后转为可存入作品库的 JSON。"""
    if "facts" not in copy:
        return ""
    facts = copy["facts"]
    if not isinstance(facts, list):
        raise ValueError("facts 须为数组")
    by_id = {row["编号"]: row for row in sources}
    links = _links(copy.get("出处"))
    contents = [_plain(copy.get(field)) for field in FIELDS]
    packed = []
    for index, fact in enumerate(facts, 1):
        prefix = f"第 {index} 条事实依据"
        if (
            not isinstance(fact, dict)
            or set(fact) != FACT_FIELDS
            or any(
                not isinstance(value, str) or not value.strip()
                for value in fact.values()
            )
        ):
            raise ValueError(f"{prefix}须包含非空的结论、情报编号和原文摘录")
        conclusion = _plain(fact["结论"])
        identifier = fact["情报编号"].strip()
        excerpt = _plain(fact["原文摘录"])
        row = by_id.get(identifier)
        if row is None:
            raise ValueError(f"{prefix}的情报编号不属于本选题")
        if not links & _links(row.get("原始链接")):
            raise ValueError(f"{prefix}对应的原始链接须列入出处")
        if not any(conclusion in content for content in contents):
            raise ValueError(f"{prefix}的结论须出现在稿件中")
        if not any(excerpt in text for text in _texts(row)):
            raise ValueError(f"{prefix}的原文摘录须逐字对应情报内容")
        packed.append({"结论": conclusion, "情报编号": identifier, "原文摘录": excerpt})
    return json.dumps(packed, ensure_ascii=False, separators=(",", ":"))


def _tokens(pattern, value):
    return dict.fromkeys(match.group().strip() for match in pattern.finditer(value))


def _entities(value):
    known = _tokens(ENTITY, value)
    for token in _tokens(OTHER_ENTITY, value):
        if not any(token.casefold() in name.casefold() for name in known.copy()):
            known[token] = None
    return known


def _key(token):
    return re.sub(r"\s+", "", token.casefold().replace("％", "%").replace(",", ""))


def _unsupported(tokens, value, references, extract):
    supported = set()
    for fact in references:
        if fact["结论"] in value:
            cited = {_key(token) for token in extract(fact["原文摘录"])}
            supported.update(cited & {_key(token) for token in extract(fact["结论"])})
    return [token for token in tokens if _key(token) not in supported]


def _inline(value):
    return re.sub(r"([\\`*_\[\]<>|])", r"\\\1", value)


def check(work, sources):
    """输出证据对照和待人工核查的数字、模型名称。"""
    lines = ["## 事实依据核稿", ""]
    references = []
    stored = work.get("事实依据")
    if stored:
        try:
            facts = json.loads(stored)
            references = json.loads(pack({**work, "facts": facts}, sources))
        except (TypeError, ValueError) as error:
            lines.append(f"- 事实依据校验失败。{_inline(str(error))}")
    if references:
        for fact in references:
            lines.append(
                f"- {_inline(fact['结论'])}（{_inline(fact['情报编号'])}）"
                f"｜摘录「{_inline(fact['原文摘录'])}」"
            )
    else:
        lines.append("- 未登记可核验的结构化事实依据。")
    lines.extend(["", "### 人工核稿提示", ""])
    warnings = []
    for field in FIELDS:
        value = _plain(URL.sub("", str(work.get(field) or "")))
        without_entities = value
        entities = _entities(value)
        for entity in sorted(entities, key=len, reverse=True):
            without_entities = without_entities.replace(entity, "")
        numbers = _unsupported(
            _tokens(NUMBER, without_entities),
            value,
            references,
            lambda text: _tokens(NUMBER, text),
        )
        names = _unsupported(entities, value, references, _entities)
        for label, tokens in (("数字", numbers), ("英文模型名称", names)):
            if tokens:
                warnings.append(
                    f"- {field}的{label}缺少对应摘录。{_inline('、'.join(tokens))}"
                )
    lines.extend(warnings or ["- 未发现缺少对应摘录的数字或英文模型名称。"])
    lines.append("- 请对照原始链接核实结论、指标口径和比较条件。")
    return "\n".join(lines)
