import copy
import pytest

from hm import desk, digest, intake, reading, work
from hm.store import Store
from tests.test_flash import QUOTE, article


def test_day_to_night_offline():
    db = Store()
    intake.seed(db)
    source = {"id": "metr-blog", "role": "独立", "independence": "独立"}
    incoming = article()
    for field in ("采集时间", "信源编号", "采集方式", "状态"):
        incoming.pop(field, None)
    intake.batch(db, source, [incoming], [], "2026-12-18T12:00:00")
    row = db.rows("情报库")[0]
    key = row["编号"]
    pending = digest.pending(db)[0]
    digest.apply(db, [dict(编号=key, 指纹=pending["指纹"], 标题="智能体评测", 摘要="METR 在 42 个开发任务上评测智能体。", 摘录=[QUOTE])])
    reading.refresh(db)
    db.put("情报库", key, 晚上聊=True, 我的想法="测试条件是否公平？")
    intake.submit(db, "", "另一条人工线索", "")
    manual = next(r for r in db.rows("情报库") if r.get("采集方式") == "人工")
    db.put("情报库", manual["编号"], 我的想法="这条也要讨论")
    db.rows("选题库")
    db.save()
    before = copy.deepcopy(db.data)
    result = desk.today(db)
    assert db.data == before and not db.changes
    note = next(n for n in result["晚上聊"] if n["情报编号"] == key)
    assert note["我的想法"] == "测试条件是否公平？"
    assert note["出处"] and note["采集日期"] and note["发布日期"] and note["证据缺口"] and note["下一步"]
    assert any(n["情报编号"] == manual["编号"] for n in result["旧笔记回看"])
    db.put("情报库", key, 事件编号="same-event")
    db.put("情报库", "sibling", **article(1, 事件编号="same-event"))
    topic = work.confirm_topic(db, key, "测试条件是否公平？")
    assert work.confirm_topic(db, key, "测试条件是否公平？") == topic
    assert db.require("情报库", key)["状态"] == "已提案"
    assert db.require("情报库", key)["晚上聊"] is True
    assert not {key, "sibling"} & {x["编号"] for x in work.brief(db)["items"]}
    assert work.propose(db) == []
    assert work.brief(db, topic)["items"][0]["编号"] == key
    assert db.require("情报库", key)["我的想法"] == "测试条件是否公平？"
    assert not db.rows("作品库")


def test_reuse_and_filter():
    db = Store()
    db.put("情报库", "i", 标题="评测", 筛选反馈="不相关", 采集方式="自动")
    db.put("选题库", "t", 题目="旧选题", 情报编号="i", 状态="待处理")
    assert desk.today(db)["候选"] == []
    assert work.confirm_topic(db, "i", "如何比较？") == "t"
    db.put("作品库", "w", 选题编号="t", 标题="历史稿")
    db.put("选题库", "t", 当前稿件="w", 状态="写作中")
    with pytest.raises(ValueError):
        work.confirm_topic(db, "i", "另一个问题？")
    assert db.require("作品库", "w")["标题"] == "历史稿"


def test_more_marks_and_unstable_manual():
    db = Store()
    for i in range(7):
        db.put("情报库", str(i), 标题="线索", 采集方式="人工", 我的想法="想讨论", 晚上聊=True)
    first = desk.today(db)
    second = desk.today(db, 5)
    assert len(first["晚上聊"]) == 5 and len(second["晚上聊"]) == 2
    assert first["下一页"] == "today --offset 5"
    assert len({n["情报编号"] for n in first["晚上聊"] + second["晚上聊"]}) == 7
    db.put("情报库", "raw", 标题="新提交", 我的想法="想法")
    with pytest.raises(ValueError, match="稳定情报编号"):
        work.confirm_topic(db, "raw", "问题？")
    assert not db.rows("选题库")


def test_missing_benchmark_plan_decide_and_draft():
    from hm import columns
    from tests.test_desk import decision, copy as draft_copy
    db = Store()
    intake.seed(db)
    columns.seed(db)
    db.put("情报库", "i", 标题="一篇文章的标题", 采集方式="人工", 原始链接="https://example.com/test")
    topic = work.confirm_topic(db, "i", "这个线索能说明什么？")
    assert db.require("选题库", topic)["评测"] == "待核实"
    db.save()
    plan = desk.plan(db, topic, "快速", "小红书", "Benchmark词典")
    assert plan["items"][0]["编号"] == "i" and not db.changes
    assert not db.rows("作品库")
    desk.decide(db, topic, decision("快速", "小红书", "Benchmark词典"))
    draft = draft_copy()
    draft["标题"] = "这个线索说明什么？"
    key = work.draft(db, topic, "小红书", draft)
    assert db.require("作品库", key)["状态"] == "待审核"
    assert not db.require("选题库", topic)["已核实"]


def test_compact_roundtrip_day_to_draft():
    from hm import columns, layout
    from tests.test_layout import migrated
    from tests.test_desk import decision, copy as draft_copy

    api, db = migrated()
    intake.seed(db)
    columns.seed(db)
    db.put("情报库", "i", **article(事件编号="event"))
    row = digest.pending(db)[0]
    digest.apply(db, [dict(编号="i", 指纹=row["指纹"], 标题="智能体评测", 摘要="METR 在 42 个开发任务上评测智能体。", 摘录=[QUOTE])])
    reading.refresh(db)
    db.save()
    physical = layout.NAMES["情报库"]
    entry = next(r for r in api.read(physical) if r.get("编号") == "i")
    api.write(physical, [{"_rid": entry["_rid"], "晚上聊": True, "我的想法": "条件是否公平？"}])
    night = Store(remote=layout.Remote(api))
    assert desk.today(night)["晚上聊"][0]["我的想法"] == "条件是否公平？"
    assert not night.changes
    topic = work.confirm_topic(night, "i", "条件是否公平？")
    night.save()
    later = Store(remote=layout.Remote(api))
    assert work.confirm_topic(later, "i", "条件是否公平？") == topic
    assert later.require("情报库", "i")["状态"] == "已提案"
    assert later.require("情报库", "i")["晚上聊"] is True
    assert work.brief(later, topic)["items"][0]["编号"] == "i"
    assert desk.plan(later, topic, "快速", "小红书", "Benchmark词典")["items"]
    assert not later.changes
    desk.decide(later, topic, decision("快速", "小红书", "Benchmark词典"))
    draft = draft_copy()
    draft["标题"] = "SWE-bench 条件是否公平？"
    key = work.draft(later, topic, "小红书", draft)
    later.save()
    final = Store(remote=layout.Remote(api))
    assert final.require("作品库", key)["状态"] == "待审核"
    assert not final.require("选题库", topic).get("已核实")
    assert final.require("情报库", "i")["我的想法"] == "条件是否公平？"


def test_today_source_and_empty_diagnostics():
    db = Store()
    db.put("情报库", "a", 阅读中=True, 采集方式="自动", 采集时间="2026-12-18T12:00:00")
    db.data["情报库"]["raw"] = {"编号": "raw", "_blank": True, "备注": "private"}
    db.rows("选题库")
    db.save()
    before = copy.deepcopy(db.data)
    result = desk.today(db)
    assert result["数据来源"] == "本地"
    assert result["数据诊断"] == {"白天读报数": 1, "最近自动采集日期": "2026-12-18", "有待处理未编号手工行": True}
    assert "private" not in str(result["数据诊断"])
    assert db.data == before and not db.changes


def test_today_remote_source_and_no_diagnostics_with_marks():
    from hm import layout
    from tests.test_layout import migrated
    api, db = migrated()
    db.put("情报库", "i", 标题="线索", 采集方式="人工", 晚上聊=True)
    db.save()
    remote = Store(remote=layout.Remote(api))
    result = desk.today(remote)
    assert result["数据来源"] == "飞书"
    assert "数据诊断" not in result
    assert not remote.changes
