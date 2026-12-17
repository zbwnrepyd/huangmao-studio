"""飞书阅读页和晚间接续。人工想法不进入摘要请求或自动评分。"""

from . import editor, intake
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
    origin = " · ".join(s for s in (day, source, role) if s)
    if row.get("中文标题") and row.get("中文摘要") and row.get("事实摘录"):
        return "\n".join(
            [
                row["中文标题"],
                origin,
                row["中文摘要"],
                "原文摘录（机器提取，待核）",
                row["事实摘录"],
            ]
        )
    return "\n".join(
        [
            row.get("标题", ""),
            origin,
            "原文片段" if not row.get("跑分编号") else "榜单记录",
            row.get("摘要", "")[:320],
        ]
    )


def refresh(db):
    """同事件仅展示一条，过去的记录留在完整表，手动标记不受轮换影响。"""
    rows = db.rows("情报库")
    names = {s["id"]: s["name"] for s in intake.config()}

    def eligible(row):
        return (
            row.get("采集方式") == "自动"
            and row.get("信源编号") in names
            and not row.get("收件编号")
            and row.get("标题")
            and row.get("摘要")
            and row.get("评测")
            and row.get("筛选反馈") != "不相关"
            and bool(editor._public_items([row]))
        )

    pool = sorted(
        (r for r in rows if eligible(r)),
        key=lambda r: (
            (r.get("发布时间") or r.get("采集时间") or "")[:10],
            bool(r.get("中文摘要")),
            r.get("采集时间", ""),
        ),
        reverse=True,
    )
    seen, selected = set(), set()
    for row in pool:
        event = row.get("事件编号") or row["编号"]
        if event in seen:
            continue
        selected.add(row["编号"])
        seen.add(event)
        if len(selected) == 12:
            break
    for row in rows:
        if row["编号"] in selected:
            db.put("情报库", row["编号"], 阅读中=True, 手机速读=_card(row, names))
        elif row.get("阅读中") is True:
            db.put("情报库", row["编号"], 阅读中=False)
    return len(selected)


def evening(db):
    # 只交给本地开工命令，避免工作流日志、模型请求、工作台复述私人想法。
    rows = [r for r in db.rows("情报库") if flagged(r)]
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
    db.put("情报库", key, 晚上聊=False, 已聊指纹=uid("N", _note(row)))
