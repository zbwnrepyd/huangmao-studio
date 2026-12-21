"""飞书阅读页和晚间接续。人工想法不进入摘要请求或自动评分。"""

import re
from datetime import datetime, timedelta, timezone

from . import editor, intake, intel, digest
from .store import uid


def _note(row):
    return str(row.get("我的想法") or "").strip()


def flagged(row):
    return row.get("晚上聊") is True or (
        bool(_note(row)) and uid("N", _note(row)) != row.get("已聊指纹")
    )


def _card(row, names):
    day = " · ".join(f"{label}：{_format_time(row.get(label))}" for label in ("采集时间", "发布时间"))
    role = "厂商自述" if row.get("信源角色") == "厂商" else row.get("证据角色", "")
    source = names.get(row.get("信源编号"), row.get("信源编号", ""))
    origin = " · ".join(s for s in (source, role, day) if s)
    title = row.get("中文标题") if digest.chinese(row.get("中文标题")) else row.get("标题", "")
    return "\n".join([title, origin, digest.display(row)])


def _stamp(row):
    return row.get("发布时间") or row.get("采集时间") or ""


def _parallel(rows, names):
    # 原文并排保留，不拼写成媒体共识。排除备注、私有条目和查询参数。
    parts = []
    for row in rows:
        source = names.get(row.get("信源编号"), "")
        role = "厂商自述" if row.get("信源角色") == "厂商" else row.get("证据角色", "")
        title = row.get("中文标题") if digest.chinese(row.get("中文标题")) else row["标题"]
        excerpt = digest.display(row)
        link = _public(row)["原始链接"]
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


def _public(row):
    # 人工收件处理后也可显示公开字段；备注和私密标记只用于排除，不复制。
    if editor.PRIVATE.search(" ".join(str(row.get(k) or "") for k in ("中文标题", "中文摘要", "情报分类", "证据角色", "信源角色"))):
        return None
    candidate = {**row, "采集方式": "自动", "收件编号": ""}
    items = editor._public_items([candidate])
    return items[0] if items else None


def _time(value):
    try:
        stamp = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone(timedelta(hours=8)))
        return stamp.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _format_time(value):
    stamp = _time(value)
    return stamp.astimezone(timezone(timedelta(hours=8))).strftime("%m-%d %H:%M") if stamp else "未披露"


def _collected(row):
    return _time(row.get("采集时间"))


def _manual_placeholder(row):
    return bool(row.get("采集方式") == "人工" and row.get("收件编号")
                and not row.get("原始链接") and (row.get("备注") or row.get("附件")))


def refresh(db, *, preview=False):
    """展示最近滚动 24 小时采集的公开事件，每个事件使用最新来源。"""
    rows = db.rows("情报库")
    now = datetime.now(timezone.utc)
    names = {s["id"]: s["name"] for s in intake.config()}
    public = []
    manual = []
    for row in rows:
        stamp = _collected(row)
        if (stamp is None or not timedelta(0) <= now - stamp <= timedelta(hours=24)
                or row.get("筛选反馈") == "不相关"
                or row.get("状态") in ("合并", "忽略")):
            continue
        if _manual_placeholder(row):
            manual.append(row)
        elif row.get("标题") and _public(row):
            public.append(row)
    groups = intel.clusters(public)
    for group in groups:
        group.sort(key=lambda r: (_collected(r), r["编号"]), reverse=True)
    selected = {group[0]["编号"] for group in groups}
    if preview:
        return selected
    selected.update(row["编号"] for row in manual)
    for row in manual:
        db.put("情报库", row["编号"], 阅读中=True, 同题来源="",
               手机速读=f"人工投稿，点开原记录查看。\n采集时间：{_format_time(row.get('采集时间'))} · 发布时间：未披露")
    for group in groups:
        for row in group:
            key = row["编号"]
            values = {}
            if not row.get("中文摘要") and not row.get("中文标题"):
                values.update(digest.structured(row))
            display_row = {**row, **values}
            values["手机速读"] = _card(display_row, names)
            if (not display_row.get("中文摘要") and not row.get("摘要状态")
                    and (not row.get("摘要", "").strip() or digest.display(display_row).startswith("待译"))):
                values["摘要状态"] = digest.caution(row.get("摘要", "")) or "待补中文摘要"
            others = [v for v in group if v["编号"] != key]
            values["同题来源"] = _parallel(others, names) if others else ""
            if others:
                values["手机速读"] += f"\n另有 {len(others)} 条相关记录，展开「同题来源」查看。"
            values["阅读中"] = key in selected
            values["笔记待聊"] = bool(_note(row)) and uid("N", _note(row)) != row.get("已聊指纹")
            db.put("情报库", key, **values)
    current = {r["编号"] for r in public + manual}
    for row in rows:
        values = {}
        if row["编号"] not in current and row.get("阅读中"):
            values["阅读中"] = False
        pending = bool(_note(row)) and uid("N", _note(row)) != row.get("已聊指纹")
        if pending != bool(row.get("笔记待聊")):
            values["笔记待聊"] = pending
        if values:
            db.put("情报库", row["编号"], **values)
    return len(selected)


def summary_coverage(db):
    """只统计当前阅读中的自动情报；不返回原文或其他字段。"""
    def valid(text, *, native=False):
        text = str(text or "").strip()
        if re.match(r"^(?:待译|待翻译|待补|无正文|无摘要|信源未提供正文|请查看原文|占位)", text):
            return False
        chinese = len(re.findall(r"[\u4e00-\u9fff]", text))
        return chinese >= 4 and (not native or chinese >= len(re.findall(r"[A-Za-z]", text)))

    rows = [r for r in db.rows("情报库") if r.get("阅读中") and r.get("采集方式") == "自动"]
    count = sum(valid(r.get("中文摘要")) or valid(r.get("摘要"), native=True) for r in rows)
    return count, len(rows)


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
