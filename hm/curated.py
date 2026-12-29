"""精选信源目录解析和新增详情轻量采集。"""

import json
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

from .collect import _date_time


_URLS = {
    "arena-blog": ("arena.ai", r"/blog/[\w-]+/?"),
    "matraix-research": ("matraix.ai", r"/research/[\w-]+\.html"),
    "anthropic": ("www.anthropic.com", r"/research/[\w-]+/?"),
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
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%b %d, %y", "%B %d %Y", "%b %d %Y", "%b %d %y", "%d %b %Y"):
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


def _dated_cards(source, payload):
    """Arena、Anthropic 的日期和摘要在链接之外，按单张文章卡取，避免串文。"""
    from .collect import _plain_text
    host, pattern = _URLS[source["id"]]
    cards = {}
    for block in re.findall(r"<article\b[^>]*>.*?</article>", payload.decode("utf8", "replace"), re.I | re.S):
        parser = _Links()
        parser.feed(block)
        text = _plain_text(block)
        match = _DATE.search(text) or re.search(r"\b\d{1,2} [A-Z][a-z]{2} \d{4}\b", text)
        if not match:
            continue
        for link in parser.links:
            target = urlsplit(urljoin(source["url"], link["href"]))
            title = _clean(" ".join(link["heading"] or link["text"]))
            if (title and title.lower() != "read article" and target.scheme == "https"
                    and target.netloc == host and re.fullmatch(pattern, target.path)):
                url = "https://" + host + target.path.rstrip("/")
                summary = " ".join(_plain_text(p) for p in re.findall(r"<p\b[^>]*>.*?</p>", block, re.I | re.S)
                                   if len(_plain_text(p)) > 32)
                cards[url] = _entry(source, title, url, _date(match[0]), summary)
                break
    return cards


def research_entries(source, payload):
    """三类目录只登记官方可定位的页面。无时间戳的条目首次用于建立基线。"""
    parser = _Links()
    parser.feed(payload.decode("utf8", errors="replace"))
    sid = source["id"]
    rows = {}
    for entry in parser.links:
        target = urlsplit(urljoin(source["url"], entry["href"]))
        if target.scheme != "https" or target.netloc != urlsplit(source["url"]).netloc:
            continue
        title = _clean(" ".join(entry["heading"] or entry["text"]))
        path = target.path.rstrip("/")
        stamp = _date(entry["datetime"])
        if sid == "matharena":
            match = re.fullmatch(r"comp=([a-zA-Z0-9_-]+)", target.query)
            if path or not match:
                continue
            path = "/?" + target.query
            title = "MathArena · " + match[1].replace("--", " / ").replace("_", " ")
        elif sid == "aimo":
            path = path.removesuffix(".md")
            match = re.fullmatch(r"/updates/(\d{4}-\d{2}-\d{2})-[a-z0-9-]+", path)
            if not match:
                continue
            stamp = _date(match[1])
        elif not re.fullmatch(r"/research/[a-z0-9-]+", path):
            continue
        if title:
            url = "https://" + target.netloc + path
            rows.setdefault(url, _entry(source, title, url, stamp, _clean(" ".join(entry["paragraph"]))))
    return list(rows.values())


def parse(source, payload: bytes) -> list[dict]:
    source_id = source.get("id")
    if source_id in {"arena-blog", "anthropic"}:
        cards = _dated_cards(source, payload)
        if cards:
            return list(cards.values())
    if source_id in {"matharena", "aimo", "anthropic"}:
        rows = research_entries(source, payload)
        if not rows:
            raise ValueError("研究或赛事目录未发现有效条目")
        return rows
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
        if source_id == "matraix-research":
            if not date_match or len(link["text"]) < 4:
                continue
            title = _clean(link["text"][2])
            link["paragraph"] = [link["text"][3]]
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

# Only these repository-controlled public directories may trigger detail requests.
_DETAIL_SOURCES = {
    "arena-blog": "https://arena.ai/blog",
    "matraix-research": "https://matraix.ai/research/",
    "anthropic": "https://www.anthropic.com/research",
    "aa-articles": "https://artificialanalysis.ai/articles",
    "vals-benchmarks": "https://www.vals.ai/benchmarks",
    "andon-publications": "https://andonlabs.com/publications",
    "scale-leaderboards": "https://labs.scale.com/leaderboard",
}


def _excerpt(text):
    """长页按原文顺序保留导语、量化结果和局限，避免导航、长表格挤掉正文。"""
    from . import digest, comparison, screen
    from .collect import MAX_SUMMARY_CHARS, EVALUATION_TERMS

    if len(text) <= MAX_SUMMARY_CHARS:
        return text
    marker = " …（采集片段，完整内容见原始链接）"
    space = MAX_SUMMARY_CHARS - len(marker)
    lines = list(dict.fromkeys(s for s in digest.sentences(text) if len(s) <= 480))
    evidence = re.compile(r"\d(?:\.\d+)?%|\d[\d,]* (?:tasks?|models?|trials?|participants?|cases?)\b|"
                          r"\b(?:limitations?|caveats?|failed|however|whereas|compared|baseline)\b|局限|样本|失败", re.I)
    selected = set()
    facts = {i for i, line in enumerate(lines) if screen.NAMED.search(line)
             or EVALUATION_TERMS.search(line) or comparison.comparable({"摘要": line})}
    def priority(i):
        if i in facts and evidence.search(lines[i]):
            return 0
        if i in facts or (i < 2 or evidence.search(lines[i])) and (i - 1 in facts or i + 1 in facts):
            return 1
        if i < 3 or evidence.search(lines[i]):
            return 2
        return 3
    for i in sorted(range(len(lines)), key=priority):
        if len(lines[i]) + 1 <= space:
            selected.add(i)
            space -= len(lines[i]) + 1
    if not selected:
        return text[:MAX_SUMMARY_CHARS - len(marker)].rstrip() + marker
    return "\n".join(lines[i] for i in sorted(selected)) + marker


def enrich_new(source, accepted, directory, db, budget, *, recheck_only=False):
    """只读仓库登记的同站详情。先抓新增，再处理排队、重试及读报缺摘要时的正文核对。"""
    from .collect import _article_text, _same_https_origin
    from .intake import canonical, article_id
    from . import translation

    sid = source.get("id")
    if sid not in _DETAIL_SOURCES or source.get("kind") != "curated" or _DETAIL_SOURCES[sid] != source.get("url"):
        return accepted
    queue = {}
    for item in accepted:
        link = canonical(item["原始链接"])
        if not db.get("情报库", article_id(item)):
            queue.setdefault(link, (0, item))
    priorities = {"详情待采集": 1, "详情采集失败": 2, "详情已采集": 3}
    for item in directory:
        link = canonical(item["原始链接"])
        old = db.get("情报库", article_id(item))
        if not old or old.get("采集方式") != "自动" or old.get("信源编号") != sid:
            continue
        priority = priorities.get(old.get("摘要状态"))
        if priority is None or any(old.get(k) for k in (*translation.BLOCKED, "中文摘要", "中文标题", "事实摘录")):
            continue
        if (priority == 3) != recheck_only:
            continue
        queue.setdefault(link, (priority, item))
    candidates = []
    host, pattern = _URLS[sid]
    for link, (priority, item) in sorted(queue.items(), key=lambda pair: pair[1][0]):
        if priority != 3:
            candidates.append(item)
        target = urlsplit(link)
        if not (_same_https_origin(link, source["url"]) and target.hostname == host
                and re.fullmatch(pattern, target.path, re.I) and not target.query):
            item["摘要状态"] = "详情地址不可信"
            continue
        if budget[0] <= 0:
            if priority == 0:
                item["摘要状态"] = "详情待采集"
            continue
        budget[0] -= 1
        text = _article_text(link)
        if text:
            teaser = item.get("摘要", "")
            item["摘要"] = _excerpt(text if not teaser or teaser in text else teaser + "\n" + text)
            item["摘要状态"] = "详情已采集"
        else:
            item["摘要状态"] = "详情重试失败" if priority == 2 else "详情采集失败"
    return candidates

