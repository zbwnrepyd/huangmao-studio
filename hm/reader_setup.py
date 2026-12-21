"""升级现有读报。默认只读，不改飞书原稿、个人标记、采集设置或预算。"""

import argparse
import hashlib
import json
import re
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

from . import digest, flash, intake, layout, reading, translation, views
from .feishu import Feishu, FeishuError
from .store import Store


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
        api.setup({table: {"编号": 1, "研究对象": 1, "内容性质": 1}})
        intake.seed_sources(db, additions_only=True)
        added = len(db.changes.get("信源库", {}))
        intake.label_missing(db, limit=200)
        reading.refresh(db)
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
    cleanup = views.simplify(api, apply=apply and verified)
    path = api._table_path(table) + "/views"
    remaining = list(api._pages(path))
    count = len(remaining)
    extra = [v for v in remaining if v.get("view_name") not in ("随手记", "白天读报", "晚上聊", "全部情报")]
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
    pending = {"无正文": 0, "未通过校验": 0, "其他待译": 0}
    class OneRow:
        def __init__(self, row):
            self.row = row

        def rows(self, name):
            return [self.row]

    for row in after:
        if row.get("阅读中") is not True or row.get("采集方式") != "自动":
            continue
        if reading.summary_coverage(OneRow(row))[0]:
            continue
        if not str(row.get("摘要") or "").strip():
            reason = "无正文"
        elif "校验未通过" in str(row.get("摘要状态") or ""):
            reason = "未通过校验"
        else:
            reason = "其他待译"
        pending[reason] += 1
    notes = reading._reading_notes(Path(__file__).resolve().parents[1] / "registry" / "reading-notes.json")
    hits = successes = 0
    for row in rows:
        note = notes.get(row.get("原始链接"))
        if not isinstance(note, dict) or not note.get("旧稿指纹"):
            continue
        normalized = (re.sub(r"\s+", "", str(row.get(k) or "")).replace("、", "，")
                      for k in ("中文标题", "中文摘要"))
        fingerprint = hashlib.sha256("\n".join(normalized).encode("utf-8")).hexdigest()
        if fingerprint != note["旧稿指纹"] or reading._reading_note(row) != note:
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

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--mobile", action="store_true")
    args = parser.parse_args()
    try:
        report = mobile(Feishu(), args.apply) if args.mobile else run(Feishu(), args.apply, probe=args.apply)
    except Exception as exc:
        if args.mobile:
            error = {"通过": False, "错误": type(exc).__name__}
            if isinstance(exc, FeishuError) and (match := re.search(r"业务码 (\d+)", str(exc))):
                error["业务码"] = int(match.group(1))
            print("MOBILE", json.dumps(error, ensure_ascii=False))
        else:
            print("读报升级中断 " + type(exc).__name__)
        return 1
    print("MOBILE" if args.mobile else "READER", json.dumps(report, ensure_ascii=False))
    return int(not report["通过"])


if __name__ == "__main__":
    raise SystemExit(main())
