"""飞书阅读页和晚间接续。人工想法不进入摘要请求或自动评分。"""

import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from . import editor, intake, events, intel, digest, screen
from .store import uid


def _note(row):
    return str(row.get("我的想法") or "").strip()


def flagged(row):
    return row.get("晚上聊") is True or (
        bool(_note(row)) and uid("N", _note(row)) != row.get("已聊指纹")
    )


def _card(row, names):
    day = (row.get("发布时间") or row.get("采集时间") or "")[:10]
    role = "厂商自述" if row.get("信源角色") == "厂商" else row.get("证据角色", "")
    source = names.get(row.get("信源编号"), row.get("信源编号", ""))
    topic = screen.topic(" ".join(str(row.get(k) or "") for k in ("标题", "摘要", "中文标题", "中文摘要")))
    origin = " · ".join(s for s in (row.get("情报分类"), topic, day, source, role) if s)
    return "\n".join([row.get("中文标题") or row.get("标题", ""), origin, digest.display(row)])


def _stamp(row):
    return row.get("发布时间") or row.get("采集时间") or ""


def _parallel(rows, names):
    # 原文并排保留，不拼写成媒体共识。排除备注、私有条目和查询参数。
    parts = []
    for row in rows:
        source = names.get(row.get("信源编号"), "")
        role = "厂商自述" if row.get("信源角色") == "厂商" else row.get("证据角色", "")
        title = row.get("中文标题") or row["标题"]
        excerpt = digest.display(row)
        link = editor._public_items([row])[0]["原始链接"]
        if re.fullmatch(
            r"https://news\.ycombinator\.com/item\?id=\d+", row.get("原始链接", "")
        ):
            link = row["原始链接"]
        parts.append(
            f"{source} · {role} · {_stamp(row)[:10]}\n{title}\n{excerpt}\n{link}  {row['编号']}"
        )
    joined = "\n\n".join(parts)
    if len(joined) > 90000:
        return joined[:90000].rpartition("\n\n")[0] + "\n更多记录见全部情报。"
    return joined


def refresh(db, *, preview=False):
    """首页优先展示近期多来源事件及不同类型。分类页保留其他文章。"""
    for r in db.rows("情报库"):
        if not r.get("中文摘要") and not r.get("中文标题") and (fields := digest.structured(r)):
            db.put("情报库", r["编号"], **fields)
    rows = db.rows("情报库")
    names = {s["id"]: s["name"] for s in intake.config()}
    public = [
        r
        for r in rows
        if r.get("采集方式") == "自动"
        and r.get("信源编号") in names
        and r.get("标题")
        and r.get("筛选反馈") != "不相关"
        and editor._public_items([r])
    ]
    groups = intel.clusters(public)

    def has_summary(r):
        text = str(r.get("中文摘要") or "").strip()
        return bool(re.search(r"[\u4e00-\u9fff]", text)) and text not in ("待补中文摘要", "待补中文摘要。")

    def rank(r):
        return (
            (not has_summary(r) and r["编号"] in db.changes.get("情报库", {})
             and not r.get("_rid")) if preview else has_summary(r),
            not has_summary(r) if preview else False,
            r.get("证据角色") == "一手",
            bool(r.get("摘要")),
            _stamp(r),
            r["编号"],
        )

    def latest(group):
        return max(map(_stamp, group))

    for group in groups:
        group.sort(key=rank, reverse=True)

    def relevant(group):
        r = group[0]
        if not r.get("摘要"):
            return False
        if screen.topic(r.get("标题", "") + " " + r.get("摘要", "")):
            return True
        if r.get("信源编号") in ("simon-willison", "dwarkesh", "ail"):
            return bool(
                r.get("评测")
                or re.search(
                    r"\b(?:AI|LLMs?|agents?|inference|reasoning|GPT|OpenAI|Claude|Gemini|DeepSeek|Anthropic|machine learning)\b",
                    r["标题"] + " " + r["摘要"].split("Tags:", 1)[0][:300],
                    re.I,
                )
            )
        return True

    choices = [g for g in groups if relevant(g)]
    # 请求前仍从全部新线索选候选。正式读报只展示已经完成的中文卡片。
    if not preview and getattr(db.remote, "compact", False):
        choices = [g for g in choices if has_summary(g[0])]
    choices.sort(
        key=lambda g: (latest(g)[:10], len(g) > 1, bool(g[0].get("评测")), latest(g)),
        reverse=True,
    )
    selected = set()
    used = Counter()

    def add(group):
        key = group[0]["编号"]
        if key not in selected and len(selected) < 12:
            selected.add(key)
            used[group[0]["信源编号"]] += 1

    if choices:
        newest = events._day(max(choices[0], key=_stamp))

        def within(g, days):
            day = events._day(max(g, key=_stamp))
            return newest and day and 0 <= (newest - day).days <= days

        # 不让高频媒体占满首页。来源不足时放宽限制。
        recent = [g for g in choices if within(g, 13)]
        for topic in ("办公表格", "视频生成", "音频生成"):
            first = next((g for g in recent if screen.topic(
                g[0].get("标题", "") + " " + g[0].get("摘要", "")
            ) == topic), None)
            if first:
                add(first)
        for kind in intel.KINDS:
            first = next((g for g in recent if g[0].get("情报分类") == kind), None)
            if first:
                add(first)
        for g in recent:
            if within(g, 3) and len(g) > 1 and used[g[0]["信源编号"]] < 2:
                add(g)
        for g in recent:
            if within(g, 3) and g[0].get("评测") and used[g[0]["信源编号"]] < 2:
                add(g)
        for g in recent:
            if used[g[0]["信源编号"]] < 2:
                add(g)
        for g in choices:
            add(g)
    if preview:
        return selected
    fields = {}
    for group in groups:
        for r in group:
            key = r["编号"]
            values = {"手机速读": _card(r, names)}
            if not r.get("中文摘要") and not r.get("摘要状态"):
                values["摘要状态"] = digest.caution(r.get("摘要", "")) or "待补中文摘要"
            if len(group) > 1:
                others = [v for v in group if v["编号"] != key]
                values["同题来源"] = _parallel(others, names)
                values["手机速读"] += (
                    f"\n另有 {len(others)} 条相关记录，展开「同题来源」查看。"
                )
            fields[key] = values
    for row in rows:
        key = row["编号"]
        values = fields.get(key, {})
        for field in ("手机速读", "同题来源"):
            if row.get(field) and field not in values:
                values[field] = ""
        for field, value in (
            ("阅读中", key in selected),
            (
                "笔记待聊",
                bool(_note(row)) and uid("N", _note(row)) != row.get("已聊指纹"),
            ),
        ):
            if value != bool(row.get(field)):
                values[field] = value
        if values:
            db.put("情报库", key, **values)
    return len(selected)


def evening(db):
    # 只交给本地开工命令，避免工作流日志、模型请求、工作台复述私人想法。
    rows = [r for r in db.rows("情报库") if flagged(r) and r.get("筛选反馈") != "不相关"]
    rows.sort(
        key=lambda r: (bool(r.get("晚上聊")), r.get("采集时间", "")), reverse=True
    )
    result = []
    for r in rows:
        item = {
            "情报编号": r["编号"],
            "标题": r.get("中文标题") or r.get("标题") or r.get("评测", ""),
        }
        if editor.PRIVATE.search(
            " ".join([_note(r), str(r.get("备注", "")), item["标题"]])
        ):
            item.update(标题="保密标记，请在飞书原记录查看")
        else:
            item.update(
                我的想法=_note(r),
                情报分类=r.get("情报分类", ""),
                同题来源=r.get("同题来源", ""),
                中文摘要=r.get("中文摘要", ""),
                事实摘录=r.get("事实摘录", ""),
                原始链接=r.get("原始链接", ""),
            )
        result.append(item)
    return result


def done(db, key):
    row = db.require("情报库", key)
    if not flagged(row):
        return
    db.put("情报库", key, 晚上聊=False, 笔记待聊=False, 已聊指纹=uid("N", _note(row)))


def recent_manual(db, exclude=(), limit=5):
    """只读补充人工表单；未编号记录无可靠日期，单独限量。"""
    now = datetime.now(timezone.utc)
    candidates = []
    for r in db.rows("情报库"):
        if r["编号"] in exclude or r.get("筛选反馈") == "不相关":
            continue
        if r.get("状态") in ("合并", "忽略"):
            continue
        blank = not (r.get("采集方式") or r.get("信源编号"))
        if not blank and r.get("采集方式") != "人工":
            continue
        if not (r.get("备注") or r.get("原始链接") or r.get("附件")):
            continue
        if not blank:
            try:
                stamp = datetime.fromisoformat(r.get("采集时间") or "")
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                if not timedelta(0) <= now - stamp <= timedelta(days=7):
                    continue
            except (TypeError, ValueError, OverflowError):
                continue
        elif r.get("状态") == "已处理":
            continue
        text = " ".join(str(r.get(k) or "") for k in ("标题", "备注", "原始链接", "我的想法"))
        if editor.PRIVATE.search(text):
            continue
        item = {"情报编号": r["编号"], "备注": r.get("备注", ""),
                "原始链接": r.get("原始链接", ""), "有附件": bool(r.get("附件")),
                "采集时间": r.get("采集时间", ""),
                "下一步": "在原记录查看附件并处理" if blank else "核实来源后讨论"}
        candidates.append((blank, r.get("采集时间") or "", item))
    candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [item for _, _, item in candidates[:limit]]
