import http.client
import json
import threading
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer

import pytest

from hm import public_reader


def test_public_only(tmp_path):
    raw, output = tmp_path / "private.json", tmp_path / "public.json"
    now = datetime.now(timezone.utc).isoformat()
    src = dict(source="METR 研究动态", collected=now, title="测试", published=now,
               url="https://metr.org/blog/story", summary="结果待核实。", status="机器摘录，待核实",
               original="raw-only", rid="recSECRET", notes="hidden")
    raw.write_text(json.dumps(dict(generated=now, events=[dict(category="评测研究", sources=[src])])))
    public_reader.publish(raw, output)
    with pytest.raises(ValueError):
        public_reader.publish(raw, raw)
    assert json.loads(output.read_bytes())["generated"] == now
    with ThreadingHTTPServer(("127.0.0.1", 0), public_reader.handler(output)) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def check(path, status, method="GET"):
            conn = http.client.HTTPConnection(*server.server_address, timeout=4)
            conn.request(method, path)
            res = conn.getresponse()
            body = res.read().decode()
            conn.close()
            assert status == res.status
            assert res.getheader("WWW-Authenticate") is None
            assert all(k not in body for k in ("recSECRET", "raw-only", '"rid"', "record_links", "feishu.cn"))
            return body
        try:
            for route in ("/", "/models", "/products", "/api/data"):
                assert check(route, 200)
                assert not check(route, 200, "HEAD")
            assert "结果待核实" in check("/api/data", 200)
            for route in ("/record/recSECRET", "/snapshot.json", "/api/notes", "/reader.html"):
                check(route, 404)
            check("/api/data", 405, "POST")
            output.write_bytes(raw.read_bytes())
            check("/api/data", 503)
            output.unlink()
            check("/api/data", 503)
        finally:
            server.shutdown()
            thread.join()


def test_scope_filters_before_pagination_and_preserves_representative(tmp_path):
    now = datetime.now(timezone.utc).isoformat()
    def source(n, scope=None):
        row = dict(title=f'新闻 {n}', summary='研究人员报告了测试结果。', source='来源',
                   published=now, collected=now, url=f'https://example.com/{n}')
        if scope:
            row.update(scope=scope, label='评测研究' if scope != 'compare' else '', basis='作者报告')
        return row
    events = [dict(title=f'新闻 {n}', category='研究', collected=now, sources=[source(n, 'both')]) for n in range(22)]
    events.append(dict(title='旧新闻', category='研究', collected=now, sources=[source('old')]))
    events.append(dict(title='代表', category='研究', collected=now,
                       sources=[source('representative', 'compare'), source('other', 'benchmark')]))
    path = tmp_path / 'feed.json'
    path.write_text(json.dumps(dict(generated=now, events=events)))
    index = public_reader._index(path)
    assert public_reader._page(index, 'scope=compare')['total'] == 24
    first = public_reader._page(index, 'scope=benchmark')
    assert first['total'] == 23 and len(first['events']) == 20
    second = public_reader._page(index, 'scope=benchmark&before=' + first['next'])
    assert len(second['events']) == 3
    assert len({e['title'] for e in first['events'] + second['events']}) == 23
    grouped = next(e for e in first['events'] + second['events'] if len(e['sources']) == 2)
    assert grouped['sources'][0]['title'] == grouped['title'] == '新闻 representative'
    assert public_reader._page(index, 'scope=compare&q=old')['total'] == 1
    with pytest.raises(ValueError):
        public_reader._page(index, 'scope=unknown')
