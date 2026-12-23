"""公开站只服务经过筛选的快照。采集任务单独运行，不向网页进程传入飞书凭证。"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .mobile import live_snapshot, write_snapshot
from .public_feed import public_feed
from .public_ranks import rank_html

PAGE = Path(__file__).with_name("public_feed.html")
EVENT = {"title", "category", "collected", "sources"}
SOURCE = {"title", "summary", "source", "published", "collected", "url"}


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
            if (not isinstance(source, dict) or set(source) != SOURCE
                    or any(not isinstance(item, str) for item in source.values())):
                raise ValueError("invalid source")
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


def handler(snapshot):
    pages = {"/": PAGE.read_bytes()}
    for name in ("models", "products"):
        pages["/" + name] = rank_html(name).encode()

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
            path = self.path.partition("?")[0]
            if path in pages:
                return self.reply(200, pages[path], "text/html")
            if path != "/api/data":
                return self.reply(404)
            try:
                snapshot_data = validate(json.loads(Path(snapshot).read_bytes()))
                data = json.dumps(live_snapshot(snapshot_data), ensure_ascii=False).encode()
            except (OSError, ValueError, TypeError, OverflowError):
                return self.reply(503)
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
