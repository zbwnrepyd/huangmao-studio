from unittest.mock import patch

from hm import intake, reading
from hm.store import Store
from tests.test_flash import article
from tests.test_layout import migrated


def test_rolling_window_and_latest_representative(monkeypatch):
    from datetime import datetime, timezone
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 18, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(reading, "datetime", Clock)
    _, db = migrated()
    db.put("情报库", "old", **article(事件编号="same", 采集时间="2026-12-18T18:00:00+08:00", 中文摘要="中文摘要。"))
    db.put("情报库", "new", **article(事件编号="same", 采集时间="2026-12-18T19:00:00+08:00", 发布时间="2020-01-01"))
    db.put("情报库", "boundary", **article(事件编号="boundary", 采集时间="2026-12-17T20:00:00+08:00"))
    db.put("情报库", "expired", **article(事件编号="expired", 采集时间="2026-12-17T19:59:59+08:00"), 阅读中=True, 手机速读="保留")
    db.put("情报库", "future", **article(事件编号="future", 采集时间="2026-12-18T20:00:01+08:00"))
    db.save()
    assert reading.refresh(db, preview=True) == {"new", "boundary"}
    assert not db.changes
    assert reading.refresh(db) == 2
    assert db.get("情报库", "new")["阅读中"]
    assert not db.get("情报库", "old")["阅读中"]
    assert "采集时间" in db.get("情报库", "new")["手机速读"]
    assert "发布时间" in db.get("情报库", "new")["手机速读"]
    assert "old" in db.get("情报库", "new")["同题来源"]
    assert db.get("情报库", "expired")["手机速读"] == "保留"
    assert not db.get("情报库", "expired")["阅读中"]


def test_collect_skips_bad_links_and_handles_bad_dates():
    db = Store()
    intake.seed(db)
    db.put('信源库', 'metr-blog', 最近成功='2026-01-10T00:00:00+00:00')
    rows = [
        dict(标题='Bad', 原始链接='http://[bad', 发布时间='2026-01-12T00:00:00+00:00'),
        dict(标题='Good', 原始链接='https://example.org/good', 发布时间='nonsense'),
        dict(标题='Old', 原始链接='https://example.org/old', 发布时间='2020-01-01T00:00:00'),
    ]
    with patch('hm.collect.fetch', return_value=(rows, [])):
        assert intake.collect(db, force=True, only='metr-blog') == []
    assert [x['标题'] for x in db.rows('情报库')] == ['Good']


def test_empty_index_is_valid_and_empty_rss_parser_fails():
    from hm.collect import fetch

    db = Store()
    intake.seed(db)
    catalog = intake.config()
    rss = next(x for x in catalog if x['kind'] == 'rss')
    index = next(x for x in catalog if x['kind'] == 'hn')
    with patch('hm.collect._download', return_value=b'<rss><channel/></rss>'):
        try:
            fetch(rss)
            assert False, 'empty RSS should fail'
        except ValueError:
            pass
    with patch('hm.collect.fetch', return_value=([], [])):
        assert intake.collect(db, force=True, only=index['id']) == []


def test_topics_require_specific_subject_and_signal():
    from hm import screen
    assert screen.topic('SpreadsheetBench') == '办公表格'
    assert screen.topic('New Excel agent tool released') == '办公表格'
    assert screen.topic('文生视频模型发布') == '视频生成'
    assert screen.topic('We tested speech synthesis models') == '音频生成'
    assert not screen.topic('A music festival releases its programme')
    assert not screen.topic('A video about a new model')
    assert not screen.identify({'标题': '文生视频模型发布'})


def test_filtered_feeds_accept_topics_and_skip_invalid_link():
    from hm.collect import _news, _index_news
    import json
    src = dict(kind='rss_opinion', url='https://example.org/feed', benchmark='', role='独立观点')
    feed = b'''<rss><channel>
      <item><title>Bad video generation model release</title><link>http://[bad</link></item>
      <item><title>Video generation model released</title><link>https://example.org/good</link></item>
      <item><title>Music festival programme</title><link>https://example.org/music</link></item>
    </channel></rss>'''
    assert [x['标题'] for x in _news(feed, src)] == ['Video generation model released']
    paper = {'paper': {'id': '1234', 'title': 'Speech synthesis model evaluation'}, 'publishedAt': '2026-01-01'}
    src.update(kind='papers')
    assert len(_index_news(json.dumps([paper]).encode(), src)) == 1
    src.update(kind='hn')
    hn = {'hits': [{'objectID': '123', 'title': 'New Excel model tested', 'points': 30, 'created_at': '2026-01-01'}]}
    assert len(_index_news(json.dumps(hn).encode(), src)) == 1


def test_all_recent_events_without_quota_and_private_manual_excluded(monkeypatch):
    from datetime import datetime, timezone
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 18, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(reading, "datetime", Clock)
    _, db = migrated()
    for i in range(20):
        db.put("情报库", str(i), **article(标题=f"Topic {i}", 事件编号=str(i)))
    db.put("情报库", "manual", **article(标题="公开材料", 事件编号="manual", 采集方式="人工", 收件编号="m", 备注="普通备注"))
    db.put("情报库", "private", **article(事件编号="private", 备注="保密：私密资料"))
    assert reading.refresh(db) == 21
    assert db.get("情报库", "manual")["阅读中"]
    assert "普通备注" not in db.get("情报库", "manual")["手机速读"]
    assert not db.get("情报库", "private").get("阅读中")


def test_old_rows_are_not_rewritten(monkeypatch):
    from datetime import datetime, timezone
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 18, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(reading, "datetime", Clock)
    _, db = migrated()
    for i in range(1100):
        db.put("情报库", str(i), **article(采集时间="2020-01-01", 手机速读="旧卡片"))
    db.save()
    assert reading.refresh(db) == 0
    assert not db.changes


def test_chinese_source_displays_locally_without_translation(monkeypatch):
    from datetime import datetime, timezone
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 18, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(reading, "datetime", Clock)
    _, db = migrated()
    db.put("情报库", "zh", **article(标题="研究结果", 摘要="研究团队公布了新的评测结果。"))
    assert reading.refresh(db) == 1
    row = db.get("情报库", "zh")
    assert "研究团队公布了新的评测结果。" in row["手机速读"]
    assert "待译" not in row["手机速读"]
    assert not row.get("摘要状态")


def test_manual_placeholder_time_privacy_and_old_note(monkeypatch):
    from datetime import datetime, timezone
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 18, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(reading, "datetime", Clock)
    _, db = migrated()
    db.put("情报库", "manual", 采集方式="人工", 收件编号="form", 标题="私人标题", 备注="保密：私人备注", 采集时间="2026-12-18T11:30:00Z")
    db.data["情报库"]["manual"]["附件"] = "私人附件"
    db.put("情报库", "public", **article(标题="Original English title", 中文标题="待译", 中文摘要="待补中文摘要", 采集时间="2026-12-18T11:00:00Z"))
    db.put("情报库", "oldnote", **article(采集时间="2020-01-01"), 我的想法="记录的想法")
    db.save()
    assert reading.refresh(db, preview=True) == {"public"}
    assert not db.changes
    assert reading.refresh(db) == 2
    card = db.require("情报库", "manual")["手机速读"]
    assert "人工投稿" in card and "12-18 19:30" in card and "发布时间：未披露" in card
    assert all(s not in card for s in ("私人标题", "私人备注", "私人附件"))
    card = db.require("情报库", "public")["手机速读"]
    assert "Original English title" in card and "待译 · 原文片段" in card
    assert "12-18 19:00" in card
    assert db.require("情报库", "oldnote")["笔记待聊"]
    db.save()
    reading.refresh(db)
    assert not db.changes
