from unittest.mock import patch
import pytest
from hm import intake, work, editor
from hm.store import Store
from tests.test_work import MemoryRemote


def test_english_research_before_cutoff_and_repeat():
    db = Store()
    for i in range(48):
        db.put(
            "情报库",
            str(i),
            标题="New product",
            摘要="A passing reference to evaluation.",
            状态="待处理",
            采集时间="2026-12-16",
        )
    db.put(
        "情报库",
        "old",
        标题="Measuring AI Uplift on a Fixed Research Task",
        摘要="A fixed research task",
        原始链接="https://example.org/p",
        状态="待处理",
        采集时间="2026-12-15",
    )
    intake.annotate(db)
    assert db.get("情报库", "0").get("评测", "") == ""
    assert work.brief(db)["items"][0]["编号"] == "old"
    assert len(work.propose(db)) == 1
    db.put("情报库", "new", 事件编号=db.get("情报库", "old")["事件编号"], 状态="待处理")
    assert not work.propose(db)


def test_overflow_and_backoff(monkeypatch):
    d = Store()
    intake.seed(d)
    monkeypatch.setenv("HM_MAX_INTAKE", "1")
    feed = [
        dict(标题="Eval", 原始链接="https://example.org/" + str(i)) for i in range(2)
    ]
    with patch("hm.collect.fetch", return_value=(feed, [])):
        assert intake.collect(d, only="metr-blog") == ["metr-blog"]
    assert not d.rows("情报库")
    assert not d.require("信源库", "metr-blog").get("最近成功")
    row = dict(最近成功="2026-12-10T00:00:00", 间隔小时=6, 连续无更新=3)
    assert not intake.due(row, "2026-12-10T08:00:00")
    assert intake.due(row, "2026-12-10T12:00:00")


def test_budget_across_saves():
    remote = MemoryRemote()
    d = Store(remote=remote)
    d.max_writes = 1
    d.put("情报库", "1", 标题="一")
    d.save()
    d.put("情报库", "2", 标题="二")
    with pytest.raises(RuntimeError):
        d.save()
    assert remote.writes == 1


def test_manual_link_preserved_without_external_ai():
    d = Store()
    d.put("人工收件箱", "inbox", 原始链接="https://example.org/secret")
    intake.manual(d)
    intake.annotate(d)
    b = work.brief(d)
    assert b["待补资料"] and not editor._public_items(b["items"])
    assert work.propose(d) == []
