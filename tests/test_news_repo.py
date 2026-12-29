import json

from hm import collect


SOURCE = next(s for s in collect.config() if s['id'] == 'terminal-bench-code')
SHA = '9b10a685411bc3ec1cd0c6e1d4f3d3842b50c189'


def feed(repo, sha, title):
    return (f'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>{title}</title>'
            f'<link rel="alternate" href="https://github.com/{repo}/commit/{sha}"/>'
            f'<updated>2026-12-28T18:00:29Z</updated><content type="text">{title}</content>'
            '</entry></feed>').encode()


TER = feed('harbor-framework/terminal-bench', SHA, 'fix verifier coverage (#3099)')
OS = feed('xlang-ai/OSWorld', '557b71da73c66115796a974d171264eb32615f51',
          'fix tasks: add missing tasks (#1044)')


def test_atom_commit_pr_enrichment_and_cleaning(monkeypatch):
    articles = collect._news(TER, SOURCE)
    row = next(r for r in articles if r['原始链接'].endswith(SHA))
    calls = []
    def download(url):
        calls.append(url)
        return json.dumps({'number': 3099, 'html_url': 'https://github.com/harbor-framework/terminal-bench/pull/3099',
                           'merge_commit_sha': SHA, 'merged_at': '2026-12-28T18:00:29Z',
                           'title': 'Improve verifier coverage',
                           'body': 'The verifier now checks the expected output.\n<!-- secret -->\n```python\nsecret()\n```\nThanks @person\nhttps://example.com\n- [x] done'}).encode()
    monkeypatch.setattr(collect, '_download', download)
    collect.enrich_reports(SOURCE, [row])
    assert calls == ['https://api.github.com/repos/harbor-framework/terminal-bench/pulls/3099']
    assert 'The verifier now checks the expected output.' in row['摘要']
    assert all(x not in row['摘要'] for x in ('secret', '@person', 'example.com', '[x]'))


def test_unsupported_or_unverified_pr_does_not_change_article(monkeypatch):
    rows = collect._news(TER, SOURCE)
    row = next(r for r in rows if r['原始链接'].endswith(SHA))
    before = row.copy()
    monkeypatch.setattr(collect, '_download', lambda _: b'{"number":3099}')
    collect.enrich_reports(SOURCE, [row])
    assert row == before
    calls = []
    monkeypatch.setattr(collect, '_download', lambda url: calls.append(url))
    collect.enrich_reports({**SOURCE, 'url': 'https://github.com/other/repo/commits/main.atom'}, [row])
    collect.enrich_reports(SOURCE, [{**row, '原始链接': row['原始链接'][:-1]}])
    collect.enrich_reports(SOURCE, [{**row, '标题': 'fix(ci): update pipeline'}])
    assert calls == []


def test_osworld_sample_only_matching_events(monkeypatch):
    source = next(s for s in collect.config() if s['id'] == 'osworld-code')
    rows = collect._news(OS, source)
    calls = []
    def fail(url):
        calls.append(url)
        raise OSError('unavailable')
    monkeypatch.setattr(collect, '_download', fail)
    before = [r.copy() for r in rows]
    collect.enrich_reports(source, rows)
    assert rows == before
    assert all(url.startswith('https://api.github.com/repos/xlang-ai/OSWorld/pulls/') for url in calls)
