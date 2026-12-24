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
    assert '更新 未披露' in html and '2025-01-01' not in html
    assert 'id="test"' in html and 'href="#test"' in html


def test_static_navigation(monkeypatch):
    monkeypatch.setattr(public_ranks.directory, 'boards', lambda kind: [])
    html = public_ranks.rank_html('products', static=True)
    assert 'href="https://read.aistartups.cn/"' in html
    assert 'href="models.html"' in html and 'href="products.html"' in html
