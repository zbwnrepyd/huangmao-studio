"""读取 SuperCLUE 页面和页面引用的静态专项榜资源，不执行脚本。"""

import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from . import curated


_ORIGIN = "https://www.superclueai.com"
_ENTRY = re.compile(r"/assets/index-[A-Za-z0-9_-]+\.js")
_CHUNK = re.compile(r"\./(SpecificBoardPage-[A-Za-z0-9_-]+\.js)")
_REPORT = re.compile(
    r'"(\d{4}年(?:1[0-2]|[1-9])月)":\{url:"(/reports/[A-Za-z0-9_-]+\.pdf)",'
    r'label:"([^"\\]{1,80})"\}'
)


class _Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.entries = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            src = dict(attrs).get("src", "")
            if _ENTRY.fullmatch(src):
                self.entries.append(src)


def fetch(source, download):
    url = urlsplit(source["url"])
    if (url.scheme != "https" or url.hostname != "www.superclueai.com"
            or url.username or url.password or url.port not in (None, 443)):
        raise ValueError("SuperCLUE 信源地址无效")
    html = download(source["url"])
    try:
        return curated.parse(source, html)
    except ValueError:
        pass
    parser = _Scripts()
    parser.feed(html.decode("utf-8", errors="replace"))
    entries = list(dict.fromkeys(parser.entries))
    if len(entries) != 1:
        raise ValueError("SuperCLUE 页面缺少明确的入口资源")
    entry = download(_ORIGIN + entries[0]).decode("utf-8", errors="replace")
    chunks = list(dict.fromkeys(_CHUNK.findall(entry)))
    if len(chunks) != 1:
        raise ValueError("SuperCLUE 页面缺少明确的专项榜资源")
    script = download(_ORIGIN + "/assets/" + chunks[0]).decode("utf-8", errors="replace")
    rows, seen = [], set()
    for month, path, _ in _REPORT.findall(script):
        if path in seen:
            continue
        slug = path.rsplit("/", 1)[-1][:-4]
        topic = {"agent-scenario": "智能体", "code-scenario": "编程"}.get(slug[:-8], slug)
        rows.append(curated._entry(source, f"SuperCLUE {month} {topic}专项报告", _ORIGIN + path))
        seen.add(path)
    if not rows:
        raise ValueError("SuperCLUE 专项榜资源未发现有效报告")
    return rows
