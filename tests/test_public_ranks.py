import pytest
from hm import public_ranks


def test_public_pages_use_validated_source():
    for kind, title in (("models", "模型榜"), ("products", "产品榜")):
        html = public_ranks.rank_html(kind)
        assert title in html and 'href="/"' in html and 'href="/models"' in html and 'href="/products"' in html
        assert "测试条件与来源" in html and "https://" in html
        assert '<script' not in html and 'rel="stylesheet"' not in html


def test_missing_data_and_unknown_kind(monkeypatch):
    def missing():
        raise FileNotFoundError()
    monkeypatch.setattr(public_ranks.site, "public_overall", missing)
    assert "暂无可展示" in public_ranks.rank_html("models")
    with pytest.raises(ValueError):
        public_ranks.rank_html("other")


def test_escape_content_and_ties(monkeypatch):
    board = dict(benchmark="<评测>", date="2025-01-01", metric="得分", note="<条件>", url="https://example.com/", source="来源", entries=[["<甲>", "", 2], ["乙", "", 2]])
    monkeypatch.setattr(public_ranks.site, "public_overall", lambda: {"model": board})
    html = public_ranks.rank_html("models")
    assert "&lt;甲&gt;" in html and "<甲>" not in html
    assert html.count('class="number">01') == 2
