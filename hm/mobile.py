"""个人读报：只生成公开字段快照；服务只监听本机，由 HTTPS 代理转发。"""

import argparse
import base64
import hmac
import json
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit, parse_qsl

from . import digest, editor, intake, intel, reading, reader
from .store import Store

COMPILED = ("机器摘录，待核实", "本地编译，待核实")
PAGE = Path(__file__).with_name("mobile.html")
UNSAFE = re.compile(
    r"https?://|www\.|" + editor.EMAIL_PATTERN + r"|\b(?:token|secret|password|api[_ -]?key)\s*[=:]", re.I
)
RID = re.compile(r"rec[A-Za-z0-9]+\Z")


def clean(value, limit=4000):
    text = str(value or "").strip()
    if not text or len(text) > limit or UNSAFE.search(text) or editor.PRIVATE.search(text):
        return ""
    return text


def export(rows, now=None, *, comparisons_only=False, catalog=None):
    now = now or datetime.now(timezone.utc)
    catalog = catalog if catalog is not None else {s["id"]: s for s in intake.config()}
    eligible = []
    decisions = {}
    for row in rows:
        t = reading._collected(row)
        try:
            url_parts = urlsplit(str(row.get("原始链接") or ""))
        except ValueError:
            continue
        secret_query = any(
            re.search(r"token|secret|password|auth|key|signature|credential|session", k, re.I)
            for k, _ in parse_qsl(url_parts.query, keep_blank_values=True)
        )
        private_fields = " ".join(str(row.get(k) or "") for k in ("备注", "我的想法", "附件"))
        if (
            row.get("信源编号") not in catalog
            or row.get("附件")
            or editor.PRIVATE.search(private_fields)
            or UNSAFE.search(private_fields)
            or secret_query
            or row.get("采集方式") != "自动"
            or row.get("收件编号")
            or not t
            or t > now
            or row.get("筛选反馈") == "不相关"
            or row.get("状态") in ("合并", "忽略")
            or not reading._public(row)
        ):
            continue
        if comparisons_only:
            decision = reading.news_decision(row, catalog.get(row.get("信源编号"), {}))
            if not reading.comparison_ready(row, catalog=catalog, decision=decision):
                continue
            decisions[id(row)] = decision
        # 不从旧卡片、同题来源、人工备注或附件复制任何内容。
        url = reader._safe_url(str(row.get("原始链接") or ""))
        title = (
            clean(row.get("中文标题"), 220) if row.get("摘要状态") in COMPILED else ""
        ) or clean(row.get("标题"), 220)
        if not url.startswith("https://") or not title:
            continue
        eligible.append(row)
    result = []
    for group in intel.clusters(eligible):
        group.sort(key=lambda r: reading._collected(r), reverse=True)
        representative = intel.representative(group)
        group.sort(key=lambda r: r is not representative)
        sources = []
        for r in group:
            url = reader._safe_url(str(r.get("原始链接") or ""))
            chosen_title, chosen_summary = reading.content(r)
            title = clean(chosen_title, 220) or clean(r.get("标题"), 220)
            raw = clean(r.get("摘要"))
            note = reading._reading_note(r)
            structured = digest.structured(r)
            summary = clean(chosen_summary) if digest.ready(chosen_title, chosen_summary) else ""
            # 原文条件和局限独立展示，不依赖模型是否保留。
            source = catalog.get(r.get("信源编号"), {})
            rid = str(r.get("_rid") or "")
            status = clean(r.get("摘要状态"), 120)
            # 结构化成绩可重新计算。人工改写任一字段后，不沿用原来的自动整理标记。
            if structured:
                verified = (chosen_title, chosen_summary) == (structured["中文标题"], structured["中文摘要"])
            else:
                verified = r.get("摘要状态") in COMPILED or (
                    not r.get("中文摘要") and chosen_summary == raw
                    and chosen_title == str(r.get("标题") or "").strip()
                )
            if summary and (note or verified):
                status = "已整理的来源摘要"
            elif summary:
                status = "人工整理"
            elif structured:
                status = structured["摘要状态"]
            elif not summary and digest.chinese(raw):
                status = "中文原文片段"
            elif not summary and not raw:
                status = "未取得可展示的正文，请查看出处"
            elif not summary and not status.startswith(("待译", "请求", "中文或证据", "待补")):
                status = "原文片段，待译"
            policy = decisions.get(id(r))
            if policy is None:
                policy = reading.news_decision(r, source)
            metadata = {}
            if policy.get("decision") == "ready" and policy.get("scope") in ("compare", "benchmark", "both"):
                metadata = {k: policy.get(k, "") for k in ("scope", "label", "basis")}
            # 公开快照只携带可回查的事实句和公开榜单标识。不复制记录、重试信息或备注。
            if metadata and summary and (note or verified):
                from . import reasons, research_queue
                if r.get("推荐理由"):
                    reason = clean(reasons.for_row(r), 105)
                    if reason:
                        metadata["reason"] = reason
                ids = research_queue.read_note(r).get("ids")
                if isinstance(ids, list) and ids and len(ids) <= 40 and all(
                        isinstance(v, str) and research_queue.ID.fullmatch(v) for v in ids):
                    metadata["board_ids"] = list(dict.fromkeys(ids))
            sources.append(
                {
                    "title": title,
                    "summary": summary or raw or "来源未提供可展示的摘要。",
                    "original": raw,
                    "status": status or ("原文片段，待译" if not summary and raw else ""),
                    "source": clean(source.get("name"), 120) or "来源未标注",
                    "published": clean(r.get("发布时间"), 80) or "发布时间未披露",
                    "collected": clean(r.get("采集时间"), 80),
                    "url": url,
                    "rid": rid if RID.fullmatch(rid) else "",
                    **metadata,
                }
            )
        first = group[0]
        result.append(
            {
                "title": sources[0]["title"],
                "category": clean(first.get("情报分类"), 80) or "其他",
                "collected": sources[0]["collected"],
                "sources": sources,
            }
        )
    result.sort(key=lambda r: reading._time(r["collected"]), reverse=True)
    return {"generated": now.isoformat(), "events": result}


def write_snapshot(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".mobile-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def live_snapshot(snapshot, now=None):
    # 旧快照不能无限展示过期条目；撤回需刷新或删除快照。
    now = now or datetime.now(timezone.utc)
    events = []
    for event in snapshot.get("events", []):
        sources = [
            s
            for s in event.get("sources", [])
            if (t := reading._time(s.get("collected")))
            and timedelta(0) <= now - t <= timedelta(hours=24)
        ]
        if sources:
            events.append(
                {
                    **event,
                    "sources": sources,
                    "title": sources[0]["title"],
                    "collected": sources[0]["collected"],
                }
            )
    return {**snapshot, "events": events}


def record_url(template, rid):
    if not RID.fullmatch(rid or "") or template.count("{record_id}") != 1:
        return ""
    if "{" in template.replace("{record_id}", "") or "}" in template.replace("{record_id}", ""):
        return ""
    link = template.replace("{record_id}", quote(rid, safe=""))
    try:
        u = urlsplit(link)
        host = (u.hostname or "").lower()
        if (
            "{record_id}" in urlsplit(template).netloc
            or any(
                re.search(r"token|secret|password|auth|signature|credential|session", k, re.I)
                for k, _ in parse_qsl(u.query, keep_blank_values=True)
            )
            or u.scheme != "https"
            or u.username
            or u.password
            or u.port not in (None, 443)
            or not (host.endswith(".feishu.cn") or host.endswith(".larksuite.com"))
            or any(ord(c) < 33 or c in '\\<>"' for c in link)
            or any(
                re.search(r"token|secret|password|auth|key|signature|credential|session", k, re.I)
                for k, _ in parse_qsl(u.query, keep_blank_values=True)
            )
        ):
            return ""
    except ValueError:
        return ""
    return link


def make_handler(path, password, template=""):
    expected = base64.b64encode(("reader:" + password).encode()).decode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if not hmac.compare_digest(self.headers.get("Authorization", ""), "Basic " + expected):
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="Personal reading", charset="UTF-8"')
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
            route = urlsplit(self.path).path
            if route == "/":
                data, kind = PAGE.read_bytes(), "text/html; charset=utf-8"
            elif route == "/api/data":
                try:
                    snapshot = json.loads(Path(path).read_text(encoding="utf-8"))
                    snapshot = live_snapshot(snapshot)
                    snapshot["record_links"] = bool(record_url(template, "recTEST"))
                    data = json.dumps(snapshot, ensure_ascii=False).encode()
                except (OSError, ValueError):
                    self.send_error(503, "Snapshot unavailable")
                    return
                kind = "application/json; charset=utf-8"
            elif route.startswith("/record/"):
                rid = route.removeprefix("/record/")
                try:
                    snapshot = live_snapshot(json.loads(Path(path).read_text(encoding="utf-8")))
                    valid = any(s.get("rid") == rid for e in snapshot["events"] for s in e["sources"])
                except (OSError, ValueError, KeyError, TypeError):
                    valid = False
                link = record_url(template, rid) if valid else ""
                if not link:
                    self.send_error(404)
                    return
                self.send_response(302)
                self.send_header("Location", link)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
            else:
                self.send_error(404)
                return
            self.send_response(200)
            for k, v in [
                ("Content-Type", kind),
                ("Content-Length", str(len(data))),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"),
                (
                    "Content-Security-Policy",
                    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'",
                ),
            ]:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            self.send_error(405)

    return Handler


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    refresh = sub.add_parser("refresh", help="只读刷新本地私有快照")
    source = refresh.add_mutually_exclusive_group(required=True)
    source.add_argument("--online", action="store_true")
    source.add_argument("--local", metavar="JSON")
    refresh.add_argument("--output", required=True)
    serve = sub.add_parser("serve", help="只监听 127.0.0.1，密码由环境变量提供")
    serve.add_argument("--snapshot", required=True)
    serve.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    if args.command == "refresh":
        if args.online:
            from .feishu import Feishu
            from .layout import Remote

            db = Store(remote=Remote(Feishu()))
        else:
            if not Path(args.local).is_file():
                parser.error("本地数据文件不存在")
            db = Store(args.local)
        write_snapshot(args.output, export(db.rows("情报库"), comparisons_only=args.online))
        print("快照已刷新")
    else:
        password = os.environ.get("HM_MOBILE_PASSWORD", "")
        if len(password) < 24 or ":" in password or not password.isascii():
            parser.error("HM_MOBILE_PASSWORD 须为至少 24 位 ASCII 字符，不能包含冒号")
        server = ThreadingHTTPServer(
            ("127.0.0.1", args.port),
            make_handler(args.snapshot, password, os.environ.get("HM_MOBILE_FEISHU_TEMPLATE", "")),
        )
        server.serve_forever()


if __name__ == "__main__":
    main()
