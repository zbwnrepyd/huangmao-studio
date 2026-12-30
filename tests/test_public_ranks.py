from html import unescape
import pytest
from hm import board_feed, board_sync, public_ranks, public_reader


def test_public_pages_use_real_sources():
    for kind, title in (("models", "模型榜"), ("products", "产品榜")):
        html = public_ranks.rank_html(kind)
        assert title in html and 'href="/"' in html and 'href="/models"' in html and 'href="/products"' in html
        assert 'https://' in html and '官方榜单' in html and '全部排名' in html
        assert '<div id="tools" hidden>' in html
        assert '最近更新' in html and '黄毛精选' in html and '最新收录' in html
        assert 'rel="stylesheet"' not in html


def test_missing_data_and_unknown_kind(monkeypatch):
    def missing(kind):
        raise FileNotFoundError()
    monkeypatch.setattr(public_ranks.directory, 'boards', missing)
    assert '暂无可展示' in public_ranks.rank_html('models')
    with pytest.raises(ValueError):
        public_ranks.rank_html('other')


def test_escape_content_and_reject_unsafe_links(monkeypatch):
    board = dict(id='test', name='<榜单>', summary='<测试>', category='分类', publisher='机构', url='javascript:alert(1)', evidence='https://example.com/?a=1&b=2', updated='', checked='2025-01-01', featured=True)
    monkeypatch.setattr(public_ranks.directory, 'boards', lambda kind: [board])
    html = public_ranks.rank_html('models')
    assert '&lt;榜单&gt;' in html and '<榜单>' not in html
    assert 'href="javascript:' not in html and 'https://example.com/?a=1&amp;b=2' in html
    assert '未披露' not in html and '2025-01-01' not in html
    assert 'id="test"' in html and 'href="#test"' in html


def test_static_navigation(monkeypatch):
    monkeypatch.setattr(public_ranks.directory, 'boards', lambda kind: [])
    html = public_ranks.rank_html('products', static=True)
    assert 'href="https://read.aistartups.cn/"' in html
    assert 'href="models.html"' in html and 'href="products.html"' in html


def test_task_and_summary_first_then_ranking_and_sources(monkeypatch):
    board = dict(id='sample', name='榜单甲', ranking='第 1 名 甲', publisher='机构甲', summary='简介甲', meaning='用途甲',
                 takeaway='结论甲', change='更新甲', updated='2025-02-01',
                 evidence='https://example.com/update', url='https://example.com/')
    monkeypatch.setattr(public_ranks.directory, 'boards', lambda kind: [board])
    for kind in ('models', 'products'):
        html = public_ranks.rank_html(kind)
        listing, detail = html.split('<article class="detail"', 1)
        card = listing.split('<article class="board"', 1)[1].split('<h2>', 1)[1].split('</article>', 1)[0]
        assert 'href="#sample"' in card
        for value in ('榜单甲', '简介甲'):
            assert value in card and value in detail
        for value in ('第 1 名 甲', '2025-02-01', 'https://example.com/update'):
            assert value not in card and value in detail
        assert '机构甲' in detail
        assert all(old not in html for old in ('用途甲', '结论甲', '更新甲'))


def test_empty_card_does_not_invent_missing_facts(monkeypatch):
    monkeypatch.setattr(public_ranks.directory, 'boards', lambda kind: [dict(id='empty', name='空榜')])
    html = public_ranks.rank_html('models')
    assert '空榜' in html and 'href="#empty"' in html
    assert all(x not in html for x in ('未披露', '见官方榜单', '官方榜单 ↗', '<table>'))


def test_latest_boards_only_show_short_public_copy(monkeypatch):
    boards = [dict(id=f'board-{i}', kind='models' if i % 2 else 'products', name=f'榜单{i}',
                   summary='听懂声音</a>', added='2026-01-01' if i == 0 else '2026-01-02',
                   publisher='作者', evidence='https://example.com/detail') for i in range(6)]
    monkeypatch.setattr(board_sync, 'load', lambda path: {b['id']: {'disabled': i == 1} for i,b in enumerate(boards)})
    monkeypatch.setattr(board_feed, 'catalog', lambda: boards)
    html = public_reader._catalog(None, newest=True)
    assert html.count('<a ') == 3
    assert '/products?from=reader#board-2' in html and '/models?from=reader#board-3' in html
    assert '听懂声音&lt;/a&gt;' in html
    assert all(x not in html for x in ('榜单0', '榜单1', '榜单5', '作者', 'example.com'))
    assert public_ranks.latest_boards([]) == ''


def test_all_real_cards_show_catalog_content_without_search_attributes():
    from html.parser import HTMLParser
    from hm import directory

    class CardParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.cards = []
            self.card = None
            self.depth = 0

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == 'article' and 'board' in attrs.get('class', '').split():
                self.card = {'text': [], 'links': []}
                self.depth = 1
            elif self.card is not None:
                if tag not in {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}:
                    self.depth += 1
                if tag == 'a':
                    self.card['links'].append(attrs.get('href'))

        def handle_endtag(self, tag):
            if self.card is not None:
                self.depth -= 1
                if self.depth == 0:
                    self.cards.append(self.card)
                    self.card = None

        def handle_data(self, data):
            if self.card is not None:
                self.card['text'].append(data)

    baseline = board_sync.baseline()
    total = 0
    for kind in ('models', 'products'):
        boards = directory.boards(kind)
        parser = CardParser()
        page = public_ranks.rank_html(kind)
        parser.feed(page)
        assert len(parser.cards) == len(boards)
        total += len(boards)
        for board, card in zip(boards, parser.cards):
            text = ' '.join(card['text'])
            for field in ('name', 'summary'):
                assert board[field] and board[field] in text, (board['id'], field)
            assert card['links'] == ['#' + board['id']]
            item = baseline[board['id']]
            detail = unescape(page.split(f'<article class="detail" id="{board["id"]}">', 1)[1].split('</article>', 1)[0])
            for field in ('name', 'summary', 'publisher', 'url'):
                assert board[field] and board[field] in detail, (board['id'], field)
            assert (item["updated"] or item['checked'][:10]) in detail
            assert item['rows'][0][1] not in text
            assert detail.count('<tr data-vendor=') == len(item['rows'])
            for rank, model, score in item['rows']:
                assert f'<td>{rank}</td><td>{model}</td><td>{score}</td>' in detail
    assert total >= 32
