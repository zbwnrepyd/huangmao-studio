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
    platforms = columns.by_brand(db).get("黄毛 Benchmark", {}).get("一条评测", [])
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
        "一条评测已启用": bool(platforms),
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


def v14_push():
    """复用有写入锁的桌面上线任务，普通接入与定时任务不切栏目。"""
    if os.getenv("GITHUB_EVENT_NAME") != "push" or os.getenv("GITHUB_REF") != "refs/heads/main":
        return False
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    message = (event.get("head_commit") or {}).get("message", "")
    return message.startswith("[studio-setup] [activate-v14] ")



def inventory(api):
    from . import intake
    from collections import Counter
    tables = api.tables()
    known = set("白天读报 今日读报 晚上聊 今晚聊 随手记 丢一条灵感 接着看 今日待处理 选题会 选题素材 稿件历史 继续创作 存稿库 栏目看板 写作看板 信源管理 栏目管理 全部情报 表格".split())
    print("独立接着看", "接着看" in tables)
    for key in ("情报库","选题库","信源库","知识库","公司生死簿"):
        name = layout.NAMES[key]
        if name not in tables:
            print(key, "不存在")
            continue
        path = api._table_path(name)
        rows = api.read(name)
        seen = list(api._pages(path + "/views"))
        print(key,len(rows),len(seen),[(v["view_name"],v["view_type"]) for v in seen if v["view_name"] in known])
        if key == "信源库":
            print("目录外",len({r.get("编号") for r in rows} - {s["id"] for s in intake.config()} - {"manual"}))
        if key == "知识库":
            ids = {e.key for e in columns._catalog()}
            print("栏目",sum(r.get("分类")=="栏目" for r in rows),"已知",sum(r.get("编号") in ids for r in rows))
        if key == "情报库":
            print("接着看及学习",sum(bool(r.get("接着看")) for r in rows),sum(bool(r.get("学习内容")) for r in rows))
        if key == "选题库":
            print("稿件",sum(r.get("记录类型")=="稿件" for r in rows))
    return 0

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--activate-v14", action="store_true", help="和 --apply 一起使用，明确切换首批三个栏目与学习入口")
    args = parser.parse_args()
    try:
        if os.getenv("GITHUB_EVENT_NAME") == "push" and not v14_push():
            return inventory(Feishu())
        if args.apply and (args.activate_v14 or v14_push()):
            from .activate_v14 import launch
            return launch(Feishu())
        report = run(Feishu(), args.apply)
    except Exception:
        # 异常可能包含敏感记录、表标识或凭证，不输出原文。
        print("上线检查失败，请检查飞书权限和配置。", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False))
    status = report["视图回读"]
    return int(not report["开工只读成功"] or not report["一条评测已启用"] or any(status[k] for k in ("missing", "conflicts", "failed", "表单异常")))


if __name__ == "__main__":
    sys.exit(main())
