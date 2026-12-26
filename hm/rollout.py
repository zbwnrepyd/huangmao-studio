"""受限上线检查：默认只读，显式 --apply 才补建缺失项。"""

import argparse
import json
import re
import os
from pathlib import Path
import sys

from . import columns, desk, layout, views
from .feishu import Feishu
from .store import Store


def run(api, apply=False):
    db = Store(remote=layout.Remote(api))
    intel = db.rows("情报库")
    sources = db.rows("信源库")
    active = [e for e in columns._catalog() if e.default]
    reading = [r for r in intel if r.get("阅读中") is True]
    def valid_summary(row):
        text = str(row.get("中文摘要") or "").strip()
        return bool(re.search(r"[\u4e00-\u9fff]", text)) and text not in ("待补中文摘要", "待补中文摘要。")
    try:
        desk.today(db)
        today_ok = True
    except Exception:
        today_ok = False
    result = {
        "情报": len(intel),
        "阅读中": sum(r.get("阅读中") is True for r in intel),
        "启用源": sum(r.get("启用") is True for r in sources),
        "栏目": len(active),
        "启用数": len(active),
        "栏目已启用": bool(active),
        "中文摘要覆盖": {"有效": sum(valid_summary(r) for r in reading), "阅读中总数": len(reading)},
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--migrate-v17", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--split", action="store_true", help="创作三表核验，指定 --apply 才迁移")
    parser.add_argument("--align-operations", action="store_true", help="仅调整五个已核对的运营视图显示列")
    args = parser.parse_args()
    if args.align_operations and args.split:
        parser.error("运营核对与拆表需分别运行")
    if args.migrate_v17:
        parser.error("旧版迁移已退役")
    if (args.split or args.align_operations) and os.getenv("GITHUB_EVENT_NAME") and (
            os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch" or os.getenv("GITHUB_REF") != "refs/heads/main"):
        parser.error("线上迁移仅接受主分支手动任务")
    try:
        if args.split:
            from .migration_v18 import launch
            return launch(Feishu(), args.apply)
        api = Feishu()
        if args.align_operations:
            from .operations_views import sync
            print("运营列核对", sync(api, apply=args.apply), flush=True)
        report = run(api, args.apply and not args.align_operations)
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
