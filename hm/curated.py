"""Parse the visible entries of the selected benchmark sources without fetching."""

import json
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

from .collect import _date_time


_URLS = {
    "aa-articles": ("artificialanalysis.ai", r"/articles/[^/]+/?"),
    "vals-benchmarks": ("www.vals.ai", r"/benchmarks/[^/]+/?"),
    "epoch-reviews": ("epoch.ai", r"/benchmarks/[^/]+/review/?"),
    "andon-publications": ("andonlabs.com", r"/(?:blog|evals)/[^/]+/?"),
    "superclue": ("www.superclueai.com", r"/reports/[^/]+\.pdf"),
    "scale-leaderboards": ("labs.scale.com", r"/leaderboard/[^/]+/?"),
}
_DATE = re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},?\s+\d{2,4}\b|\b\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?", re.I)


def _date(value):
    value = value.strip()
    date = _date_time(value)
    if date:
        return date
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%b %d, %y", "%B %d %Y", "%b %d %Y", "%b %d %y"):
        try:
            return _date_time(datetime.strptime(value, fmt).isoformat())
        except ValueError:
            pass
    return ""


def _clean(value):
    return " ".join(value.split())


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.current = None
        self.links = []
        self.tags = []
        self.labels = {}
        self.cards = {}
        self.card = None
        self.card_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "div":
            if self.card is not None:
                self.card_depth += 1
            elif {"benchmark", "cover-link-parent"}.issubset(set(attrs.get("class", "").split())):
                self.card = {"href": "", "text": []}
                self.card_depth = 1
        if self.card is not None and tag == "a" and "cover-link" in attrs.get("class", "").split():
            self.card["href"] = attrs.get("href", "")
        if tag in {"script", "style", "noscript", "nav", "footer", "header", "template"}:
            self.skip += 1
        if self.skip:
            return
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}:
            self.tags.append((tag, attrs.get("id", "")))
        if tag == "a" and self.current is None:
            self.current = {"href": attrs.get("href", ""), "text": [], "heading": [], "paragraph": [], "datetime": "", "labelledby": attrs.get("aria-labelledby", "")}
        if self.current and tag == "time" and attrs.get("datetime"):
            self.current["datetime"] = attrs["datetime"]

    def handle_endtag(self, tag):
        if tag == "div" and self.card is not None:
            self.card_depth -= 1
            if not self.card_depth:
                self.cards[self.card["href"]] = _clean(" ".join(self.card["text"]))
                self.card = None
        if self.skip:
            if tag in {"script", "style", "noscript", "nav", "footer", "header", "template"}:
                self.skip -= 1
            return
        if tag == "a" and self.current is not None:
            self.links.append(self.current)
            self.current = None
        names = [item[0] for item in self.tags]
        if tag in names:
            self.tags = self.tags[:len(names) - 1 - names[::-1].index(tag)]

    def handle_data(self, data):
        if not self.skip and data.strip():
            if self.card is not None:
                self.card["text"].append(data)
            for _, element_id in self.tags:
                if element_id:
                    self.labels.setdefault(element_id, []).append(data)
        if not self.skip and self.current and data.strip():
            self.current["text"].append(data)
            if any(tag in {"h1", "h2", "h3", "h4", "h5", "h6"} for tag, _ in self.tags):
                self.current["heading"].append(data)
            elif any(tag == "p" for tag, _ in self.tags):
                self.current["paragraph"].append(data)


def _entry(source, title, link, date="", summary=""):
    return {"标题": title, "原始链接": link, "发布时间": date,
            "摘要": summary[:4000], "类型": "机构动态", "评测": source.get("benchmark", "")}


def parse(source, payload: bytes) -> list[dict]:
    source_id = source.get("id")
    if source_id in {"drb-unified", "arena-image"}:
        # 只报告官方数据版本变化。Space 的其他文件也可能更新，不能据此判定改分。
        try:
            data = json.loads(payload)
            if source_id == "arena-image":
                file = next(f for f in data if re.fullmatch(
                    r"text_to_image/latest-00000-of-\d+\.parquet", f["path"]))
                sha, modified = file["oid"], file["lastCommit"]["date"]
                title = "Arena 文生图榜数据文件更新"
                url = "https://arena.ai/leaderboard/image/text-to-image"
            else:
                sha, modified = data["sha"], data["lastModified"]
                title = "DeepResearch Bench 统一榜空间更新"
                url = "https://huggingface.co/spaces/muset-ai/DeepResearch-Bench-Leaderboard"
            if not re.fullmatch(r"[0-9a-fA-F]{40,64}", sha) or not _date(modified):
                raise ValueError("无效的数据版本")
        except (KeyError, StopIteration, AttributeError, TypeError, UnicodeError) as exc:
            raise ValueError("无效的榜单响应") from exc
        row = _entry(source, title, url, _date(modified),
                     f"公开版本 {sha[:10]}。具体分数和名次是否变化，请核对榜单原文。")
        row["_revision"] = sha
        return [row]
    if source_id not in _URLS:
        raise ValueError("未知精选信源")
    host, pattern = _URLS[source_id]
    parser = _Links()
    parser.feed(payload.decode("utf-8", errors="replace"))
    rows, seen = [], set()
    for link in parser.links:
        target = urlsplit(urljoin(source["url"], link["href"]))
        if target.scheme != "https" or target.hostname != host or target.username or target.password or target.port not in (None, 443) or not re.fullmatch(pattern, target.path, re.I):
            continue
        url = urlunsplit(("https", host, target.path.rstrip("/") or "/", "", ""))
        if url in seen:
            continue
        text = _clean(" ".join(link["text"]))
        title = _clean(" ".join(link["heading"])) or _clean(" ".join(parser.labels.get(link["labelledby"], [])))
        date_match = _DATE.search(text)
        if not title:
            title = _clean(link["text"][0]) if link["text"] else ""
            if date_match and date_match.group() in title:
                title = _clean(title.replace(date_match.group(), ""))
        if not title or title.lower().startswith(("see the full ", "view all ")) or title.lower() in {"view", "read more", "learn more", "view full ranking", "image"}:
            continue
        summary = _clean(" ".join(link["paragraph"]))
        if source_id == "epoch-reviews":
            summary = parser.cards.get(link["href"], "") or summary
        if summary == title or _DATE.fullmatch(summary):
            summary = ""
        rows.append(_entry(source, title, url, _date(link["datetime"]) or (_date(date_match.group()) if date_match else ""), summary))
        seen.add(url)
    if not rows:
        raise ValueError("精选信源页面未发现有效条目")
    return rows
