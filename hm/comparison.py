"""在原始公开标题、摘要中找两个不同对象之间的比较。无需模型调用。"""
import re
import unicodedata

# 通用英文专名、带版本的名称、中文品牌和带“模型/产品”前缀的新名字。
# 这里不按信源、热度、类别或绝对分数决定是否入选。
_NAME = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"(?P<known>(?i:claude(?: (?:code|opus|sonnet|haiku))?|chatgpt|gpt|gemini|deepseek|qwen|llama|"
    r"openai|anthropic|google|microsoft|mistral|grok|cursor|codex|copilot|perplexity|"
    r"amazon(?: ergo)?|opus|sonnet|haiku|kimi|gpt-?oss|o[134]))"
    r"|(?P<typed>(?:Model|Product|Vendor) [A-Z0-9])|[A-Z][A-Za-z0-9]*(?:[.-][A-Za-z0-9]+)*|[a-z]+[A-Z][a-zA-Z0-9]*"
    r")(?:[ -]?[vV]?\d+(?:\.\d+)*[a-zA-Z]?)?(?:[- ](?:Pro|Flash|Plus|Max|Mini|Turbo|Ultra))?(?![a-zA-Z0-9])"
    r"|(?P<cn>通义千问|千问|豆包|文心一言|腾讯混元|混元|智谱|可灵|即梦|秘塔|元宝|"
    r"阿里云|百度|腾讯|阿里巴巴|字节跳动|微软|谷歌|华为|苹果|小米|英伟达|亚马逊|科大讯飞|讯飞星火|"
    r"(?:产品|模型|厂商|工具)\s*[甲乙丙丁A-Z]|[「《“][^「《”」》\n]{1,24}[」》”])"
)
_SKIP = set('''ai api llm llms gpu cpu ml nlp usd cny us uk we i it the a an in on of is its for new
this how which why what after before schools according meanwhile final attach from price pricing cost performance model models company
score scores test results benchmark benchmarks time speed accuracy compared comparison compare
researchers study more less higher lower better best vs versus than with both and or to at as
swebench mmlu gpqa metr arena pass average leaderboard tokens input output data release update'''.split())
_CONTEXT = re.compile(
    r"模型|产品|工具|软件|助手|平台|厂商|性能|编程|推理|性价比|价格|评测|跑分|手机|显卡|"
    r"\b(?:ai|llms?|models?|vendors?|products?|software|apps?|phones?|tools?|coding|"
    r"assistants?|agents?|tokens?|benchmark|performance|pricing|latency|api)\b", re.I)
_BRANDS = set("apple meta samsung nvidia amd intel windsurf cline notion slack figma canva "
              "adobe perplexity llama xiaomi huawei tencent alibaba xai mistral vercel "
              "dify groq openrouter mistral sonnet suno midjourney runway veo sora".split())
_STRONG = re.compile(
    r"\b(?:vs\.?|versus|outperform\w*|beat(?:s|en)?|surpass\w*|outscor\w*|"
    r"trail(?:s|ed)?|overtook|overtakes?|lags? behind|ahead of|on par with|"
    r"(?:better|worse|faster|slower|cheaper|costlier|higher|lower|less|more|stronger|"
    r"more accurate|more expensive|less expensive) than|prefer(?:red)? .*? over)\b"
    r"|相比|优于|胜过|不如|不及|逊于|领先于?|落后于?|超越|反超|击败|碾压|力压|险胜|完胜|"
    r"击溃|战胜|对阵|打平|持平|追平|平手|媲美|相当于|打败|对比|横评|对决|赶超|遥遥领先|超过|高于|低于", re.I)
_METRIC = re.compile(
    r"性价比|优劣|差距|胜负|更(?:好|强|快|慢|优|稳|省|便宜|贵|适合|划算|准|低|高)|"
    r"便宜|贵了|快了|慢了|强在|弱在|各有优|各有千秋|准确率|成功率|成本|价格|得分|排名|延迟|"
    r"\b(?:comparison|head.to.head|benchmark results|price|pricing|costs?|accuracy|"
    r"latency|faster|slower|cheaper|better|worse|trade.offs?|wins?|scores?|rankings?)\b", re.I)
_PAIR = re.compile(r"和|与|及|、|比|相比|对标|分别|\b(?:compare[ds]?|comparing|between|against|and|respectively)\b", re.I)
_VALUE = re.compile(r"[$¥]\s*\d+(?:\.\d+)?|\d+(?:\.\d+)?\s*(?:%|分|元|秒|ms\b|tokens/s|美元|points?\b)",re.I)
_NEG = re.compile(r"没有(?:直接)?比较|未(?:作|做|进行)?对比|没有对比|不做比较|\b(?:no comparison|not compar(?:e|ing)|did not compare)\b",re.I)


def _objects(text):
    for m in _NAME.finditer(text):
        name = re.sub(r"[\s-]", "", m[0]).casefold()
        if name in _SKIP or len(name) < 2 or name.endswith("bench") or re.fullmatch(r"(?:mmlu|gpqa|api|ai|q[1-4]|llm)\d*", name):
            continue
        yield m, name


def _compares(text):
    if _NEG.search(text):
        return False
    # "better ways to use A and B" 比的是方法，不能据此认定 A 与 B 有高下。
    text = re.sub(r"\b(?:better|faster|cheaper) (?:ways?|methods?|tips?) (?:of|to|for)\b|更好地(?:使用|利用)", " ", text, flags=re.I)
    # VS Code 是产品名，数量、时间及发布预告中的 than/ahead of 不代表两款产品有高下。
    text = re.sub(r"\bVS Code\b", "VSCode", text)
    # 同一模型按官方和参考判分器算出的两个通过率，不是两个模型的成绩。
    text = re.sub(r"\b(?:true|reference) Oracle (accuracy|pass rate)\b", r"reference \1", text, flags=re.I)
    text = re.sub(r"\b(?:more|less|higher|lower) than (?=(?:[$\d]|one\b|two\b|three\b|ever\b))"
                  r"|\bahead of (?=[^.]{0,40}\b(?:release|launch|rollout)\b)", " ", text, flags=re.I)
    names = list(_objects(text))
    for i, (a, left) in enumerate(names):
        for b, right in names[i+1:i+4]:
            if left == right or b.start() - a.end() > 105:
                continue
            # 两个任意大写词不足以证明是产品。例如体育对阵。
            if not (a.lastgroup or b.lastgroup or left in _BRANDS or right in _BRANDS
                    or _CONTEXT.search(text) or re.search(r"\d|[a-z][A-Z]", a[0]+ " "+b[0])):
                continue
            bridge = text[a.end():b.start()]
            nearby = text[max(0, a.start()-22):b.end()+52]
            if re.search(r"(?:合作|携手|联合发布|partner(?:ed|s)? with|team up)", nearby, re.I) and not _STRONG.search(bridge):
                continue
            if re.search(r"\bcomes (?:in )?first,? followed by\b", bridge, re.I):
                return True
            if re.fullmatch(r"\s+and\s+", bridge, re.I) and re.search(
                    r"\b\d+ and \d+ (?:out )?of \d+ (?:answers?|tasks?|runs?|cases?|tests?|trials?)\b",
                    text[b.end():b.end()+100], re.I):
                return True
            if _STRONG.search(bridge):
                return True
            if re.search(r"比|相较于?", bridge) and re.search(
                r"快|慢|贵|便宜|强|高|低|好|差|多|少|省|稳定|准|优|逊|划算|适合|流畅", text[b.end():b.end()+24]
            ):
                return True
            if _PAIR.search(bridge) and (
                re.search(r"对比|比较|横评|\bcompar(?:e[ds]?|ing|ison)\b", nearby, re.I)
                or (_METRIC.search(nearby) and re.search(
                    r"更|优劣|差距|胜负|贵了|便宜|快了|慢了|分别|各有|\b(?:better|wins?|faster|cheaper|worse|slower|trade.offs?|respectively)\b", nearby, re.I))
            ):
                return True
            # 并列成绩、同单位报价。每个数字都需要紧跟各自对象。
            x = _VALUE.search(bridge[:30])
            y = _VALUE.search(text[b.end():b.end()+30])
            if x and y and re.sub(r"[\s\d.]", "", x[0]) == re.sub(r"[\s\d.]", "", y[0]):
                return True
    return False


def comparable(row):
    for field in ("标题", "摘要"):
        raw = unicodedata.normalize("NFKC", str(row.get(field) or ""))
        raw = re.split(r"(?:^|\s)More from Tom.s Guide\b", raw, maxsplit=1, flags=re.I)[0]
        for sentence in re.split(r"[。！？!?;；\n]|(?<!\bvs)\.\s+", raw, flags=re.I):
            if _compares(sentence):
                return True
    return False

_METHOD = re.compile(
    r"对照|同一|相同|基于|测试|评测|样本|采用|任务|工作流|实验|测量|限制|条件|局限|不代表|"
    r"\b(?:test\w*|using|tasks?|measured|evaluat\w*|ran|trials?|benchmarks?|"
    r"under|conditions?|limitations?|results?|caveats?|samples?|however)\b", re.I)
_OUTCOME = re.compile(r"得分|领先|优于|落后|快了|更快|更便宜|超过|低于|高于|胜出|打平|%|美元|元/|更适合|不如")


def focus(lines, title):
    """先留比较原句，再留相邻的测试条件、结果和限制，避免导语挤走关键证据。"""
    anchors = [i for i, line in enumerate(lines) if comparable({"摘要": line})]
    if not anchors:
        if not comparable({"标题": title}):
            return lines
        # 只有标题点名双方，摘要里只选可用方法和结果。
        return [line for line in lines if _METHOD.search(line) or _VALUE.search(line)
                or _OUTCOME.search(line) or _STRONG.search(line)][:6]
    adjacent = {i + d for i in anchors for d in (-2, -1, 1, 2)}
    return [lines[i] for i in anchors] + [
        line for i, line in enumerate(lines) if i in adjacent and i not in anchors
        and (_METHOD.search(line) or _VALUE.search(line) or _OUTCOME.search(line))
    ]


def native(title, raw):
    """中文源直接摘原句，不用模型改写，也不借用其他文章补足缺项。"""
    parts = [x.strip() for x in re.split(r"(?<=[。！？])|\n", raw) if x.strip()]
    selected = focus(parts, title)
    basis = [x for x in selected if comparable({"摘要": x})]
    result = next((x for x in basis if not re.search(r"谁|哪个|哪款|[?？]", x) and (
        _OUTCOME.search(x) or _STRONG.search(x) and not re.search(r"对比|横评|vs", x, re.I))), None)
    if not result:
        result = next((x for x in selected if _OUTCOME.search(x) and not re.search(r"谁|哪个|哪款|[?？]", x)), None)
    method = next((x for x in selected if x != result and _METHOD.search(x)), None)
    context = next((x for x in basis if x not in (method, result)), title)
    if not comparable({"标题": context}) and result and not (_CONTEXT.search(context) or _METHOD.search(context)):
        context = next((x for x in selected if x not in (result, method) and _METHOD.search(x)), "原文未单独交代")
    if context == result:
        context = "原文未单独交代"
    def fit(text, n):
        return text if text and len(text) <= n and "…" not in text else "原文片段未说明"
    if result and len(result) > 125:
        return ""
    content = (f"【背景】{fit(context, 55)} 【过程】{fit(method, 65)} "
               f"【结果】{fit(result, 125)}")
    return content if content.endswith(("。", "！", "？", ".")) else content + "。"
