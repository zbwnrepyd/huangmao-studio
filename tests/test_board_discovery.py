import json

import pytest

from hm import board_discovery as discovery


def page(*, header='<th>Rank</th><th>Model</th><th>Accuracy</th>',
         entries='<tr><td>1</td><td>A</td><td>70%</td></tr><tr><td>2</td><td>B</td><td>60%</td></tr>',
         method=True):
    detail = '<h2>Methodology</h2><p>' + ('The same dataset and test conditions are used for all evaluated models. ' * 3) + '</p>' if method else ''
    return '<h1>Test</h1>Updated 12/22/2026' + detail + '<table><tr>' + header + '</tr>' + entries + '</table>'


def directory_page():
    return '''<a href="/benchmarks/fabv2-1"><h3>Finance Agent v2.1</h3></a>
    <a href="/benchmarks/vals_index"><h3>Known</h3></a>
    <h3>Finance Agent v2</h3><p>Old version</p><a href="/benchmarks/fabv2">View Details</a>
    <a href="https://evil.example/benchmarks/x"><h3>Evil</h3></a>
    <a href="/benchmarks/fabv2-1?evil=1"><h3>Query</h3></a>'''


def test_directory_deduplicates_registered_urls_and_retains_versions():
    rows = discovery.candidates({'vals-benchmarks'}, get=lambda _: directory_page())
    assert {r['url'].rsplit('/', 1)[-1] for r in rows} == {'fabv2-1'}
    assert len({r['id'] for r in rows}) == 1
    assert all(discovery.trusted(r) for r in rows)
    assert discovery.candidates(set(), get=lambda _: pytest.fail('disabled source accessed')) == []


def test_article_links_are_only_evidence_not_unrestricted_fetch():
    calls = []
    def get(url):
        calls.append(url)
        raise OSError('offline')
    rows = discovery.candidates({'vals-benchmarks', 'news'}, [
        {'信源编号': 'news', '原始链接': 'https://www.vals.ai/benchmarks/new_v2',
         '引用链接': ['https://www.vals.ai.evil.example/benchmarks/bad',
                  'https://www.vals.ai/benchmarks/../../../admin',
                  'https://www.vals.ai/benchmarks/new_v2?x=1']},
        {'信源编号': 'disabled', '原始链接': 'https://www.vals.ai/benchmarks/other'},
    ], get=get)
    assert calls == [discovery.BASE]
    assert rows == []
    rows = [discovery._candidate(discovery.BASE + '/new_v2', 'New')]
    for url in ('https://www.vals.ai/benchmarks/a?x=1', 'https://www.vals.ai.evil/benchmarks/a',
                'http://www.vals.ai/benchmarks/a', 'https://www.vals.ai/benchmarks/../a'):
        assert not discovery.trusted(dict(rows[0], url=url))
    assert not discovery.trusted(dict(rows[0], id='auto-wrong'))
    assert not discovery.trusted(dict(rows[0], source_id='news'))


def test_verified_original_table_and_method():
    c = discovery._candidate(discovery.BASE + '/new_bench', 'New Bench')
    result, data = discovery.fetch_board(c, get=lambda _: page())
    assert data == {'updated': '2026-12-22', 'rows': [[1, 'A', '70%'], [2, 'B', '60%']]}
    assert 'Accuracy' in result['method'] and '候选' not in result['summary']
    with pytest.raises(ValueError):
        discovery.fetch_board(c, get=lambda _: page(method=False))
    with pytest.raises(ValueError):
        discovery.fetch_board(c, get=lambda _: page(header='<th>Rank</th><th>Model</th><th>Price</th>'))
    with pytest.raises(ValueError):
        discovery.fetch_board(c, get=lambda _: page(entries='<tr><td>1</td><td>A</td><td>70%</td></tr>'))


def test_product_table_only_compares_one_fixed_model():
    c = discovery._candidate(discovery.BASE + '/harness-benchmark', 'Harness Benchmark')
    header = '<th>Rank</th><th>Model</th><th>Harness</th><th>Score</th>'
    rows = '<tr><td>1</td><td>Model A</td><td>Tool A</td><td>70%</td></tr><tr><td>2</td><td>Model A</td><td>Tool B</td><td>60%</td></tr>'
    result, data = discovery.fetch_board(c, get=lambda _: page(header=header, entries=rows) + 'equal-weight mean of the five benchmark scores')
    assert result['kind'] == 'products' and 'Model A' in result['summary'] and 'Model A' in result['name'] and 'Model A' in result['method']
    assert data['rows'][0] == [1, 'Tool A · Model A', '70%']
    with pytest.raises(ValueError):
        discovery.fetch_board(c, get=lambda _: page(header=header, entries=rows.replace('<td>Model A</td><td>Tool B', '<td>Model B</td><td>Tool B')) + 'equal-weight mean of the five benchmark scores')


def test_scale_psi_official_group_and_fixed_harness():
    c = discovery.candidates({discovery.SCALE_SOURCE}, get=lambda _: '<a href="/leaderboard/psi-bench"><h3>PSI Bench</h3></a>')[0]
    entries = [{'rank': 1, 'score': 51.76, 'model': 'A (psi-always-on)', 'version': 'max'},
               {'rank': 2, 'score': 45.1, 'model': 'B (psi-always-on)', 'version': 'high'}]
    payload = '1:' + json.dumps({'entries': entries})
    body = '<h1>PSI Bench</h1> Performance Comparison How the benchmark was built pass@1 averaged over 3 trials<script>self.__next_f.push(' + json.dumps([1, payload]) + ')</script>'
    result, data = discovery.fetch_board(c, get=lambda _: body)
    assert data['rows'] == [[1, 'A (psi-always-on) max', '51.76%'], [2, 'B (psi-always-on) high', '45.1%']]
    assert 'pass@1' in result['method'] and data['updated'] == ''
    with pytest.raises(ValueError):
        discovery.fetch_board(c, get=lambda _: body.replace('psi-always-on', 'different'))
    assert not discovery.trusted(dict(c, url='https://labs.scale.com/leaderboard/other'))


def test_scale_directory_discovers_new_single_group_and_rejects_ambiguous():
    listing = '<a href="/leaderboard/future-bench"><h3>Future Bench</h3></a>'
    listing += '<a href="https://attacker.invalid/leaderboard/evil"><h3>Evil</h3></a>'
    entries = [{'rank': 1, 'score': 55, 'model': 'A', 'version': ''},
               {'rank': 2, 'score': 44, 'model': 'B', 'version': ''}]
    body = '<h1>Future Bench</h1> Performance Comparison pass@1 is the primary metric pass@1 averaged over three attempts per task'
    body += '<script>self.__next_f.push(' + json.dumps([1, json.dumps({'entries': entries})]) + ')</script>'
    rows = discovery.candidates({discovery.SCALE_SOURCE}, get=lambda _: listing)
    assert len(rows) == 1 and discovery.trusted(rows[0])
    result, data = discovery.fetch_board(rows[0], get=lambda _: body)
    assert result['name'] == 'Scale AI · Future Bench' and data['rows'][0] == [1, 'A', '55%']
    with pytest.raises(ValueError):
        discovery.fetch_board(rows[0], get=lambda _: body.replace('pass@1 is the primary metric', 'metric unknown'))
    with pytest.raises(ValueError):
        discovery.fetch_board(rows[0], get=lambda _: body + body)


def test_vals_new_product_is_identified_from_table_not_slug():
    c = discovery._candidate(discovery.BASE + '/new-product-v2', 'New Tool Benchmark v2')
    header = '<th>Rank</th><th>Model</th><th>Search Tool</th><th>Score</th>'
    entries = '<tr><td>1</td><td>Model A</td><td>Tool A</td><td>70%</td></tr><tr><td>2</td><td>Model A</td><td>Tool B</td><td>60%</td></tr>'
    result, data = discovery.fetch_board(c, get=lambda _: page(header=header, entries=entries))
    assert result['kind'] == 'products' and discovery.trusted(result)
    assert data['rows'][0][1] == 'Tool A · Model A'
