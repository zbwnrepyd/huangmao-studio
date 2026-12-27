from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from hm import intake
from hm.store import Store

STAMP = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)


def iso(days=0, hours=0):
    return (STAMP - timedelta(days=days, hours=hours)).isoformat()


def test_activity_excludes_backfill_and_undated():
    rows = [
        {'信源编号': 's', '采集方式': '自动', '采集时间': iso(), '发布时间': iso(hours=1)},
        {'信源编号': 's', '采集方式': '自动', '采集时间': iso(), '发布时间': iso(days=30)},
        {'信源编号': 's', '采集方式': '自动', '采集时间': iso()},
        {'信源编号': 's', '采集方式': '人工', '采集时间': iso(), '发布时间': iso()},
    ]
    assert intake._activity(rows, iso())['s'][0] == 1


def test_intervals_manual_backoff_and_silence():
    row = {'间隔小时': 4}
    source = {'id': 's', 'interval': 4, 'source_class': '其他'}
    assert intake.interval_hours(row, source, {'s': (28, STAMP)}, iso()) == 2
    assert intake.interval_hours(row, source, {'s': (0, STAMP - timedelta(days=14))}, iso()) == 18
    assert intake.interval_hours(row, source, {'s': (0, STAMP - timedelta(days=30))}, iso()) == 24
    assert intake.interval_hours({'间隔小时': 5}, source, {}, iso()) == 5
    assert intake.interval_hours({'间隔小时': 5, '连续失败': 3}, source, {}, iso()) == 8
    assert intake.due({'间隔小时': 6, '最近成功': iso(hours=6)}, iso())
    source['source_class'] = '专业评测机构'
    assert intake.interval_hours(row, source, {}, iso()) == 6


def test_new_source_does_not_import_old_articles_even_when_selected(monkeypatch):
    source = {'id': 's', 'name': 's', 'kind': 'rss', 'url': 'https://example.org',
              'benchmark': '', 'enabled': True, 'interval': 4}
    monkeypatch.setattr(intake, 'config', lambda: [source])
    monkeypatch.setattr(intake, 'now', lambda: iso())
    db = Store()
    intake.seed_sources(db)
    articles = [{'标题': 'old', '摘要': 'Claude vs Gemini', '原始链接': 'https://example.org/old', '发布时间': iso(days=30)},
                {'标题': 'new', '摘要': 'Claude vs Gemini', '原始链接': 'https://example.org/new', '发布时间': iso(hours=1)}]
    with patch('hm.collect.fetch', return_value=(articles, [])):
        assert intake.collect(db, only='s') == []
    assert [row['标题'] for row in db.rows('情报库')] == ['new']
