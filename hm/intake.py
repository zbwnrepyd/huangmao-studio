"""公开信源与人工入口，保留成绩历史及人工备注。"""

import json
import math
import os
import re
from decimal import Decimal, InvalidOperation
from . import events, screen, intel
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .comparison import comparable
from .store import uid

CN = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[1]
MANUAL_INTRO = "人工收件箱用于汇集编辑手动登记的线索和资料，内容来源与可信度因条目而异，需逐条回查原始出处和核实事实。"


def score_limit(sid):
    return {
        "metr-horizon": "人类专家任务耗时对应的成功概率，不能解释为模型连续自主工作的时长。",
        "swe-verified": "仅反映给定测试集、代理和工具条件下的解决率，不能直接换算为日常开发效率或人力替代率。",
    }.get(sid)


def now():
    return datetime.now(CN).isoformat(timespec="seconds")


def config():
    return json.loads((ROOT / "sources.json").read_text("utf8"))


def seed_sources(db, *, additions_only=False):
    for item in config():
        sid = item["id"]
        existing = db.get("信源库", sid)
        if additions_only and (existing or not item.get("first_hours")):
            continue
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
            信源分类=(existing or {}).get("信源分类") or item.get("source_class", ""),
            主要价值=(existing or {}).get("主要价值") or item.get("purpose", ""),
            信源简介=(existing or {}).get("信源简介") or item.get("intro", ""),
            信源角色=item.get("role", "待核实"),
            独立性=item.get("independence", "待核实"),
            **extra,
        )


def sync_sources(db, *, preview=False, enable_only=False):
    """一次性应用目录开关，同时补齐缺失的信源分类及说明。"""
    catalog = config()
    ids = [item["id"] for item in catalog]
    if len(ids) != len(set(ids)) or any(type(item["enabled"]) is not bool for item in catalog):
        raise ValueError("信源目录编号重复或启用状态无效")
    summary = {"新增": 0, "启用": 0, "停用": 0, "不变": 0}
    for item in catalog:
        sid = item["id"]
        row = db.get("信源库", sid)
        enabled = item["enabled"]
        if enable_only and not enabled:
            continue
        if row is None:
            summary["新增"] += 1
            if not preview:
                db.put("信源库", sid, 名称=item["name"], 类别=item["kind"],
                       地址=item["url"], 评测=item["benchmark"],
                       信源分类=item.get("source_class", ""),
                       主要价值=item.get("purpose", ""),
                       信源简介=item.get("intro", ""),
                       信源角色=item.get("role", "待核实"),
                       独立性=item.get("independence", "待核实"),
                       启用=enabled, 间隔小时=item["interval"])
        elif row.get("启用", False) is enabled:
            summary["不变"] += 1
        else:
            summary["启用" if enabled else "停用"] += 1
            if not preview:
                db.put("信源库", sid, 启用=enabled)
        if row is not None and not preview:
            fields = {k: v for k, v in (("信源分类", item.get("source_class", "")), ("主要价值", item.get("purpose", "")), ("信源简介", item.get("intro", ""))) if v and not row.get(k)}
            if fields:
                db.put("信源库", sid, **fields)
    return summary


def seed(db):
    seed_sources(db)
    db.put(
        "信源库",
        "manual",
        名称="人工收件箱",
        类别="人工",
        信源角色="人工线索",
        独立性="待核实",
        信源简介=(db.get("信源库", "manual") or {}).get("信源简介") or MANUAL_INTRO,
    )
    from .layout import accounts

    for account in accounts():
        key = account.pop("编号")
        if not db.get("账号库", key):
            db.put("账号库", key, **account)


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
        _merge_submission(db, key, rid, url, note, r.get("评测"), old)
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


def _text(value):
    return value.strip() if isinstance(value, str) else value


def _number(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("无效数值")
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError("无效数值") from None
    if not number.is_finite():
        raise ValueError("无效数值")
    return number


def batch(db, source, articles, scores, stamp, diagnostics=None):
    sid = source["id"]
    total = 0
    stats = {"输入文章": len(articles), "输入成绩": len(scores), "已有成绩": 0,
             "新增对象": 0, "成绩变化": 0, "排名变化": 0, "条件变化": 0,
             "其他变化": 0, "未变化": 0}
    if diagnostics is not None:
        diagnostics.update(stats)
        stats = diagnostics
    stats["无比较跳过"] = 0
    for a in articles:
        if not comparable(a):
            stats["无比较跳过"] += 1
            continue
        try:
            link = canonical(a["原始链接"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        # 统一榜链接固定，同一空间版本只收一次，不覆盖历史笔记。
        if sid in {"drb-unified", "arena-image"} and a.get("_revision"):
            a = dict(a)
            key = uid("I", link, a.pop("_revision"))
        else:
            key = uid("I", link)
        a = screen.enrich(a, source)
        old = db.get("情报库", key)
        # 这两个订阅会把同一篇文章分别写成带和不带尾斜线的链接。
        # 只查对应的另一个历史编号，保留首条记录的链接和编号。
        parts = urlsplit(link)
        if sid in {"latent-main", "latent-blog"} and parts.hostname == "latent.space" and re.fullmatch(r"/p/[^/]+/?", parts.path):
            alternate_path = parts.path[:-1] if parts.path.endswith("/") else parts.path + "/"
            alternate = urlunsplit(parts._replace(path=alternate_path))
            alt_key = uid("I", alternate)
            alt_old = db.get("情报库", alt_key)
            if alt_old and (alt_old.get("信源编号") in {"latent-main", "latent-blog"} or alt_old.get("采集方式") == "人工"):
                continue  # 保留已有记录，包括人工内容及历史重复记录。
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
        elif (old.get("采集方式") == "自动" and old.get("信源编号") == sid
              and old.get("摘要状态") in {"详情待采集", "详情采集失败"}
              and a.get("摘要状态") in {"详情已采集", "详情采集失败", "详情重试失败"}):
            db.put("情报库", key, 摘要=a.get("摘要", ""), 摘要状态=a["摘要状态"])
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
    records = [r for r in db.rows("跑分档案") if _text(r.get("信源编号")) == sid]
    stats["已有成绩"] = len(records)
    predecessors = {_text(r.get("上次编号")) for r in records}
    prev = {}
    for r in records:
        identity = (_text(r.get("外部编号")), _text(r.get("指标")))
        # 同一秒内的连续采集，以版本链末端为准。
        order = (_text(r["编号"]) not in predecessors, _text(r.get("采集时间")) or "", _text(r["编号"]))
        if identity not in prev or order > prev[identity][0]:
            prev[identity] = (order, r)
    baseline = not prev
    delta = 0
    compare = ("评测", "版本", "模型", "条件", "得分", "单位", "测试方", "日期")
    result_fields = {"评测", "版本", "模型", "得分", "单位"}
    # 数值逐条入档。仅用同一次抓取、同口径的另一模型生成比较新闻。
    peers = {}
    def scope(s):
        return tuple(_text(s.get(k)) for k in ("评测", "版本", "指标", "条件", "单位", "测试方", "原始链接"))
    for s in scores:
        if s.get("模型") and s.get("得分") is not None:
            peers.setdefault(scope(s), {})[_text(s["模型"]).casefold()] = s
    for s in scores:
        identity = (_text(s["外部编号"]), _text(s["指标"]))
        old = prev[identity][1] if identity in prev else {}
        # 即使是首次写入也校验数字，避免错误格式进入历史链。
        numbers = {k: _number(s.get(k)) for k in ("得分", "排名")}
        changed = {
            k for k in compare
            if (_number(old.get(k)) if k == "得分" else _text(old.get(k)) or "")
            != (numbers[k] if k == "得分" else _text(s.get(k)) or "")
        }
        rank_changed = _number(old.get("排名")) != numbers["排名"]
        if old and not changed and not rank_changed:
            stats["未变化"] += 1
            continue
        stats["新增对象"] += not bool(old)
        if old:
            stats["成绩变化"] += "得分" in changed
            stats["排名变化"] += rank_changed
            stats["条件变化"] += "条件" in changed
            stats["其他变化"] += bool(changed - {"得分", "条件"})
        last = _text(old.get("编号", ""))
        key = uid("B", sid, identity, last, [s.get(k) for k in compare])
        if score_limit(sid) and not s.get("不可推导边界"):
            s = {**s, "不可推导边界": score_limit(sid)}
        db.put("跑分档案", key, **s, 信源编号=sid, 采集时间=stamp, 上次编号=last)
        delta += 1
        prev[identity] = ((True, stamp, key), {**s, "编号": key})
        if baseline or (old and result_fields.isdisjoint(changed)):
            continue
        peer = next((v for model, v in peers.get(scope(s), {}).items()
                     if model != _text(s["模型"]).casefold()), None)
        if not peer or s.get("得分") is None:
            continue
        typ = "新增" if not old else "修订"
        info = f"{s['模型']} · {s['指标']} {s['得分']}{s['单位']}。{s.get('条件', '')}"
        info += f"。同口径对比：{peer['模型']} {peer['得分']}{peer['单位']}。"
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


def label_missing(db, limit=80):
    """优先补当天标签，历史分批补空值，保留人工修改。"""
    catalog = {x["id"]: x for x in config()}
    remaining = limit
    for row in sorted(db.rows("情报库"), key=lambda x: x.get("采集时间") or "", reverse=True):
        if not row.get("信源编号") or (row.get("研究对象") and row.get("内容性质") and row.get("评测类型")):
            continue
        labels = intel.labels(row, catalog.get(row["信源编号"], {}))
        values = {k: v for k, v in labels.items() if v and not row.get(k)}
        if not values:
            continue
        if row["编号"] not in db.changes.get("情报库", {}):
            if remaining <= 0:
                continue
            remaining -= 1
        db.put("情报库", row["编号"], **values)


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


def _activity(rows, stamp):
    """以实际入库时间算最近产量，人工投稿、旧文回填和无效记录不提频。"""
    from .reading import _time

    end = _time(stamp)
    activity = {}
    for item in rows:
        sid = item.get("信源编号")
        if (not sid or item.get("采集方式") != "自动" or item.get("收件编号")
                or item.get("状态") in ("合并", "忽略") or item.get("筛选反馈") == "不相关"):
            continue
        collected = _time(item.get("采集时间"))
        if not collected or collected > end:
            continue
        published = _time(item.get("发布时间"))
        if not published or not timedelta(0) <= collected - published <= timedelta(hours=48):
            continue
        count, last = activity.get(sid, (0, collected))
        activity[sid] = (count + int(end - collected < timedelta(days=7)), max(last, collected))
    return activity


def interval_hours(row, source, activity, stamp):
    """每周新增 n 条时目标为每条检查三次。按现有两小时调度取整。"""
    from .reading import _time

    failures = int(row.get("连续失败") or 0)
    if failures:
        return min(24, 2 ** min(failures, 5))
    base = float(row["间隔小时"])
    if base != source.get("interval"):
        # 飞书手调值优先。恢复目录默认值即恢复自适应。
        return base
    count, last = activity.get(source.get("id"), (0, None))
    protected = source.get("source_class") in {"专业评测机构", "赛事与挑战平台", "厂商与研究机构"}
    ceiling = 6 if protected else 12
    if not protected and last:
        silent = (_time(stamp) - last).days
        if silent >= 30:
            return 24
        if silent >= 14:
            return 18
    return min(ceiling, max(2, 2 * math.ceil(28 / count))) if count else ceiling


def due(row, stamp, *, hours=None):
    from .reading import _time

    failures = int(row.get("连续失败") or 0)
    last = row.get("最近检查") if failures else row.get("最近成功")
    if not last:
        return True
    if hours is None:
        hours = interval_hours(row, {}, {}, stamp)
    previous = _time(last)
    if previous is None:
        raise ValueError("检查时间无效")
    return (_time(stamp) - previous).total_seconds() >= hours * 3600


def directory_delta(articles, previous, stamp, hours=24):
    """首次仅收近期有日期的条目。后续新增无日期链接保留空发布时间。"""
    if not articles:
        raise ValueError("空目录不能覆盖上次成功的记录")
    known = set((previous.get("上次目录") or "").split())
    current = []
    accepted = []
    end = datetime.fromisoformat(stamp)
    start = datetime.fromisoformat(previous.get("最近成功") or stamp)
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    floor = start - timedelta(hours=hours)
    for item in articles:
        key = uid("D", canonical(item["原始链接"]), item.get("_revision", ""))
        published = item.get("发布时间")
        if published:
            dt = datetime.fromisoformat(published)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt > end:
                continue
            recent = floor <= dt
        else:
            recent = bool(known)
        if recent and key not in known:
            accepted.append(item)
        current.append(key)
    if not current:
        raise ValueError("无有效目录条目")
    # 仅保留公开链接指纹，短暂掉出目录后再次出现不算新增。
    history = dict.fromkeys(current + (previous.get("上次目录") or "").split())
    return accepted, " ".join(list(history)[:1500])


def collect(db, force=False, only=None):
    from .collect import fetch

    # 仅保存本次公开抓取结果；不把账本行或人工备注放进翻译载荷。
    db._translation_collected = []
    fail = []
    db.max_writes = int(os.getenv("HM_MAX_WRITES", "1000"))
    limit = int(os.getenv("HM_MAX_INTAKE", "500"))
    db._detail_budget = [12]
    used = manual(db)
    if used > limit:
        raise RuntimeError("人工收件超过单次入库上限，未提交")
    catalog = config()
    if only and not any(x["id"] == only for x in catalog):
        raise ValueError("找不到信源编号")
    activity = _activity(db.rows("情报库"), now())
    for s in catalog:
        sid = s["id"]
        if only and only != sid:
            continue
        r = db.get("信源库", sid)
        # 配置错误只隔离当前来源，不输出用户填写的原始值。
        if not r:
            if not only and (s["kind"] == "curated" or sid == "simon-evals"):
                print(f"信源 {sid} 尚未登记，请运行 init 或 sync-sources")
                continue
            fail.append(sid)
            print(f"信源 {sid} 配置缺失，已跳过")
            continue
        enabled = r.get("启用", False)
        if not isinstance(enabled, bool):
            fail.append(sid)
            print(f"信源 {sid} 开关无效，已跳过")
            continue
        if not only and not enabled:
            continue
        try:
            interval = r.get("间隔小时")
            if isinstance(interval, bool) or not math.isfinite(float(interval)) or float(interval) <= 0:
                raise ValueError
            stamp = now()
            hours = interval_hours(r, s, activity, stamp)
            if not force and not due(r, stamp, hours=hours):
                continue
        except (TypeError, ValueError, OverflowError):
            fail.append(sid)
            print(f"信源 {sid} 配置或检查时间无效，已跳过")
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
            def article_time(item):
                try:
                    value = datetime.fromisoformat(item.get("发布时间") or "")
                    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
                except (TypeError, ValueError, OverflowError):
                    return None

            directory = None
            all_articles = a
            if s["kind"] == "curated":
                a, directory = directory_delta(a, r, stamp, s.get("first_hours", 24))
                from . import curated
                a = curated.enrich_new(s, a, all_articles, db, db._detail_budget)
            elif a and (s.get("first_hours") or s["kind"] in {"rss", "hn", "papers"}):
                # 首次只拿最近一天。后续保留相同的时间重叠，避免第二轮倒灌旧文。
                start = datetime.fromisoformat(r.get("最近成功") or stamp)
                if start.tzinfo is None:
                    start = start.replace(tzinfo=timezone.utc)
                # 显式单源试采旧订阅时可回看一周。日常轮询保持一天的重叠。
                manual_probe = only and not s.get("first_hours")
                floor = start - timedelta(hours=s.get("first_hours", 168 if manual_probe else 24))
                end = datetime.fromisoformat(stamp)
                a = [x for i, x in enumerate(a)
                     if (floor <= t <= end if (t := article_time(x)) else manual_probe and i < 10)]
            elif a and not r.get("最近成功"):
                a = sorted(a, key=lambda item: article_time(item) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)[:10]
            elif a:
                # 无法解析日期的条目仅在前十条中考虑，限制旧文回流。
                since = datetime.fromisoformat(r["最近成功"])
                since = (since.replace(tzinfo=timezone.utc) if since.tzinfo is None else since.astimezone(timezone.utc)) - timedelta(days=2)
                a = [x for i, x in enumerate(a) if (article_time(x) >= since if article_time(x) else i < 10)]
            diagnostics = {}
            ni, nb = batch(db, s, a, b, stamp, diagnostics)
            if used + ni + nb > limit:
                raise OverflowError("单次入库超限")
            used += ni + nb
            summary = f"新增情报 {ni}，新增跑分 {nb}，无比较跳过 {diagnostics['无比较跳过']}，本轮检查间隔 {hours:g} 小时"
            detail = "，".join(f"{name} {value}" for name, value in diagnostics.items())
            db.put(
                "信源库",
                sid,
                最近检查=stamp,
                最近成功=stamp,
                上次目录=directory,
                连续失败=0,
                连续无更新=0 if ni + nb else int(r.get("连续无更新", 0)) + 1,
                运行结果=summary,
            )
            # 此记录仅存在于进程内，异常不能影响采集或泄露旧行内容。
            try:
                from . import translation
                translation.capture(db, s, all_articles, snapshot["情报库"])
            except Exception:
                pass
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
        if not summary.startswith("采集失败"):
            print(sid, summary + "，" + detail)
        else:
            print(sid, summary)
    annotate(db)
    label_missing(db)
    return fail


def _merge_submission(db, key, rid, url, note, benchmark, old):
    row = old or {}
    if not row or key == rid:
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
    current = db.get("情报库", key) or {}
    if not current.get("评测类型"):
        assessment = screen.assessment_type({**current, **fields})
        if assessment:
            fields["评测类型"] = assessment
    db.put("情报库", key, **fields)


def submit(db, url, note, benchmark):
    rid = uid("M", url, note, benchmark)
    if getattr(db.remote, "compact", False):
        key = uid("I", canonical(url)) if url else uid("I", rid)
        _merge_submission(db, key, rid, url, note, benchmark, db.get("情报库", key))
        return key
    db.put("人工收件箱", rid, 原始链接=url, 备注=note, 评测=benchmark)
    manual(db)
    return rid

