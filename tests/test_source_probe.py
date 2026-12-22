from datetime import datetime, timedelta, timezone

from hm import source_probe


def test_probe_reports_only_safe_statistics(monkeypatch):
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(source_probe, 'fetch', lambda source: ([
        {'标题': 'private title', '原始链接': 'https://example.com/path?secret=1', '发布时间': now.isoformat()},
        {'标题': 'another', '原始链接': 'https://user:password@example.org/', '发布时间': (now - timedelta(days=2)).isoformat()},
    ], []))
    report = source_probe.probe({'id': 'example'})
    assert report == {'id': 'example', 'count': 2, 'newest': now.date().isoformat(), 'daily': 1,
                      'hosts': ['example.com'], 'error': None}
    assert 'private' not in str(report) and 'secret' not in str(report)


def test_probe_masks_exception(monkeypatch):
    def fail(source):
        raise ValueError('private data')
    monkeypatch.setattr(source_probe, 'fetch', fail)
    assert source_probe.probe({'id': 'x'})['error'] == 'ValueError'


def test_candidates_file_takes_precedence(monkeypatch, tmp_path):
    monkeypatch.setattr(source_probe, 'ROOT', tmp_path)
    (tmp_path / 'probe-candidates.json').write_text('[{"id": "candidate"}]')
    assert source_probe.candidates() == [{'id': 'candidate'}]


def test_empty_hosts_is_included_without_candidates(monkeypatch, tmp_path):
    monkeypatch.setattr(source_probe, 'ROOT', tmp_path)
    monkeypatch.setattr(source_probe.subprocess, 'check_output', lambda *a, **k: b'[]')
    monkeypatch.setattr(source_probe, 'config', lambda: [{'id': 'forum', 'hosts': []}])
    assert source_probe.candidates() == [{'id': 'forum', 'hosts': []}]


def test_probe_includes_selection_and_new_sources(monkeypatch, tmp_path):
    monkeypatch.setattr(source_probe, 'ROOT', tmp_path)
    monkeypatch.setattr(source_probe.subprocess, 'check_output', lambda *a, **k: b'[{"id":"old"}]')
    monkeypatch.setattr(source_probe, 'config', lambda: [
        {'id': 'old', 'enabled': False, 'hosts': []},
        {'id': 'selected', 'enabled': True},
        {'id': 'new', 'kind': 'curated', 'enabled': False},
    ])
    assert [s['id'] for s in source_probe.candidates()] == ['selected', 'new']
