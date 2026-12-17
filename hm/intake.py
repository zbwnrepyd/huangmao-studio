"""公开信源与人工入口，保留成绩历史及人工备注。"""

import json
import os
from . import events, screen, intel
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .store import uid

CN = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[1]


def score_limit(sid):
    return {
        "metr-horizon": "人类专家任务耗时对应的成功概率，不能解释为模型连续自主工作的时长。",
        "swe-verified": "仅反映给定测试集、代理和工具条件下的解决率，不能直接换算为日常开发效率或人力替代率。",
    }.get(sid)


def now():
    return datetime.now(CN).isoformat(timespec="seconds")


def config():
    return json.loads((ROOT / "sources.json").read_text("utf8"))


def seed(db):
    for item in config():
        sid = item["id"]
        existing = db.get("信源库", sid)
        extra = (
            {} if existing else {"启用": item["enabled"], "间隔小时": item["interval"]}
        )
        db.put(
            "信源库",
            sid,
            名称=item["name"],
            类别=item["kind"],
            地址=item["url"],
            评测=item["benchmark"],
            信源角色=item.get("role", "待核实"),
            独立性=item.get("independence", "待核实"),
            **extra,
        )
    db.put(
        "信源库",
        "manual",
        名称="人工收件箱",
        类别="人工",
        信源角色="人工线索",
        独立性="待核实",
    )
    from .layout import accounts

    for account in accounts():
        key = account.pop("编号")
        if not db.get("账号库", key):
            db.put("账号库", key, **account)
    for k, t, s in [
        (
            "verify",
            "核稿清单",
            "逐项打开原始链接，检查日期、版本、测试条件、对照和单位。明确实测与推断，核查引用、商单和 AI 标识。",
        ),
        (
            "routine",
            "每日编辑",
            "处理收件箱，筛选不超过五条选题，审核五问和封面，人工发布后回填链接。",
        ),
        (
            "weekly",
            "周末复盘",
            "按统一观察期比较同账号栏目，记录下周调整。检查常青存稿是否至少有五套。",
        ),
    ]:
        if not db.get("知识库", k):
            db.put("知识库", k, 标题=t, 分类="编辑规范", 内容=s)


def canonical(link):
    u = urlsplit(link.strip())
    if u.scheme not in ("https", "http") or not u.hostname or u.username:
        raise ValueError("仅支持完整 http/https 链接")
    args = [
        (k, v)
        for k, v in parse_qsl(u.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid"}
    ]
    return urlunsplit((u.scheme, u.netloc.lower(), u.path or "/", urlencode(args), ""))


def manual(db):
    count = 0
    direct = getattr(db.remote, "compact", False)
    inbox = "情报库" if direct else "人工收件箱"
    for r in db.rows(inbox):
        if direct and (
            r.get("采集方式") or r.get("信源编号") or r.get("状态") == "合并"
        ):
            continue
        if r.get("状态") in ("已处理", "忽略"):
            continue
        rid = r["编号"]
        url = r.get("原始链接", "").strip()
        note = r.get("备注", "").strip()
        if not (note or url or r.get("附件")):
            continue
        try:
            key = uid("I", canonical(url)) if url else uid("I", rid)
        except ValueError:
            db.put(inbox, rid, 状态="请修正链接")
            continue
        old = db.get("情报库", key)
        if direct and not old:
            # 表单行原位补编号，保留原 record_id、附件和用户笔记。
            if rid != key:
                entry = db.data[inbox].pop(rid)
                entry["编号"] = key
                entry["_blank"] = True
                db.data[inbox][key] = entry
                db.changes.get(inbox, {}).pop(rid, None)
        if not old or (direct and key == rid):
            db.put(
                "情报库",
                key,
                标题=(note or url or "截图待核实")[:120],
                原始链接=url,
                采集时间=now(),
                类型="人工线索",
                信源编号="manual",
                状态="待处理",
            )
        prev = old or {}
        fields = {
            "采集方式": "人工"
            if prev.get("信源编号", "manual") == "manual"
            else "自动+人工",
            "收件编号": ",".join(
                dict.fromkeys(filter(None, [*prev.get("收件编号", "").split(","), rid]))
            ),
        }
        if note and note not in prev.get("备注", "").splitlines():
            fields["备注"] = (prev.get("备注", "") + "\n" + note).strip()
        if r.get("评测") and not prev.get("评测"):
            fields["评测"] = r["评测"]
        db.put("情报库", key, **fields)
        if not direct:
            db.put(inbox, rid, 状态="已处理", 情报编号=key)
        elif old and rid != key:
            db.put(
                inbox,
                rid,
                状态="合并",
                收件编号=key,
                采集方式="重复投稿",
                标题="重复投稿，已并入 " + key,
            )
        count += 1
    return count


def batch(db, source, articles, scores, stamp):
    sid = source["id"]
    total = 0
    for a in articles:
        a = screen.enrich(a, source)
        key = uid("I", canonical(a["原始链接"]))
        old = db.get("情报库", key)
        if not old:
            db.put(
                "情报库",
                key,
                **a,
                采集时间=stamp,
                信源编号=sid,
                采集方式="自动",
                状态="待处理",
            )
            total += 1
        elif old.get("采集方式") == "人工":
            db.put(
                "情报库",
                key,
                标题=a["标题"],
                摘要=a.get("摘要", ""),
                发布时间=a.get("发布时间", ""),
                评测=old.get("评测") or a.get("评测", ""),
                采集方式="自动+人工",
                信源编号=sid,
            )
        elif (
            old.get("状态") == "待处理"
            and old.get("信源编号") == sid
            and len(old.get("摘要", "")) in (0, 600)
            and len(a.get("摘要", "")) > len(old.get("摘要", ""))
        ):
            db.put("情报库", key, 摘要=a["摘要"])
    if not scores:
        return total, 0
    prev = {}
    for r in db.rows("跑分档案"):
        if r.get("信源编号") == sid:
            p = (r.get("外部编号"), r.get("指标"))
            if p not in prev or prev[p]["采集时间"] < r["采集时间"]:
                prev[p] = r
    baseline = not prev
    delta = 0
    for s in scores:
        identity = (s["外部编号"], s["指标"])
        old = prev.get(identity, {})
        compare = ["评测", "版本", "模型", "条件", "得分", "单位", "测试方", "日期"]
        same = old and all((old.get(k) or 0) == (s.get(k) or 0) for k in compare)
        if same and old.get("排名") == s.get("排名"):
            continue
        last = old.get("编号", "")
        key = uid("B", sid, identity, last, [s.get(k) for k in compare])
        if score_limit(sid) and not s.get("不可推导边界"):
            s = {**s, "不可推导边界": score_limit(sid)}
        db.put("跑分档案", key, **s, 信源编号=sid, 采集时间=stamp, 上次编号=last)
        delta += 1
        if baseline or same:
            continue
        typ = "新增" if not old else "修订"
        info = f"{s['模型']} · {s['指标']} {s['得分']}{s['单位']}。{s.get('条件', '')}"
        if old:
            info += f"。前次记录 {old['得分']}{old['单位']}，请先核对版本和测试条件。"
        db.put(
            "情报库",
            uid("I", key),
            标题=f"{s['评测']} {typ}记录 · {s['模型']}",
            原始链接=s["原始链接"],
            采集时间=stamp,
            评测=s["评测"],
            摘要=info,
            类型="评测指标",
            信源编号=sid,
            跑分编号=key,
            采集方式="自动",
            状态="待处理",
        )
        total += 1
    return total, delta


def annotate(db):
    catalog = {x["id"]: x for x in config()}
    data = [
        screen.enrich(row, catalog.get(row.get("信源编号"), {}))
        for row in db.rows("情报库")
        if row.get("信源编号") or not getattr(db.remote, "compact", False)
    ]
    for row in events.group(data):
        fields = {
            k: row[k]
            for k in ("信源角色", "独立性", "证据角色", "事件编号", "关联事件")
            if row[k] or db.require("情报库", row["编号"]).get(k)
        }
        fields["情报分类"] = intel.category(row, catalog.get(row.get("信源编号"), {}))
        if row["评测"] and row.get("状态") == "待处理":
            fields["评测"] = row["评测"]
        db.put("情报库", row["编号"], **fields)


def due(row, stamp):
    failures = int(row.get("连续失败", 0))
    last = row.get("最近检查") if failures else row.get("最近成功")
    if not last:
        return True
    base = float(row["间隔小时"])
    idle = int(row.get("连续无更新", 0))
    hours = (
        min(24, 2 ** min(failures, 5))
        if failures
        else max(base, min(48, base * 2 ** min(idle // 3, 3)))
    )
    return (
        datetime.fromisoformat(stamp) - datetime.fromisoformat(last)
    ).total_seconds() >= hours * 3600


def collect(db, force=False, only=None):
    from .collect import fetch

    fail = []
    db.max_writes = int(os.getenv("HM_MAX_WRITES", "1000"))
    limit = int(os.getenv("HM_MAX_INTAKE", "500"))
    used = manual(db)
    if used > limit:
        raise RuntimeError("人工收件超过单次入库上限，未提交")
    catalog = config()
    if only and not any(x["id"] == only for x in catalog):
        raise ValueError("找不到信源编号")
    for s in catalog:
        sid = s["id"]
        r = db.require("信源库", sid)
        if (only and only != sid) or (not only and not r.get("启用")):
            continue
        stamp = now()
        if not force and not due(r, stamp):
            continue
        # Store.put creates fresh rows. Snapshot pending payloads so a broken feed cannot partially commit.
        tables = ("情报库", "跑分档案")
        for name in tables:
            db.rows(name)
        snapshot = {name: db.data[name].copy() for name in tables}
        pending = {
            name: {k: v.copy() for k, v in db.changes.get(name, {}).items()}
            for name in tables
        }
        try:
            a, b = fetch(s)
            if not a and not b and s["kind"] in ("swe_bench", "metr_horizon"):
                raise ValueError("榜单返回空结果")
            if a and not r.get("最近成功"):
                a = sorted(a, key=lambda item: item.get("发布时间", ""), reverse=True)[
                    :10
                ]
            elif a:
                # 滑动窗口保留最近两天交叠项，避免第二次把整个历史 RSS 导入。
                since = datetime.fromisoformat(r["最近成功"]) - timedelta(days=2)
                a = [
                    x
                    for i, x in enumerate(a)
                    if (
                        datetime.fromisoformat(x["发布时间"]) >= since
                        if x.get("发布时间")
                        else i < 10
                    )
                ]
            ni, nb = batch(db, s, a, b, stamp)
            if used + ni + nb > limit:
                raise OverflowError("单次入库超限")
            used += ni + nb
            summary = f"新增情报 {ni}，新增跑分 {nb}"
            db.put(
                "信源库",
                sid,
                最近检查=stamp,
                最近成功=stamp,
                连续失败=0,
                连续无更新=0 if ni + nb else int(r.get("连续无更新", 0)) + 1,
                运行结果=summary,
            )
        except Exception as ex:
            db.data.update(snapshot)
            db.changes.update(pending)
            summary = "采集失败 " + (
                "入库超限" if isinstance(ex, OverflowError) else type(ex).__name__
            )
            fail.append(sid)
            db.put(
                "信源库",
                sid,
                最近检查=stamp,
                连续失败=int(r.get("连续失败", 0)) + 1,
                运行结果=summary,
            )
        print(sid, summary)
    annotate(db)
    return fail


def submit(db, url, note, benchmark):
    rid = uid("M", url, note, benchmark)
    if getattr(db.remote, "compact", False):
        key = uid("I", canonical(url)) if url else uid("I", rid)
        row = db.get("情报库", key) or {}
        if not row:
            db.put(
                "情报库",
                key,
                标题=(note or url)[:120],
                原始链接=url,
                采集时间=now(),
                类型="人工线索",
                信源编号="manual",
                状态="待处理",
            )
        fields = {
            "采集方式": "人工"
            if row.get("信源编号", "manual") == "manual"
            else "自动+人工",
            "收件编号": ",".join(
                dict.fromkeys(filter(None, [*row.get("收件编号", "").split(","), rid]))
            ),
        }
        if note and note not in row.get("备注", "").splitlines():
            fields["备注"] = (row.get("备注", "") + "\n" + note).strip()
        if benchmark and not row.get("评测"):
            fields["评测"] = benchmark
        db.put("情报库", key, **fields)
        return key
    db.put("人工收件箱", rid, 原始链接=url, 备注=note, 评测=benchmark)
    manual(db)
    return rid
