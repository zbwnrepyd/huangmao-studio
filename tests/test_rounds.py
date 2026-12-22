from copy import deepcopy

import pytest

from hm import rounds


def result(question, evidence=(), **changes):
    return {**deepcopy(question), "证据": list(evidence), **changes}


def evidence(fact="事实", url="https://example.org/a"):
    return {"事实": fact, "出处": url, "位置": "第 1 页", "局限": "样本有限"}


def plan():
    r = rounds.initial()
    rounds.apply(r, {"动作": "计划", "问题": ["问题一", "问题二"]})
    return r


def start(r, scope=("R01",)):
    rounds.apply(r, {"动作": "开始", "范围": list(scope)})


def deliver(r, items, stop=False):
    rounds.apply(r, {"动作": "交回", "结果": items, "停止": stop})


def test_budget_and_duplicate_evidence_stop():
    r = plan()
    start(r)
    assert r["轮次"] == 1
    deliver(r, [result(r["问题"][0], [evidence()], 回答="已有答案")])
    start(r)
    deliver(r, [result(r["问题"][0], [evidence()], 回答="")])
    assert r["状态"] == "已停止"
    assert r["问题"][0]["回答"] == "已有答案"
    assert len(r["问题"][0]["证据"]) == 1
    with pytest.raises(ValueError):
        start(r)
    with pytest.raises(ValueError):
        rounds.apply(r, {"动作": "计划", "问题": ["改名"]})


def test_supplement_is_one_explicit_round_and_preserves_evidence():
    r = plan()
    start(r)
    deliver(r, [result(r["问题"][0], [evidence()], 回答="旧答案")], True)
    rounds.apply(r, {"动作": "加一轮", "范围": ["R01"], "作者指令": "补查原始数据"})
    assert r["轮次"] == 2
    deliver(r, [result(r["问题"][0], [evidence("新事实")], 回答="新答案")])
    assert r["状态"] == "已停止"
    assert len(r["问题"][0]["证据"]) == 2
    with pytest.raises(ValueError):
        start(r)


def test_reject_wrong_scope_and_credential_without_mutation():
    r = plan()
    start(r)
    before = deepcopy(r)
    with pytest.raises(ValueError):
        deliver(r, [result(r["问题"][1])])
    assert r == before
    with pytest.raises(ValueError):
        deliver(r, [result(r["问题"][0], [evidence(url="https://user:pass@example.org/")])])
    assert r == before
    with pytest.raises(ValueError):
        deliver(r, [result(r["问题"][0], [evidence(url="https://example.org/?access_token=secret")])])
    assert r == before


def test_three_round_cap_and_explicit_extra():
    r = plan()
    for n in range(3):
        start(r)
        deliver(r, [result(r["问题"][0], [evidence(str(n))])])
    assert (r["轮次"], r["上限"], r["状态"]) == (3, 3, "已停止")
    rounds.apply(r, {"动作": "加一轮", "范围": ["R02"], "作者指令": "补查第二题"})
    assert (r["轮次"], r["上限"]) == (4, 4)
    deliver(r, [result(r["问题"][1])])
    assert r["状态"] == "已停止"


def test_invalid_state():
    with pytest.raises(ValueError):
        rounds.validate({"问题": [], "轮次": -1, "上限": 3, "状态": "未开始", "范围": []})
