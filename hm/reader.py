"""只供本机阅读的情报视图与人工标记。"""

import hmac
import json
import re
import secrets
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from threading import Lock
from urllib.parse import parse_qsl, urlsplit

from . import intake, intel, reading, digest, editor


_TABLE = "情报库"
_IRRELEVANT = "不相关"
_FIELDS = {"evening": "晚上聊", "note": "我的想法", "irrelevant": "筛选反馈"}
_CACHE_SECONDS = 30
# 两个 95,000 字符的文本字段即使完全转义为 JSON 也能放进同一个请求。
_MAX_BODY = 3 * 1024 * 1024
_CONTENT_TYPE = re.compile(r'application/json(?:\s*;\s*charset="?utf-8"?)?', re.I)
_DOMAIN = re.compile(r"(?:[a-z0-9-]+\.)+(?:[a-z][a-z0-9-]*)", re.I)
_BENCHMARKS = {
    "arc-agi-2": re.compile(r"(?<![a-z0-9])ARC[- ]AGI[- ]2(?![a-z0-9.])", re.I),
    "gpqa-diamond": re.compile(r"(?<![a-z0-9])GPQA[- ]Diamond(?![a-z0-9])", re.I),
    "mmlu": re.compile(r"(?<![a-z0-9-])MMLU(?![a-z0-9-]| +Pro)", re.I),
    "hle": re.compile(r"(?<![a-z0-9])(?:Humanity['’]s Last Exam|HLE)(?![a-z0-9-])", re.I),
    "osworld": re.compile(r"OSWorld[- ]Verified(?![a-z0-9])", re.I),
    "terminal-bench-2": re.compile(r"Terminal[- ]Bench +2\.0(?![a-z0-9.])", re.I),
    "livecodebench": re.compile(r"LiveCodeBench +(?:release_)?v6(?![a-z0-9])", re.I),
    "mmmu": re.compile(r"(?<![a-z0-9-])MMMU(?![a-z0-9-]| +Pro)", re.I),
    "swe-verified": re.compile(r"(?<![a-z0-9])SWE[- ]bench\s+Verified(?![a-z0-9])", re.I),
    "metr-horizon": re.compile(r"\bMETR\s+(?:time[- ]horizons?\b|时间跨度|任务时长)", re.I),
}


def _text(row, field):
    return str(row.get(field) or "").strip()


def public_query(url):
    """仅保留定位公开条目所必需的标识，其他参数全部丢弃。"""
    allowed = {
        ("news.ycombinator.com", "/item"): ("id", r"[0-9]+"),
        ("matharena.ai", "/"): ("comp", r"[a-zA-Z0-9_-]+"),
        ("www.youtube.com", "/watch"): ("v", r"[a-zA-Z0-9_-]{11}"),
    }
    rule = allowed.get((url.hostname, url.path))
    if not rule:
        return ""
    key, pattern = rule
    values = [value for name, value in parse_qsl(url.query, keep_blank_values=True) if name == key]
    return f"{key}={values[0]}" if len(values) == 1 and re.fullmatch(pattern, values[0]) else ""


def _safe_url(value):
    if not value or any(c.isspace() or ord(c) < 32 or c in '\\<>"' for c in value):
        return ""
    try:
        url = urlsplit(value)
        host = (url.hostname or "").rstrip(".")
        port = url.port
    except ValueError:
        return ""
    if url.scheme not in {"https", "http"} or url.username is not None or port == 0:
        return ""
    try:
        address = ip_address(host)
    except ValueError:
        try:
            domain = host.encode("idna").decode("ascii")
        except UnicodeError:
            return ""
        if not _DOMAIN.fullmatch(domain) or domain.endswith(
            (".localhost", ".local", ".internal", ".home.arpa")
        ):
            return ""
        # 浏览器会把以十六进制数字结尾的主机名当作 IPv4 地址解析。
        if re.fullmatch(r"0x[0-9a-f]*", domain.rsplit(".", 1)[-1], re.I):
            return ""
    else:
        if not address.is_global or address.is_multicast:
            return ""
    query = public_query(url)
    return url._replace(query=query, fragment="").geturl()


def _date(row):
    for field, kind in (("发布时间", "公布"), ("采集时间", "采集")):
        try:
            return date.fromisoformat(_text(row, field)[:10]).isoformat(), kind
        except ValueError:
            continue
    return "", ""


def _benchmark(row, url):
    source = _text(row, "信源编号")
    if source in _BENCHMARKS:
        return source
    names = "\n".join(_text(row, field) for field in ("评测", "标题", "中文标题"))
    matches = {key for key, pattern in _BENCHMARKS.items() if pattern.search(names)}
    link = urlsplit(url)
    host = (link.hostname or "").rstrip(".")
    if host in {"swebench.com", "www.swebench.com"} and link.path.startswith("/verified/"):
        matches.add("swe-verified")
    if host in {"metr.org", "www.metr.org"} and link.path.startswith("/time-horizons/"):
        matches.add("metr-horizon")
    return next(iter(matches)) if len(matches) == 1 else ""


def _background(row):
    """正文只提供延伸阅读，不据此认定评测版本或建立反向关联。"""
    text = "\n".join(_text(row, k) for k in ("标题", "中文标题", "摘要", "中文摘要"))
    found = {key for key, pattern in _BENCHMARKS.items() if pattern.search(text)}
    if re.search(r"\bMETR\b", text) and re.search(r"time[- ]horizons?|时间跨度", text, re.I):
        found.add("metr-horizon")
    return next(iter(found)) if len(found) == 1 else ""


def payload(db, mode):
    """从当前情报生成只读快照，保留每条原记录的编号。"""
    if mode not in ("online", "local"):
        raise ValueError("阅读模式无效")
    sources = {source["id"]: source for source in intake.config()}
    items = {}
    rows = []
    for row in db.rows(_TABLE):
        key = row["编号"]
        url = _safe_url(_text(row, "原始链接"))
        host = urlsplit(url).hostname or ""
        source = sources.get(_text(row, "信源编号"), {})
        manual = row.get("采集方式") in (None, "", "人工", "重复投稿")
        label = source.get("name") or ("人工收件箱" if manual else host or "来源未标注")
        original_title = _text(row, "标题")
        title, selected_summary = reading.content(row)
        title = title or original_title or _text(row, "评测")
        title = title or host or "未命名情报"
        # 有些人工收件的标题就是提交地址，避免展示含私密参数的原字符串。
        if title == _text(row, "原始链接"):
            title = host or "未命名情报"
        raw = _text(row, "摘要")
        summary = _text(row, "中文摘要")
        feedback = row.get("筛选反馈") or ""
        row = {
            **row,
            "标题": original_title or title,
            "原始链接": url,
            "引用链接": _safe_url(_text(row, "引用链接")),
            "评测": _text(row, "评测"),
            "备注": _text(row, "备注"),
        }
        if editor.PRIVATE.search(" ".join(_text(row, k) for k in ("标题", "中文标题", "备注", "我的想法", "情报分类"))):
            items[key] = {"id": key, "title": "保密标记，请在飞书原记录查看", "category": "", "source": "",
                          "date": "", "dateKind": "", "benchmark": "", "background": "", "summary": "",
                          "quote": "", "url": "", "related": [], "evening": row.get("晚上聊") is True,
                          "note": "", "pending": reading.flagged(row), "notePending": False,
                          "irrelevant": feedback == _IRRELEVANT, "canMarkIrrelevant": False, "featured": False, "private": True}
            continue
        if original_title or url:
            rows.append(row)
        day, date_kind = _date(row)
        items[key] = {
            "id": key,
            "title": title[:220],
            "category": _text(row, "情报分类") or intel.category(row, source),
            "source": label,
            "date": day,
            "dateKind": date_kind,
            "benchmark": _benchmark(row, url),
            "background": _background(row),
            "summary": reading._summary(row) if row.get("采集方式") == "自动" else summary or raw,
            "quote": _text(row, "事实摘录") or (raw if summary != raw else ""),
            "url": url,
            "related": [],
            "evening": row.get("晚上聊") is True,
            "note": str(row.get("我的想法") or ""),
            "pending": reading.flagged(row),
            "notePending": reading.note_updated(row),
            "irrelevant": feedback == _IRRELEVANT,
            "canMarkIrrelevant": feedback in ("", _IRRELEVANT),
            "featured": row.get("阅读中") is True,
        }
    for group in intel.clusters(rows):
        articles = [items[row["编号"]] for row in group]
        for item in articles:
            seen = {"", item["url"]}
            for other in articles:
                if other["url"] not in seen:
                    item["related"].append({k: other[k] for k in ("title", "source", "url")})
                    seen.add(other["url"])
    articles = sorted(items.values(), key=lambda item: (item["date"], item["id"]), reverse=True)
    return {"mode": mode, "asOf": articles[0]["date"] if articles else "", "items": articles}


class _MarkError(ValueError):
    status = 400
    message = "标记格式无效"

    def __init__(self):
        super().__init__(self.message)


class _Missing(_MarkError):
    status = 404
    message = "找不到这条情报"


class _Conflict(_MarkError):
    status = 409
    message = "当前标记无法更新，请刷新后核对"


def _validate(body):
    if not isinstance(body, dict) or body.keys() != {"id", "field", "value", "previous"}:
        raise _MarkError()
    key, field = body["id"], body["field"]
    if (
        not isinstance(key, str) or not key.strip() or len(key) > 256
        or not isinstance(field, str) or field not in _FIELDS
    ):
        raise _MarkError()
    expected = str if field == "note" else bool
    for value in (body["value"], body["previous"]):
        if type(value) is not expected:
            raise _MarkError()
        if isinstance(value, str) and (len(value) > 95000 or re.search(r"[\ud800-\udfff]", value)):
            raise _MarkError()


def mark(db, body):
    """每次只保存一个人工标记，编辑前核对浏览器看到的值。"""
    _validate(body)
    field, key = body["field"], body["id"]
    row = db.get(_TABLE, key)
    if row is None:
        raise _Missing()
    name = _FIELDS[field]
    value = body["value"]
    if field == "note":
        current = str(row.get(name) or "")
    elif field == "evening":
        current = row.get(name) is True
    else:
        current = row.get(name) == _IRRELEVANT
    if current != body["previous"]:
        raise _Conflict()
    if current == value:
        return
    if field == "irrelevant":
        if row.get(name) and not current:
            raise _Conflict()
        value = _IRRELEVANT if value else ""
    db.put(_TABLE, key, **{name: value})
    db.save()


def _unique_fields(pairs):
    body = dict(pairs)
    if len(body) != len(pairs):
        raise _MarkError()
    return body


class _ReaderServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # 不输出浏览请求、表数据或外部接口异常。
        pass


def _server(make_db, render, port, fallback=None):
    token = secrets.token_urlsafe(32)
    pages = {}
    expires = 0.0
    lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, format, *args):
            pass

        def _response(self, status, content, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "connect-src 'self'; img-src 'self' data:; font-src 'self'; "
                "base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
            )
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(content)

        def _json(self, status, **body):
            self._response(status, json.dumps(body, ensure_ascii=False).encode(), "application/json")

        def send_error(self, code, message=None, explain=None):
            self._json(code, ok=False, error="请求无效")

        def _header(self, name):
            values = self.headers.get_all(name) or []
            return values[0] if len(values) == 1 else ""

        def _allowed(self, *, write=False):
            host = f"127.0.0.1:{self.server.server_port}"
            if self._header("Host") != host:
                return False
            origin = f"http://{host}"
            if (write or "Origin" in self.headers) and self._header("Origin") != origin:
                return False
            return not write or hmac.compare_digest(
                self._header("X-HM-Token").encode(), token.encode()
            )

        def do_GET(self):
            nonlocal pages, expires
            if not self._allowed():
                self._json(403, ok=False, error="请求未获授权")
                return
            try:
                with lock:
                    if time.monotonic() >= expires:
                        pages = render(make_db(), token)
                        expires = time.monotonic() + _CACHE_SECONDS
                    page = pages.get(self.path.partition("?")[0])
                content = page.encode() if page is not None else None
            except Exception:
                if fallback and self.path.partition("?")[0] == "/benchmarks.html":
                    self._response(200, fallback.encode(), "text/html")
                    return
                self._json(503, ok=False, error="暂时无法读取情报")
                return
            if content is None:
                self._json(404, ok=False, error="找不到页面")
            else:
                self._response(200, content, "text/html")

        do_HEAD = do_GET

        def do_POST(self):
            nonlocal pages, expires
            if not self._allowed(write=True):
                self._json(403, ok=False, error="请求未获授权")
                return
            if self.path != "/api/mark":
                self._json(404, ok=False, error="找不到标记接口")
                return
            if not _CONTENT_TYPE.fullmatch(self._header("Content-Type")):
                self._json(415, ok=False, error="标记请求需要 JSON")
                return
            length = self._header("Content-Length")
            if "Transfer-Encoding" in self.headers or not re.fullmatch(r"[1-9][0-9]*", length):
                self._json(400, ok=False, error="内容长度无效")
                return
            if len(length) > 7 or int(length) > _MAX_BODY:
                self._json(413, ok=False, error="标记内容过长")
                return
            try:
                raw = self.rfile.read(int(length))
                if len(raw) != int(length):
                    raise _MarkError()
                body = json.loads(raw.decode(), object_pairs_hook=_unique_fields)
            except (ValueError, OSError, RecursionError):
                self._json(400, ok=False, error="标记格式无效")
                return
            try:
                with lock:
                    _validate(body)
                    # 更新始终读取最新记录，失效后只在需要时重新渲染。
                    pages, expires = {}, 0.0
                    mark(make_db(), body)
            except _MarkError as exc:
                self._json(exc.status, ok=False, error=exc.message)
            except Exception:
                self._json(503, ok=False, error="暂时无法保存标记")
            else:
                self._json(200, ok=True)

    return _ReaderServer(("127.0.0.1", port), Handler)


def serve(make_db, render, port, fallback=None):
    """运行本机页面。渲染器返回由路径指定的 HTML 页面。"""
    with _server(make_db, render, port, fallback) as server:
        print(f"阅读站 http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
