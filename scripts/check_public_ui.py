"""用 Chromium 检查公开页面；运行：python scripts/check_public_ui.py。"""
import json
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hm.public_reader import handler
from hm import directory
from hm.public_ranks import rank_html
from playwright.sync_api import sync_playwright

with tempfile.TemporaryDirectory() as tmp:
    snapshot = Path(tmp) / 'public.json'
    snapshot.write_text(json.dumps({'generated': '2026-01-01T00:00:00Z', 'events': []}), encoding='utf-8')
    directory.boards = lambda kind: [{'id': 'test-board', 'name': 'Alpha board', 'category': '测试'}]
    static_page = Path(tmp) / 'models.html'
    static_page.write_text(rank_html('models', static=True), encoding='utf-8')
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler(snapshot))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}'
    with sync_playwright() as p:
        executable = os.environ.get('CHROMIUM_EXECUTABLE_PATH')
        browser = p.chromium.launch(executable_path=executable, headless=True, args=['--no-sandbox'])
        for width in (320, 768, 1440):
            page = browser.new_page(viewport={'width': width, 'height': 800})
            for path in ('/', '/models/', '/products/'):
                assert page.goto(base + path).status == 200
                page.wait_for_load_state('networkidle')
                assert page.locator('nav a').all_text_contents() == ['读报', '模型榜', '产品榜']
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            page.goto(base + '/models?q=test&sort=added#%FF')
            assert page.locator('#search').input_value() == 'test'
            assert page.locator('#sort').input_value() == 'added'
            page.locator('#search').fill('first')
            page.wait_for_timeout(400)
            length = page.evaluate('history.length')
            page.locator('#search').fill('second')
            page.wait_for_timeout(400)
            assert page.evaluate('history.length') == length
            assert 'q=second' in page.url
            page.locator('#sort').select_option('featured')
            assert page.locator('#sort').get_attribute('aria-label') == '排序或筛选'
            page.go_back()
            assert page.locator('#sort').input_value() == 'added'
            page.goto(base + '/')
            assert page.locator('[data-scope]').all_text_contents() == ['全部', '产品比较', 'Benchmark']
            page.locator('[data-scope=benchmark]').click()
            assert 'scope=benchmark' in page.url
            assert page.locator('[data-scope=benchmark]').get_attribute('aria-pressed') == 'true'
            page.go_back()
            assert page.locator('[data-scope=all]').get_attribute('aria-pressed') == 'true'
            page.locator('#search').fill('first')
            page.wait_for_timeout(400)
            length = page.evaluate('history.length')
            page.locator('#search').fill('second')
            page.wait_for_timeout(400)
            assert page.evaluate('history.length') == length
            assert 'q=second' in page.url
            page.close()
        page = browser.new_page()
        page.goto(base + '/')
        page.goto(base + '/models')
        page.locator('#sort').select_option('updated')
        page.locator('#search').fill('Alpha')
        page.locator('.board .detail-link').click()
        assert page.locator('.detail.active').count() == 1
        assert 'q=Alpha' in page.url
        page.locator('.detail.active .back').click()
        page.wait_for_function("!document.documentElement.classList.contains('detail-open')")
        assert page.locator('#search').input_value() == 'Alpha'
        assert page.locator('#sort').input_value() == 'updated'
        page.go_back()
        assert page.locator('.detail.active').count() == 0
        assert page.locator('#sort').input_value() == 'added'

        page.goto(base + '/')
        page.goto(base + '/models?q=Alpha#test-board')
        page.locator('.detail.active .back').click()
        assert page.locator('.detail.active').count() == 0
        assert page.locator('#search').input_value() == 'Alpha'
        page.go_back()
        assert page.url == base + '/'

        page.goto(static_page.as_uri())
        page.locator('#search').fill('Alpha')
        page.locator('.board .detail-link').click()
        page.locator('.detail.active .back').click()
        page.wait_for_function("!document.documentElement.classList.contains('detail-open')")
        assert page.locator('#search').input_value() == 'Alpha'
        page.goto(static_page.as_uri() + '#test-board')
        page.locator('.detail.active .back').click()
        assert page.locator('.detail.active').count() == 0
        assert page.url.startswith('file:')
        page.close()
        browser.close()
    server.shutdown()
print('公开页面检查通过')
