import json

import pytest

from hm import site


@pytest.fixture
def news_file(tmp_path, monkeypatch):
    path = tmp_path / "news.json"
    monkeypatch.setattr(site, "NEWS", path)

    def write(data):
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    return write


@pytest.fixture
def item():
    return {"kind": "model", "category": "coding", "date": "2026-01-01",
            "title": "公开动态", "summary": "动态摘要", "source": "来源名称",
            "url": "https://example.org/news"}


def build():
    snapshot = json.loads(site.SNAPSHOT.read_text(encoding="utf8"))
    return site.build_public(snapshot)


def test_news_are_public_and_sorted_newest_first(news_file, item):
    newer = dict(item, kind="product", category="research", date="2026-02-01")
    news_file([item, newer])
    assert build()["news"] == [newer, item]


@pytest.mark.parametrize("changes", [
    {"kind": "other"}, {"category": "research"}, {"date": "2026-2-01"},
    {"date": "2026-02-30"}, {"title": ""}, {"source": None},
    {"url": "http://example.org"}, {"url": "https://user@example.org"},
    {"url": "https://127.0.0.1/"}, {"url": "https://host.localhost/"},
    {"url": "https://example.org\\@evil.test/"}, {"extra": "private"},
])
def test_rejects_invalid_news(news_file, item, changes):
    news_file([dict(item, **changes)])
    with pytest.raises(ValueError):
        build()


def test_rejects_duplicate_and_non_array(news_file, item):
    for invalid in ([item, item.copy()], {"items": [item]}):
        news_file(invalid)
        with pytest.raises(ValueError):
            build()


def test_overall_preserves_source_values_and_ties(tmp_path, monkeypatch, news_file):
    sample = {
        kind: {"benchmark": "示例评测", "date": "2025-01-01", "source": "示例来源",
               "url": "https://example.org/", "metric": "示例指标", "note": "测试样本",
               "entries": [["样本甲", "条件甲", 73.25], ["样本乙", "条件乙", 61.125],
                           ["样本丙", "条件丙", 61.125]]}
        for kind in ("model", "product")
    }
    path = tmp_path / "overall.json"
    path.write_text(json.dumps(sample, ensure_ascii=False), encoding="utf8")
    monkeypatch.setattr(site, "OVERALL", path)
    news_file([])
    public = build()
    assert public["overall"] == sample
    assert public["news"] == []


@pytest.mark.parametrize("change", ["extra", "kind", "date", "url", "duplicate", "order", "score", "entry"])
def test_rejects_invalid_overall(tmp_path, monkeypatch, change):
    data = json.loads(site.OVERALL.read_text(encoding="utf8"))
    board = data["product"]
    if change == "extra":
        board["private"] = "unexpected"
    elif change == "kind":
        data["other"] = data.pop("model")
    elif change == "date":
        board["date"] = "2026-2-01"
    elif change == "url":
        board["url"] = "https://127.0.0.1/"
    elif change == "duplicate":
        board["entries"][1][0] = board["entries"][0][0]
    elif change == "order":
        board["entries"].reverse()
    elif change == "score":
        board["entries"][0][2] = True
    else:
        board["entries"][0].append("extra")
    path = tmp_path / "overall.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    monkeypatch.setattr(site, "OVERALL", path)
    with pytest.raises(ValueError):
        build()
