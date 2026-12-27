import pytest

from hm import pitch
from hm.store import Store


def payload(**changes):
    return {"栏目": "AI选型指导", "情报编号": "I-1", "题目": "定题", "单一主线": "比较成本",
            "行文大纲": "先范围后比较", "判断": "限制条件影响选择", "主编定题": True} | changes


def database(**changes):
    db = Store()
    db.put("情报库", "I-1", **({"标题": "公开", "采集方式": "自动", "状态": "待处理"} | changes))
    db.save()
    return db


def test_direct_create_and_retry_preserves_schedule():
    db = database()
    key = pitch.apply(db, "single", payload())
    t = db.require("选题库", key)
    assert t["情报编号"] == "I-1" and t["状态"] == "选题会"
    assert db.require("选题素材", t["素材编号"])["选题编号"] == key
    db.save()
    db.put("选题库", key, 排期="2027-01-03 10:30", 载体平台="公众号")
    db.save()
    assert pitch.apply(db, "single", payload()) == key
    assert not db.changes
    assert db.require("选题库", key)["排期"] == "2027-01-03 10:30"
    with pytest.raises(ValueError):
        pitch.apply(db, "single", payload(题目="不同题目"))
    assert not db.changes
    db.put("选题库", key, 状态="已选")
    db.save()
    with pytest.raises(ValueError):
        pitch.apply(db, "single", payload())
    assert not db.changes


@pytest.mark.parametrize("change", [{"_blank": True}, {"采集方式": ""}, {"筛选反馈": "不相关"},
                                     {"标题": "保密资料"}, {"中文标题": "私密资料"}, {"我的想法": "未经授权"}])
def test_invalid_intel_does_not_write(change):
    db = database()
    db.data["情报库"]["I-1"].update(change)
    with pytest.raises(ValueError):
        pitch.apply(db, "single", payload())
    assert not db.changes


def test_related_topic_requires_explicit_selection_and_checks_sources():
    db = database()
    db.put("选题库", "other", 题目="旧题", 情报编号="I-1", 状态="待处理")
    db.save()
    with pytest.raises(ValueError, match="选题编号"):
        pitch.apply(db, "single", payload())
    assert not db.changes
    existing = payload()
    existing.pop("情报编号")
    existing["选题编号"] = "other"
    db.put("情报库", "I-1", 备注="保密")
    db.save()
    with pytest.raises(ValueError, match="保密"):
        pitch.apply(db, "single", existing)
    assert not db.changes
    db.put("情报库", "I-1", 备注="公开")
    db.save()
    assert pitch.apply(db, "single", existing) == "other"


def test_exactly_one_identifier_and_missing_source():
    db = database()
    for data in (payload(选题编号="t"), {k: v for k, v in payload().items() if k != "情报编号"},
                 payload(情报编号=" I-1"), payload(情报编号="I-1,I-2"), payload(情报编号="missing")):
        with pytest.raises(ValueError):
            pitch.apply(db, "single", data)
        assert not db.changes
    db.put("选题库", "t", 状态="待处理", 题目="旧题", 情报编号="missing")
    db.save()
    data = payload(选题编号="t")
    data.pop("情报编号")
    with pytest.raises(ValueError):
        pitch.apply(db, "single", data)
    assert not db.changes


def test_additional_association_blocks_retry():
    db = database()
    key = pitch.apply(db, "single", payload())
    db.save()
    db.put("选题库", "other", 题目="另一题", 情报编号="I-1", 状态="待处理")
    db.save()
    with pytest.raises(ValueError, match="选题编号"):
        pitch.apply(db, "single", payload())
    assert not db.changes
    assert db.require("选题库", key)["状态"] == "选题会"


def test_missing_confirmation_does_not_write():
    db = database()
    with pytest.raises(ValueError):
        pitch.apply(db, "single", payload(主编定题=False))
    assert not db.changes


def test_direct_registration_retries_through_desktop_adapter(monkeypatch):
    import io
    import json
    from hm import layout, register
    from tests.test_workspace import API
    api = API()
    api.write(layout.NAMES["情报库"], [{"编号": "I-1", "标题": "测试", "采集方式": "自动",
                                      "晚上聊": True, "我的想法": "保留这句原话"}])
    monkeypatch.setattr("scripts.desktop_credentials.credentials", lambda env: {})
    monkeypatch.setattr(register, "Feishu", lambda: api)
    def submit():
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload(栏目="AI初创图鉴"))))
        return register.main(["single", "--confirmed"])
    first = submit()
    assert first["步骤"] == "single"
    writes = len(api.writes)
    assert submit() == first
    assert len(api.writes) == writes
    assert len(api.read(layout.NAMES["选题库"])) == 1
    assert len(api.read(layout.NAMES["选题素材"])) == 1
    assert api.read(layout.NAMES["情报库"])[0]["我的想法"] == "保留这句原话"
