from http.server import ThreadingHTTPServer
import threading
from urllib.error import HTTPError
from urllib.request import urlopen
import pytest
from hm.public_reader import handler


def test_public_routes_and_invalid_encoding(tmp_path):
    snapshot = tmp_path / 'public.json'
    snapshot.write_text('{"generated":"", "events":[]}', encoding='utf-8')
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler(snapshot))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f'http://127.0.0.1:{server.server_port}'
    try:
        for path in ('/', '/models', '/models/', '/products', '/products/'):
            with urlopen(base + path) as response:
                assert response.status == 200
        for query in ('q=%FF', 'q=%zz'):
            with pytest.raises(HTTPError) as exc:
                urlopen(base + '/api/data?' + query)
            assert exc.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
