"""一榜一份当前快照。网站不访问飞书，两个出口共用公开源、校验和调度。"""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

from . import board_feed as feed, intake
from .reading import _time

TABLES = {"models": "02 模型榜", "products": "03 产品榜"}
FIELDS = {"榜单": 1, "比较内容": 1, "排名与成绩": 1, "发起人": 1, "更新时间": 1,
          "原榜": 15, "最近核对": 1, "调度": 1}
SEED_DAY = "2026-12-28"


def baseline():
    return {k: dict(feed.check(v), checked=SEED_DAY) for k,v in json.loads(feed.SEED.read_text("utf8")).items()}


def due(board, state, stamp):
    source = {"id": board["id"], "interval": 6, "source_class": "专业评测机构"}
    row = {"间隔小时": 6, "连续失败": state.get("fail", 0), "最近检查": state.get("attempt"),
           "最近成功": state.get("success")}
    activity = {board["id"]: (len(state.get("changes", [])), None)}
    return intake.due(row, stamp, hours=intake.interval_hours(row, source, activity, stamp))


def refresh(previous, stamp, parser=feed.parse):
    seed = baseline()
    def one(b):
        k = b["id"]
        old = previous.get(k) or seed[k]
        if not due(b, old, stamp):
            return k, old
        changes = [t for t in old.get("changes", []) if _time(stamp)-_time(t) < timedelta(days=7)]
        try:
            fresh = feed.check(parser(b))
            if len(fresh["rows"]) < len(old["rows"]) * .6 or (old["updated"] and fresh["updated"] < old["updated"]):
                raise ValueError("原榜条数骤减或日期回退")
            if old["rows"] != fresh["rows"]:
                changes.append(stamp)
            return k, dict(fresh, checked=stamp, success=stamp, attempt=stamp, changes=changes)
        except Exception as exc:
            # 不清空旧榜，不向公开日志传入响应正文。
            return k, dict(old, attempt=stamp, fail=old.get("fail",0)+1, error=type(exc).__name__)
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(one, feed.catalog()))


def report(data):
    return {"榜单": len(data), "名次": sum(len(d["rows"]) for d in data.values()),
            "沿用上次快照": {k: d["error"] for k,d in data.items() if d.get("fail")}}


def load(path=None):
    data = baseline()
    if path and Path(path).is_file():
        for k,v in json.loads(Path(path).read_text("utf8")).items():
            if k in data:
                data[k] = feed.check(v)
    return data


def publish(path):
    from .mobile import write_snapshot
    old = load(path)
    data = refresh(old, intake.now())
    if old != data:
        write_snapshot(path, data)
    print("双榜", json.dumps(report(data), ensure_ascii=False))


def note(k):
    if k in feed.DERIVED:
        return "按公开成绩降序，同分并列"
    if k.startswith("arena-"):
        return "原榜名次，分值保留两位小数"
    return "原榜名次"


def render(b, data):
    lines = [f"{rank}. {name} ｜ {score}" for rank,name,score in data["rows"]]
    meta = {k:v for k,v in data.items() if k not in {"rows","updated"}}
    return {"榜单": b["name"], "比较内容": b["summary"]+" · "+note(b["id"]),
            "排名与成绩": "\n".join(lines), "发起人": b["publisher"],
            "更新时间": data["updated"] or "原榜未披露",
            "原榜": {"text": "查看原榜", "link": b["url"]},
            "最近核对": data["checked"][:16].replace("T"," ")+(" · 沿用上次" if data.get("fail") else ""),
            "调度": json.dumps(dict(meta, id=b["id"]), separators=(",",":"))}


def decode(row):
    state = json.loads(row["调度"])
    key = state.pop("id")
    rows = []
    for line in row["排名与成绩"].splitlines():
        prefix, value = line.split(". ", 1)
        name, score = value.rsplit(" ｜ ", 1)
        rows.append([int(prefix), name, score])
    return key, feed.check(dict(state, rows=rows, updated="" if row["更新时间"]=="原榜未披露" else row["更新时间"]))


def sync(api, *, setup=False):
    if setup:
        api.setup({name: FIELDS for name in TABLES.values()}, primary="榜单")
    old, by_id, known = {}, {}, set()
    for name in TABLES.values():
        for row in api.read(name):
            if row.get("榜单"):
                known.add((name, row["榜单"]))
            if row.get("调度"):
                k, state = decode(row)
                if k in old:
                    raise ValueError("榜单编号重复")
                old[k], by_id[k] = state, (name, row)
    data = refresh(old, intake.now())
    writes = {name: [] for name in TABLES.values()}
    for b in feed.catalog():
        k, name = b["id"], TABLES[b["kind"]]
        target = render(b, data[k])
        if k in by_id:
            table, row = by_id[k]
            if table != name:
                raise ValueError("榜单归属不符")
            if data[k] == old[k] and row["榜单"] == b["name"] and row["比较内容"] == target["比较内容"]:
                continue
            target["_rid"] = row["_rid"]
        elif (name,b["name"]) in known:
            raise ValueError("存在同名手填榜单")
        writes[name].append(target)
    for name, rows in writes.items():
        api.write(name, rows)
        if rows:
            actual = {r["榜单"]: r for r in api.read(name) if r.get("榜单")}
            for target in rows:
                saved = actual[target["榜单"]]
                if (any(saved.get(k) != target[k] for k in FIELDS if k != "原榜")
                        or saved["原榜"]["link"] != target["原榜"]["link"]):
                    raise ValueError("双榜回读不一致")
    return dict(report(data), 写入=sum(map(len,writes.values())))


if __name__ == "__main__":
    import sys
    publish(sys.argv[1])
