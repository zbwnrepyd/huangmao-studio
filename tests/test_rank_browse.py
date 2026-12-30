from hm.rank_vendors import vendor


def test_models_use_known_prefixes():
    assert vendor('models', 'any', 'Claude Sonnet 4') == 'Anthropic'
    assert vendor('models', 'any', 'Gemini 2.5 Pro') == 'Google'
    assert vendor('models', 'any', 'Unlisted Model') == ''


def test_products_do_not_treat_base_model_as_vendor():
    assert vendor('products', 'swe-verified', 'TRAE (Claude 3.7 Sonnet)') == '字节跳动'
    assert vendor('products', 'unknown', 'A tool (Claude 3.7 Sonnet)') == ''
    assert vendor('products', 'music-listeners', 'Suno') == 'Suno'


def test_related_news_is_optional_and_escaped(monkeypatch):
    from hm import public_ranks
    board = dict(id='test', name='测试榜', publisher='机构', category='任务')
    monkeypatch.setattr(public_ranks.directory, 'boards', lambda kind: [board])
    monkeypatch.setattr(public_ranks.board_sync, 'load', lambda snapshot: {})
    assert '相关新闻' not in public_ranks.rank_html('models')
    html = public_ranks.rank_html('models', related={'test': [
        {'title': '<报道>', 'url': 'https://example.com/article'},
        {'title': '危险', 'url': 'javascript:alert(1)'},
    ]})
    assert '相关新闻' in html and '&lt;报道&gt;' in html
    assert 'href="https://example.com/article"' in html
    assert 'href="javascript:' not in html


def test_detail_puts_rankings_before_guides_and_exposes_sources(monkeypatch):
    from hm import public_ranks
    board = dict(id='auto-sample', kind='models', name='样本榜', publisher='机构', category='任务',
                 source_id='public-research', url='https://example.com/',
                 evidence='https://example.com/paper', official_url='https://example.com/table',
                 rank_basis='论文快照', method='方法说明', limits='局限')
    item = {'board': board, 'rows': [(1, 'GPT-4', '80'), (2, 'Claude', '70')],
            'updated': '', 'checked': '2026-01-01'}
    monkeypatch.setattr(public_ranks.directory, 'boards', lambda kind: [])
    monkeypatch.setattr(public_ranks.board_sync, 'load', lambda snapshot: {'auto-sample': item})
    html = public_ranks.rank_html('models')
    detail = html.split('<article class="detail"', 1)[1]
    assert detail.index('全部排名') < detail.index('评测方法与适用范围')
    assert 'https://example.com/table' in detail and '官方原始成绩表' in detail
    assert 'https://example.com/paper' in detail and '论文出处' in detail
    assert detail.count('机构简介') == 0
