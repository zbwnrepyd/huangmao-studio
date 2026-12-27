"""十步创作的本地进度，不执行创作或检索。"""

from copy import deepcopy

from . import rounds

STEPS = (
    ("选题 · 追哪条？", "开工，先聊我的想法"),
    ("策划 · 谁会点开？", "给我标题和封面方向"),
    ("计划 · 哪些必须查？", "只列这篇必查的问题"),
    ("研究 · 查实了什么？", "按计划查，先给事实"),
    ("观点 · 我的判断成立吗？", "我说完了，现在反驳我"),
    ("提纲 · 怎么讲？", "按我的观点写提纲级初稿"),
    ("成文 · 怎么表达？", "照这版提纲写全文"),
    ("视觉 · 图帮读者看懂什么？", "按确认的方向出图"),
    ("核稿 · 哪儿不符合要求？", "核稿，别改我的文字"),
    ("交付 · 用哪一版？", "用我手改的版本整理交付"),
)


def initial():
    return {"步骤": 1, "成果": {}, "待决定": "", "确认": [],
            "研究": rounds.initial(), "已到": 1, "成果版本": {}}


def validate(flow):
    if not isinstance(flow, dict):
        raise ValueError("创作进度格式异常")
    step = flow.get("步骤")
    reached = flow.get("已到", step)
    results = flow.get("成果")
    confirms = flow.get("确认")
    if (type(step) is not int or not 1 <= step <= 10
            or type(reached) is not int or not 1 <= reached <= 10
            or not isinstance(results, dict)
            or any(k not in {str(i) for i in range(1, 11)} or not isinstance(v, str)
                   for k, v in results.items())
            or not isinstance(flow.get("待决定"), str)
            or not isinstance(confirms, list)):
        raise ValueError("创作进度格式异常")
    if type(flow.get("证据更新版本", 0)) is not int:
        raise ValueError("证据更新版本异常")
    versions = flow.get("成果版本", {})
    if (not isinstance(versions, dict) or any(
            k not in results or type(v) is not int or v < 1 for k, v in versions.items())):
        raise ValueError("成果版本格式异常")
    for entry in confirms:
        if (not isinstance(entry, dict) or type(entry.get("步骤")) is not int
                or not 1 <= entry["步骤"] <= 10
                or type(entry.get("版本")) is not int or entry["版本"] < 1
                or not isinstance(entry.get("内容"), str) or not entry["内容"].strip()):
            raise ValueError("确认记录格式异常")
    rounds.validate(flow.get("研究"))


def ready(flow):
    validate(flow)
    if flow["研究"]["状态"] in ("进行中", "待继续"):
        return False
    # 旧稿缺少选题版本时无法判断确认是否晚于换题，须显式重存。
    if "1" in flow["成果"] and "1" not in flow.get("成果版本", {}):
        return False
    for step in (5, 6):
        content = flow["成果"].get(str(step), "")
        latest = next((item for item in reversed(flow["确认"]) if item["步骤"] == step), None)
        changed = max(flow.get("成果版本", {}).get(str(step), 0), flow.get("证据更新版本", 0),
                      flow.get("成果版本", {}).get("1", 0))
        if not content.strip() or not latest or latest["内容"] != content or latest["版本"] < changed:
            return False
    outline = next(item for item in reversed(flow["确认"]) if item["步骤"] == 6)
    viewpoint = next(item for item in reversed(flow["确认"]) if item["步骤"] == 5)
    return outline["版本"] >= max(viewpoint["版本"], flow.get("成果版本", {}).get("5", 0))


def apply(state, action, data):
    if not isinstance(state, dict) or type(state.get("版本")) is not int or state["版本"] < 1:
        raise ValueError("版本无效")
    flow = deepcopy(state.get("协作", initial()))
    validate(flow)
    if action == "round":
        if isinstance(data, dict) and data.get("动作") == "计划" and flow.get("已到", flow["步骤"]) < 2:
            raise ValueError("请先完成策划，再建立研究计划")
        if isinstance(data, dict) and data.get("动作") == "跳过":
            raise ValueError("请在 step 中指定跳转目标")
        before = deepcopy(flow["研究"]["问题"])
        rounds.apply(flow["研究"], data)
        if data["动作"] == "计划":
            flow["步骤"] = 3
            flow["已到"] = max(flow.get("已到", 1), 3)
            flow["待决定"] = "请确认研究范围"
        elif data["动作"] in ("开始", "交回", "加一轮", "中止"):
            flow["步骤"] = 4
            flow["已到"] = max(flow.get("已到", 1), 4)
            if data["动作"] in ("交回", "中止"):
                flow["待决定"] = "请复查研究结果并决定下一步"
                if "5" in flow["成果"] and before != flow["研究"]["问题"]:
                    flow["证据更新版本"] = state["版本"]
                    flow["待决定"] = "证据已更新，请复查原观点和提纲"
            else:
                flow["待决定"] = "等待研究结果"
    elif action == "step":
        if flow["研究"]["状态"] == "进行中":
            raise ValueError("本轮已计数，请先交回结果或中止研究")
        required = {"步骤", "内容", "待决定"}
        if (not isinstance(data, dict) or not required <= data.keys()
                or data.keys() - required - {"确认", "跳过"}
                or type(data["步骤"]) is not int or not 1 <= data["步骤"] <= 10
                or not isinstance(data["内容"], str) or not isinstance(data["待决定"], str)
                or any(type(data.get(k, False)) is not bool for k in ("确认", "跳过"))):
            raise ValueError("步骤数据格式异常")
        step = data["步骤"]
        reached = flow.get("已到", flow["步骤"])
        if not data.get("跳过", False) and (step > reached + 1 or
                (step > 1 and not flow["成果"] and reached == 1)):
            raise ValueError("请按顺序推进，跳步须由作者明确指定")
        if step >= 5 and flow["研究"]["状态"] == "待继续":
            raise ValueError("须先结束研究或中止补查")
        if step >= 4 and flow["研究"]["状态"] == "已计划":
            if not data.get("跳过"):
                raise ValueError("请先按计划研究，或由作者明确跳过")
            rounds.apply(flow["研究"], {"动作": "跳过"})
        if step == 10 and any(flag["阻止交付"] for flag in state.get("复核提示", [])):
            raise ValueError("存在阻止交付的复核提示，请先处理")
        if step >= 7 and not ready(flow):
            raise ValueError("请先确认观点和提纲")
        if data.get("确认", False) and not data["内容"].strip():
            raise ValueError("确认内容不能为空")
        if step == 4 and "5" in flow["成果"] and flow["成果"].get("4") != data["内容"]:
            flow["证据更新版本"] = state["版本"]
        flow["步骤"] = step
        flow["已到"] = max(reached, step)
        if (step == 7 or str(step) not in flow.get("成果版本", {})
                or flow["成果"].get(str(step)) != data["内容"]):
            flow.setdefault("成果版本", {})[str(step)] = state["版本"]
        flow["成果"][str(step)] = data["内容"]
        flow["待决定"] = data["待决定"]
        if data.get("确认", False):
            flow["确认"].append({"步骤": step, "版本": state["版本"], "内容": data["内容"]})
    else:
        raise ValueError("未知创作动作")
    state["协作"] = flow
