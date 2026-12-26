"""按明确授权交接一条情报的学习摘要；默认只预览。"""
import argparse
import hashlib
import json
from pathlib import Path

from . import editor, layout, views
from .feishu import Feishu
from .store import Store


def fingerprint(row):
    raw = json.dumps([str(row.get("学习内容") or ""), row.get("接着看") is True], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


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


def handoff(db, key, content, *, apply=False, expected=None):
    raise ValueError("学习交接功能已停用，已有学习内容保留")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id", nargs="?")
    parser.add_argument("--file", type=Path, help="经授权的学习摘要 UTF-8 文件")
    parser.add_argument("--online", action="store_true", help="明确使用飞书")
    parser.add_argument("--local", type=Path, help="本地数据库路径")
    parser.add_argument("--apply", action="store_true", help="明确授权写入")
    parser.add_argument("--expected", help="预览所得旧值指纹")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--feedback", action="store_true", help="只读指定记录的手机反馈")
    mode.add_argument("--fields", action="store_true", help="预览或补建两个学习字段")
    mode.add_argument("--view", action="store_true", help="预览或配置接着看视图")
    args = parser.parse_args()
    try:
        if args.view or args.fields:
            if not args.online or args.local or args.id or args.file or args.expected:
                raise ValueError("视图或字段操作需单独指定 --online")
            result = {"状态": "已停用"}
        else:
            if not args.id or not (args.feedback or args.file) or args.online == bool(args.local):
                raise ValueError("需指定编号、摘要文件，以及 --online 或 --local")
            db = Store(remote=layout.Remote(Feishu())) if args.online else Store(path=args.local)
            if args.feedback:
                if args.file or args.apply or args.expected:
                    raise ValueError("反馈只读，不接受写入参数")
                result = feedback(db, args.id)
            else:
                result = handoff(db, args.id, args.file.read_text(encoding="utf-8"), apply=args.apply, expected=args.expected)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as exc:
        # 不输出服务端异常、文件内容或私密记录。
        print(json.dumps({"状态": "未完成", "错误": str(exc) if type(exc) is ValueError else type(exc).__name__}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
