"""升级现有读报。默认只读，不改飞书原稿、个人标记、采集设置或预算。"""

import argparse
import os
import copy
import json
import re
from collections import Counter
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

from . import digest, events, flash, intake, intel, layout, reading, screen, translation, views
from .feishu import Feishu, FeishuError
from .store import Store, uid


def run(api, apply=False, *, probe=False):
    table = layout.NAMES["情报库"]
    required = {table, layout.NAMES["信源库"], layout.NAMES["工作台"]}
    if not required.issubset(api.tables()):
        raise ValueError("缺少工作室数据表")
    db = Store(remote=layout.Remote(api))
    db.max_writes = 1000
    before = {r["编号"] for r in db.rows("情报库")}
    catalog = {s["id"] for s in intake.config()}
    added = 0
    if apply:
        api.setup({table: {"编号": 1, "研究对象": 1, "内容性质": 1},
                   layout.NAMES["信源库"]: {"编号": 1, "上次目录": 1, "信源简介": 1}})
        intake.seed_sources(db, additions_only=True)
        added = len(db.changes.get("信源库", {}))
        intake.label_missing(db, limit=200)
        reading.refresh(db, comparisons_only=True)
        db.save()
    # 所有计数均来自重新读取的表，不在日志中输出记录、私人字段和视图标识。
    db = Store(remote=layout.Remote(api))
    rows = db.rows("情报库")
    sources = {r["编号"]: r for r in db.rows("信源库")}
    enabled = sum(sources.get(s, {}).get("启用") is True for s in catalog)
    active = [r for r in rows if r.get("阅读中") is True]
    now = datetime.now(timezone.utc)
    recent = [r for r in active if (stamp := reading._collected(r)) and
              timedelta(0) <= now - stamp <= timedelta(hours=24)]
    fields = api._fields(api._table_path(table))
    valid = all(fields.get(k, {}).get("type") == 1 for k in ("研究对象", "内容性质"))
    try:
        db.require("工作台", flash.LEDGER + "-guard")
        flash._read(db.require("工作台", flash.LEDGER), date.fromisoformat(intake.now()[:10]))
        ledger_ok = True
    except (TypeError, ValueError, KeyError, IndexError):
        ledger_ok = False
    checks = views.rollout(api, apply=apply and valid, reader_only=True)
    verified = checks["verified"] == 3 and valid and before <= {r["编号"] for r in rows}
    cleanup = views.simplify(api)
    path = api._table_path(table) + "/views"
    remaining = list(api._pages(path))
    count = len(remaining)
    extra = [v for v in remaining if v.get("view_name") not in ("全部情报", "丢一条灵感", "今日读报", "今晚聊", "新榜线索")]
    reevaluation = {}
    if probe:
        reevaluation = translation.refresh_pending(db)
        eligible = [r for r in db._translation_collected if translation.matches(db.get("情报库", r["编号"]), r)]
        reevaluation["公开原文一致"] = len(eligible)
        reevaluation["含可用完整句"] = sum(bool(flash.payload(r)) for r in eligible)
    return {
        "新增信源": added, "启用源": enabled, "未登记源": len(catalog - sources.keys()),
        "保留原记录": before <= {r["编号"] for r in rows}, "情报": len(rows),
        "阅读中": len(active), "近24小时": len(recent),
        "有中文摘要": sum(digest.chinese(r.get("中文摘要") or r.get("摘要")) for r in active),
        "已标对象": sum(bool(r.get("研究对象")) for r in active),
        "已标性质": sum(bool(r.get("内容性质")) for r in active),
        "预算账本可读": ledger_ok, "标签列": valid, "读报视图": checks,
        "旧视图": cleanup, "情报视图数": count,
        "额外首项": bool(extra and remaining[0] in extra),
        "额外通用表格": sum(v.get("view_name") in ("表格", "表格视图", "Grid", "默认视图") for v in extra),
        "公开源补译预检": reevaluation,
        "通过": verified and cleanup["入口齐全"] and not cleanup["失败"]
                and not catalog - sources.keys() and len(recent) == len(active) and ledger_ok,
    }



def mobile(api, apply=False):
    """只重排现有卡片，并在回读成功后迁移已有读报视图。"""
    table = layout.NAMES["情报库"]
    if table not in api.tables():
        raise ValueError("缺少情报中心")
    path = api._table_path(table)
    fields = api._fields(path)
    if fields.get("手机速读", {}).get("type") != 1:
        raise ValueError("手机速读字段类型不符")
    if "阅读链接" in fields and fields["阅读链接"].get("type") != 15:
        raise ValueError("阅读链接字段类型不符")
    db = Store(remote=layout.Remote(api))
    rows = db.rows("情报库")
    now = datetime.now(timezone.utc)
    current = [r for r in rows if r.get("阅读中") is True]
    old = [r for r in rows if r.get("阅读中") is not True and r.get("手机速读")
           and r.get("采集方式") == "自动" and reading._public(r)
           and (stamp := reading._collected(r)) and timedelta(0) <= now - stamp <= timedelta(days=7)]
    old.sort(key=lambda r: reading._collected(r), reverse=True)
    candidates = (current + old)[:500]
    names = {s["id"]: s["name"] for s in intake.config()}
    expected = {}
    for row in candidates:
        card = reading.mobile_card(row, names)
        if card and not row.get("_blank"):
            expected[row["编号"]] = (card, layout.public_link(row.get("原始链接")))
    updated = 0
    if apply:
        if "阅读链接" not in fields:
            api.setup({table: {"编号": 1, "阅读链接": 15}})
        for key, (card, link) in expected.items():
            row = db.require("情报库", key)
            if row.get("手机速读") != card or row.get("阅读链接") != link:
                # 即使卡片未变，也要触发链接投影；不回写任何其他字段。
                db.changes.setdefault("情报库", {})[key] = {
                    "编号": key, "_rid": row["_rid"], "手机速读": card}
        updated = len(db.changes.get("情报库", {}))
        db.max_writes = 500
        db.save()
    fresh = Store(remote=layout.Remote(api))
    after = fresh.rows("情报库")
    by_id = {r["编号"]: r for r in after}
    verified = 0
    cards_ok = True
    for key, (card, link) in expected.items():
        row = by_id.get(key, {})
        match = row.get("手机速读") == card and (row.get("阅读链接") or None) == link
        cards_ok = cards_ok and match
        verified += int(match and link is not None)
    # 附件可能包含每次读取都会变化的临时下载链接。
    ignored = {"手机速读", "阅读链接", "附件"}
    preserved = set(by_id) == {r["编号"] for r in rows} and all(key in by_id and
                    {k: v for k, v in row.items() if k not in ignored} ==
                    {k: v for k, v in by_id[key].items() if k not in ignored}
                    for row in rows for key in (row["编号"],))
    current_links_ok = all((by_id.get(r["编号"], {}).get("阅读链接") or None) == link
                           for r in current if (link := layout.public_link(r.get("原始链接"))))
    safe = cards_ok and preserved and current_links_ok
    checks = views.rollout(api, apply=apply and safe, mobile_only=True)
    coverage, total = reading.summary_coverage(fresh)
    pending = reading.coverage_report(fresh)["待补原因"]
    notes = reading._reading_notes(Path(__file__).resolve().parents[1] / "registry" / "reading-notes.json")
    hits = successes = 0
    for row in rows:
        note = notes.get(row.get("原始链接"))
        if not isinstance(note, dict) or not note.get("旧稿指纹"):
            continue
        if not reading.previous_copy(note, row.get("中文标题"), row.get("中文摘要")) or reading._reading_note(row) != note:
            continue
        hits += 1
        card = by_id.get(row["编号"], {}).get("手机速读") or ""
        successes += int(reading._spacing(note["标题"]) in card and reading._spacing(note["正文"]) in card)
    corrected = sum(bool((note := reading._reading_note(r)) and
                         reading._spacing(note["正文"]) in (r.get("手机速读") or ""))
                    for r in after if r.get("阅读中") is True)
    return {"处理量": len(expected), "实际更新": updated, "已核验链接数": verified,
            "中文覆盖": {"有效": coverage, "总数": total}, "仍待译": pending, "读报数": len(current),
            "读报中已核原文校订": corrected, "旧稿命中数": hits, "旧稿成功数": successes,
            "记录保留": preserved, "卡片回读通过": cards_ok, "读报链接通过": current_links_ok,
            "视图回读": checks["verified"], "通过": safe and checks["verified"] == 1}


# 仅在明确执行本次扩源时打开这组旧订阅，普通采集尊重飞书的开关。
REOPEN = frozenset({"tech-ai", "openrouter-news", "semianalysis", "the-decoder",
                    "marktechpost", "ars-ai", "sv101", "late-talk"})


def source_rollout(api):
    """新增或重启订阅时回看一周。已有订阅不回灌，保留人工笔记和视图。"""
    from .collect import fetch

    table = layout.NAMES["情报库"]
    if not {table, layout.NAMES["信源库"]}.issubset(api.tables()):
        raise ValueError("缺少工作室数据表")
    fields = api._fields(api._table_path(table))
    if fields.get("手机速读", {}).get("type") != 1 or fields.get("阅读链接", {}).get("type") != 15:
        raise ValueError("读报字段类型不符")
    db = Store(remote=layout.Remote(api))
    db.max_writes = 1000
    original = db.rows("情报库")
    before = {r["编号"] for r in original}
    private_fields = ("晚上聊", "我的想法", "筛选反馈", "笔记待聊", "学习内容")
    private_before = {r["编号"]: tuple(r.get(k) for k in private_fields) for r in original}
    api.setup({layout.NAMES["信源库"]: {"编号": 1, "上次目录": 1, "信源简介": 1}})
    existing = {r["编号"]: r for r in db.rows("信源库")}
    catalog = intake.config()
    new = [s for s in catalog if s["id"] not in existing and s.get("first_hours")]
    intake.seed_sources(db, additions_only=True)
    # 仅随首批新源登记恢复一次，后续再次扩源不得重置用户关闭的订阅。
    first_batch = any(s["id"] == "zapier-blog" for s in new)
    reopened = {s["id"] for s in catalog if first_batch and s["id"] in REOPEN and s["enabled"]
                and s["id"] in existing and not existing[s["id"]].get("启用")}
    for sid in reopened:
        db.put("信源库", sid, 启用=True)
    candidates = [s for s in catalog if not intake.board_only(s)
                  and (s.get("first_hours") or s["id"] in REOPEN)
                  and (row := db.get("信源库", s["id"])) and row.get("启用") is True
                  and (s["id"] in reopened or not row.get("最近成功"))]
    failed = []
    failure_types = {}
    success = 0
    sources_with_additions = 0
    stamp = intake.now()
    now = datetime.fromisoformat(stamp).astimezone(timezone.utc)
    for source in candidates:
        sid = source["id"]
        snapshot_data = copy.deepcopy(db.data.get("情报库", {}))
        snapshot_changes = copy.deepcopy(db.changes.get("情报库", {}))
        try:
            articles, scores = fetch(source)
            if scores:
                raise ValueError("新增源不支持榜单回灌")
            directory = None
            if source["kind"] == "curated":
                from . import curated
                directory_rows = articles
                articles, directory = intake.directory_delta(articles, {}, stamp, 168)
                articles = curated.enrich_new(source, articles, directory_rows, db, [len(articles)])
            accepted = []
            for article in articles:
                try:
                    dt = datetime.fromisoformat(article.get("发布时间") or "")
                    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
                    link = intake.canonical(article["原始链接"])
                except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
                    continue
                if (now - timedelta(days=7) <= dt <= now
                        and not db.get("情报库", intake.article_id(article))):
                    accepted.append(article)
            from . import news_policy
            from .collect import enrich_reports
            enrich_reports(source, accepted)
            accepted = [r for r in accepted if news_policy.decide(r, source)["decision"] != "drop"]
            if len({r["编号"] for r in db.rows("情报库")} - before) + len(accepted) > 500:
                raise OverflowError("单次入库超限")
            count, _ = intake.batch(db, source, accepted, [], stamp)
            sources_with_additions += int(count > 0)
            db.put("信源库", sid, 最近检查=stamp, 最近成功=stamp, 连续失败=0, 上次目录=directory,
                   连续无更新=0 if accepted else 1, 运行结果=f"新增情报 {len(accepted)}，新增跑分 0")
            success += 1
        except Exception as exc:
            db.data["情报库"] = snapshot_data
            db.changes["情报库"] = snapshot_changes
            failure_types[sid] = type(exc).__name__
            row = db.require("信源库", sid)
            db.put("信源库", sid, 最近检查=stamp,
                   连续失败=int(row.get("连续失败") or 0) + 1,
                   运行结果="采集失败 " + type(exc).__name__)
            failed.append(sid)
    # 基于完整上下文归组，只写本次新行，避免修改既有记录的分类。
    catalog_by_id = {s["id"]: s for s in catalog}
    context = [screen.enrich(row, catalog_by_id.get(row.get("信源编号"), {}))
               for row in db.rows("情报库") if row.get("信源编号")]
    for row in events.group(context):
        if row["编号"] in before:
            continue
        source = catalog_by_id.get(row.get("信源编号"), {})
        values = {k: row[k] for k in ("信源角色", "独立性", "证据角色", "事件编号", "关联事件") if row.get(k)}
        values["情报分类"] = intel.category(row, source)
        values.update({k: v for k, v in intel.labels(row, source).items() if v})
        db.put("情报库", row["编号"], **values)
    class ReaderStore:
        def __getattr__(self, name):
            return getattr(db, name)
        def put(self, table, key, **values):
            values.pop("笔记待聊", None)
            if values:
                return db.put(table, key, **values)
    groups = reading.refresh(ReaderStore(), comparisons_only=True)
    # 只校准有出处、有原文且可重现的历史自动卡片。不把旧稿重新置顶。
    names = {s["id"]: s["name"] for s in catalog}
    for row in original:
        if (not reading._reading_note(row) or not reading._public(row)
                or row.get("状态") in ("合并", "忽略")
                or any(row.get(k) for k in translation.BLOCKED)
                or not (stamp := reading._collected(row)) or stamp >= now - timedelta(hours=24)):
            continue
        decision = reading.news_decision(row)
        if decision["decision"] == "ready":
            fields = reading._reusable_fields(row)
            card = reading.mobile_card({**row, **fields}, names)
            if card:
                db.put("情报库", row["编号"], 手机速读=card, **fields)
        elif decision["decision"] == "archive" and row.get("手机速读"):
            db.put("情报库", row["编号"], 手机速读="待核实线索\n\n" + reading.mobile_card(row, names))
    # 写入前仅允许新增情报和读报展示字段，避免覆盖旧的私人数据。
    allowed = {"编号", "_rid", "阅读中", "同题来源", "手机速读", "中文摘要", "中文标题", "事实摘录", "摘要状态"}
    for key, patch in db.changes.get("情报库", {}).items():
        if key in before and set(patch) - allowed:
            raise ValueError("旧记录包含非读报字段")
    revised = {k: {f: v for f, v in patch.items() if f in ("中文标题", "中文摘要", "手机速读")}
               for k, patch in db.changes.get("情报库", {}).items()
               if k in before and any(f in patch for f in ("中文标题", "中文摘要", "手机速读"))}
    added = len({r["编号"] for r in db.rows("情报库")} - before)
    db.save()
    fresh = Store(remote=layout.Remote(api))
    rows = fresh.rows("情报库")
    ids = {r["编号"] for r in rows}
    saved_source_rows = {r["编号"]: r for r in fresh.rows("信源库")}
    saved_sources = set(saved_source_rows)
    active = [r for r in rows if r.get("阅读中") is True]
    links_ok = all((r.get("阅读链接") or None) == layout.public_link(r.get("原始链接"))
                   for r in active if layout.public_link(r.get("原始链接")))
    by_id = {r["编号"]: r for r in rows}
    private_preserved = all(key in by_id and tuple(by_id[key].get(k) for k in private_fields) == values
                            for key, values in private_before.items())
    coverage = reading.summary_coverage(fresh)[0]
    verified_revisions = sum(all(by_id.get(k, {}).get(f) == v for f, v in values.items())
                             for k, values in revised.items())
    scopes = Counter(reading.news_decision(r)["scope"] for r in active if r.get("采集方式") == "自动")
    checked = Counter(r["信源编号"] for r in active if reading._shown_note(r))
    def card_hint(row):
        return any(hint in str(row.get("手机速读") or "") for hint in ("待译", "摘要较长", "视频内容未译"))
    cards = sum(bool(str(r.get("手机速读") or "").strip()) for r in active)
    card_ok = cards == len(active) == groups
    host_ids = {s["id"] for s in catalog if "hosts" in s}
    enabled_total = sum(saved_source_rows.get(s["id"], {}).get("启用") is True for s in catalog)
    enabled_new = sum(saved_source_rows.get(sid, {}).get("启用") is True for sid in host_ids)
    successful_new = sum(bool(saved_source_rows.get(sid, {}).get("最近成功")) for sid in host_ids)
    public = [r for r in rows if reading._public(r) and r.get("标题") and
              r.get("筛选反馈") != "不相关" and r.get("状态") not in ("合并", "忽略") and
              (t := reading._collected(r)) and timedelta(0) <= datetime.now(timezone.utc) - t <= timedelta(hours=24)]
    collected_sources = {r.get("信源编号") for r in rows if r.get("信源编号") and
                         (t := reading._collected(r)) and
                         timedelta(0) <= datetime.now(timezone.utc) - t <= timedelta(hours=24)}
    multi = sum(len({intel.origin(r) for r in group if intel.origin(r)}) >= 2
                for group in intel.clusters(public))
    batch = reopened | {s["id"] for s in new if s["enabled"]}
    batch_ok = all(saved_source_rows.get(sid, {}).get("启用") is True for sid in batch)
    verified = before <= ids and {s["id"] for s in new} <= saved_sources and links_ok and private_preserved and card_ok and batch_ok
    return {"新增信源": len(new), "重新启用": len(reopened), "本批开关回读": batch_ok,
            "更新卡片": len(revised), "回读一致": verified_revisions, "自动读报范围": dict(scopes),
            "在读校订来源": dict(checked), "七天待补中文事件": translation.pending_count(fresh),
            "本批新增在读": sum(r["编号"] not in before for r in active),
            "成功": success, "失败源": failed, "失败类别": failure_types,
            "有新增的源": sources_with_additions, "过去24小时采集来源数": len(collected_sources),
            "有效中文": coverage, "多源事件": multi,
            "启用信源": enabled_total, "新源总数": len(host_ids), "新源启用": enabled_new,
            "新源曾成功": successful_new, "需查看原文提示": sum(card_hint(r) for r in active),
            "同题来源组数": sum(bool(str(r.get("同题来源") or "").strip()) for r in active),
            "有效卡片": cards, "卡片及数量通过": card_ok,
            "私人标记保留": private_preserved,
            "真实新增": len(ids - before), "预期新增": added, "读报": len(active), "组数": groups,
            "记录保留": before <= ids, "链接通过": links_ok,
            "通过": verified and len(ids - before) == added and verified_revisions == len(revised) and not failed}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--mobile", action="store_true")
    mode.add_argument("--source-rollout", action="store_true")
    mode.add_argument("--evening", action="store_true", help="只核对今晚聊视图")
    mode.add_argument("--boards", action="store_true", help="双榜与工作台调整，需 --apply")
    mode.add_argument("--board-library", action="store_true", help="仅补齐双榜资料和新闻关联，需 --apply")
    mode.add_argument("--board-recheck", action="store_true", help="复查已有新闻中的榜单，不调整表结构和视图")
    args = parser.parse_args()
    event = os.getenv("GITHUB_EVENT_PATH")
    if args.apply and event and os.getenv("GITHUB_EVENT_NAME") == "push":
        head = json.loads(Path(event).read_text("utf8")).get("head_commit") or {}
        args.boards = args.boards or "[board-layout]" in head.get("message","").split("\n")[0]
        args.board_library = args.board_library or "[board-library]" in head.get("message","").split("\n")[0]
        args.board_recheck = args.board_recheck or "[board-recheck]" in head.get("message","").split("\n")[0]
    if (args.board_library or args.board_recheck) and not args.apply:
        parser.error("榜单更新需指定 --apply")
    if args.boards and not args.apply:
        parser.error("--boards 需指定 --apply")
    try:
        if args.board_recheck:
            from . import board_library
            result = board_library.sync(Feishu(), checked=set(), verify=True)
            print("LIBRARY 回读", json.dumps(result, ensure_ascii=False))
            return 0
        if args.board_library:
            from . import board_library
            result = board_library.rollout(Feishu())
            print("LIBRARY", json.dumps(result, ensure_ascii=False))
            return int(not result["通过"])
        if args.boards:
            from .board_setup import run as install_boards
            print("BOARD",json.dumps(install_boards(Feishu()), ensure_ascii=False))
            return 0
        if args.evening:
            checks = views.rollout(Feishu(), apply=args.apply, evening_only=True)
            print(json.dumps(checks, ensure_ascii=False))
            return int(checks["verified"] != 1)
        report = (source_rollout(Feishu()) if args.source_rollout else
                  mobile(Feishu(), args.apply) if args.mobile else run(Feishu(), args.apply, probe=args.apply))
    except Exception as exc:
        if args.boards or args.board_library or args.board_recheck:
            import traceback
            loc = traceback.extract_tb(exc.__traceback__)[-1]
            code = re.search(r"业务码 (\d+)", str(exc))
            print("BOARD", type(exc).__name__, Path(loc.filename).name, loc.lineno, code[1] if code else "")
            return 1
        if args.mobile or args.source_rollout:
            error = {"通过": False, "错误": type(exc).__name__}
            if isinstance(exc, FeishuError) and (match := re.search(r"业务码 (\d+)", str(exc))):
                error["业务码"] = int(match.group(1))
            print("SOURCE" if args.source_rollout else "MOBILE", json.dumps(error, ensure_ascii=False))
        else:
            print("读报升级中断 " + type(exc).__name__)
        return 1
    print("SOURCE" if args.source_rollout else "MOBILE" if args.mobile else "READER", json.dumps(report, ensure_ascii=False))
    return int(not report["通过"])


if __name__ == "__main__":
    raise SystemExit(main())
