"""把明确确认的选题或本地预览索引登记到线上工作室。"""

import argparse
import fcntl
import json
import os
import sys

from . import columns, desk, layout, reading, session, work
from .feishu import Feishu
from .store import Store, uid

FORMATS = {"小红书图文": "小红书", "公众号长文": "公众号"}
BRANDS = {"黄毛 Benchmark", "AI Startups"}


def available(db):
    return columns.by_brand(db)


def topic(db, intel_id, data, existing=None):
    if not isinstance(data, dict) or set(data) != {"问题"} or not isinstance(data["问题"], str):
        raise ValueError("请输入 JSON 对象，且只包含文本字段「问题」")
    key = work.confirm_topic(db, intel_id, data["问题"], existing)
    db.save()
    return {"选题编号": key}


def draft(db, local_id, version, topic_id):
    # 与 session.change 共用锁，避免读取后本地版本被修改。
    folder = session._folder(local_id)
    if not folder.is_dir() or (folder / ".lock").is_symlink():
        raise ValueError("本地进度或锁文件异常")
    with (folder / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = session.resume(local_id)
        if (type(version) is not int or version < 1 or state.get("阶段") != "预览"
                or state.get("版本") != version or type(state.get("预览版本")) is not int
                or not 1 <= state["预览版本"] <= version):
            raise ValueError("请确认当前版本已有对应预览，版本不得过期")
        session.require_current_preview(state)
        if any(flag["阻止交付"] for flag in state.get("复核提示", [])):
            raise ValueError("存在阻止交付的复核提示，请先处理")
        brand, form, column = (state.get(k) for k in ("品牌", "形式", "栏目"))
        if brand not in BRANDS or form not in FORMATS or not isinstance(column, str) or not column.strip():
            raise ValueError("本地品牌、形式或栏目无效")
        if form == "小红书图文":
            if not isinstance(state.get("页面"), list) or not state["页面"] or not isinstance(state.get("配文"), str) or not state["配文"].strip():
                raise ValueError("本地预览不完整")
        elif not isinstance(state.get("标题"), str) or not state["标题"].strip() or not isinstance(state.get("章节"), list) or not state["章节"]:
            raise ValueError("本地预览不完整")
        if state.get("选题编号") and state["选题编号"] != topic_id:
            raise ValueError("本地已关联其他选题，禁止登记到当前选题")
        t = db.require("选题库", topic_id)
        if t.get("_blank") or state.get("情报编号") not in work.ids(t.get("情报编号", "")):
            raise ValueError("本地预览与选题的情报来源不匹配")
        if t.get("状态") not in ("已选", "写作中", "已核实"):
            raise ValueError("选题状态不允许登记预览")
        platform = FORMATS[form]
        preview_version = state["预览版本"]
        key = uid("W", "本地预览索引", local_id, preview_version, topic_id, brand, form)
        marker = json.dumps({"类型": "本地预览索引", "本地编号": local_id, "版本": preview_version,
                             "品牌": brand, "形式": form}, ensure_ascii=False, sort_keys=True)
        base = {"选题编号": topic_id, "平台": platform, "标题": f"{brand} · {column} · {form} · {local_id} · v{preview_version}",
                "栏目": column, "制作模式": marker, "状态": "本地预览"}
        snapshot = state.get("规则快照")
        checked = None
        if snapshot is not None:
            checked = columns.validate_snapshot(snapshot, brand, column, platform)
        old = db.get("作品库", key)
        if old:
            if (any(old.get(k) != value for k, value in base.items())
                    or not isinstance(old.get("栏目版本"), str) or not old["栏目版本"]
                    or not isinstance(old.get("栏目指纹"), str) or not old["栏目指纹"]
                    or (checked is not None and (old["栏目版本"] != checked["版本"]
                        or old["栏目指纹"] != uid("C", checked["规范"])) )):
                raise ValueError("已有同编号记录与本次登记不一致，请人工核对")
            return {"作品编号": key, "状态": "本地预览", "结果": "已登记"}
        if checked is not None:
            selected = columns.resolve_snapshot(checked, brand, column, platform)
        else:
            # 旧稿只有可核对的原版本和指纹才可登记，不能推测其当时规则。
            proof = state if state.get("栏目版本") and state.get("栏目指纹") else t
            if (proof is t and (t.get("栏目") != column or t.get("平台") != platform)):
                raise ValueError("旧稿缺少可核对的栏目版本和指纹，请人工核对")
            if not proof.get("栏目版本") or not proof.get("栏目指纹"):
                raise ValueError("旧稿缺少可核对的栏目版本和指纹，请人工核对")
            try:
                selected = columns.legacy_rules(column, platform, desk.account_for(platform), brand, proof["栏目版本"])
                if proof["栏目指纹"] != uid("C", selected["规范"]):
                    raise ValueError("历史规则指纹不符")
            except ValueError:
                selected = columns.load(db, column, platform, desk.account_for(platform, column), brand=brand)
                if (proof["栏目版本"] != selected["版本"]
                        or proof["栏目指纹"] != uid("C", selected["规范"])):
                    raise ValueError("旧稿栏目版本或指纹无法证明原规范，请人工核对")
        fields = {**base, "栏目版本": selected["版本"], "栏目指纹": uid("C", selected["规范"])}
        db.put("作品库", key, **fields)
        db.save()
        return {"作品编号": key, "状态": "本地预览", "结果": "已登记"}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("columns")
    rules = sub.add_parser("rules")
    rules.add_argument("--brand", required=True)
    rules.add_argument("--column", required=True)
    rules.add_argument("--platform", required=True)
    sub.add_parser("reports")
    sub.add_parser("pending")
    for action in ("takeaways", "example", "match", "meeting", "single", "schedule", "final"):
        sub.add_parser(action).add_argument("--confirmed", action="store_true", required=True)
    discussed = sub.add_parser("discussed")
    discussed.add_argument("intel_id")
    discussed.add_argument("--confirmed", action="store_true", required=True)
    t = sub.add_parser("topic")
    t.add_argument("intel_id")
    t.add_argument("--topic")
    t.add_argument("--confirmed", action="store_true", required=True)
    d = sub.add_parser("draft")
    d.add_argument("local_id")
    d.add_argument("--version", type=int, required=True)
    d.add_argument("--topic", required=True)
    d.add_argument("--confirmed", action="store_true", required=True)
    args = p.parse_args(argv)
    data = json.load(sys.stdin) if args.action == "topic" else None
    if args.action == "columns":
        return available(None)
    if args.action == "rules":
        return columns.load_desktop(None, args.column, args.platform, desk.account_for(args.platform, args.column), brand=args.brand)
    # 密钥只经环境变量交给当前进程，不输出或写入文件。
    from scripts.desktop_credentials import credentials
    os.environ.update(credentials(os.environ))
    db = Store(remote=layout.Remote(Feishu()))
    if args.action == "pending":
        from .pitch import pending
        return pending(db)
    if args.action in ("takeaways", "example", "match", "meeting", "single", "schedule", "final"):
        from .pitch import apply
        result = apply(db, args.action, json.load(sys.stdin))
        db.save()
        return {"步骤": args.action, "编号": result}
    if args.action == "reports":
        rows = sorted(db.rows("复盘"), key=lambda r: r.get("日期", ""), reverse=True)[:4]
        return [{k: row.get(k, "") for k in ("日期", "观察期", "报告", "下周调整")} for row in rows]
    if args.action == "discussed":
        reading.done(db, args.intel_id)
        db.save()
        return {"情报编号": args.intel_id, "结果": "已标记聊完"}
    if args.action == "topic":
        return topic(db, args.intel_id, data, args.topic)
    return draft(db, args.local_id, args.version, args.topic)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(f"登记未完成：{exc}")
