"""受限上线检查：默认只读，显式 --apply 才补建缺失项。"""

import argparse
import json
import os
from pathlib import Path
import sys

from . import columns, desk, layout, reading, views
from .feishu import Feishu
from .store import Store


def run(api, apply=False):
    db = Store(remote=layout.Remote(api))
    intel = db.rows("情报库")
    sources = db.rows("信源库")
    active = [e for e in columns._catalog() if e.default]
    enabled = [r for r in db.rows("知识库") if r.get("分类") == "栏目" and r.get("启用") is True]
    aligned = {(e.key, e.name) for e in active} == {(r["编号"], r.get("标题")) for r in enabled}
    coverage = reading.coverage_report(db)
    try:
        desk.today(db)
        today_ok = True
    except Exception:
        today_ok = False
    result = {
        "情报": len(intel),
        "阅读中": coverage["阅读中总数"],
        "启用源": sum(r.get("启用") is True for r in sources),
        "信源简介": {"总数": len(sources), "符合长度": sum(
            50 <= len(str(r.get("信源简介") or "").strip()) <= 70 for r in sources
        )},
        "栏目": len(active),
        "启用数": len(enabled),
        "栏目已启用": bool(active) and aligned,
        "中文摘要覆盖": coverage,
        "开工只读成功": today_ok,
        "视图回读": views.rollout(api, apply=apply),
    }
    path = api._table_path(layout.NAMES["情报库"]) + "/views"
    forms = [v for v in api._pages(path) if v.get("view_name") == "丢一条灵感"]
    if not forms and apply:
        api.form(layout.NAMES["情报库"], "丢一条灵感")
        forms = [v for v in api._pages(path) if v.get("view_name") == "丢一条灵感"]
    form_ok = len(forms) == 1 and forms[0].get("view_type") == "form"
    result["视图回读"]["各视图"]["丢一条灵感"] = "回读通过" if form_ok else "缺失或冲突"
    result["视图回读"]["表单通过"] = int(form_ok)
    result["视图回读"]["表单异常"] = int(not form_ok)
    return result


def repair_reading(api):
    """复用已有内容。写前重读核对，写后核验，不输出记录内容。"""
    db = Store(remote=layout.Remote(api))
    before = reading.coverage_report(db)
    originals = {row["编号"]: row for row in db.rows("情报库")}
    stats = reading.repair(db)
    patches = db.changes.get("情报库", {}).copy()
    allowed = {"编号", "_rid", "中文标题", "中文摘要", "手机速读", "摘要状态"}
    if set(db.changes) - {"情报库"} or any(set(p) - allowed for p in patches.values()):
        raise ValueError("修复超出读报字段范围")
    if patches:
        fresh = Store(remote=layout.Remote(api))
        if any(not originals[k].get("_rid") or originals[k] != fresh.get("情报库", k) for k in patches):
            raise ValueError("读报已变化，请重试")
        db.save()
        for key, patch in patches.items():
            current = db.require("情报库", key)
            if any(current.get(k) != value for k, value in patch.items()):
                raise ValueError("读报写入后核对未通过")
    return {"修复前": before, **stats, "回读通过": len(patches)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--apply", action="store_true", help="补建缺失的视图")
    action.add_argument("--repair-reading", action="store_true", help="复用已有中文内容补齐读报")
    args = parser.parse_args()
    if (args.repair_reading or args.apply) and os.getenv("GITHUB_EVENT_NAME") and (
            os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch" or os.getenv("GITHUB_REF") != "refs/heads/main"):
        parser.error("线上写入仅接受主分支手动任务")
    try:
        api = Feishu()
        repair = repair_reading(api) if args.repair_reading else None
        report = run(api, args.apply)
        if repair is not None:
            report["读报补齐"] = repair
    except Exception as exc:
        import traceback
        print(type(exc).__name__, views._api_error(exc) if isinstance(exc, views.FeishuError) else "",
              [(Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)[-4:]])
        # 异常可能包含敏感记录、表标识或凭证，不输出原文。
        print("上线检查失败，请检查飞书权限和配置。", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False))
    status = report["视图回读"]
    return int(not report["开工只读成功"] or not report["栏目已启用"] or any(status[k] for k in ("missing", "conflicts", "failed", "表单异常")))


if __name__ == "__main__":
    sys.exit(main())
