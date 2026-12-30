"""公开站只服务经过筛选的快照。采集任务单独运行，不向网页进程传入飞书凭证。"""
import argparse
import base64
import binascii
import hashlib
import json
from collections import Counter
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote_to_bytes
from pathlib import Path

from .digest import ready
from .mobile import write_snapshot
from .reading import _time
from .public_feed import public_feed, valid_metadata, valid_ids, valid_reason
from .public_ranks import rank_html, latest_boards, masthead, CSS

PAGE = Path(__file__).with_name("public_feed.html")
EVENT = {"title", "category", "collected", "sources"}
SOURCE = {"title", "summary", "source", "published", "collected", "url"}
SOURCE_NEWS = SOURCE | {"scope", "label", "basis"}


def validate(feed):
    # 指错文件时拒绝响应，绝不直接发送含有原文和记录编号的内部快照。
    if (not isinstance(feed, dict) or set(feed) != {"generated", "events"}
            or not isinstance(feed["generated"], str) or not isinstance(feed["events"], list)):
        raise ValueError("invalid feed")
    for event in feed["events"]:
        if (not isinstance(event, dict) or set(event) != EVENT
                or any(not isinstance(event[k], str) for k in EVENT - {"sources"})
                or not isinstance(event["sources"], list) or not event["sources"]):
            raise ValueError("invalid event")
        for source in event["sources"]:
            optional = {"reason", "board_ids"}
            if (not isinstance(source, dict) or set(source) - optional not in (SOURCE, SOURCE_NEWS)
                    or any(not isinstance(v, str) for k,v in source.items() if k != "board_ids")):
                raise ValueError("invalid source")
            if (set(source) != SOURCE and (not valid_metadata(source)
                    or ("board_ids" in source and not valid_ids(source["board_ids"]))
                    or ("reason" in source and not valid_reason(source["reason"], source)))):
                raise ValueError("invalid source classification")
    return feed


def publish(source, output):
    if Path(source).resolve() == Path(output).resolve():
        raise ValueError("公开输出必须与内部快照分开")
    data = json.loads(Path(source).read_bytes())
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        raise ValueError("快照不可用")
    result = validate(public_feed(data))
    write_snapshot(output, result)
    print("公开事件", len(result["events"]))


PAGE_SIZE = 20


def _index(snapshot):
    """只在公开文件被替换时重新校验、索引。"""
    data = validate(json.loads(Path(snapshot).read_bytes()))
    rows = []
    now = datetime.now(timezone.utc)
    occurrences = Counter()
    for event in data["events"]:
        sources = [s for s in event["sources"] if (t := _time(s["collected"])) and t <= now
                   and ready(s["title"], s["summary"])]
        if not sources:
            continue
        first = sources[0]
        event = dict(event, sources=sources, title=first["title"], collected=first["collected"])
        digest = hashlib.sha256(json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        identity = (_time(first["collected"]).astimezone(timezone.utc).isoformat(), digest)
        occurrences[identity] += 1
        key = (*identity, occurrences[identity])
        text = " ".join([event["category"], *(s.get(k, "") for s in sources for k in ("title", "source", "summary", "reason"))])
        rows.append((key, text.casefold(), event))
    rows.sort(key=lambda r: r[0], reverse=True)
    return data["generated"], rows, sorted({r[2]["category"] for r in rows})


def _page(index, query):
    generated, rows, categories = index
    import re
    if re.search(r"%(?![0-9a-fA-F]{2})", query):
        raise ValueError("invalid encoding")
    unquote_to_bytes(query).decode("utf-8", errors="strict")
    args = parse_qs(query, keep_blank_values=True, max_num_fields=5, strict_parsing=True, errors="strict")
    if any(k not in {"q", "category", "before", "scope"} or len(v) != 1 for k, v in args.items()):
        raise ValueError("invalid query")
    search = args.get("q", [""])[0].strip().casefold()
    category = args.get("category", [""])[0]
    token = args.get("before", [""])[0]
    scope = args.get("scope", ["all"])[0]
    if scope not in ("all", "compare", "benchmark"):
        raise ValueError("invalid scope")
    if len(search) > 1000 or len(category) > 1000 or len(token) > 512:
        raise ValueError("invalid query")
    before = None
    if token:
        try:
            raw = base64.b64decode(token.encode("ascii"), altchars=b"-_", validate=True)
            before = json.loads(raw)
            if (not isinstance(before, list) or len(before) != 3
                    or not isinstance(before[0], str) or not _time(before[0])
                    or not isinstance(before[1], str) or len(before[1]) != 64
                    or any(c not in "0123456789abcdef" for c in before[1])
                    or type(before[2]) is not int or before[2] < 1):
                raise ValueError("invalid cursor")
            before = tuple(before)
        except (ValueError, TypeError, UnicodeError, binascii.Error, OverflowError) as exc:
            raise ValueError("invalid cursor") from exc
    def matches(source):
        # 旧版快照只有比较新闻，保留原有读取方式。
        value = source.get("scope", "compare")
        return scope == "all" or value in (scope, "both")

    items = []
    for key, text, event in rows:
        if ((category and category != event["category"]) or search not in text
                or not any(matches(s) for s in event["sources"])):
            continue
        items.append((key, event))
    remaining = [(key, event) for key, event in items if before is None or key < before]
    page = remaining[:PAGE_SIZE]
    cursor = ""
    if len(remaining) > PAGE_SIZE:
        cursor = base64.urlsafe_b64encode(json.dumps(page[-1][0], separators=(",", ":")).encode()).decode()
    return dict(generated=generated, events=[event for _, event in page], categories=categories,
                total=len(items), next=cursor)


def _catalog(path, *, newest=False):
    from . import board_sync, board_feed
    data = board_sync.load(path)
    catalog = {b["id"]:b for b in board_feed.catalog()}
    catalog.update({k:v["board"] for k,v in data.items() if k.startswith("auto-")})
    if newest:
        return latest_boards([b for k,b in catalog.items() if k in data and not data[k].get("disabled")])
    return {k:dict(id=k, kind=b["kind"], name=b["name"], count=len(data[k]["rows"]))
            for k,b in catalog.items() if k in data and not data[k].get("disabled")}


def _links(page, catalog):
    """快照更新不同步时不显示还没有成绩的链接，绝不接受新闻自行提供的目标网址。"""
    events = []
    for event in page["events"]:
        sources = []
        for source in event["sources"]:
            row = source.copy()
            links = [catalog[k] for k in row.pop("board_ids", []) if k in catalog]
            if links:
                row["boards"] = links
            sources.append(row)
        events.append(dict(event, sources=sources))
    return dict(page, events=events)


def _related(index):
    by_id = {}
    for _, _, event in index[1]:
        for source in event["sources"]:
            for key in source.get("board_ids", []):
                items = by_id.setdefault(key, [])
                if len(items) < 3 and all(x["url"] != source["url"] for x in items):
                    items.append(dict(title=source["title"], url=source["url"]))
    return by_id


def handler(snapshot):
    @lru_cache(maxsize=1)
    def read_index(identity):
        return _index(snapshot)

    template = PAGE.read_text("utf8").replace("/* common */", CSS).replace("<!-- mast -->", masthead("读报"))
    rank_path = Path(snapshot).with_name("standings.json")

    @lru_cache(maxsize=1)
    def board_catalog(identity):
        try:
            return _catalog(rank_path)
        except (OSError, KeyError, ValueError, TypeError):
            return {}

    @lru_cache(maxsize=1)
    def front_page(identity):
        try:
            newest = _catalog(rank_path, newest=True) if identity else ''
        except (OSError, KeyError, ValueError, TypeError):
            newest = ''
        return template.replace("<!-- latest -->", newest).encode()

    @lru_cache(maxsize=2)
    def rank_page(kind, identity, news_identity):
        try:
            related = _related(read_index(news_identity)) if news_identity else {}
        except (OSError, ValueError, TypeError, OverflowError):
            related = {}
        return rank_html(kind, snapshot=rank_path, related=related).encode()

    def identity(path):
        try:
            info = Path(path).stat()
            return info.st_ino, info.st_mtime_ns, info.st_size
        except OSError:
            return None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body=b"", kind="text/plain"):
            self.send_response(status)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            if status == 405:
                self.send_header("Allow", "GET, HEAD")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            path, _, query = self.path.partition("?")
            if path in ("/models/", "/products/"):
                path = path[:-1]
            if path in ("/models", "/products"):
                return self.reply(200, rank_page(path[1:], identity(rank_path), identity(snapshot)), "text/html")
            if path == "/":
                return self.reply(200, front_page(identity(rank_path)), "text/html")
            if path != "/api/data":
                return self.reply(404)
            try:
                info = Path(snapshot).stat()
                index = read_index((info.st_ino, info.st_mtime_ns, info.st_size))
            except (OSError, ValueError, TypeError, OverflowError):
                return self.reply(503)
            try:
                page = _page(index, query)
                data = json.dumps(_links(page, board_catalog(identity(rank_path))), ensure_ascii=False).encode()
            except (ValueError, TypeError, OverflowError):
                return self.reply(400)
            self.reply(200, data, "application/json")

        do_HEAD = do_GET

        def do_POST(self):
            self.reply(405)

        do_PUT = do_PATCH = do_DELETE = do_POST

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("publish")
    export.add_argument("--source", required=True)
    export.add_argument("--output", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--snapshot", required=True)
    serve.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.command == "publish":
        publish(args.source, args.output)
    else:
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler(args.snapshot)) as server:
            server.serve_forever()


if __name__ == "__main__":
    main()
