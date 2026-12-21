from datetime import datetime, timezone
import pytest

@pytest.fixture(autouse=True)
def reading_clock(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 18, 12, tzinfo=timezone.utc)
    monkeypatch.setattr("hm.reading.datetime", Clock)
    monkeypatch.setattr("hm.intake.now", lambda: "2026-12-18T20:00:00+08:00")

import json

import pytest

from hm import digest, flash, reading, layout
from tests.test_flash import QUOTE, article, response
from tests.test_layout import migrated


def test_physical_fields_roundtrip():
    api, db = migrated()
    name = layout.NAMES["情报库"]
    db.put("情报库", "auto", **article())
    db.put("情报库", "hand", 采集方式="人工", 摘要="留给自己")
    db.save()
    a, hand = api.read(name)
    assert a["原文摘要"] == QUOTE and not a["摘要"]
    assert hand["摘要"] == "留给自己" and "原文摘要" not in hand
    db.put("情报库", "auto", 中文摘要="这是一条中文摘要。")
    db.save()
    a = api.read(name)[0]
    assert a["摘要"] == a["中文摘要"] and a["原文摘要"] == QUOTE
    assert db.require("情报库", "auto")["摘要"] == QUOTE


def test_exact_lines_and_reject_broken_output():
    _, data = flash.payload(article(摘要=QUOTE + " Trailing clause..."))
    assert data["片段"] == QUOTE
    r = response()
    for sentence in ["在测评中含有不完整的", "中文 This is mostly written in English。", "这是一条省略…的内容。", "评测包含了 43 项任务。"]:
        r["choices"][0]["message"]["content"] = json.dumps(dict(标题="智能体", 摘要=sentence, 摘录=[1]))
        with pytest.raises(ValueError):
            flash.extract(r, data)
    r["choices"][0]["message"]["content"] = json.dumps(dict(标题="智能体", 摘要="研究团队评测了 42 个任务。", 摘录=[1]))
    assert flash.extract(r, data)[0]["事实摘录"] == QUOTE


def test_new_front_eligible_and_scores_are_local():
    _, db = migrated()
    db.put("情报库", "f", **article(标题="A different study", 评测=""))
    db.put("情报库", "m", **article(跑分编号="s", 信源编号="metr-horizon", 摘要="abc · 50% 成功率任务时长 12分钟。test"))
    assert "f" in reading.refresh(db, preview=True)
    reading.refresh(db)
    assert "12 分钟" in db.require("情报库", "m")["中文摘要"]
    assert "原文片段" in db.require("情报库", "f")["手机速读"]
    assert QUOTE in db.require("情报库", "f")["手机速读"]
    assert "仅据" in digest.display(dict(中文摘要="测试。", 摘要="x" * 4000))


def test_bounded_excerpt_and_missing_body_fallback():
    from hm.collect import _bounded, _plain_text
    text = _bounded("Complete sentence. " + "x" * 5000)
    assert len(text) <= 4000 and "xxx" not in text and "片段" in text
    assert list(digest.sentences(text)) == ["Complete sentence."]
    meta = '<meta name="description" content="Official description.">'
    assert _plain_text(meta, article_only=True) == "Official description."
    assert _plain_text(meta + "<article>Full text.</article>", article_only=True) == "Full text."


def test_feishu_front_keeps_pending_available_for_flash():
    _, db = migrated()
    db.put("情报库", "fresh", **article())
    assert reading.refresh(db, preview=True) == {"fresh"}
    assert reading.refresh(db) == 1
    assert db.get("情报库", "fresh")["摘要"] == QUOTE
    db.put("情报库", "fresh", 中文标题="开发任务", 中文摘要="团队评测了开发任务。")
    assert reading.refresh(db) == 1


def test_local_backfill_is_bound_to_source_and_excludes_manual():
    _, db = migrated()
    db.put("情报库", "a", **article(我的想法="我的私人内容"))
    db.put("情报库", "b", **article(采集方式="人工"))
    db.save()
    [row] = digest.pending(db)
    assert "我的私人内容" not in json.dumps(row, ensure_ascii=False)
    item = dict(编号=row["编号"], 指纹=row["指纹"], 标题="任务测试", 摘要="团队评测了 42 项开发任务。", 摘录=[QUOTE])
    with pytest.raises(ValueError):
        digest.apply(db, [dict(item, 指纹="bad")])
    with pytest.raises(ValueError):
        digest.apply(db, [dict(item, 摘录=["fake"])])
    assert digest.apply(db, [item]) == 1
    db.save()
    assert digest.pending(db) == []
    assert db.require("情报库", "a")["摘要"] == QUOTE
    with pytest.raises(ValueError):
        digest.apply(db, [item])
