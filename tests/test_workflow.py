from copy import deepcopy

import pytest

from hm import workflow


def step(state, number, content="内容", **kw):
    state["版本"] += 1
    workflow.apply(state, "step", {"步骤": number, "内容": content, "待决定": "", **kw})


def test_author_confirms_current_viewpoint_and_outline():
    state = {"版本": 1}
    step(state, 1)
    step(state, 5, "我的观点", 跳过=True, 确认=True)
    step(state, 6, "我的提纲", 确认=True)
    assert workflow.ready(state["协作"])
    step(state, 7)
    step(state, 5, "改过的观点")
    assert not workflow.ready(state["协作"])
    step(state, 5, "我的观点")
    assert not workflow.ready(state["协作"])
    with pytest.raises(ValueError, match="确认观点和提纲"):
        step(state, 7)
    step(state, 5, "我的观点", 确认=True)
    assert not workflow.ready(state["协作"])
    step(state, 6, "我的提纲", 确认=True)
    assert workflow.ready(state["协作"])
    step(state, 7)
    assert len(state["协作"]["确认"]) == 4


def test_explicit_skip_does_not_bypass_confirmation():
    state = {"版本": 1}
    with pytest.raises(ValueError, match="跳步"):
        step(state, 3)
    with pytest.raises(ValueError, match="确认观点和提纲"):
        step(state, 7, 跳过=True)
    assert "协作" not in state
    step(state, 5, "作者观点", 跳过=True, 确认=True)
    step(state, 6, "提纲", 确认=True)
    step(state, 10, 跳过=True)
    assert state["协作"]["步骤"] == 10


def test_round_detour_preserves_return_and_prevents_jumps(monkeypatch):
    state = {"版本": 1}
    step(state, 1)
    step(state, 2)
    # 模拟独立研究模块，以单独验证步骤路由。
    monkeypatch.setattr(workflow.rounds, "apply", lambda research, data: None)
    workflow.apply(state, "round", {"动作": "计划"})
    workflow.apply(state, "round", {"动作": "开始"})
    workflow.apply(state, "round", {"动作": "交回"})
    step(state, 5, "观点", 确认=True)
    step(state, 6, "提纲", 确认=True)
    step(state, 7)
    workflow.apply(state, "round", {"动作": "加一轮"})
    assert state["协作"]["步骤"] == 4
    assert state["协作"]["已到"] == 7
    step(state, 7)
    with pytest.raises(ValueError, match="跳步"):
        step(state, 10)


def test_invalid_input_never_mutates_saved_flow():
    state = {"版本": 1}
    step(state, 1)
    before = deepcopy(state["协作"])
    with pytest.raises(ValueError):
        workflow.apply(state, "step", {"步骤": True, "内容": "a", "待决定": ""})
    assert state["协作"] == before
    damaged = deepcopy(before)
    damaged["确认"] = [{"步骤": 5, "版本": True, "内容": "a"}]
    with pytest.raises(ValueError):
        workflow.validate(damaged)


def test_research_actions_record_progress_and_refresh_pending():
    state = {"版本": 1}
    step(state, 1)
    with pytest.raises(ValueError, match="策划"):
        workflow.apply(state, "round", {"动作": "计划", "问题": ["问题？"]})
    step(state, 2)
    workflow.apply(state, "round", {"动作": "计划", "问题": ["问题？"]})
    assert state["协作"]["步骤"] == 3
    assert state["协作"]["待决定"] == "请确认研究范围"
    workflow.apply(state, "round", {"动作": "开始", "范围": ["R01"]})
    question = deepcopy(state["协作"]["研究"]["问题"][0])
    workflow.apply(state, "round", {"动作": "交回", "结果": [question], "停止": True})
    assert state["协作"]["步骤"] == 4
    assert "复查" in state["协作"]["待决定"]
    step(state, 5, "观点", 确认=True)


def test_explicit_skip_once_and_new_evidence_after_outline():
    state = {"版本": 1}
    step(state, 1)
    step(state, 2)
    workflow.apply(state, "round", {"动作": "计划", "问题": ["有反例吗？"]})
    step(state, 5, "判断", 确认=True, 跳过=True)
    step(state, 6, "提纲", 确认=True)
    step(state, 7, "正文")
    workflow.apply(state, "round", {"动作": "加一轮", "作者指令": "补查 R01", "范围": ["R01"]})
    question = dict(state["协作"]["研究"]["问题"][0], 回答="一个反例")
    workflow.apply(state, "round", {"动作": "交回", "结果": [question], "停止": True})
    assert "证据已更新" in state["协作"]["待决定"]
    with pytest.raises(ValueError, match="确认观点和提纲"):
        step(state, 7, "新正文")
    step(state, 5, "判断", 确认=True)
    step(state, 6, "提纲", 确认=True)
    step(state, 7, "新正文")
