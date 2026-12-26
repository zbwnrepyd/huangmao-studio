import json
from http.client import HTTPConnection
from threading import Thread

import pytest

from hm import reader, site
from hm.store import Store


TABLE = "情报库"


def test_payload_preserves_independent_records_and_labels_date_sources():
    db = Store()
    db.put(
        TABLE, "original", 标题="SWE-bench Verified results for Model A",
        中文标题="Model A 的 Verified 跑分", 中文摘要="中文摘要", 摘要="Original excerpt",
        原始链接="https://example.org/results?session=secret#section",
        发布时间="2026-03-04T01:02:03+08:00", 采集时间="2026-03-06",
        晚上聊=True, 我的想法="私下想法", 备注="不应展示的原始备注", 阅读中=True,
    )
    db.put(
        TABLE, "report", 标题="Independent review of these results",
        原始链接="https://news.ycombinator.com/item?id=123",
        引用链接="https://example.org/results", 发布时间="无日期",
        采集时间="2026-03-06", 筛选反馈="作者另有标记",
    )
    db.put(
        TABLE, "legacy", 标题="Results from SWE-bench Pro", 评测="SWE-bench",
        原始链接="file:///private/report",
    )
    db.put(
        TABLE, "metr", 标题="Official benchmark update", 信源编号="metr-horizon",
        筛选反馈="不相关",
    )
    snapshot = reader.payload(db, "local")
    assert snapshot["asOf"] == "2026-03-06"
    assert [item["id"] for item in snapshot["items"]][:2] == ["report", "original"]
    report, original = snapshot["items"][:2]
    items = {item["id"]: item for item in snapshot["items"]}
    assert original["title"] == "Model A 的 Verified 跑分"
    assert original["summary"] == "中文摘要"
    assert original["quote"] == "Original excerpt"
    assert original["url"] == "https://example.org/results"
    assert original["related"] == [
        {"title": report["title"], "source": report["source"], "url": report["url"]}
    ]
    assert original["evening"] and original["pending"] and original["featured"]
    assert original["note"] == "私下想法"
    assert "不应展示的原始备注" not in json.dumps(snapshot, ensure_ascii=False)
    assert (original["benchmark"], original["date"], original["dateKind"]) == (
        "swe-verified", "2026-03-04", "公布"
    )
    assert (report["date"], report["dateKind"]) == ("2026-03-06", "采集")
    assert report["url"] == "https://news.ycombinator.com/item?id=123"
    assert not report["canMarkIrrelevant"]
    assert items["legacy"]["benchmark"] == items["legacy"]["dateKind"] == items["legacy"]["url"] == ""
    assert items["metr"]["benchmark"] == "metr-horizon"
    assert items["metr"]["irrelevant"] and items["metr"]["canMarkIrrelevant"]


def test_marks_are_single_field_edits_and_preserve_existing_feedback(tmp_path):
    path = tmp_path / "data.json"
    db = Store(path)
    db.put(TABLE, "article", 标题="记录", 筛选反馈="待复核", 晚上聊=True)
    db.save()

    reader.mark(db, {"id": "article", "field": "note", "value": "  原样保留\n", "previous": ""})
    assert Store(path).require(TABLE, "article") == {
        "编号": "article", "标题": "记录", "筛选反馈": "待复核", "晚上聊": True,
        "我的想法": "  原样保留\n",
    }
    with pytest.raises(reader._Conflict):
        reader.mark(db, {"id": "article", "field": "note", "value": "过期", "previous": ""})
    with pytest.raises(reader._Conflict):
        reader.mark(db, {"id": "article", "field": "irrelevant", "value": True, "previous": False})
    assert Store(path).require(TABLE, "article")["筛选反馈"] == "待复核"

    db.put(TABLE, "unmarked", 标题="另一条记录")
    db.save()
    for previous in (False, True):
        reader.mark(
            db, {"id": "unmarked", "field": "irrelevant", "value": not previous, "previous": previous}
        )
        assert Store(path).require(TABLE, "unmarked")["筛选反馈"] == ("" if previous else "不相关")


@pytest.fixture
def loopback(tmp_path, monkeypatch):
    monkeypatch.setattr(site, "ROOT", tmp_path)
    monkeypatch.setattr(site, "registry", dict)
    path = tmp_path / "runtime/local/data.json"
    db = Store(path)
    db.put(TABLE, "article", 标题="本地记录", 我的想法="初始想法")
    db.save()
    captured = {}

    def capture(make_db, render, port, fallback=None):
        captured.update(make_db=make_db, render=render, fallback=fallback)

    monkeypatch.setattr(reader, "serve", capture)
    site.serve({"asOf": "2026-03-06", "rows": []}, False, 0)
    failure = {}

    def make_db():
        if failure:
            raise OSError("底层异常包含私密细节")
        return captured["make_db"]()

    with reader._server(make_db, captured["render"], 0, captured["fallback"]) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"

        def request(method, route, body=None, headers=None):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=2)
            try:
                connection.request(method, route, body=body, headers=headers or {})
                response = connection.getresponse()
                return response.status, response.headers, response.read().decode()
            finally:
                connection.close()

        try:
            yield request, origin, failure
        finally:
            server.shutdown()
            thread.join()


def _reader_data(body):
    return json.JSONDecoder().raw_decode(body.split("window.HM_READER = ", 1)[1])[0]


def test_loopback_navigation_and_mark_refresh(loopback):
    request, origin, _ = loopback
    status, headers, page = request("GET", "/")
    assert status == 200
    assert headers["Cache-Control"] == "no-store"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert all(f'href="benchmarks.html#{kind}-rank"' in page for kind in ("model", "product"))
    data = _reader_data(page)
    assert data["items"][0]["note"] == "初始想法"
    status, _, archive = request("GET", "/benchmarks.html?benchmark=metr-horizon")
    assert status == 200 and "window.HM_DATA =" in archive
    assert data["token"] not in archive and "初始想法" not in archive
    status, headers, body = request("HEAD", "/index.html")
    assert status == 200 and int(headers["Content-Length"]) > 0 and body == ""

    auth = {"Origin": origin, "X-HM-Token": data["token"], "Content-Type": "application/json"}
    edit = {"id": "article", "field": "note", "value": "新想法", "previous": "初始想法"}
    status, _, body = request("POST", "/api/mark", json.dumps(edit), auth)
    assert status == 200 and json.loads(body) == {"ok": True}
    assert _reader_data(request("GET", "/")[2])["items"][0]["note"] == "新想法"
    assert request("POST", "/api/mark", json.dumps(edit), auth)[0] == 409


def test_loopback_refuses_invalid_requests_and_hides_backend_errors(loopback):
    request, origin, failure = loopback
    token = _reader_data(request("GET", "/")[2])["token"]
    auth = {"Origin": origin, "X-HM-Token": token, "Content-Type": "application/json"}
    edit = {"id": "article", "field": "evening", "value": True, "previous": False}
    assert request("GET", "/", headers={"Host": "example.org"})[0] == 403
    assert request("GET", "/", headers={"Origin": "https://example.org"})[0] == 403
    assert request("POST", "/api/mark", json.dumps(edit), {"Origin": origin})[0] == 403
    assert request(
        "POST", "/api/mark", json.dumps(edit), dict(auth, **{"Content-Type": "text/plain"})
    )[0] == 415
    assert request("POST", "/api/mark", '{"id":"a","id":"b"}', auth)[0] == 400
    assert request("POST", "/api/mark", json.dumps(dict(edit, value=1)), auth)[0] == 400
    assert request("POST", "/api/mark", json.dumps(dict(edit, id="unknown")), auth)[0] == 404
    assert request("GET", "/missing")[0] == 404
    assert not _reader_data(request("GET", "/")[2])["items"][0]["evening"]
    failure["database"] = True
    status, _, body = request("POST", "/api/mark", json.dumps(edit), auth)
    assert status == 503 and json.loads(body) == {"ok": False, "error": "暂时无法保存标记"}
    status, _, body = request("GET", "/")
    assert status == 503 and json.loads(body) == {"ok": False, "error": "暂时无法读取情报"}
    status, _, page = request("GET", "/benchmarks.html")
    assert status == 200 and "window.HM_DATA =" in page and "初始想法" not in page


def test_match_explicit_dictionary_names_only():
    for text, expected in (
        ("看SWE-bench Verified结果", "swe-verified"),
        ("GPQA Diamond 变动", "gpqa-diamond"),
        ("ARC-AGI-2 的新成绩", "arc-agi-2"),
        ("MMLU-Pro 结果", ""),
        ("MMMU 和 MMLU", ""),
        ("Terminal-Bench 2.1", ""),
    ):
        assert reader._benchmark({"标题": text}, "") == expected


def test_background_is_not_a_claim_about_the_benchmark():
    db = Store()
    db.put(TABLE, "source", 标题="METR 发布博客", 摘要="A discussion of time horizons")
    db.put(TABLE, "unrelated", 标题="METR 发布博客", 摘要="Annual report")
    items = {x["id"]: x for x in reader.payload(db, "local")["items"]}
    assert items["source"]["benchmark"] == ""
    assert items["source"]["background"] == "metr-horizon"
    assert not items["unrelated"]["background"]


def test_private_excerpt_cannot_reappear_in_reader_or_related_links():
    from hm import reader
    from hm.store import Store
    db = Store()
    db.put("情报库", "a", 标题="公开标题", 中文摘要="保密内容", 事实摘录="不能外传的片段",
           采集方式="自动", 原始链接="https://example.org/a")
    result = reader.payload(db, "local")
    assert result["items"][0]["private"]
    assert "不能外传的片段" not in str(result)
