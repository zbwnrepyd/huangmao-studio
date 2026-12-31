from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError

from hm import collect, intake
from hm.store import Store


def test_retry_is_per_source_and_permanent_errors_are_not_retried(monkeypatch):
    sources = [s for s in intake.config() if s['id'] in {'metr-blog', 'openai', 'deepmind-blog'}]
    monkeypatch.setattr(intake, 'config', lambda: sources)
    db = Store()
    for s in sources:
        db.put('信源库', s['id'], 启用=True, 间隔小时=s['interval'])
    calls = []
    def fetch(s):
        calls.append(s['id'])
        if s['id'] == 'metr-blog' and calls.count(s['id']) == 1:
            raise URLError(TimeoutError('secret'))
        if s['id'] == 'openai':
            raise HTTPError('https://example.org/secret', 403, 'secret', {}, None)
        return [], []
    monkeypatch.setattr(collect, 'fetch', fetch)
    failed = intake.collect(db, force=True)
    assert failed == ['openai']
    assert calls.count('metr-blog') == 2 and calls.count('openai') == 1 and calls.count('deepmind-blog') == 1
    assert db._intake_stats['metr-blog']['重试'] == 1
    assert db._intake_stats['openai']['失败'] == 'HTTP错误'
    assert 'secret' not in str(db._intake_stats)


def test_directory_repairs_only_missing_recent_dated_entries():
    now = datetime(2026, 12, 30, tzinfo=timezone.utc)
    def item(n, age):
        return {'标题': str(n), '原始链接': f'https://example.org/{n}',
                '发布时间': (now - timedelta(hours=age)).isoformat() if age is not None else ''}
    items = [item(1, 4), item(2, 100), item(3, None)]
    previous = {'最近成功': (now - timedelta(hours=10)).isoformat()}
    _, previous['上次目录'] = intake.directory_delta(items, {}, now.isoformat(), hours=200)
    accepted, _ = intake.directory_delta(items, previous, now.isoformat(), missing=lambda _: True)
    assert [x['标题'] for x in accepted] == ['1']


def test_body_fetch_is_bounded_and_rejects_private_and_untrusted(monkeypatch):
    source = next(s for s in collect.config() if s['id'] == 'openai')
    calls = []
    monkeypatch.setattr(collect, '_article_text', lambda url: calls.append(url) or 'Claude achieved 42% on SWE-bench. Irrelevant marketing sentence.')
    rows = [dict(标题='GPT benchmark', 摘要='Short summary.', 原始链接=f'https://openai.com/index/{i}') for i in range(6)]
    rows.insert(0, dict(标题='GPT benchmark confidential', 摘要='', 原始链接='https://openai.com/private'))
    rows.insert(1, dict(标题='GPT benchmark', 摘要='', 原始链接='https://openai.com.evil.example/test'))
    collect.enrich_reports(source, rows)
    assert len(calls) == collect.MAX_ARTICLES_PER_FEED
    assert all('openai.com/index/' in url for url in calls)
    assert '42%' in rows[2]['摘要'] and 'Irrelevant marketing' not in rows[2]['摘要']
