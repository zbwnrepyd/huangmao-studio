from datetime import datetime, timezone
import pytest

@pytest.fixture(autouse=True)
def reading_clock(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 18, 12, tzinfo=timezone.utc)
    monkeypatch.setattr("hm.reading.datetime", Clock)

import json
from hm import reading, desk, work
from hm.store import Store
from tests.test_flash import article


def test_reading_projection_and_handoff_with_no_key():
    db = Store()
    for i in range(16):
        db.put(
            "情报库",
            str(i),
            **article(i, 事件编号=str(i), 发布时间=f"2026-12-{i + 1:02d}"),
        )
    db.put(
        "情报库", "15", 中文标题="中文名", 中文摘要="中文摘要片段", 事实摘录="原文证据"
    )
    db.put("情报库", "14", 事件编号="15")
    db.put("情报库", "13", 采集方式="自动+人工", 收件编号="m")
    db.put("情报库", "0", 晚上聊=True)
    db.put("情报库", "14", 我的想法="是否控制了工具变量？")
    assert reading.refresh(db) == 15
    assert not db.get("情报库", "14").get("阅读中")
    assert db.get("情报库", "13")["阅读中"]
    assert "中文名" in db.get("情报库", "15")["手机速读"]
    assert "原文片段" in db.get("情报库", "12")["手机速读"]
    db.save()
    reading.refresh(db)
    assert not db.changes
    for i in range(6):
        db.put("选题库", "t" + str(i), 情报编号=str(i), 状态="待处理", 题目="测试")
    db.save()
    result = desk.today(db)
    assert result["晚上聊"][0]["关联选题"] == ["t0"]
    assert result["晚上聊"][1]["我的想法"] == "是否控制了工具变量？"
    assert len(result["候选"]) == 3
    assert not any(t["编号"] == "t0" for t in result["候选"])
    assert not db.changes
    reading.done(db, "14")
    assert len(desk.today(db)["晚上聊"]) == 1
    assert db.get("情报库", "14")["我的想法"] == "是否控制了工具变量？"
    db.put("情报库", "14", 我的想法="又有新想法")
    assert len(desk.today(db)["晚上聊"]) == 2
    db.put("情报库", "0", 我的想法="保密：内部数据")
    assert "内部数据" not in json.dumps(desk.today(db), ensure_ascii=False)
    assert "内部数据" not in json.dumps(work.brief(db), ensure_ascii=False)


def test_no_duplicate_or_gone_when_selected():
    db = Store()
    db.put("情报库", "fresh", **article(状态="已提案"), 晚上聊=True)
    assert reading.refresh(db) == 1
    reading.done(db, "fresh")
    assert not reading.evening(db)
    assert db.get("情报库", "fresh")["状态"] == "已提案"
