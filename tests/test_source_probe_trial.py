import json
from hm import source_probe


def test_trial_html_parsing():
    math = b'<a href="/?comp=one">score</a><a href="/?comp=two">score</a><a href="/?comp=one">duplicate</a>'
    assert source_probe.trial_parse('matharena', math) == (2, '')
    aimo = b'<a href="/updates/2026-01-02-test">one</a><a href="/updates/2026-01-02-test.md">two</a>'
    assert source_probe.trial_parse('aimo', aimo) == (1, '2026-01-02')
    research = b'<a href="/research/a">Title</a><a href="/research/team/alignment">Team</a>'
    assert source_probe.trial_parse('anthropic', research) == (1, '')


def test_trial_status_and_no_content(monkeypatch):
    from hm import collect
    monkeypatch.setattr(collect, '_download', lambda _: b'<a href="/?comp=one">private body</a>')
    result = source_probe.trial_probe('matharena')
    assert result == {'id': 'matharena', 'count': 1, 'newest': '', 'status': '成功'}
    assert 'private body' not in json.dumps(result)
    monkeypatch.setattr(collect, '_download', lambda _: (_ for _ in ()).throw(OSError()))
    assert source_probe.trial_probe('matharena')['status'] == '失败: OSError'
