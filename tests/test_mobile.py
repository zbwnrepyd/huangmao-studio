import base64
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from hm import mobile

NOW = datetime.now(timezone.utc)


def row(**kw):
    return {
        "编号": "one",
        "_rid": "recABC123",
        "采集方式": "自动",
        "信源编号": "metr-blog",
        "标题": "公开研究",
        "摘要": "该研究仅在有限条件下测试。",
        "原始链接": "https://example.com/story?ref=public",
        "采集时间": NOW.isoformat(),
        **kw,
    }


def test_whitelist_and_individual_exclusion():
    result = mobile.export(
        [
            row(备注="私人想法", 我的想法="private-note"),
            row(编号="two", 采集方式="人工"),
            row(编号="three", 备注="保密"),
        ],
        NOW,
    )
    text = json.dumps(result, ensure_ascii=False)
    assert len(result["events"]) == 1
    assert all(x not in text for x in ("private-file", "private-note", "私人想法", "ref=public"))
    assert "有限条件" in text


def test_real_id_and_template_validation():
    assert (
        mobile.record_url("https://foo.feishu.cn/base/a?record={record_id}", "recABC")
        == "https://foo.feishu.cn/base/a?record=recABC"
    )
    assert not mobile.record_url("https://evil.com/{record_id}", "recABC")
    assert not mobile.record_url("https://foo.feishu.cn/{record_id}", "../evil")


def test_http_auth_and_missing_snapshot(tmp_path):
    path = tmp_path / "news.json"
    mobile.write_snapshot(path, mobile.export([row()], NOW))
    password = "a" * 24
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        mobile.make_handler(path, password, "https://foo.feishu.cn/base?record={record_id}"),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    try:
        for route in ("/", "/api/data", "/record/recABC123"):
            try:
                urllib.request.urlopen(origin + route)
            except urllib.error.HTTPError as e:
                assert e.code == 401
            else:
                assert False
        auth = "Basic " + base64.b64encode(("reader:" + password).encode()).decode()
        request = urllib.request.Request(origin + "/api/data", headers={"Authorization": auth})
        with urllib.request.urlopen(request) as r:
            assert json.load(r)["record_links"] is True
        path.unlink()
        try:
            urllib.request.urlopen(request)
        except urllib.error.HTTPError as e:
            assert e.code == 503
        else:
            assert False
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_sensitive_url_and_unknown_source_rejected():
    assert not mobile.export(
        [row(原始链接="https://example.com/?token=secret"), row(信源编号="unknown"), row(附件="x")], NOW
    )["events"]


def test_old_history_keeps_only_automatic_public_rows():
    from datetime import timedelta
    old = (NOW - timedelta(days=90)).isoformat()
    snapshot = mobile.export([
        row(采集时间=old),
        row(编号='manual', 采集时间=old, 采集方式='人工'),
        row(编号='private', 采集时间=old, 备注='保密'),
        row(编号='attachment', 采集时间=old, 附件='private-file'),
        row(编号='secret', 采集时间=old, 原始链接='https://example.com/?token=secret'),
    ], NOW)
    assert sum(len(e['sources']) for e in snapshot['events']) == 1
    assert 'private-file' not in json.dumps(snapshot)


def test_expired_snapshot_is_not_served():
    from datetime import timedelta

    snapshot = mobile.export([row()], NOW)
    assert not mobile.live_snapshot(snapshot, NOW + timedelta(hours=25))["events"]


def test_record_link_template_cannot_contain_secrets_or_inject_host():
    assert not mobile.record_url("https://{record_id}.feishu.cn/base", "recABC")
    assert not mobile.record_url(
        "https://foo.feishu.cn/base?access_token=x&record={record_id}", "recABC"
    )
    snapshot = mobile.export([row(原始链接="https://["), row(编号="ok")], NOW)
    assert len(snapshot["events"]) == 1
