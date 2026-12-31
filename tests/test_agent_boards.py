"""重复任务表从原文、历史线索、飞书回读到读报。样本取自 MICAR-bench v1 表 2。"""
import json
import sys

import pytest

from hm import board_library, board_sources, board_sync, public_ranks, public_reader
from hm import reader_setup, research_queue
from tests.test_reader_discovery import MODEL, STAMP, publish, workspace

URL = 'https://arxiv.org/abs/2612.48363'
META = '<meta property="og:url" content="' + URL + 'v1">'
ROWS = [
    ('Qwen3.8-27B', '75.9', '87.8', '58.8'),
    ('Qwen3.8-Flash-Next', '69.6', '87.5', '43.3'),
    ('MiMo-V2.6-Pro', '54.5', '74.2', '26.3'),
    ('MiMo-V2.6-Flash', '43.8', '74.9', '15.0'),
    ('Qwen3.5-397B-A17B', '42.4', '65.1', '20.0'),
    ('Qwen3.6-35B-A3B ‡ ', '17.9', '25.8', '11.8'),
    ('Qwen3.5-4B ‡ ', '7.5', '11.4', '3.9'),
    ('GPT-5.6-SOL', '76.5', '88.1', '58.1'),
]


def table(items=ROWS):
    def tr(*cells):
        return '<tr>' + ''.join(f'<td>{c}</td>' for c in cells) + '</tr>'
    head = tr('System (model@agent)', 'Weights', 'Scale', 'Avg@5 ↑', 'Pass@5 ↑', 'Pass^5 ↑')
    rows = ''.join(tr(name+'@NaiveAgent', '–', '–', avg, once, every)
                   for name, avg, once, every in items)
    other = tr('GPT-5.6-SOL@Codex', 'Closed', 'Undisclosed', '86.3', '93.3', '75.2')
    return f"""<title>MICAR-bench: Cockpit</title>arXiv:2612.48363v1 [cs.AI] 30 Dec 2026
    <p>Coverage (Pass@5), repeatability (Pass^5).</p><figure id="S4.T2">
    <figcaption>Pooled results on 1,000 tasks with five runs per task.
    Pass@5 and Pass^5 are aggregated at the task level.</figcaption>
    <table>{head}{rows}{other}</table>‡ Thinking was disabled for these runs.</figure>"""


def test_unverified_news_to_board_and_back(monkeypatch, tmp_path):
    api = workspace(monkeypatch)
    row = api.data[board_library.NEWS][0]
    row.update(标题='MICAR-bench: Multi-scenario Intelligent Cockpit Agent Reasoning Benchmark',
               原始链接=URL, 中文标题='MICAR-bench 测试车载助手',
               摘要='We introduce MICAR-bench, a benchmark for in-car agents. We evaluate eight language models on 1,000 tasks. The best configuration succeeds in all five runs on 75.2% of tasks.',
               事实摘录='最佳配置在 75.2% 的任务上五次运行全部成功。',
               中文摘要='MICAR-bench 用 1,000 项中文任务测试八款语言模型。最佳配置在 75.2% 的任务上五次运行全部成功。')
    monkeypatch.setattr(board_sources, 'get', lambda u: META if u == URL else '')
    assert board_library.sync(api)['新收录'] == 0
    old = research_queue.read_note(row)
    assert old['missing'] and old['next'] > STAMP
    row['入榜记录'] = json.dumps(dict(old, parser=2))
    monkeypatch.setattr(board_sources, 'get', lambda u: META if u == URL else table())
    stats = board_library.sync(api, verify=True)
    key = board_sources._id(board_sources.MICAR_PAPER)
    assert stats['新收录'] == 1 and stats['已关联论文榜'] == {key: 8}
    assert row['关联榜单'] == 'MICAR-bench' and not row['新榜线索']
    assert row['我的想法'] == '仅供主编创作' and row['晚上聊']
    saved = api.data[MODEL][-1]
    assert saved['发起人'] == '清华大学、小米' and saved['更新时间'] == '2026-12-30'
    assert saved['收录状态'] == '论文快照' and '75.2%' in saved['适用局限']
    _, item = board_sync.decode_auto(saved, 'models')
    assert item['rows'][:2] == [[1, 'Qwen3.8-27B', '58.8%'], [2, 'GPT-5.6-SOL', '58.1%']]
    assert item['rows'][-1] == [8, 'Qwen3.5-4B（关闭思考）', '3.9%']
    assert '75.2%' not in saved['排名与成绩'] and 'NaiveAgent' in saved['比较内容']
    api.writes.clear()
    assert not board_library.sync(api)['查证线索'] and not api.writes
    publish(api, tmp_path)
    page = public_reader._page(public_reader._index(tmp_path/'public.json'), '')
    cat = public_reader._catalog(tmp_path/'standings.json')
    s = public_reader._links(page, cat)['events'][0]['sources'][0]
    assert s['boards'] == [dict(id=key, kind='models', name='MICAR-bench', count=8)]
    html = public_ranks.rank_html('models', snapshot=tmp_path/'standings.json')
    assert '清华大学、小米' in html and f'id="{key}"' in html and '58.8%' in html


@pytest.mark.parametrize('change', [
    lambda t: t.replace('Pass^5 ↑', 'Pass@5 ↑'),
    lambda t: t.replace('58.8', '92.1'),
    lambda t: t.replace('87.8', '–'),
    lambda t: t.replace('‡ Thinking was disabled for these runs.', ''),
    lambda t: t.replace('@Codex', '@NaiveAgent'),
    lambda t: t.replace('Qwen3.5-4B', 'Qwen3.8-27B'),
    lambda t: t.replace('1,000 tasks', '900 tasks'),
    lambda t: t.replace('2612.48363v1', '2612.48363v2'),
    lambda t: table(ROWS[1:]),
])
def test_changed_group_or_unclear_metrics_do_not_publish(change):
    assert board_sources.discover_source({'原始链接': URL+'v1'}, get=lambda _: change(table())) == []


def test_other_paper_and_changed_values_are_read_from_the_table():
    page = table().replace('MICAR-bench', 'OtherBench').replace('58.1', '59.6')
    source = {'原始链接': 'https://arxiv.org/abs/2612.12345v2'}
    c, = board_sources.discover_source(source, get=lambda _: page)
    b, data = board_sources.fetch(c, get=lambda _: page)
    assert b['name'] == 'OtherBench' and '小米' not in b['summary']
    assert data['rows'][0] == [1, 'GPT-5.6-SOL', '59.6%']
    ambiguous = page.replace('</table>', page[page.index('<tr><td>Qwen'):page.index('<tr><td>GPT-5.6-SOL@Codex')].replace('NaiveAgent', 'Codex') + '</table>')
    assert not board_sources.discover_source(source, get=lambda _: ambiguous)


def test_recheck_uses_existing_tables_only(monkeypatch, tmp_path):
    event = tmp_path / 'push.json'
    event.write_text(json.dumps({'head_commit': {'message': '[reader-setup] [board-recheck] 检查论文榜'}}))
    monkeypatch.setenv('GITHUB_EVENT_NAME', 'push')
    monkeypatch.setenv('GITHUB_EVENT_PATH', str(event))
    monkeypatch.setattr(sys, 'argv', ['hm.reader_setup', '--apply'])
    monkeypatch.setattr(reader_setup, 'Feishu', lambda: object())
    calls = []
    monkeypatch.setattr(board_library, 'sync', lambda api, **kw: calls.append(kw) or {})
    assert reader_setup.main() == 0 and calls == [dict(checked=set(), verify=True)]
