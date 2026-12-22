"""本地研究预算；只记录作者或执行入口交回的结果，不发起检索。"""

from copy import deepcopy
from urllib.parse import parse_qsl, urlsplit


QUESTION_KEYS = ("编号", "问题", "回答", "证据", "反证", "待核")
EVIDENCE_KEYS = ("事实", "出处", "位置", "局限")
SECRET_KEYS = {"token", "key", "api_key", "apikey", "access_token", "auth", "password",
               "signature", "sig", "x-amz-signature", "x-amz-credential", "x-amz-security-token"}


def initial():
    return {"问题": [], "轮次": 0, "上限": 3, "状态": "未开始", "范围": []}


def _text(value, required=False):
    if not isinstance(value, str) or len(value) > 4000 or (required and not value.strip()):
        raise ValueError("文本无效或过长")
    return value.strip()


def _evidence(item):
    if not isinstance(item, dict) or set(item) != set(EVIDENCE_KEYS):
        raise ValueError("证据须包含事实、出处、位置和局限")
    result = {key: _text(item[key], True) for key in EVIDENCE_KEYS}
    try:
        url = urlsplit(result["出处"])
        keys = {k.lower() for k, _ in parse_qsl(url.query, keep_blank_values=True)}
        if (url.scheme != "https" or not url.hostname or url.username is not None
                or any(c.isspace() for c in result["出处"]) or keys & SECRET_KEYS
                or "=" in url.fragment):
            raise ValueError
        _ = url.port
    except ValueError:
        raise ValueError("出处须为不含凭证的 HTTPS 链接") from None
    return result


def _question(item):
    if not isinstance(item, dict) or set(item) != set(QUESTION_KEYS):
        raise ValueError("结果须包含完整的问题字段")
    result = {key: _text(item[key], key in ("编号", "问题")) for key in QUESTION_KEYS if key != "证据"}
    if not isinstance(item["证据"], list) or len(item["证据"]) > 30:
        raise ValueError("每题证据须为不超过 30 条的数组")
    result["证据"] = [_evidence(e) for e in item["证据"]]
    return result


def validate(research):
    if not isinstance(research, dict) or not {"问题", "轮次", "上限", "状态", "范围"} <= research.keys():
        raise ValueError("研究状态格式无效")
    count, limit = research["轮次"], research["上限"]
    if type(count) is not int or type(limit) is not int or count < 0 or limit < 3 or count > limit:
        raise ValueError("研究轮次无效")
    qs = research["问题"]
    if not isinstance(qs, list) or len(qs) > 3:
        raise ValueError("研究问题须为最多三题")
    for i, q in enumerate(qs, 1):
        if _question(q)["编号"] != f"R{i:02d}":
            raise ValueError("研究问题编号无效")
    status = research["状态"]
    scope = research["范围"]
    if status not in ("未开始", "已计划", "进行中", "待继续", "已停止", "已跳过"):
        raise ValueError("研究状态无效")
    if scope:
        _scope(research, research)
    elif scope != []:
        raise ValueError("研究范围无效")
    if ((status == "未开始" and (qs or count or scope)) or (status != "未开始" and not qs)
            or (status == "进行中" and (not scope or not count)) or (status != "进行中" and scope)):
        raise ValueError("研究状态与范围不一致")


def _scope(data, research):
    scope = data.get("范围")
    ids = {q["编号"] for q in research["问题"]}
    if (not isinstance(scope, list) or not scope or any(not isinstance(x, str) for x in scope)
            or len(scope) != len(set(scope)) or not set(scope) <= ids):
        raise ValueError("范围须为已计划问题的编号")
    return list(scope)


def apply(research, data):
    """原子更新状态；开始或加一轮时先计数，交回时合并已有证据。"""
    validate(research)
    if not isinstance(data, dict):
        raise ValueError("研究动作须为对象")
    work = deepcopy(research)
    action = data.get("动作")
    if action == "计划":
        if set(data) != {"动作", "问题"} or work["状态"] not in ("未开始", "已计划"):
            raise ValueError("开始研究后不能重置计划")
        questions = data["问题"]
        if not isinstance(questions, list) or not 1 <= len(questions) <= 3:
            raise ValueError("请提交一至三个问题")
        texts = [_text(q, True) for q in questions]
        if len(set(texts)) != len(texts):
            raise ValueError("问题不能重复")
        work["问题"] = [{"编号": f"R{i:02d}", "问题": q, "回答": "", "证据": [], "反证": "", "待核": ""} for i, q in enumerate(texts, 1)]
        work["状态"] = "已计划"
    elif action in ("开始", "加一轮"):
        allowed = {"动作", "范围"} | ({"作者指令"} if action == "加一轮" else set())
        if set(data) != allowed:
            raise ValueError("研究动作字段无效")
        scope = _scope(data, work)
        if action == "加一轮":
            _text(data["作者指令"], True)
            if work["状态"] not in ("已停止", "已跳过"):
                raise ValueError("停止后才能由作者指定补查")
            work["上限"] = max(work["上限"], work["轮次"] + 1)
            work["补查"] = True
        elif work["状态"] not in ("已计划", "待继续") or work["轮次"] >= work["上限"]:
            raise ValueError("研究已停止或额度已用完")
        work.pop("停止原因", None)
        work["范围"] = scope
        work["轮次"] += 1
        work["状态"] = "进行中"
    elif action == "跳过":
        if set(data) != {"动作"} or work["状态"] != "已计划":
            raise ValueError("只能跳过尚未执行的计划")
        work.update(状态="已跳过", 停止原因="作者指定跳过研究")
    elif action == "中止":
        if set(data) != {"动作"} or work["状态"] not in ("进行中", "待继续"):
            raise ValueError("没有可中止的研究轮次")
        work.pop("补查", None)
        work.update(范围=[], 状态="已停止", 停止原因="研究中止，已用轮次保留")
    elif action == "交回":
        if set(data) != {"动作", "结果", "停止"} or type(data["停止"]) is not bool or work["状态"] != "进行中":
            raise ValueError("没有待交回的研究轮次")
        results = data["结果"]
        if not isinstance(results, list) or len(results) != len(work["范围"]):
            raise ValueError("交回结果须覆盖本轮范围")
        results = [_question(q) for q in results]
        ids = [q["编号"] for q in results]
        if len(set(ids)) != len(ids) or set(ids) != set(work["范围"]):
            raise ValueError("交回结果与本轮范围不符")
        new = False
        by_id = {q["编号"]: q for q in work["问题"]}
        for item in results:
            old = by_id[item["编号"]]
            if item["问题"] != old["问题"]:
                raise ValueError("交回时不能更改问题")
            seen = {(e["事实"], e["出处"]) for e in old["证据"]}
            for evidence in item["证据"]:
                identity = (evidence["事实"], evidence["出处"])
                if identity not in seen:
                    old["证据"].append(evidence)
                    seen.add(identity)
                    new = True
            if len(old["证据"]) > 30:
                raise ValueError("每题证据不能超过 30 条")
            for field in ("回答", "反证", "待核"):
                if item[field]:
                    old[field] = item[field]
        work["范围"] = []
        extra = work.pop("补查", False)
        if extra:
            reason = "指定补查已完成"
        elif work["轮次"] > 1 and not new:
            reason = "本轮没有新增证据"
        elif work["轮次"] >= work["上限"]:
            reason = "已用完研究轮次"
        elif data["停止"]:
            reason = "已交回，等待作者判断"
        else:
            reason = ""
        work.update(状态="已停止" if reason else "待继续", 停止原因=reason)
    else:
        raise ValueError("未知研究动作")
    validate(work)
    research.clear()
    research.update(work)
