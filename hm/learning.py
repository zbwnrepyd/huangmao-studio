"""只读查阅指定情报的反馈。"""
import argparse
import json
from pathlib import Path

from . import editor, layout
from .feishu import Feishu
from .store import Store


def _fresh(db, key):
    # 重新读取远端；调用者不能复用旧快照。
    if db.changes:
        raise ValueError("存在未保存更改，请先核对")
    if db.remote:
        db.data.pop("情报库", None)
    elif db.path and db.path.exists():
        db.data = json.loads(db.path.read_text(encoding="utf-8"))
    row = db.require("情报库", key)
    if row.get("_blank") or not row.get("编号") or not str(key).strip():
        raise ValueError("需要已有稳定情报编号")
    return row


def feedback(db, key):
    """按作品所关联的单条情报取手机反馈，不扩展待聊。"""
    row = _fresh(db, key)
    if editor.PRIVATE.search(" ".join(str(row.get(k) or "") for k in (
            "标题", "中文标题", "我的想法", "备注", "情报分类", "学习内容"))):
        raise ValueError("含保密标记，请在原记录查看")
    return {"情报编号": key, "我的想法": row.get("我的想法") or ""}


def learning_fields(api, apply=False):
    """旧学习功能已停用，保留原有学习内容。"""
    return {"状态": "已停用", "缺少": []}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id")
    parser.add_argument("--feedback", action="store_true", required=True)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--online", action="store_true")
    scope.add_argument("--local", type=Path)
    args = parser.parse_args()
    db = Store(remote=layout.Remote(Feishu())) if args.online else Store(path=args.local)
    print(json.dumps(feedback(db, args.id), ensure_ascii=False))


if __name__ == "__main__":
    main()
