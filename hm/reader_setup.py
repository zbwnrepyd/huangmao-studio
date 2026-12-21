"""升级现有读报。默认只读，不改飞书原稿、个人标记、采集设置或预算。"""

import argparse
import json
from datetime import date, datetime, timedelta, timezone

from . import digest, flash, intake, layout, reading, translation, views
from .feishu import Feishu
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        report = run(Feishu(), args.apply, probe=args.apply)
    except Exception as exc:
        print("读报升级中断", type(exc).__name__)
        return 1
    print("READER", json.dumps(report, ensure_ascii=False))
    return int(not report["通过"])


if __name__ == "__main__":
    raise SystemExit(main())
