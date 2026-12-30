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
    stamp = '2025-01-01T00:00:00Z'
    lead = '同测 20 个样本，甲通过 18 个，乙通过 12 个。'
    source = dict(title='两款工具识别票据，结果相差多少？', source='测试机构', url='https://example.org/',
                  published=stamp, collected=stamp, scope='compare', label='', basis='转述', reason=lead,
                  summary='【背景】两款工具分别识别票据。【过程】研究者核对两款工具提取的金额。【结果】' + lead + '此次未公布模型得分变化。')
    event = dict(title=source['title'], category='办公', collected=stamp, sources=[source])
    snapshot.write_text(json.dumps({'generated': stamp, 'events': [event]}), encoding='utf-8')
    boards = [{'id': 'test-board', 'name': 'Alpha board', 'category': '测试'}]
    boards.extend(dict(id=f'other-{i}', name=f'测试榜 {i}', category='测试') for i in range(20))
    directory.boards = lambda kind: boards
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
                assert page.locator('#search').is_hidden()
                if path == '/':
                    story = page.locator('.story').first
                    assert story.locator('h2').bounding_box()['y'] < 185
                    assert story.locator('.dek').inner_text() == lead
                    assert story.locator('.body').is_hidden()
                    story.locator('summary').click()
                    assert '提取的金额' in story.inner_text()
                    assert story.inner_text().count(lead) == 1 and '未公布' not in story.inner_text()
                    assert story.locator('.byline a').get_attribute('href') == source['url']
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
            page.locator('#find').click()
            assert page.locator('[data-scope]').all_text_contents() == ['全部', '产品比较', '评测']
            page.locator('[data-scope=benchmark]').click()
            assert 'scope=benchmark' in page.url
            assert page.locator('[data-scope=benchmark]').get_attribute('aria-pressed') == 'true'
            page.go_back()
            assert page.locator('[data-scope=all]').get_attribute('aria-pressed') == 'true'
            page.locator('#find').click()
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
        last_board = page.locator('.board').last
        last_board.scroll_into_view_if_needed()
        top = last_board.bounding_box()['y']
        assert page.evaluate('scrollY > 0')
        last_board.locator('.detail-link').click()
        page.locator('.detail.active .back').click()
        page.wait_for_function('top => Math.abs(document.querySelectorAll(".board")[20].getBoundingClientRect().top-top) < 2', arg=top)
        page.locator('#sort').select_option('updated')
        page.locator('#find').click()
        page.locator('#search').fill('Alpha')
        page.locator('.board:visible .detail-link').click()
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
        page.locator('#find').click()
        page.locator('#search').fill('Alpha')
        page.locator('.board:visible .detail-link').click()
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
