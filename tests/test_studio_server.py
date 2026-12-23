import http.client
import json
import threading

import pytest

from hm import session, studio_server

KEY = 'L-' + 'a' * 20


@pytest.fixture
def studio(tmp_path, monkeypatch):
    root = tmp_path / 'work'
    folder = root / KEY
    version = folder / 'v2'
    version.mkdir(parents=True)
    (folder / 'STATE.md').write_text('state')
    (version / 'index.html').write_text('<h1>preview</h1>')
    (version / '01.png').write_bytes(b'png')
    monkeypatch.setattr(session, 'ROOT', root)
    monkeypatch.setattr(session, 'listing', lambda: [{'本地编号': KEY}])
    monkeypatch.setattr(session, '_read', lambda key: {'本地编号': key, '阶段': '预览', '预览版本': 2})
    calls = []
    def resume(key):
        calls.append(key)
        return {'本地编号': key, '预览版本': 2}
    monkeypatch.setattr(session, 'resume', resume)
    server = studio_server._server(0, lambda: {'日期': 'today'})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    status, headers, _ = request(server, server.entry)
    assert status == 303 and headers['Location'] == '/?key=home'
    server.cookie = headers['Set-Cookie'].split(';')[0]
    yield server, folder, calls
    server.shutdown()
    thread.join()
    server.server_close()


def request(server, path, method='GET', headers=None):
    conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
    fields = {'Cookie': getattr(server, 'cookie', ''), **(headers or {})}
    conn.request(method, path, headers=fields)
    resp = conn.getresponse()
    content = resp.read()
    result = resp.status, dict(resp.getheaders()), content
    conn.close()
    return result


def test_snapshot_selection_and_cache(studio):
    server, folder, calls = studio
    status, headers, body = request(server, '/api/studio')
    data = json.loads(body)
    assert status == 200 and headers['Cache-Control'] == 'no-store'
    assert len(data['steps']) == 10 and data['work']['本地编号'] == KEY
    assert data['tonight'] == {'日期': 'today'}
    request(server, '/api/studio')
    assert calls == [KEY]
    (folder / 'STATE.md').write_text('changed')
    request(server, '/api/studio')
    assert calls == [KEY, KEY]
    assert json.loads(request(server, '/api/studio?key=home')[2])['work'] is None
    assert request(server, '/api/studio?key=../secret')[0] == 400


def test_host_origin_and_read_only(studio):
    server, _, _ = studio
    assert request(server, '/api/studio', headers={'Host': 'evil.test'})[0] == 403
    assert request(server, '/api/studio', headers={'Origin': 'https://evil.test'})[0] == 403
    assert request(server, '/api/studio', method='POST')[0] == 405
    assert request(server, '/api/studio', headers={'Origin': f'http://127.0.0.1:{server.server_port}'})[0] == 200


def test_preview_is_current_and_rejects_symlinks(studio, tmp_path):
    server, folder, _ = studio
    prefix = f'/preview/{KEY}/v2/'
    status, headers, body = request(server, prefix + 'index.html')
    assert status == 200 and body == b'<h1>preview</h1>'
    csp = headers['Content-Security-Policy']
    assert "script-src 'sha256-" in csp
    assert "'unsafe-inline'" not in csp.split('script-src', 1)[1]
    assert request(server, prefix + '01.png')[2] == b'png'
    assert request(server, prefix + 'STATE.md')[0] == 404
    assert request(server, f'/preview/{KEY}/v1/index.html')[0] == 404
    (folder / 'v2' / '01.png').unlink()
    (folder / 'v2' / '01.png').symlink_to(tmp_path / 'secret')
    assert request(server, prefix + '01.png')[0] == 404
    (folder / 'v2' / 'index.html').unlink()
    (folder / 'v2' / 'index.html').symlink_to(folder / 'STATE.md')
    assert request(server, prefix + 'index.html')[0] == 404


def test_entry_is_one_time_and_all_content_needs_cookie(studio):
    server, _, _ = studio
    for path in (server.entry, '/', '/api/studio', f'/preview/{KEY}/v2/index.html'):
        assert request(server, path, headers={'Cookie': ''})[0] == 403
    for path in ('/?key=home', f'/?key={KEY}'):
        status, headers, body = request(server, path)
        assert status == 200 and 'text/html' in headers['Content-Type']
        assert server.entry.encode() not in body
