import pytest
from hm import public_ranks


def test_public_pages_use_real_sources():
    for kind, title in (("models", "模型榜"), ("products", "产品榜")):
        html = public_ranks.rank_html(kind)
        assert title in html and 'href="/"' in html and 'href="/models"' in html and 'href="/products"' in html
        assert 'https://' in html and '官方榜单' in html and '查看详情' in html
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
    assert '<dt>更新时间</dt><dd>未披露' in html and '2025-01-01' not in html
    assert 'id="test"' in html and 'href="#test"' in html


def test_static_navigation(monkeypatch):
    monkeypatch.setattr(public_ranks.directory, 'boards', lambda kind: [])
    html = public_ranks.rank_html('products', static=True)
    assert 'href="https://read.aistartups.cn/"' in html
    assert 'href="models.html"' in html and 'href="products.html"' in html


def test_only_four_facts_on_list_and_detail(monkeypatch):
    board = dict(id='sample', name='榜单甲', ranking='第 1 名 甲', publisher='机构甲', summary='简介甲', meaning='用途甲',
                 takeaway='结论甲', change='更新甲', updated='2025-02-01',
                 evidence='https://example.com/update', url='https://example.com/')
    monkeypatch.setattr(public_ranks.directory, 'boards', lambda kind: [board])
    for kind in ('models', 'products'):
        html = public_ranks.rank_html(kind)
        card, detail = html.split('<article class="detail"', 1)
        for value in ('榜单甲', '简介甲', '机构甲', '第 1 名 甲', '2025-02-01', 'https://example.com/update'):
            assert value in card and value in detail
        for part in (card,detail):
            assert part.count('<dt>') == 4
            assert all(label in part for label in ['发起人','比较内容','排名','更新时间'])
            assert all(old not in part for old in ['用途甲','结论甲','更新甲'])
        assert ('选底层模型' if kind == 'models' else '选现成工具') in html


def test_missing_card_fields_are_explicit(monkeypatch):
    monkeypatch.setattr(public_ranks.directory, 'boards', lambda kind: [dict(id='empty', name='空榜')])
    card = public_ranks.rank_html('models').split('<article class="detail"', 1)[0]
    assert '<dt>比较内容</dt><dd>未披露' in card
    assert '<dt>更新时间</dt><dd>未披露' in card
    assert '<dt>发起人</dt><dd>未披露' in card
    assert '见官方榜单' in card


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

    total = 0
    for kind in ('models', 'products'):
        boards = directory.boards(kind)
        parser = CardParser()
        parser.feed(public_ranks.rank_html(kind))
        assert len(parser.cards) == len(boards)
        total += len(boards)
        for board, card in zip(boards, parser.cards):
            text = ' '.join(card['text'])
            for field in ('name', 'summary', 'publisher'):
                assert board[field] and board[field] in text, (board['id'], field)
            assert board['evidence'] in card['links'], board['id']
            assert (board["ranking"] or "见官方榜单") in text
            assert board["url"] in card["links"]
            if board['updated']:
                assert board['updated'] in text and '更新时间' in text, board['id']
            else:
                assert '未披露' in text, board['id']
    assert total >= 13
