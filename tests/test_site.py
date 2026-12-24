import json

import pytest

from hm import site, store


@pytest.fixture
def snapshot():
    return json.loads(site.SNAPSHOT.read_text(encoding="utf-8"))


def test_public_payload_preserves_both_benchmarks_and_exact_model_aliases(snapshot):
    public = site.build_public(snapshot)
    assert public["asOf"] == snapshot["asOf"]
    assert len(public["dictionary"]) == 10
    dictionary_ids = {entry["id"] for entry in public["dictionary"]}
    assert len(dictionary_ids) == 10
    assert {site.SWE, site.METR} <= dictionary_ids

    results = public["results"]
    assert len(results) == len(snapshot["rows"])
    assert {(row["benchmark"], row["metric"], row["unit"]) for row in results} == {
        (site.SWE, "resolved", "%"),
        (site.METR, "p50", "分钟"),
        (site.METR, "p80", "分钟"),
    }
    exact = [
        row for row in results
        if (row["benchmark"], row["rawModel"]) in {
            (site.SWE, "GPT 5.2"), (site.METR, "gpt_5_2")
        }
    ]
    assert {row["benchmark"] for row in exact} == {site.SWE, site.METR}
    assert {(row["modelKind"], row["modelId"]) for row in exact} == {("mapped", "gpt-5-2")}

    # 榜单泛称不足以关联到研究数据中有日期标识的任何一个版本。
    same_name = [
        row for row in results
        if row["benchmark"] == site.SWE and row["rawModel"] == "Claude 3.5 Sonnet"
    ]
    assert len(same_name) == 11
    for row in same_name:
        assert row["modelKind"] == "unmapped"
        assert not row["companyId"]
        assert not row["modelId"] or row["modelId"].startswith("raw-")

    for raw_name, kind in (("Undisclosed", "undisclosed"), ("Multiple", "multiple")):
        group = [row for row in results if row["rawModel"] == raw_name]
        assert group
        assert all(row["modelKind"] == kind and not row["modelId"] for row in group)


def test_public_build_has_no_reader_data_or_local_workspace_storage(snapshot, tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("静态预览和公开构建不应读取工作室数据库")

    monkeypatch.setattr(site, "Store", forbidden, raising=False)
    monkeypatch.setattr(store, "Store", forbidden)
    snapshot["rows"][0]["我的想法"] = "只供本机读报的编辑笔记"
    public_dir = tmp_path / "public"
    demo_dir = tmp_path / "preview"
    site.build(snapshot, public_dir)
    site.build(snapshot, demo_dir, include_demo=True)

    index = (public_dir / "index.html").read_text(encoding="utf-8")
    assert index == (public_dir / "models.html").read_text(encoding="utf-8")
    assert '榜单目录' in index and 'products.html' in index
    assert '榜单目录' in (public_dir / "products.html").read_text(encoding="utf-8")
    public_page = (public_dir / "archive.html").read_text(encoding="utf-8")
    public_data = (public_dir / "benchmarks.json").read_text(encoding="utf-8")
    demo_reader = (demo_dir / "index.html").read_text(encoding="utf-8")
    demo_archive = (demo_dir / "benchmarks.html").read_text(encoding="utf-8")
    stories = json.loads((site.WEB / "stories.json").read_text(encoding="utf-8"))

    assert "window.HM_DATA =" in public_page
    assert '<a href="#home">评测词典</a>' not in public_page
    assert '<a href="#models">模型库</a>' not in public_page
    assert '<a href="#compare">对比</a>' not in public_page
    assert 'function compare(' not in public_page
    assert 'function modelPage(' not in public_page
    assert '<noscript><p>榜单需要启用 JavaScript' in public_page
    assert '<a href="#home">评测词典</a>' in demo_archive
    assert "window.HM_READER =" in demo_reader
    assert "hm-research-v1" in demo_archive
    assert "window.HM_DATA =" in demo_archive
    for title in [story["title"] for story in stories]:
        assert title in demo_reader
        assert title not in public_page + public_data
    for marker in ("hm-research-v1", "HM_LINKS", "HM_READER", "我的想法", "只供本机读报的编辑笔记"):
        assert marker not in public_page + public_data
    assert json.loads(public_data) == site.build_public(snapshot)


def test_rejects_duplicate_benchmark_records(snapshot):
    raw = snapshot["rows"][0]
    duplicate = dict(raw, value=raw["value"] - 1)
    with pytest.raises(ValueError, match="重复"):
        site.build_public(dict(snapshot, rows=[raw, duplicate]))


def test_build_escapes_inline_data_without_changing_raw_json(snapshot, tmp_path):
    text = "条件 </script> & <样例>"
    raw = dict(snapshot["rows"][0], conditions=text)
    site.build(dict(snapshot, rows=[raw]), tmp_path)
    page = (tmp_path / "archive.html").read_text(encoding="utf-8")
    data = (tmp_path / "benchmarks.json").read_text(encoding="utf-8")
    assert text not in page
    inline = page.split("window.HM_DATA = ", 1)[1]
    assert r"\u003c/script\u003e \u0026 \u003c样例\u003e" in inline
    decoded, _ = json.JSONDecoder().raw_decode(inline)
    assert decoded == json.loads(data)
    assert decoded["results"][0]["conditions"] == text


def test_news_validates_registry_before_filtering_unavailable_categories(monkeypatch, tmp_path):
    registered = {"model": [{"id": "coding"}], "product": [{"id": "audio"}]}
    (tmp_path / "categories.json").write_text(json.dumps(registered), encoding="utf8")
    monkeypatch.setattr(site.ranks, "ROOT", tmp_path)
    news = [{"kind": "model", "category": "coding", "date": "2026-01-01",
             "title": "动态", "summary": "摘要", "source": "来源", "url": "https://example.com/"}]
    path = tmp_path / "news.json"
    path.write_text(json.dumps(news), encoding="utf8")
    monkeypatch.setattr(site, "NEWS", path)
    assert site.public_news({"model": [], "product": []}) == []
    assert site.public_news({"model": [{"id": "coding"}], "product": []}) == news
    news[0]["category"] = "unknown"
    path.write_text(json.dumps(news), encoding="utf8")
    with pytest.raises(ValueError, match="类别"):
        site.public_news({"model": [], "product": []})
