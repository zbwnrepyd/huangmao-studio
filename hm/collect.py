"""读取版本库信源配置中维护的公开数据。"""

import gzip
import json
import math
import re
import time
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

import yaml

from .intake import config

MAX_RESPONSE_BYTES = 24 * 1024 * 1024
NETWORK_TIMEOUT = 15
DOWNLOAD_DEADLINE = 60
MAX_SUMMARY_CHARS = 4000
MAX_ARTICLES_PER_FEED = 3
MAX_ARTICLE_BYTES = 1024 * 1024
ARTICLE_TIMEOUT = 4
ARTICLE_DEADLINE = 6
EVALUATION_TERMS = re.compile(
    r"\b(?:benchmarks?|benchmarking|leaderboards?|evals?|evaluation|"
    r"swe-bench|time horizons?|gpqa|hle|arc-agi|livebench|osworld|mmlu|test sets?|task suites?|scoring protocols?|"
    r"evaluation methodology|evaluation harness(?:es)?|inter-rater agreement|"
    r"test[- ]set contamination|evaluation metrics?)\b",
    re.IGNORECASE,
)


def _download(url: str) -> bytes:
    if urlsplit(url).scheme != "https":
        raise ValueError("信源应使用 HTTPS")
    deadline = time.monotonic() + DOWNLOAD_DEADLINE
    request = Request(url, headers={"User-Agent": "Studio-Benchmark-Monitor/1.0"})
    with urlopen(request, timeout=NETWORK_TIMEOUT) as response:
        if urlsplit(response.geturl()).scheme != "https":
            raise ValueError("信源发生了非 HTTPS 重定向")
        content = bytearray()
        while time.monotonic() < deadline:
            chunk = response.read1(min(65536, MAX_RESPONSE_BYTES + 1 - len(content)))
            if not chunk:
                raw = bytes(content)
                if raw.startswith(b"\x1f\x8b"):
                    from io import BytesIO

                    with gzip.GzipFile(fileobj=BytesIO(raw)) as compressed:
                        raw = compressed.read(MAX_RESPONSE_BYTES + 1)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise ValueError("信源解压超出大小限制")
                return raw
            content.extend(chunk)
            if len(content) > MAX_RESPONSE_BYTES:
                raise ValueError("信源响应超出大小限制")
    raise TimeoutError("信源下载超过时间限制")


def _number(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _swe_scores(payload: bytes, source: dict) -> list[dict]:
    boards = json.loads(payload)["leaderboards"]
    board = next((board for board in boards if board["name"] == "Verified"), None)
    if not board or not board["results"]:
        raise ValueError("SWE-bench 缺少 Verified 榜单数据")
    entries = board["results"]
    scores = []
    seen = set()
    last_score = None
    for position, row in enumerate(
        sorted(entries, key=lambda entry: entry["resolved"], reverse=True), 1
    ):
        folder, resolved = row["folder"], row["resolved"]
        if (
            not folder
            or folder in seen
            or not _number(resolved)
            or not 0 <= resolved <= 100
        ):
            raise ValueError("SWE-bench 行编号或解决率无效")
        seen.add(folder)
        if resolved != last_score:
            rank = position
            last_score = resolved
        conditions = [str(row.get("agent") or row.get("name") or "未知")]
        conditions.extend(
            str(tag)
            for tag in row.get("tags") or []
            if str(tag).startswith(("Mini:", "System: Attempts"))
        )
        if row.get("reasoning_effort"):
            conditions.append("reasoning_effort=" + str(row["reasoning_effort"]))
        if row.get("mini-swe-agent_version"):
            conditions.append(str(row["mini-swe-agent_version"]))
        if row.get("agent_org"):
            conditions.append("代理开发方 " + str(row["agent_org"]))
        scores.append(
            {
                "外部编号": folder,
                "评测": source["benchmark"],
                "版本": "Verified",
                "模型": row.get("model_display") or row["name"],
                "公司": row.get("model_org") or "",
                "测试方": "待核实",
                "条件": " / ".join(conditions),
                "指标": "解决率",
                "得分": resolved,
                "单位": "%",
                "日期": row["date"],
                "原始链接": source["url"],
                "备注": "官方核验标记为真" if row.get("checked") is True else "",
                "排名": rank,
            }
        )
    return scores


def _metr_scores(payload: bytes, source: dict) -> list[dict]:
    data = yaml.safe_load(payload)
    scores = []
    for model, row in data["results"].items():
        version = row.get("benchmark_name") or data["benchmark_name"]
        conditions = " / ".join(
            scaffold for scaffold in row.get("scaffolds") or [] if scaffold
        )
        for probability in (50, 80):
            key = f"p{probability}_horizon_length"
            metric = row["metrics"].get(key) or {}
            estimate = metric.get("estimate")
            if not _number(estimate) or estimate < 0:
                continue
            low, high = metric.get("ci_low"), metric.get("ci_high")
            note = "日期为模型发布时间"
            if _number(low) and _number(high):
                note += f"。来源给出的区间为 {low:g} 至 {high:g} 分钟"
            scores.append(
                {
                    "外部编号": f"{version}:{model}:p{probability}",
                    "评测": source["benchmark"],
                    "版本": version.removeprefix("METR-Horizon-"),
                    "模型": model,
                    "公司": "",
                    "测试方": "METR",
                    "条件": conditions,
                    "指标": f"{probability}% 成功率任务时长",
                    "得分": estimate,
                    "单位": "分钟",
                    "日期": str(row.get("release_date") or ""),
                    "原始链接": source["url"],
                    "备注": note,
                }
            )
    if not scores:
        raise ValueError("METR 缺少有效时长数据")
    return scores


class _FeedText(HTMLParser):
    blocks = frozenset(
        [
            "article",
            "blockquote",
            "br",
            "div",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "hr",
            "li",
            "main",
            "p",
            "pre",
            "section",
            "td",
            "th",
        ]
    )
    excluded = frozenset(
        [
            "aside",
            "footer",
            "form",
            "iframe",
            "nav",
            "noscript",
            "script",
            "style",
            "svg",
            "template",
        ]
    )

    def __init__(self, *, article_only=False):
        super().__init__()
        self.article_only = article_only
        self.parts = []
        self.excluded_tags = []
        self.landmarks = []

    def handle_starttag(self, tag, attrs):
        tag = tag.rsplit(":", 1)[-1]
        if tag in self.excluded:
            if not self.excluded_tags:
                self.parts.append(" ")
            self.excluded_tags.append(tag)
        elif not self.excluded_tags:
            if tag in {"main", "article"}:
                self.landmarks.append(tag)
            if tag in self.blocks:
                self.handle_data(" ")

    def handle_endtag(self, tag):
        tag = tag.rsplit(":", 1)[-1]
        if self.excluded_tags:
            if self.excluded_tags[-1] == tag:
                self.excluded_tags.pop()
            return
        if tag in self.blocks:
            self.handle_data(" ")
        if self.landmarks and tag == self.landmarks[-1]:
            self.landmarks.pop()

    def handle_data(self, data):
        if not self.excluded_tags and (self.landmarks or not self.article_only):
            self.parts.append(data)


def _plain_text(value: str, *, article_only=False) -> str:
    parser = _FeedText(article_only=article_only)
    parser.feed(value)
    parser.close()
    return " ".join("".join(parser.parts).split())


def _feed_summary(entry) -> str:
    candidates = []
    for child in entry:
        name = _local_name(child)
        if name not in {"content", "encoded", "summary", "description"}:
            continue
        if len(child):
            body = _plain_text(ET.tostring(child, encoding="unicode"))
        elif child.get("type") == "text":
            body = " ".join((child.text or "").split())
        else:
            body = _plain_text(child.text or "")
        if body:
            candidates.append((body, name in {"content", "encoded"}))
    return max(
        candidates, key=lambda item: (len(item[0]), item[1]), default=("", False)
    )[0]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _same_https_origin(link: str, base: str) -> bool:
    try:
        target, origin = urlsplit(link), urlsplit(base)
        return (
            target.scheme == origin.scheme == "https"
            and target.hostname == origin.hostname
            and target.username is None
            and target.password is None
            and target.port in {None, 443}
        )
    except ValueError:
        return False


def _article_text(link: str) -> str:
    deadline = time.monotonic() + ARTICLE_DEADLINE
    request = Request(link, headers={"User-Agent": "Studio-Benchmark-Monitor/1.0"})
    try:
        with build_opener(_NoRedirect()).open(
            request, timeout=ARTICLE_TIMEOUT
        ) as response:
            if response.headers.get_content_type() not in {
                "text/html",
                "application/xhtml+xml",
            }:
                return ""
            raw = bytearray()
            while time.monotonic() < deadline:
                chunk = response.read1(min(65536, MAX_ARTICLE_BYTES + 1 - len(raw)))
                if not chunk:
                    charset = response.headers.get_content_charset() or "utf-8"
                    return _plain_text(
                        raw.decode(charset, errors="replace"), article_only=True
                    )
                raw.extend(chunk)
                if len(raw) > MAX_ARTICLE_BYTES:
                    return ""
    except (OSError, ValueError, LookupError, HTTPException):
        return ""
    return ""


def _local_name(element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _field(element, *names: str) -> str:
    for name in names:
        for child in element:
            if _local_name(child) == name:
                value = "".join(child.itertext()).strip()
                if value:
                    return value
    return ""


def _date_time(value: str) -> str:
    if not value:
        return ""
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError:
        try:
            timestamp = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return ""
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC).isoformat()


def _feed_link(entry, base: str) -> str:
    for child in entry:
        if _local_name(child) != "link" or child.get("rel", "alternate") != "alternate":
            continue
        link = (child.get("href") or child.text or "").strip()
        if link:
            try:
                url = urljoin(base, link)
                if urlsplit(url).scheme in {"https", "http"}:
                    return url
            except ValueError:
                continue
    return ""


def _news(payload: bytes, source: dict, *, read_articles=False) -> list[dict]:
    root = ET.fromstring(payload)
    if _local_name(root) not in {"rss", "feed", "RDF"}:
        raise ValueError("信源响应不是 RSS 或 Atom")
    opinion = source["kind"] == "rss_opinion"
    stories = []
    seen = set()
    article_requests = 0
    for entry in root.iter():
        if _local_name(entry) not in {"item", "entry"}:
            continue
        title = _plain_text(_field(entry, "title"))
        link = _feed_link(entry, source["url"])
        if not title or not link or link in seen:
            continue
        summary = _feed_summary(entry)
        if (
            not summary
            and read_articles
            and article_requests < MAX_ARTICLES_PER_FEED
            and _same_https_origin(link, source["url"])
        ):
            article_requests += 1
            summary = _article_text(link)
        if opinion and not EVALUATION_TERMS.search(f"{title} {summary}"):
            continue
        seen.add(link)
        stories.append(
            {
                "标题": title,
                "原始链接": link,
                "发布时间": _date_time(
                    _field(entry, "published", "pubDate", "updated", "date")
                ),
                "摘要": summary[:MAX_SUMMARY_CHARS],
                "类型": "独立观点" if opinion else "机构动态",
                "评测": source["benchmark"],
            }
        )
    return stories


def fetch(source: dict) -> tuple[list[dict], list[dict]]:
    """接收版本库内可信配置的信源，返回（新闻条目，跑分条目）。"""
    kind = source["kind"]
    if kind not in {"swe_bench", "metr_horizon", "rss", "rss_opinion"}:
        raise ValueError(f"未知信源类型 {kind}")
    payload = _download(source["url"])
    if kind == "swe_bench":
        return [], _swe_scores(payload, source)
    if kind == "metr_horizon":
        return [], _metr_scores(payload, source)
    read_articles = any(
        all(source.get(key) == item[key] for key in ("id", "url", "kind"))
        for item in config()
    )
    return _news(payload, source, read_articles=read_articles), []
