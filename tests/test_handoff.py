import json

import pytest

from hm import handoff


def page(*items, **extra):
    return {"数据来源": "飞书", "晚上聊": list(items), **extra}


def note(key, text="白天的问题？"):
    return {"情报编号": key, "标题": "线索", "我的想法": text}


def state(key="I-1", **values):
    return {"本地编号": "L-1", "情报编号": key, "阶段": "方案", "作者原问": "原问题", "已确认": "旧决定", "待定": "证据", **values}


def test_recommend_and_snapshot():
    out = handoff.handoff(page(note("I-1"), note("I-2")), [])
    assert out["类型"] == "推荐线索"
    assert out["新稿可用的飞书想法快照"] == {"情报编号": "I-1", "我的想法": "白天的问题？"}


def test_named_and_local_precedence():
    states = [state(), state("I-2", 本地编号="L-2")]
    assert handoff.handoff(page(note("I-3")), states)["类型"] == "请选择作品"
    assert handoff.handoff(page(note("I-3")), states, named="I-3")["类型"] == "推荐线索"
    assert handoff.handoff(page(note("I-3")), states, named="L-1")["作品"]["本地编号"] == "L-1"
    assert handoff.handoff(page(note("I-3")), [states[0]])["类型"] == "续稿"
    assert handoff.handoff(page(note("I-3")), states[:1], named="原问题")["类型"] == "续稿"


def test_original_words_and_identity():
    s = state(飞书想法快照={"情报编号": "I-1", "我的想法": "旧假设？"})
    out = handoff.handoff(page(note("I-1", "新问题？")), [s])
    assert out["想法核对"]["原想法"] == "旧假设？"
    assert out["想法核对"]["当前想法"] == "新问题？"
    assert out["当前进度"]["已确认"] == "旧决定"
    assert handoff.handoff(page(note("I-1", "旧假设？")), [s])["想法核对"]["状态"] == "未变化"
    s["飞书想法快照"]["情报编号"] = "I-2"
    assert handoff.handoff(page(note("I-1")), [s])["想法核对"]["状态"] == "无可比快照"


def test_pagination_and_duplicate():
    s = state("I-6", 飞书想法快照={"情报编号": "I-6", "我的想法": "旧"})
    first = page(note("I-1"), 下一页="today --offset 5", 其余标记数=1)
    assert "未读取" in handoff.handoff(first, [s])["想法核对"]["提示"]
    assert handoff.handoff([first, page(note("I-6", "新"))], [s])["想法核对"]["状态"] == "有变化"
    with pytest.raises(ValueError):
        handoff.handoff([first, page(note("I-1"))], [])


def test_private_offline_and_local_source():
    private = {"情报编号": "I-1", "标题": handoff.PRIVATE_TITLE, "我的想法": "不应输出"}
    assert "不应输出" not in json.dumps(handoff.handoff(page(private), [state()]), ensure_ascii=False)
    s = state(飞书想法快照={"情报编号": "I-1", "我的想法": "保密：旧内容"})
    assert handoff.handoff(page(note("I-1")), [s])["想法核对"]["状态"] == "保密"
    assert handoff.handoff(None, [s], online=False)["想法核对"]["状态"] == "未获取"
    assert handoff.handoff({"数据来源": "本地", "晚上聊": [note("I-1")]}, [s])["想法核对"]["状态"] == "未获取"


def test_failure_degrades_to_local(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(handoff, "local_states", lambda: [state()])
    assert handoff.main(["--input", str(tmp_path / "missing.json")]) == 1
    out = capsys.readouterr()
    assert json.loads(out.out)["想法核对"]["状态"] == "未获取"
    assert "文件无法读取" in out.err


def test_private_item_is_never_recommended_or_named_in_multiple_drafts():
    snapshot = page(note("I-1", "保密：请勿展示"), note("I-2"))
    assert handoff.handoff(snapshot, [])["线索"]["情报编号"] == "I-2"
    assert handoff.handoff(snapshot, [], named="I-1")["类型"] == "保密"
    states = [state(标题="私下的选题"), state("I-2", 本地编号="L-2")]
    out = handoff.handoff(snapshot, states)
    assert out["作品"][0]["标题"] == handoff.PRIVATE_TITLE
    hidden = handoff.handoff(snapshot, states, named="L-1")
    assert "当前进度" not in hidden and "私下的选题" not in str(hidden)
