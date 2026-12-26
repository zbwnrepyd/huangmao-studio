"""可选浏览器回归：从仓库根目录运行：

    PYTHONPATH=. CHROMIUM_EXECUTABLE_PATH=/path/to/chromium python scripts/check_ui.py

需要安装 Playwright Python 包和可执行的 Chromium；不会访问真实服务。
"""

import os
from playwright.sync_api import sync_playwright
from pathlib import Path
from hm import local_pages, workflow, site
import json

studio = Path("hm/studio.html").read_text()
reader = (
    Path("web/reader.html")
    .read_text()
    .replace(
        "/*__HM_READER__*/",
        "window.HM_READER = "
        + json.dumps(
            {
                "mode": "demo",
                "items": [
                    {
                        "id": "a",
                        "title": "测试文章",
                        "category": "测试",
                        "featured": True,
                        "note": "原笔记",
                    },
                    {"id":"b","title":"测试后续","category":"测试","featured":True,"note":"其他笔记"},
                    {"id":"c","title":"保密内容","private":True,"evening":True},
                ],
            },
            ensure_ascii=False,
        )
        + ";",
    )
)
key = "L-" + "a" * 20
work = {
    "本地编号": key,
    "标题": "测试稿",
    "版本": 1,
    "协作": {"步骤": 4, "成果": {}, "研究": {"问题": []}},
}
state = {
    "works": [work],
    "work": work,
    "steps": [{"name": a, "prompt": b} for a, b in workflow.STEPS],
    "tonight": {"日期": "今天", "晚上聊": ["话题"], "选题会": [{"题目":"哪套方案更省钱？","栏目":"AI选型指导"}], "选题会总数":1},
}
archive = site.archive(site.build_public(json.loads(site.SNAPSHOT.read_text())), site.demo()["items"])
preview = local_pages._index([{"title": "一"}, {"title": "二"}])


def check_mobile_navigation_and_lightbox():
    executable = os.environ.get("CHROMIUM_EXECUTABLE_PATH", "/tmp/chromium")
    if not Path(executable).is_file():
        raise SystemExit("Chromium unavailable: set CHROMIUM_EXECUTABLE_PATH")
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, executable_path=executable, args=["--no-sandbox"])
        page = b.new_page(viewport={"width": 390, "height": 844})
        errors = []
        page.set_default_timeout(6000)
        page.on("pageerror", lambda e: errors.append(str(e)))

        def route(r):
            u = r.request.url
            if "/api/studio" in u:
                result = {**state, "work": None if "key=home" in u else work}
                r.fulfill(json=result)
            elif "/benchmarks" in u:
                r.fulfill(body=archive, content_type="text/html")
            elif "/reader" in u:
                r.fulfill(body=reader, content_type="text/html")
            elif "/preview" in u:
                r.fulfill(body=preview, content_type="text/html")
            else:
                r.fulfill(body=studio, content_type="text/html")

        page.route("**/*", route)
        page.goto("http://example.test/?key=" + key)
        page.wait_for_selector("#gates")
        assert page.get_by_text("② 审证据与提纲（4–6）").count() == 1
        cards = page.locator(".gate-item")
        assert cards.count() == 3
        boxes = [cards.nth(i).bounding_box() for i in range(3)]
        assert max(x["y"] for x in boxes) - min(x["y"] for x in boxes) < 2
        assert page.locator(".primary-copy").is_visible()
        assert page.locator(".prompt-details").get_attribute("open") is None
        assert page.locator(".primary-copy").inner_text() == "复制下一步指令"
        work["协作"]["研究"]["问题"] = [
            {"编号": "Q1", "问题": "测试问题", "证据": [{"事实": "测试事实"}]}
        ]
        work["预览版本"] = 1
        work["协作"]["成果"] = {"4": "已有证据"}
        page.reload()
        page.wait_for_selector("#gates")
        assert page.locator(".primary-copy").inner_text() == "复制审阅指令"
        assert page.get_by_role("link", name="查看证据").is_visible()
        assert page.get_by_role("link", name="打开预览 ↗").get_attribute("target") == "_blank"
        assert page.get_by_text("测试问题").is_visible()
        text = page.locator(".prompt-details p").text_content()
        assert "不要重复已完成的步骤" in text and "不执行新步骤" in text
        work["协作"]["成果"] = {}
        work["协作"]["待决定"] = "请确认范围"
        page.reload()
        page.wait_for_selector("#gates")
        assert page.locator(".primary-copy").inner_text() == "复制审阅指令"
        page.locator('a[href="#steps"]').click()
        assert page.locator("details:has(#steps)").get_attribute("open") is not None
        assert (
            page.locator(".side nav a.active").count() == 1
            and page.locator(".side nav a.active").get_attribute("href") == "#steps"
        )
        page.locator("details:has(#steps) > summary").click()
        page.locator('a[href="#steps"]').click()
        assert page.locator("details:has(#steps)").get_attribute("open") is not None
        page.goto("http://example.test/?key=home")
        page.wait_for_selector("#works", state="attached")
        assert "key=home" in page.url
        assert page.locator("#meeting").is_visible()
        assert page.get_by_text("哪套方案更省钱？").is_visible()
        page.locator('.side a[href="?key=home#works"]').click()
        assert page.locator("#works").is_visible()
        page.go_back()
        assert page.locator("#meeting").is_visible()
        page.set_viewport_size({"width":320,"height":700})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.goto("http://example.test/?key=home#bad-link")
        page.wait_for_selector("#meeting")
        assert page.locator(".side nav [aria-current]").count() == 1
        page.goto("http://example.test/?key=home#tonight")
        page.wait_for_selector("#tonight")
        assert "今晚聊什么" in page.locator("h1").inner_text()
        page.goto("http://example.test/preview")
        page.locator(".grid a").first.click()
        assert page.locator("#lightbox").get_attribute("open") is not None
        page.keyboard.press("ArrowRight")
        assert page.locator("#counter").inner_text() == "2 / 2"
        page.goto("http://example.test/reader")
        page.wait_for_selector("button[data-story]")
        page.locator("button[data-story]").first.click()
        assert page.url.endswith("#story/a")
        page.go_back()
        assert not page.locator("body").evaluate('(e)=>e.classList.contains("mobile-reading")')
        page.go_forward()
        page.locator("#note-input").fill("没有保存的笔记")
        page.locator("#next-story").click()
        assert page.url.endswith("#story/b")
        page.locator("#back-to-list").click()
        page.wait_for_selector("button[data-story]")
        page.locator("button[data-story=a]").click()
        assert page.locator("#note-input").input_value() == "没有保存的笔记"
        page.locator("#toggle-irrelevant").click()
        page.wait_for_selector("button[data-story=b]")
        assert "#story/" not in page.url
        page.locator("#toast-undo").click()
        page.wait_for_selector("button[data-story=a]")
        page.goto("http://example.test/reader#story/%FF")
        page.wait_for_selector("button[data-story]")
        assert "#story/" not in page.url
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.goto("http://example.test/reader#discussion")
        assert page.locator("button[data-story]").count() == 0
        page.locator("#notes-view").click()
        page.locator("#search-toggle").click()
        page.locator("#search-input").fill("原笔记")
        assert page.locator("button[data-story]").count() == 1
        page.locator("button[data-story]").first.click()
        page.go_back()
        assert page.locator("#search-input").input_value() == "原笔记"
        assert page.url.endswith("#notes")
        page.locator("#search-input").fill("没有这条")
        page.locator("#clear-filters").click()
        assert page.locator("#page-title").inner_text() == "笔记回看"
        page.set_viewport_size({"width": 320, "height": 700})
        page.goto("http://example.test/benchmarks#model-rank")
        page.wait_for_selector(".rank-tabs a")
        nav = page.locator("nav.hm-archive-nav")
        assert nav.locator("a").count() == 6
        assert nav.evaluate("(n)=>n.scrollWidth <= n.clientWidth")
        tabs = page.locator(".rank-tabs")
        assert tabs.evaluate("(n)=>n.scrollWidth > n.clientWidth")
        assert (
            page.locator("#hm-notebook-toggle").bounding_box()["y"]
            + page.locator("#hm-notebook-toggle").bounding_box()["height"]
            <= nav.bounding_box()["y"]
        )
        page.locator(".rank-tabs a").nth(1).click()
        page.wait_for_timeout(150)
        assert page.locator(".rank-tabs a[aria-current]").count() == 1
        assert "category=" in page.url
        select = page.locator("#group")
        select.scroll_into_view_if_needed()
        before = page.evaluate("window.scrollY")
        select.select_option("1")
        page.wait_for_timeout(150)
        assert page.locator("#group").input_value() == "1"
        assert abs(page.evaluate("window.scrollY") - before) < 5
        assert not errors, errors
        b.close()


if __name__ == "__main__":
    check_mobile_navigation_and_lightbox()
    print("移动端主编台、预览、阅读器与研究站验证通过")
