"""本地读报与静态跑分页。公开构建仅消费经过筛选的榜单快照，绝不打开工作室数据表。"""

import argparse
import hashlib
from html import escape
from datetime import date
import json
import math
import ipaddress
from pathlib import Path
import re
from urllib.parse import urlsplit

from . import collect, intake, ranks
from .store import Store

ROOT = intake.ROOT
WEB = ROOT / "web"
SNAPSHOT = WEB / "scores.json"
NEWS = WEB / "news.json"
OVERALL = WEB / "overall.json"
OUTPUT = ROOT / "runtime" / "site"
SWE, METR = "swe-verified", "metr-horizon"
SOURCE = {SWE: "https://www.swebench.com/", METR: "https://metr.org/time-horizons/"}
METRICS = {
    (SWE, "解决率"): ("resolved", "%"),
    (METR, "50% 成功率任务时长"): ("p50", "分钟"),
    (METR, "80% 成功率任务时长"): ("p80", "分钟"),
}


def registry():
    return ranks.aliases("models")


def project(sid, score, extra=None):
    """只对来自官方公开文件的解析结果做字段投影。"""
    metric, unit = METRICS[sid, score["指标"]]
    value = score["得分"]
    if (
        score["单位"] != unit
        or type(value) not in (float, int)
        or not math.isfinite(value)
        or value < 0
        or (sid == SWE and value > 100)
    ):
        raise ValueError("榜单数值或单位不合法")
    when = score.get("日期") or ""
    if when:
        date.fromisoformat(when)
    details = extra or {}
    release = str(details.get("model_release_date") or "") if sid == SWE else when
    if release:
        release = date.fromisoformat(release).isoformat()
    model = score["模型"]
    conditions = score.get("条件") or ""
    agent = details.get("agent") or conditions.split(" / ", 1)[0] or "未注明"
    # 输出不携带任何原始 URL 参数、编辑备注或飞书记录标识。
    return {
        "benchmark": sid, "metric": metric, "unit": unit, "value": value,
        "rawModel": model, "version": score["版本"], "date": when,
        "modelReleasedAt": release, "agent": agent, "conditions": conditions,
        "verified": sid == SWE and details.get("checked") is True,
        "entry": score["外部编号"],
    }



def validate_public_url(url):
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        port = parts.port
        if (parts.scheme != "https" or not host or parts.username is not None
                or parts.password is not None or "\\" in url
                or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)
                or not re.fullmatch(r"[a-zA-Z0-9.-]+", host)
                or any(not label or label.startswith("-") or label.endswith("-")
                       for label in host.split("."))
                or "." not in host or host.lower().endswith((".localhost", ".local", ".internal"))
                or (port is not None and not 1 <= port <= 65535)):
            raise ValueError("不安全的公开动态链接")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise ValueError("不安全的公开动态链接")
    except ValueError as exc:
        raise ValueError("不安全的公开动态链接") from exc


def public_news(categories):
    """只读取人工核实的公开动态，拒绝未声明字段和非公开链接。"""
    data = json.loads(NEWS.read_text("utf8"))
    if not isinstance(data, list):
        raise ValueError("公开动态必须是数组")
    fields = {"kind", "category", "date", "title", "summary", "source", "url"}
    registered = json.loads((ranks.ROOT / "categories.json").read_text("utf8"))
    known = {kind: {"overall", *(item["id"] for item in items)} for kind, items in registered.items()}
    visible = {kind: {"overall", *(item["id"] for item in items)} for kind, items in categories.items()}
    seen = set()
    for item in data:
        if not isinstance(item, dict) or set(item) != fields or any(
            not isinstance(item[k], str) or not item[k].strip() or item[k] != item[k].strip()
            for k in fields
        ):
            raise ValueError("公开动态字段不合法")
        if item["kind"] not in known or item["category"] not in known[item["kind"]]:
            raise ValueError("公开动态类别不合法")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", item["date"]):
            raise ValueError("公开动态日期不合法")
        date.fromisoformat(item["date"])
        validate_public_url(item["url"])
        key = tuple(item[k] for k in sorted(fields))
        if key in seen:
            raise ValueError("重复的公开动态")
        seen.add(key)
    return sorted((item for item in data if item["category"] in visible[item["kind"]]),
                  key=lambda item: item["date"], reverse=True)


def public_overall():
    """综合评测保留原始指标与成绩，不计算跨类别总分。"""
    data = json.loads(OVERALL.read_text("utf8"))
    if not isinstance(data, dict) or set(data) != {"model", "product"}:
        raise ValueError("综合榜类型不合法")
    fields = {"benchmark", "date", "source", "url", "metric", "note", "entries"}
    for board in data.values():
        if not isinstance(board, dict) or set(board) != fields:
            raise ValueError("综合榜字段不合法")
        if any(not isinstance(board[k], str) or not board[k].strip() or board[k] != board[k].strip()
               for k in fields - {"entries"}):
            raise ValueError("综合榜文字不合法")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", board["date"]):
            raise ValueError("综合榜日期不合法")
        date.fromisoformat(board["date"])
        validate_public_url(board["url"])
        entries = board["entries"]
        if not isinstance(entries, list) or len(entries) < 2:
            raise ValueError("综合榜条目不足")
        names = set()
        previous = math.inf
        for row in entries:
            if (not isinstance(row, list) or len(row) != 3
                    or not isinstance(row[0], str) or not row[0].strip() or row[0] != row[0].strip()
                    or not isinstance(row[1], str) or row[1] != row[1].strip()
                    or type(row[2]) not in (int, float) or not math.isfinite(row[2])
                    or not 0 <= row[2] <= 100 or row[2] > previous or row[0] in names):
                raise ValueError("综合榜条目不合法")
            names.add(row[0])
            previous = row[2]
    return data


def build_public(snapshot):
    index = registry()
    records = []
    keys = set()
    for raw in snapshot["rows"]:
        sid, name = raw["benchmark"], raw["rawModel"]
        key = (sid, raw["entry"], raw["metric"])
        if key in keys:
            raise ValueError("重复的榜单条目")
        keys.add(key)
        company, mid, display = index.get((sid, name), ("", "", name))
        if sid not in SOURCE or (raw["metric"], raw["unit"]) not in [
            pair for (source, _), pair in METRICS.items() if source == sid
        ]:
            raise ValueError("未知榜单、指标或单位")
        if type(raw["value"]) not in (int, float) or not math.isfinite(raw["value"]) or raw["value"] < 0 or (sid == SWE and raw["value"] > 100):
            raise ValueError("无效成绩")
        raw_id = "raw-" + hashlib.sha256((sid + ":" + name).encode()).hexdigest()[:16]
        family = next((f for f in ("opus", "sonnet") if f in mid.split("-")), "")
        row = {k: raw[k] for k in (
            "benchmark", "metric", "unit", "value", "version", "date", "agent",
            "conditions", "verified", "entry", "modelReleasedAt", "rawModel"
        )}
        row.update(
            model=display if sid == METR else name,
            modelId=mid or (raw_id if name not in ("Multiple", "Undisclosed", "", "未注明") else ""),
            companyId=company, familyId=family,
            modelKind={"Multiple": "multiple", "Undisclosed": "undisclosed"}.get(
                name, "mapped" if mid else "unmapped"
            ),
            dateKind="source_record" if sid == SWE else "model_release",
            evaluatedAt=None, publishedAt=None, source=SOURCE[sid],
        )
        records.append(row)
    dictionary = json.loads((WEB / "dictionary.json").read_text("utf8"))
    for entry in dictionary:
        if len(entry["questions"]) != 5 or not all(
            url.startswith("https://") for url in [entry["url"], *(x["url"] for x in entry["extra"])]
        ):
            raise ValueError("词条缺少五问或来源")
    boards = ranks.build(records)
    categories = ranks.categories(boards)
    return {"schemaVersion": 2, "boards": boards, "categories": categories, "news": public_news(categories), "overall": public_overall(),
            "asOf": date.fromisoformat(snapshot["asOf"]).isoformat(),
            "results": records, "dictionary": dictionary}


def refresh():
    """显式拉取两份公开数据，生成待检查的独立快照，不接触线上飞书。"""
    rows = []
    for source in intake.config():
        sid = source["id"]
        if sid not in SOURCE:
            continue
        payload = collect._download(source["url"])
        extra = {}
        if sid == SWE:
            scores = collect._swe_scores(payload, source)
            board = next(b for b in json.loads(payload)["leaderboards"] if b["name"] == "Verified")
            extra = {x["folder"]: x for x in board["results"]}
        else:
            scores = collect._metr_scores(payload, source)
        rows.extend(project(sid, row, extra.get(row["外部编号"])) for row in scores)
    if {r["benchmark"] for r in rows} != set(SOURCE):
        raise ValueError("请检查两个榜单输入，已保留原快照")
    return {"asOf": intake.now()[:10], "rows": rows}


def inject(template, name, obj, content=None):
    marker = "/*__" + name + "__*/"
    if content is None:
        content = (WEB / template).read_text("utf8")
    if content.count(marker) != 1:
        raise ValueError("页面缺少唯一的数据入口")
    blob = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    blob = blob.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    return content.replace(marker, "window." + name + " = " + blob + ";")


def demo():
    items = json.loads((WEB / "stories.json").read_text("utf8"))
    return {"mode": "demo", "asOf": "2026-12-16", "items": [
        {"note":"", "evening":False, "irrelevant":False, "featured":True, "related":[], **x}
        for x in items
    ]}


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", "utf8")


def archive(public, items=None):
    # 先组装所需脚本，再注入数据，避免把输入值当作模板。
    page = (WEB / "benchmarks.html").read_text("utf8")
    core = (WEB / ("research.js" if items is not None else "public.js")).read_text("utf8")
    page = page.replace("/*__RANK_STYLE__*/", (WEB / "rank.css").read_text("utf8"))
    core += (WEB / "rank.js").read_text("utf8")
    extension = ""
    if items is not None:
        page = page.replace('<a href="#model-rank">模型榜</a></nav>', '<a href="#model-rank">模型榜</a><a href="#home">评测词典</a><a href="#models">模型库</a><a href="#compare">对比</a></nav>')
        core = core.replace("/*__NOTE_HOOK__*/", "attachCurrentNote({bench,model,id,route,path,params,active,title,query});")
        links = [{key: x.get(key, "") for key in ("id", "title", "benchmark", "modelId")} for x in items]
        extension = "/*__HM_LINKS__*/\n" + (WEB / "notebook.js").read_text("utf8")
        extension = inject(None, "HM_LINKS", links, extension)
        page = page.replace('<a href="benchmarks.json" download>下载公开数据 ↓</a>', '<a href="index.html">返回读报</a>')
    else:
        core = core.replace("/*__NOTE_HOOK__*/", "")
    if items is not None:
        static = "<h1>评测词典</h1>" + "".join(
            f'<h2>{escape(d["name"])}</h2><p>{escape(d["summary"])}</p>'
            + "".join("<p>"+escape(q)+"</p>" for q in d["questions"])
            + f'<a href="{escape(d["url"])}">原始资料</a>' for d in public["dictionary"]
        )
        compare = (WEB / "compare.js").read_text("utf8")
    else:
        static = '<noscript><p>榜单需要启用 JavaScript。您也可以下载公开数据。</p></noscript>'
        compare = ""
    page = page.replace("<!--STATIC-->", static).replace("/*__CORE__*/", core)
    page = page.replace("/*__COMPARE__*/", compare)
    head, tail = page.split("/*__EXTENSION__*/")
    return inject(None, "HM_DATA", public, head) + extension + tail


def build(snapshot, folder, include_demo=False):
    public = build_public(snapshot)
    sample = demo() if include_demo else None
    html = archive(public, sample["items"] if sample else None)
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / "benchmarks.json", public)
    if include_demo:
        (folder / "benchmarks.html").write_text(html, "utf8")
        html = inject("reader.html", "HM_READER", sample)
    else:
        from .public_ranks import rank_html

        (folder / "archive.html").write_text(html, "utf8")
        html = rank_html("models", static=True)
        (folder / "models.html").write_text(html, "utf8")
        (folder / "products.html").write_text(rank_html("products", static=True), "utf8")
    (folder / "index.html").write_text(html, "utf8")


def serve(snapshot, online, port):
    from . import reader, layout
    from .feishu import Feishu

    def db():
        if online:
            return Store(remote=layout.Remote(Feishu()))
        return Store(ROOT / "runtime/local/data.json")

    public = build_public(snapshot)

    # 私人情报与模型仅按同一信源的原始名称精确关联。
    model_ids = {(r["benchmark"], r["rawModel"]): r["modelId"] for r in public["results"]}

    def render(store, token):
        data = reader.payload(store, "online" if online else "local")
        for item in data["items"]:
            row = store.require("情报库", item["id"])
            if row.get("跑分编号"):
                name = str(row.get("标题") or "").partition("记录 · ")[2]
                item["modelId"] = model_ids.get((item["benchmark"], name), "")
        data["benchmarkNames"] = {d["id"]: d["name"] for d in public["dictionary"]}
        page = inject("reader.html", "HM_READER", dict(data, token=token))
        return {"/": page, "/index.html": page, "/benchmarks.html": archive(public, data["items"])}

    reader.serve(db, render, port, fallback=archive(public, []))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "demo", "refresh", "serve"])
    parser.add_argument("--online", action="store_true", help="仅 serve 可接入飞书")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--candidate", action="store_true", help="构建候选快照预览")
    a = parser.parse_args()
    if (a.online and a.action != "serve") or (a.candidate and a.action != "build"):
        parser.error("--online 仅用于 serve，--candidate 仅用于 build")
    candidate = OUTPUT / "candidate.json"
    if a.action == "refresh":
        data = refresh()
        build_public(data)
        candidate.parent.mkdir(parents=True, exist_ok=True)
        write_json(candidate, data)
        print("已生成待审快照", candidate, len(data["rows"]), "条")
        return
    snapshot = json.loads((candidate if a.candidate else SNAPSHOT).read_text("utf8"))
    if a.action == "serve":
        serve(snapshot, a.online, a.port)
        return
    target = OUTPUT / ("candidate" if a.candidate else ("preview" if a.action == "demo" else "public"))
    build(snapshot, target, a.action == "demo")
    print(target / "index.html")


if __name__ == "__main__":
    main()
