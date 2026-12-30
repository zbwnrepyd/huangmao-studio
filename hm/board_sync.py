"""一榜一份当前快照。定时任务从飞书双榜生成公开快照，网站进程不持有飞书凭证。"""
import hashlib
import re
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from . import board_feed as feed, intake
from .reading import _time

TABLES = {"models": "02 模型榜", "products": "03 产品榜"}
FIELDS = {"榜单": 1, "比较内容": 1, "排名与成绩": 1, "发起人": 1, "更新时间": 1,
          "原榜": 15, "最近核对": 1, "调度": 1}
SEED_DAY = "2026-12-28"
# 旧服务会严格解析每条 AUTO。研究榜的扩展格式单独存放，滚动升级或回退时原站仍能刷新。
RESEARCH = "原榜核验资料"
AUTO = "自动收录资料"  # 与旧站会全量校验的固定目录「调度」分开，旧站可继续读原榜。


def baseline():
    return {k: dict(feed.check(v), checked=SEED_DAY) for k,v in json.loads(feed.SEED.read_text("utf8")).items()}


def due(board, state, stamp):
    # 旧快照尚未读取 METR 原页日期，成功补齐一次后恢复原调度。
    if board["id"] == "metr-horizon" and not state.get("updated") and not state.get("fail"):
        return True
    source = {"id": board["id"], "interval": 6, "source_class": "专业评测机构"}
    row = {"间隔小时": 6, "连续失败": state.get("fail", 0), "最近检查": state.get("attempt"),
           "最近成功": state.get("success")}
    activity = {board["id"]: (len(state.get("changes", [])), None)}
    return intake.due(row, stamp, hours=intake.interval_hours(row, source, activity, stamp))


def refreshed(old, stamp, fresh):
    """固定目录与自动榜共用刷新边界，避免把半页或旧版写成新结果。"""
    feed.check(fresh)
    if old and (len(fresh["rows"]) < len(old["rows"]) * .6 or
                (old["updated"] and fresh["updated"] < old["updated"])):
        raise ValueError("原榜条数骤减或日期回退")
    changes = [t for t in old.get("changes", []) if _time(stamp)-_time(t) < timedelta(days=7)]
    if old and old["rows"] != fresh["rows"]:
        changes.append(stamp)
    return dict(fresh, checked=stamp, success=stamp, attempt=stamp, changes=changes)


def refresh(previous, stamp, parser=feed.parse, *, disabled=()):
    seed = baseline()
    def one(b):
        k = b["id"]
        old = previous.get(k) or seed[k]
        if k in disabled or not due(b, old, stamp):
            return k, old
        try:
            return k, refreshed(old, stamp, parser(b))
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
            elif k.startswith("auto-"):
                validate_board(k, v["board"], v["checked"])
                data[k] = feed.check(v)
    return data


def _checksum(key, item):
    # 排查误改或截断，权限仍由飞书只读角色控制。
    content = [key, item["rows"], item["updated"], item["checked"]]
    if key.startswith("auto-"):
        content.append(item["board"])
    return hashlib.sha256(json.dumps(content, separators=(",", ":")).encode()).hexdigest()


def auto_field(row):
    if row.get(AUTO) and row.get(RESEARCH):
        raise ValueError("同一榜单有两套元数据")
    return RESEARCH if row.get(RESEARCH) else AUTO


def validate_board(key, board, checked):
    from .board_discovery import trusted
    from .directory import validate
    allowed = {"id", "name", "kind", "publisher", "url", "category", "summary",
               "source_id", "method", "meaning", "limits", "added"}
    research = board.get("source_id") == "public-research"
    if research:
        allowed.update({"evidence", "rank_basis", "origin_id"})
        if "official_url" in board:
            allowed.add("official_url")
            if not isinstance(board["official_url"], str):
                raise ValueError("缺少原榜链接")
        if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", board.get("origin_id", ""))
                or not isinstance(board.get("rank_basis"), str)
                or not 1 <= len(board["rank_basis"]) <= 100):
            raise ValueError("研究榜的来源或排序依据缺失")
    if key != board.get("id") or not trusted(board) or set(board) != allowed:
        raise ValueError("自动榜资料不符")
    # 一并用公开目录的文本规则检验排序说明，不能把任意附加字段带出飞书。
    public = {k:v for k,v in board.items() if k not in ("source_id", "origin_id", "rank_basis", "official_url")}
    if research:
        public["takeaway"] = board["rank_basis"]
    validate([{"evidence":"", **public, "checked":checked[:10],
               "updated":"", "ranking":"", "featured":False}])


def decode_auto(row, kind):
    field = auto_field(row)
    key, item = decode({**row, "调度": row[field]})
    board = item["board"]
    validate_board(key, board, item["checked"])
    if (board["kind"] != kind or board["name"] != row.get("榜单")
            or board["url"] != (row.get("原榜") or {}).get("link")
            or json.loads(row[field]).get("checksum") != _checksum(key, item)):
        raise ValueError("自动榜校验失败")
    return key, item


def from_feishu(api):
    """只读两表。整套校验通过才允许替换旧文件，绝不直接导出飞书记录。"""
    catalog = {b["id"]: b for b in feed.catalog()}
    public = {}
    automatic = {}
    for kind, table in TABLES.items():
        for row in api.read(table):
            if not row.get("调度"):
                if row.get(auto_field(row)) and row.get("停用") is not True:
                    key, item = decode_auto(row, kind)
                    if key in automatic:
                        raise ValueError("自动榜重复")
                    automatic[key] = dict(rows=item["rows"], updated=item["updated"],
                                          checked=datetime.fromisoformat(item["checked"]).date().isoformat(),
                                          board=item["board"])
                    if item.get("fail"):
                        automatic[key].update(fail=1, error="原榜更新失败")
                continue
            key, item = decode(row)
            board = catalog.get(key)
            if (not board or key in public or board["kind"] != kind
                    or row.get("榜单") != board["name"]
                    or (row.get("原榜") or {}).get("link") != board["url"]):
                raise ValueError("双榜来源不符或重复")
            if json.loads(row["调度"]).get("checksum") != _checksum(key, item):
                raise ValueError("排名未通过采集校验")
            checked = datetime.fromisoformat(item["checked"]).date().isoformat()
            public[key] = dict(rows=item["rows"], updated=item["updated"], checked=checked)
            if row.get("停用") is True:
                public[key]["disabled"] = True
            if item.get("fail"):
                public[key].update(fail=1, error="原榜更新失败")
    if not public or public.keys() != catalog.keys():
        raise ValueError("双榜不完整，保留旧快照")
    return {**public, **automatic}


def publish(path, *, api=None):
    from .mobile import write_snapshot
    old = load(path)
    data = from_feishu(api) if api is not None else refresh(old, intake.now())
    if old != data or not Path(path).is_file():
        write_snapshot(path, data)
    print("双榜", json.dumps(report(data), ensure_ascii=False))


def note(k, board=None):
    if board and board.get("rank_basis"):
        return board["rank_basis"]
    if k in feed.DERIVED:
        return "按公开成绩降序，同分并列"
    if k.startswith("arena-"):
        return "原榜名次，分值保留两位小数"
    return "原榜名次"


def render(b, data):
    lines = [f"{rank}. {name} ｜ {score}" for rank,name,score in data["rows"]]
    meta = {k:v for k,v in data.items() if k not in {"rows","updated"}}
    return {"榜单": b["name"], "比较内容": b["summary"]+" · "+note(b["id"], b),
            "排名与成绩": "\n".join(lines), "发起人": b["publisher"],
            "更新时间": data["updated"] or "原榜未披露",
            "原榜": {"text": "查看原榜", "link": b["url"]},
            "最近核对": data["checked"][:16].replace("T"," ")+(" · 沿用上次" if data.get("fail") else ""),
            "调度": json.dumps(dict(meta, id=b["id"], checksum=_checksum(b["id"], data)), separators=(",",":"))}


def decode(row):
    state = json.loads(row["调度"])
    key = state.pop("id")
    state.pop("checksum", None)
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
    seed = baseline()
    for name in TABLES.values():
        for row in api.read(name):
            if row.get("榜单"):
                known.add((name, row["榜单"]))
            if row.get("调度"):
                k, state = decode(row)
                if k in by_id:
                    raise ValueError("榜单编号重复")
                checksum = json.loads(row["调度"]).get("checksum")
                # 旧版没有校验值，只认可仓库已公开的同一份排名。其他情况从原榜重取。
                if (checksum == _checksum(k, state) or
                        (checksum is None and k in seed and
                         all(state[f] == seed[k][f] for f in ("rows", "updated")))):
                    old[k] = state
                by_id[k] = (name, row)
    paused = {k for k, (_, row) in by_id.items() if row.get("停用") is True}
    data = refresh(old, intake.now(), **({"disabled": paused} if paused else {}))
    writes = {name: [] for name in TABLES.values()}
    for b in feed.catalog():
        k, name = b["id"], TABLES[b["kind"]]
        if k in paused:
            continue
        target = render(b, data[k])
        if k in by_id:
            table, row = by_id[k]
            if table != name:
                raise ValueError("榜单归属不符")
            if k not in old and data[k].get("fail"):
                # 未经验证的手填内容不发布，也不拿旧种子覆盖。
                continue
            if (data[k] == old.get(k) and row["榜单"] == b["name"]
                    and row["比较内容"] == target["比较内容"] and row["调度"] == target["调度"]
                    and (row.get("原榜") or {}).get("link") == b["url"]):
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
    import argparse
    from .feishu import Feishu
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument("--feishu", action="store_true", help="仅从飞书 02、03 生成快照")
    args = parser.parse_args()
    if args.feishu:
        try:
            publish(args.path, api=Feishu())
        except Exception as exc:
            raise SystemExit(f"双榜同步失败，保留原快照（{type(exc).__name__}）") from None
    else:
        publish(args.path)
