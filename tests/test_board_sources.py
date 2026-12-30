import pytest
from hm import board_discovery as d, board_sources as s

# 以公开表 3 中七个模型的全量分数构造最小表格，子集数值只用于检验列选择。
SCORES = [('MiMo-V2.6-Flash', '55.6'), ('Gemini-3.8-Live', '45.8'), ('Qwen3-Omni-30B', '43.9'),
          ('Step-Audio-R1.1', '43.7'), ('Phi-4-MM', '11.1'), ('Qwen2.5-Omni-7B', '6.2'), ('Kimi-Audio-7B', '5.9')]
HEAD = 'Model|Open|Params|F1|R|P|FAR ↓|F1|R|P|FAR ↓'
ROWS = ['Human (majority)|-|-|73.5|75.3|73.0|5.0|-|-|-|-'] + [
    f'{model}|-|-|1|2|3|4|{score}|5|6|7' for model, score in SCORES]
OFFICIAL = ('condition A, five policies, every clip (2254)\n' +
            '\n'.join('|' + line + '|' for line in [HEAD, '|'.join(['---'] * 11),
                                                  ' | | |*labelled*| | | |*all*| | | ', *ROWS]))
PAPER = ('<figure id="S4.T3"><table><tr><th>523</th><th>2254</th></tr>' +
         ''.join('<tr><td>' + line.replace('|', '</td><td>') + '</td></tr>'
                 for line in [HEAD.replace('F1', 'F1 ↑'), *ROWS]) +
         '</table><figcaption>Main results with audio input (A), macro action F1 over five policies.</figcaption></figure>')


def test_aac_official_and_paper_agree():
    c = d.discover_source({'原始链接': 'https://arxiv.org/abs/2612.40235v1', '信源编号':'news'})[0]
    assert d.trusted(c)
    official = OFFICIAL
    paper = PAPER
    b, data = d.fetch_board(c, get=lambda _: official)
    def unavailable(url):
        if url == s.AAC_RAW:
            raise OSError('offline')
        return paper
    pb, pdata = d.fetch_board(c, get=unavailable)
    assert data == pdata and len(data['rows']) == 7
    assert data['rows'][0] == [1, 'MiMo-V2.6-Flash', '55.6']
    assert '论文快照' in pb['rank_basis'] and '论文快照' not in b['rank_basis']
    assert not d.trusted(dict(c, evidence='https://evil.test'))


@pytest.mark.parametrize('old,new', [('condition A','condition C'), ('every clip (2254)','every clip (523)'), ('*all*','*all?*'), ('55.6','-'), ('Gemini-3.8-Live','MiMo-V2.6-Flash')])
def test_aac_rejects_bad_or_ambiguous_data(old,new):
    c = d.discover_source({'原始链接':s.AAC_URL})[0]
    page = OFFICIAL.replace(old,new)
    with pytest.raises(ValueError):
        d.fetch_board(c,get=lambda _:page)


def test_generic_paper_requires_explicit_group_and_version():
    page = '''<figure id="S1.T1"><table><tr><th>Model</th><th>Score ↑</th></tr>
    <tr><td>A</td><td>4</td></tr><tr><td>B</td><td>3</td></tr></table>
    <figcaption>Benchmark version v1.0, score on all tasks.</figcaption></figure>'''
    c = d.discover_source({'原始链接':'https://arxiv.org/abs/2601.12345v1'},get=lambda _:page)[0]
    b, data = d.fetch_board(c,get=lambda _:page)
    assert data['rows'] == [[1,'A','4'], [2,'B','3']]
    assert '论文快照' in b['rank_basis']
    assert not d.discover_source({'原始链接':'https://arxiv.org/abs/2601.12345v1'},get=lambda _:page.replace('version v1.0',''))
    assert not d.discover_source({'原始链接':'https://evil.test/abs/2601.12345v1'},get=lambda _:pytest.fail('不应访问'))
    assert not d.trusted(dict(c,url='https://arxiv.org/html/2601.12345v1#S1.T2'))

@pytest.mark.parametrize('extension,content', [
    ('md', '| Model | Score ↑ |\n| --- | --- |\n| A | 8 |\n| B | 7 |'),
    ('csv', 'Model,Score ↑\nA,8\nB,7\n'),
    ('json', '[{"model":"A","score":8},{"model":"B","score":7}]'),
    ('html', '<table><tr><th>Model</th><th>Score ↑</th></tr><tr><td>A</td><td>8</td></tr><tr><td>B</td><td>7</td></tr></table>'),
])
def test_project_official_data_precedes_paper(extension, content):
    paper = '''<a href="https://github.com/org/bench">Official project</a>
    <figure id="S1.T1"><table><tr><th>Model</th><th>Score ↑</th></tr>
    <tr><td>A</td><td>4</td></tr><tr><td>B</td><td>3</td></tr></table>
    <figcaption>Benchmark version v1.0, score on all tasks.</figcaption></figure>'''
    readme = f'Leaderboard version v1.0\n[Leaderboard](results.{extension})'
    def read(url):
        if 'arxiv.org' in url:
            return paper
        if url.endswith('README.md'):
            return readme
        assert url.endswith('results.' + extension)
        return content
    c = d.discover_source({'原始链接':'https://arxiv.org/html/2601.12345v1'}, get=read)[0]
    board, data = d.fetch_board(c,get=read)
    assert data['rows'] == [[1,'A','8'], [2,'B','7']]
    assert board['official_url'].endswith('results.' + extension)
    assert '官方榜' in board['rank_basis']
    with pytest.raises(ValueError):
        d.fetch_board(c,get=lambda url: readme.replace('v1.0','v2.0') if url.endswith('README.md') else read(url))


def test_unversioned_arxiv_and_products():
    paper = """<figure id="S1.T1"><table><tr><th>Product</th><th>Score ↑</th></tr>
    <tr><td>A</td><td>4</td></tr><tr><td>B</td><td>3</td></tr></table>
    <figcaption>Benchmark version v1.0, all tasks.</figcaption></figure>"""
    urls = []
    def read(url):
        urls.append(url)
        if url.endswith('/abs/2601.12345'):
            return '<meta property="og:url" content="https://arxiv.org/abs/2601.12345v3"><a href="/abs/2601.12345v1">v1</a>'
        return paper
    c = d.discover_source({'原始链接':'https://arxiv.org/abs/2601.12345'},get=read)[0]
    assert c['kind'] == 'products' and 'v3#' in c['url']
    assert d.fetch_board(c,get=read)[1]['rows'][0] == [1,'A','4']
    assert not d.trusted(dict(c, official_url='https://evil.test/a.csv'))


def test_official_failure_does_not_replace_snapshot():
    c = d.discover_source({'原始链接':s.AAC_URL})[0]
    c['official_url'] = s.AAC_RAW
    def offline(url):
        raise OSError('offline')
    with pytest.raises(OSError):
        d.fetch_board(c,get=offline)


def test_multicolumn_requires_explicit_primary_metric():
    paper = '''<title>DemoBench: Test</title><figure id="S1.T1"><table>
    <tr><th>Model</th><th>Accuracy ↑</th><th>F1 ↑</th></tr>
    <tr><td>A</td><td>4</td><td>3</td></tr><tr><td>B</td><td>3</td><td>4</td></tr></table>
    <figcaption>Benchmark version v1.0, primary metric is accuracy.</figcaption></figure>'''
    source = {'原始链接':'https://arxiv.org/abs/2601.12345v1'}
    c = d.discover_source(source,get=lambda _:paper)[0]
    assert c['name'] == 'DemoBench'
    assert d.fetch_board(c,get=lambda _:paper)[1]['rows'][0] == [1,'A','4']
    assert not d.discover_source(source,get=lambda _:paper.replace('primary metric is accuracy','results'))
    assert not d.discover_source(source,get=lambda _:paper.replace('<td>3</td><td>4</td>','<td>-</td><td>4</td>'))


@pytest.mark.parametrize('extension,content', [
    ('csv', 'Rank,Model,Score\n1,A,90\n1,B,89\n3,C,80\n'),
    ('json', '[{"rank":1,"model":"A","score":90},{"rank":1,"model":"B","score":89},{"rank":3,"model":"C","score":80}]'),
    ('md', '| Rank | Model | Score |\n| --- | --- | --- |\n| 1 | A | 90 |\n| 1 | B | 89 |\n| 3 | C | 80 |'),
])
def test_official_explicit_rank_is_preserved(extension, content):
    paper = '''<a href="https://github.com/org/bench">Official project</a>
    <figure id="S1.T1"><table><tr><th>Model</th><th>Score ↑</th></tr>
    <tr><td>A</td><td>4</td></tr><tr><td>B</td><td>3</td></tr></table>
    <figcaption>Benchmark version v1.0, all tasks.</figcaption></figure>'''
    def read(url):
        if 'arxiv.org' in url: return paper
        if url.endswith('README.md'): return f'Leaderboard version v1.0\n[Leaderboard](results.{extension})'
        return content
    c = d.discover_source({'原始链接':'https://arxiv.org/abs/2601.12345v1'}, get=read)[0]
    assert d.fetch_board(c, get=read)[1]['rows'] == [[1,'A','90'], [1,'B','89'], [3,'C','80']]


def test_generic_rank_and_unit_validation():
    paper = '''<figure id="S1.T1"><table><tr><th>Rank</th><th>Model</th><th>Score ↑</th></tr>
    <tr><td>1</td><td>A</td><td>4</td></tr><tr><td>1</td><td>B</td><td>3</td></tr></table>
    <figcaption>Benchmark version v1.0, all tasks.</figcaption></figure>'''
    source = {'原始链接':'https://arxiv.org/abs/2601.12345v1'}
    c = d.discover_source(source, get=lambda _:paper)[0]
    assert d.fetch_board(c, get=lambda _:paper)[1]['rows'] == [[1,'A','4'],[1,'B','3']]
    for bad in (paper.replace('<td>3</td>', '<td>3%</td>'), paper.replace('<td>B</td>', '<td></td>'), paper.replace('<th>Score ↑</th>', '<th>Setting</th>')):
        assert not d.discover_source(source, get=lambda _:bad)


def test_author_project_page_and_mixed_units():
    paper = '''<a href="https://author.github.io/bench/">Project page</a>
    <figure id="S1.T1"><table><tr><th>Product</th><th>Score ↑</th></tr>
    <tr><td>A</td><td>4</td></tr><tr><td>B</td><td>3</td></tr></table>
    <figcaption>Benchmark version v1.0, all tasks.</figcaption></figure>'''
    site = '''<h1>Leaderboard version v1.0</h1><table>
    <tr><th>Rank</th><th>Product</th><th>Score</th></tr>
    <tr><td>1</td><td>A</td><td>90%</td></tr><tr><td>1</td><td>B</td><td>89%</td></tr></table>'''
    def read(url): return paper if 'arxiv.org' in url else site
    c = d.discover_source({'原始链接':'https://arxiv.org/abs/2601.12345v1'}, get=read)[0]
    b, data = d.fetch_board(c, get=read)
    assert data['rows'] == [[1, 'A', '90%'], [1, 'B', '89%']]
    assert b['official_url'] == 'https://author.github.io/bench/'
    assert d.trusted(b)
    with pytest.raises(ValueError):
        d.fetch_board(c, get=lambda url: paper if 'arxiv.org' in url else site.replace('89%', '89'))


def test_named_overall_uses_only_matching_project_data_without_running_code():
    source = {'原始链接': 'https://arxiv.org/abs/2612.12345v1', '信源编号': 'papers'}
    paper = """<title>ToolWalk: Agent tasks</title>
    <a href="https://toolwalk.github.io/">Project page</a>
    <figure id="S2.T1"><figcaption>Results on the ToolWalk benchmark. We report the overall score.</figcaption>
    <table><tr><th></th><th>Evaluation</th><th>Rollout Statistics</th></tr>
    <tr><th>Model</th><th>Overall ↑</th><th>Visual ↑</th><th>Turns</th></tr>
    <tr><td>M1</td><td>71.93</td><td>61</td><td>100</td></tr>
    <tr><td>M2</td><td>69.22</td><td>80</td><td>90</td></tr></table></figure>"""
    site = """<a href="https://arxiv.org/abs/2612.12345">Paper</a>
    <button data-rank-key="overall">Overall</button><script defer src="results.js"></script>"""
    static = '''const models = [["M1",71.93,61,100],["M2",69.22,80,90]];
    const metrics = {overall: {index: 1, name: "Overall score"}}; throw new Error("不执行");'''
    def read(url):
        if 'arxiv.org' in url:
            return paper
        return static if url.endswith('.js') else site
    c = d.discover_source(source, get=read)[0]
    b, data = d.fetch_board(c, get=read)
    assert b['name'] == 'ToolWalk' and b['official_url'] == 'https://toolwalk.github.io/'
    assert data['rows'] == [[1, 'M1', '71.93'], [2, 'M2', '69.22']]
    for invalid in ('subset', 'ablation', 'pilot'):
        assert not d.discover_source(source, get=lambda _: paper.replace('Results', invalid))
    with pytest.raises(ValueError):
        d.fetch_board(b, get=lambda url: read(url).replace('71.93', '80.5') if url.endswith('.js') else read(url))
    assert '论文快照' in d.fetch_board(c, get=lambda u: read(u).replace('Project page', 'citation'))[0]['rank_basis']
