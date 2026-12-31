"""公开信源与人工入口，保留成绩历史及人工备注。"""

import json
import math
import os
import re
import errno
import socket
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from . import events, screen, intel, news_policy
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


def article_id(article):
    """公告的明确修订号单独留存。原有文章沿用规范链接编号。"""
    link = canonical(article["原始链接"])
    revision = events.revision(article)
    return uid("I", link, revision) if revision else uid("I", link)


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


# 纯榜单及文件修订不属于新闻，保留旧配置和历史档案供查证。
BOARD_ONLY = news_policy.BOARD_ONLY


def board_only(source):
    return source["id"] in BOARD_ONLY or source.get("kind") in {"swe_bench", "metr_horizon"}


def batch(db, source, articles, scores, stamp, diagnostics=None):
    sid = source["id"]
    total = 0
    stats = {"输入文章": len(articles), "略过": 0, "留线索": 0, "评测事件": 0}
    if diagnostics is not None:
        diagnostics.update(stats)
        stats = diagnostics
    if board_only(source):
        return 0, 0
    for a in articles:
        policy = news_policy.decide(a, source)
        if policy["decision"] == "drop":
            stats["略过"] += 1
            continue
        try:
            link = canonical(a["原始链接"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        key = article_id(a)
        if policy["decision"] == "archive":
            stats["留线索"] += 1
        elif policy["code"]:
            stats["评测事件"] += 1
        a = screen.enrich(a, source)
        old = db.get("情报库", key)
        # 这两个订阅会把同一篇文章分别写成带和不带尾斜线的链接。
        # 只查对应的另一个历史编号，保留首条记录的链接和编号。
        parts = urlsplit(link)
        if sid in {"latent-main", "latent-blog"} and parts.hostname == "latent.space" and re.fullmatch(r"/p/[^/]+/?", parts.path):
            alternate_path = parts.path[:-1] if parts.path.endswith("/") else parts.path + "/"
            alternate = urlunsplit(parts._replace(path=alternate_path))
            alt_key = article_id({**a, "原始链接": alternate})
            alt_old = db.get("情报库", alt_key)
            if alt_old and (alt_old.get("信源编号") in {"latent-main", "latent-blog"} or alt_old.get("采集方式") == "人工"):
                continue  # 保留已有记录，包括人工内容及历史重复记录。
        # 目录抓取的临时字段不属于飞书表头。
        a = {k: v for k, v in a.items() if not k.startswith("_")}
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
        elif (old.get("采集方式") == "自动" and old.get("信源编号") == sid
              and not old.get("中文摘要") and not old.get("事实摘录")
              and policy["decision"] == "ready"
              and news_policy.decide(old, source)["decision"] == "archive"):
            db.put("情报库", key, 标题=a["标题"], 摘要=a.get("摘要", ""),
                   摘要状态="待补中文摘要")
        elif (
            old.get("状态") == "待处理"
            and old.get("信源编号") == sid
            and len(old.get("摘要", "")) in (0, 600)
            and len(a.get("摘要", "")) > len(old.get("摘要", ""))
        ):
            db.put("情报库", key, 摘要=a["摘要"])
    # 保持旧调用方的返回格式，任何来源的逐条分数都不入库。
    return total, 0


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


def directory_delta(articles, previous, stamp, hours=24, *, missing=None):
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
        key = uid("D", canonical(item["原始链接"]), item.get("_revision") or events.revision(item))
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
        if recent and (key not in known or (published and missing and missing(item))):
            accepted.append(item)
        current.append(key)
    if not current:
        raise ValueError("无有效目录条目")
    # 仅保留公开链接指纹，短暂掉出目录后再次出现不算新增。
    history = dict.fromkeys(current + (previous.get("上次目录") or "").split())
    return accepted, " ".join(list(history)[:1500])


def _transient_error(ex):
    """只重试明确的暂时性网络故障；不重试解析、配置或认证错误。"""
    if isinstance(ex, HTTPError):
        return ex.code in {408, 429, 500, 502, 503, 504}
    if isinstance(ex, URLError):
        ex = ex.reason
    if isinstance(ex, (TimeoutError, ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
        return True
    if isinstance(ex, socket.gaierror):
        return ex.errno == socket.EAI_AGAIN
    return isinstance(ex, OSError) and ex.errno in {errno.ECONNRESET, errno.ECONNABORTED, errno.ETIMEDOUT, errno.EAGAIN}


def _failure_kind(ex):
    if isinstance(ex, OverflowError):
        return "入库超限"
    if isinstance(ex, HTTPError):
        return "HTTP暂时错误" if _transient_error(ex) else "HTTP错误"
    if isinstance(ex, (URLError, OSError, HTTPException)):
        return "网络错误"
    if isinstance(ex, (ValueError, TypeError, KeyError)):
        return "数据或配置错误"
    return "处理错误"


def collect(db, force=False, only=None):
    from .collect import fetch, enrich_reports

    # 仅保存本次公开抓取结果；不把账本行或人工备注放进翻译载荷。
    db._translation_collected = []
    db._checked_sources = set()
    db._intake_stats = {}
    fail = []
    db.max_writes = int(os.getenv("HM_MAX_WRITES", "1000"))
    limit = int(os.getenv("HM_MAX_INTAKE", "500"))
    # 首轮新增目录项均检查，过往待译详情单独轮转，避免老文章耗尽本轮次数。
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
        if board_only(s):
            if only == sid:
                print(sid, "仅供双榜查阅，已停采逐条成绩")
            continue
        if only and only != sid:
            continue
        r = db.get("信源库", sid)
        stats = {"输入": 0, "略过": 0, "留线索": 0, "新增": 0, "重试": 0, "失败": ""}
        db._intake_stats[sid] = stats
        # 配置错误只隔离当前来源，不输出用户填写的原始值。
        if not r:
            if not only and (s["kind"] == "curated" or sid == "simon-evals"):
                stats["失败"] = "配置缺失"
                print(f"信源 {sid} 尚未登记，请运行 init 或 sync-sources")
                continue
            stats["失败"] = "配置缺失"
            fail.append(sid)
            print(f"信源 {sid} 配置缺失，已跳过")
            continue
        enabled = r.get("启用", False)
        if not isinstance(enabled, bool):
            stats["失败"] = "配置错误"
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
            stats["失败"] = "配置错误"
            fail.append(sid)
            print(f"信源 {sid} 配置或检查时间无效，已跳过")
            continue
        # Store.put creates fresh rows. Snapshot pending payloads so a broken feed cannot partially commit.
        tables = ("情报库",)
        for name in tables:
            db.rows(name)
        snapshot = {name: db.data[name].copy() for name in tables}
        pending = {
            name: {k: v.copy() for k, v in db.changes.get(name, {}).items()}
            for name in tables
        }
        try:
            try:
                a, b = fetch(s)
            except Exception as ex:
                if not _transient_error(ex) or (isinstance(ex, HTTPError) and
                        (ex.code == 429 or (ex.headers and ex.headers.get("Retry-After")))):
                    raise
                stats["重试"] = 1
                a, b = fetch(s)
            stats["输入"] = len(a)
            def article_time(item):
                try:
                    value = datetime.fromisoformat(item.get("发布时间") or "")
                    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
                except (TypeError, ValueError, OverflowError):
                    return None

            directory = None
            all_articles = a
            overlap = 24 if r.get("最近成功") else s.get("first_hours", 24)
            if s["kind"] == "curated":
                a, directory = directory_delta(
                    a, r, stamp, overlap,
                    missing=lambda item: not db.get("情报库", article_id(item)),
                )
                from . import curated
                a = curated.enrich_new(s, a, all_articles, db, [len(a) + 3])
            elif a and (s.get("first_hours") or s["kind"] in {"rss", "hn", "papers"}):
                # 新入口首轮回看一周，后续仅重叠一天。
                start = datetime.fromisoformat(r.get("最近成功") or stamp)
                if start.tzinfo is None:
                    start = start.replace(tzinfo=timezone.utc)
                # 显式单源试采旧订阅时可回看一周。日常轮询保持一天的重叠。
                manual_probe = only and not s.get("first_hours") and not r.get("最近成功")
                floor = start - timedelta(hours=168 if manual_probe else overlap)
                end = datetime.fromisoformat(stamp)
                a = [x for i, x in enumerate(a)
                     if (floor <= t <= end if (t := article_time(x)) else (manual_probe or (r.get("最近成功") and not s.get("first_hours"))) and i < 10)]
            elif a and not r.get("最近成功"):
                a = sorted(a, key=lambda item: article_time(item) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)[:10]
            elif a:
                # 无法解析日期的条目仅在前十条中考虑，限制旧文回流。
                since = datetime.fromisoformat(r["最近成功"])
                since = (since.replace(tzinfo=timezone.utc) if since.tzinfo is None else since.astimezone(timezone.utc)) - timedelta(days=2)
                a = [x for i, x in enumerate(a) if (article_time(x) >= since if article_time(x) else i < 10)]
            if s["kind"] != "curated":
                from . import translation
                # 已有人为标记的条目不再发起正文请求。
                eligible = []
                for item in a:
                    try:
                        old = db.get("情报库", article_id(item))
                    except (KeyError, TypeError, ValueError, AttributeError):
                        continue
                    if old and (old.get("采集方式") != "自动" or any(old.get(k) for k in translation.BLOCKED)):
                        continue
                    if old and (old.get("摘要") == item.get("摘要")
                                or any(old.get(k) for k in translation.TRANSLATED if k != "摘要状态")):
                        # 原文已与输入一致，无需再补正文。避免改变旧记录的核对依据。
                        continue
                    eligible.append(item)
                enrich_reports(s, eligible)
            diagnostics = {}
            ni, nb = batch(db, s, a, b, stamp, diagnostics)
            stats.update({"略过": max(0, stats["输入"] - len(a)) + diagnostics.get("略过", 0), "留线索": diagnostics.get("留线索", 0), "新增": ni})
            if used + ni + nb > limit:
                raise OverflowError("单次入库超限")
            used += ni + nb
            db._checked_sources.add(sid)
            summary = f"新增情报 {ni}，本轮检查间隔 {hours:g} 小时"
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
                # 仅重验本轮实际涉及的记录，避免在全量 RSS 历史上重复执行分类。
                translation.capture(db, s, a, snapshot["情报库"])
                if s["kind"] != "curated" and len(all_articles) > len(a):
                    # 订阅里已取回、但超出增量入库窗口的旧文可用于核对补译。
                    # 只传本轮原文，不改变首次发布时间、采集时间或老记录。
                    fresh = {id(x) for x in a}
                    end = datetime.fromisoformat(stamp)
                    older = [x for x in all_articles if id(x) not in fresh and (t := article_time(x))
                             and end - timedelta(days=7) <= t <= end]
                    translation.capture(db, s, older, snapshot["情报库"], only_old=True)
            except Exception:
                pass
        except Exception as ex:
            db.data.update(snapshot)
            db.changes.update(pending)
            stats.update({"新增": 0, "留线索": 0, "失败": _failure_kind(ex)})
            summary = "采集失败 " + stats["失败"]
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

