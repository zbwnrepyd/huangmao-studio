import http.client
import json
import threading
from http.server import ThreadingHTTPServer
from urllib.parse import urlencode

from hm import public_reader


def event(title, timestamp='2024-01-01T00:00:00+00:00', category='评测'):
    source = dict(title=title, summary='这是公开的完整摘要。', source='来源', published=timestamp,
                  collected=timestamp, url='https://example.com/same')
    return dict(title=title, category=category, collected=timestamp, sources=[source])


def test_cursor_ties_insertion_and_full_history(tmp_path):
    path = tmp_path / 'feed.json'
    events = [event(f'标题 {i:02}', category='其他' if i % 2 else '评测') for i in range(65)]
    path.write_text(json.dumps(dict(generated='2024-01-01', events=events)))
    index = public_reader._index(path)
    first = public_reader._page(index, '')
    assert len(first['events']) == 20 and first['total'] == 65
    # Snapshot replacement adds a newer event while the reader is paging.
    path.write_text(json.dumps(dict(generated='2024-01-02', events=[event('新增', '2024-01-02T00:00:00+00:00'), *events])))
    index = public_reader._index(path)
    seen = [x['title'] for x in first['events']]
    token = first['next']
    while token:
        page = public_reader._page(index, urlencode({'before': token}))
        seen.extend(x['title'] for x in page['events'])
        token = page['next']
    assert len(seen) == len(set(seen)) == 65
    assert set(seen) == {x['title'] for x in events}
    filtered = public_reader._page(index, urlencode({'q': '标题 64', 'category': '评测'}))
    assert [x['title'] for x in filtered['events']] == ['标题 64']
    assert filtered['total'] == 1
    assert public_reader._page(index, urlencode({'q': '不存在'}))['events'] == []


def test_identical_events_are_not_lost(tmp_path):
    path = tmp_path / 'feed.json'
    path.write_text(json.dumps(dict(generated='', events=[event('同一事件')] * 41)))
    index = public_reader._index(path)
    first = public_reader._page(index, '')
    second = public_reader._page(index, urlencode({'before': first['next']}))
    third = public_reader._page(index, urlencode({'before': second['next']}))
    assert [len(p['events']) for p in (first, second, third)] == [20, 20, 1]
    assert not third['next']


def test_invalid_requests_and_recovery(tmp_path):
    path = tmp_path / 'feed.json'
    path.write_text(json.dumps(dict(generated='', events=[event('公开')])))
    with ThreadingHTTPServer(('127.0.0.1', 0), public_reader.handler(path)) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def get(query=''):
            connection = http.client.HTTPConnection(*server.server_address, timeout=4)
            connection.request('GET', '/api/data' + query)
            response = connection.getresponse()
            body = response.read()
            connection.close()
            return response.status, body
        try:
            for query in ('?before=garbage', '?q=a&q=b', '?bad=x', '?q', '?a=1&b=2&c=3&d=4&e=5&f=6'):
                assert get(query)[0] == 400
            path.write_text('{')
            assert get()[0] == 503
            path.write_text(json.dumps(dict(generated='', events=[event('恢复')])))
            status, body = get()
            assert status == 200 and json.loads(body)['events'][0]['title'] == '恢复'
        finally:
            server.shutdown()
            thread.join()


def test_old_snapshot_does_not_reintroduce_untranslated_cards(tmp_path):
    path = tmp_path / 'old.json'
    missing = event('空摘要')
    missing['sources'][0]['summary'] = ''
    events = [event('v1.0'), event('English title'), missing, event('已经补齐')]
    path.write_text(json.dumps(dict(generated='', events=events)))
    page = public_reader._page(public_reader._index(path), '')
    assert page['total'] == 1 and page['events'][0]['title'] == '已经补齐'
    assert not public_reader._page(public_reader._index(path), 'q=v1')['events']
