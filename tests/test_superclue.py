import pytest

from hm import superclue


SOURCE = {"id": "superclue", "url": "https://www.superclueai.com/", "benchmark": "SuperCLUE"}
HOME = b'<script type="module" src="/assets/index-aBc_1.js"></script>'
ENTRY = b'()=>import("./SpecificBoardPage-QcmDBdxi.js")'
CHUNK = ('const K={AgentScenario:{"2026年9月":{url:"/reports/agent-scenario-2026-09.pdf",'
         'label:"查看测评报告（PDF）"},"2026年11月":{url:"/reports/agent-scenario-2026-11.pdf",'
         'label:"查看分析报告（PDF）"}},CodeScenario:{"2026年11月":{url:'
         '"/reports/code-scenario-2026-11.pdf",label:"查看分析报告（PDF）"}}}').encode()


def test_reads_referenced_static_report_list_without_executing_js():
    assets = {SOURCE["url"]: HOME, "https://www.superclueai.com/assets/index-aBc_1.js": ENTRY,
              "https://www.superclueai.com/assets/SpecificBoardPage-QcmDBdxi.js": CHUNK}
    requested = []

    def download(url):
        requested.append(url)
        return assets[url]

    rows = superclue.fetch(SOURCE, download)
    assert len(rows) == 3 and len(requested) == 3
    assert rows[0]["原始链接"] == "https://www.superclueai.com/reports/agent-scenario-2026-09.pdf"
    assert "2026年9月" in rows[0]["标题"]
    assert rows[0]["发布时间"] == "" and rows[0]["评测"] == "SuperCLUE"


def test_old_html_falls_back_without_loading_scripts():
    html = b'<a href="/reports/one.pdf">SuperCLUE report</a>'
    assert superclue.fetch(SOURCE, lambda _: html)[0]["原始链接"].endswith("/reports/one.pdf")


@pytest.mark.parametrize("home,entry,chunk", [
    (b"<html></html>", ENTRY, CHUNK),
    (HOME, b'import("https://evil.test/SpecificBoardPage-X.js")', CHUNK),
    (HOME, ENTRY, b'const data = {}'),
    (HOME, ENTRY, b'"2026\xe5\xb9\xb49\xe6\x9c\x88":{url:"/reports/../../private.pdf",label:"x"}'),
])
def test_empty_invalid_and_untrusted_resource_links_fail(home, entry, chunk):
    assets = {SOURCE["url"]: home, "https://www.superclueai.com/assets/index-aBc_1.js": entry,
              "https://www.superclueai.com/assets/SpecificBoardPage-QcmDBdxi.js": chunk}
    with pytest.raises(ValueError):
        superclue.fetch(SOURCE, assets.__getitem__)
