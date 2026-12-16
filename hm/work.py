"""编辑、审核、排期与复盘。无社交平台写入接口。"""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from . import editor, review, evidence
from .intake import CN, canonical, now
from .store import QUESTIONS, uid


def ids(value):
    return [x.strip() for x in value.split(",") if x.strip()]


def brief(db, topic=None, platform="小红书"):
    def public(row):
        return {k: v for k, v in row.items() if not k.startswith("_") and k != "附件"}

    if topic:
        row = db.require("选题库", topic)
        items = [public(db.require("情报库", x)) for x in ids(row["情报编号"])]
        for r in items:
            if r.get("跑分编号"):
                r["跑分记录"] = public(db.require("跑分档案", r["跑分编号"]))
        return dict(topic=public(row), items=items, platform=platform)
    reports = sorted(db.rows("复盘"), key=lambda x: x.get("日期", ""), reverse=True)
    feedback = next((r["下周调整"] for r in reports if r.get("下周调整")), "")
    rows = db.rows("情报库")
    used = {
        x["事件编号"] for x in rows if x.get("状态") == "已提案" and x.get("事件编号")
    }
    available = [
        public(x)
        for x in rows
        if x.get("状态") == "待处理"
        and x.get("事件编号") not in used
        and x.get("筛选反馈") != "不相关"
    ]
    selected = editor.shortlist(available, feedback)
    return dict(
        items=selected,
        feedback=feedback,
        待补资料=[
            r["编号"]
            for r in available
            if r.get("收件编号") and not (r.get("摘要") or r.get("备注"))
        ],
    )


def propose(db, pitches=None, ai=False):
    b = brief(db)
    if pitches is None:
        used = sum(x.get("创建时间", "")[:10] == now()[:10] for x in db.rows("选题库"))
        if used >= 5:
            return []
        pitches = editor.propose(b["items"], b["feedback"], ai)[: 5 - used]
    if not isinstance(pitches, list) or len(pitches) > 5:
        raise ValueError("需要不超过五条的选题数组")
    valid = {r["编号"] for r in db.rows("情报库")}
    keys = []
    for p in pitches:
        if not editor._valid_topic(p, valid):
            raise ValueError("选题未通过校验，请核对栏目、评测、情报编号和 HKR")
        key = uid("T", p["题目"], sorted(ids(p["情报编号"])))
        if not db.get("选题库", key):
            db.put(
                "选题库",
                key,
                **p,
                总分=sum(p[k] for k in "HKR"),
                状态="待处理",
                已核实=False,
                创建时间=now(),
            )
        for i in ids(p["情报编号"]):
            if db.require("情报库", i).get("状态") == "待处理":
                db.put("情报库", i, 状态="已提案")
        keys.append(key)
    return keys


def draft(db, topic, platform, copy=None, ai=False):
    b = brief(db, topic, platform)
    t = b["topic"]
    if t.get("状态") not in ("已选", "写作中", "已核实", "已发布"):
        raise ValueError("请主编先在选题库改为已选，或使用 select")
    scores = [t.get(k) for k in "HKR"]
    if any(v not in (1, 2, 3) for v in scores) or sum(scores) < (
        7 if platform == "公众号" else 6
    ):
        raise ValueError("此平台的 HKR 分数不达标")
    if copy is None:
        copy = editor.draft(t, b["items"], platform, ai)
    if not isinstance(copy, dict):
        raise ValueError("稿件须为对象")
    facts = evidence.pack(copy, b["items"])
    copy = {k: v for k, v in copy.items() if k != "facts"}
    if not editor._valid_draft(copy, t["评测"], platform):
        raise ValueError("检查标题、两行备选标题、评测名、五问、正文、出处和字数")
    if facts:
        copy["事实依据"] = facts
    key = uid("W", topic, platform, copy)
    if not db.get("作品库", key):
        db.put(
            "作品库",
            key,
            选题编号=topic,
            平台=platform,
            **copy,
            状态="待审核",
            创建时间=now(),
        )
        if t.get("状态") == "已选":
            db.put("选题库", topic, 状态="写作中")
    return key


def content(db, key):
    w = db.require("作品库", key)
    t = db.require("选题库", w["选题编号"])
    fields = (*editor.DRAFT_FIELDS, "平台", "选题编号", "商单合作", "标注已检查")
    if w.get("事实依据"):
        fields += ("事实依据",)
    signature = uid(
        "V", *[w.get(k) or "" for k in fields], t.get("评测"), t.get("情报编号")
    )
    return w, t, signature


def approve(db, key):
    w, t, _ = content(db, key)
    if not all(
        str(w.get(k, "")).strip() and "待补" not in w[k] for k in editor.DRAFT_FIELDS
    ):
        raise ValueError("待补或缺失内容不能核实")
    if not editor._valid_draft(
        {k: w[k] for k in editor.DRAFT_FIELDS}, t["评测"], w["平台"]
    ):
        raise ValueError("请检查三个标题、评测名和五问长度")
    if w.get("商单合作") and not re.search(r"广告|合作", w["正文"]):
        raise ValueError("合作稿正文须标明广告或合作")
    if w.get("事实依据"):
        evidence.pack(
            {**w, "facts": json.loads(w["事实依据"])}, brief(db, t["编号"])["items"]
        )
    links = {x["原始链接"] for x in brief(db, t["编号"])["items"] if x.get("原始链接")}
    cited = set(re.findall(r"https?://[^\s]+", w["出处"]))
    if not {canonical(x) for x in links} & {canonical(x) for x in cited}:
        raise ValueError("出处中至少一行需为关联的原始链接")
    if w["平台"] == "小红书" and re.search("公众号|微信号|https?://", w["正文"]):
        raise ValueError("小红书正文请去除外链和公众号引导")
    db.put("作品库", key, 标注已检查=True)
    sign = content(db, key)[2]
    db.put("作品库", key, 状态="已核实", 审核指纹=sign)
    db.put("选题库", t["编号"], 状态="已核实", 已核实=True)
    return sign


def checked(db, key):
    w, t, sig = content(db, key)
    if not t.get("已核实") or w.get("状态") != "已核实" or sig != w.get("审核指纹"):
        raise ValueError("稿件未核实或内容已变，请重新审核")
    return w, t, sig


def export(db, key, root, demo=False, preview=False):
    from .cards import render

    w, t, signature = (content if preview else checked)(db, key)
    folder = Path(root) / ("预览" if preview else "成稿") / signature
    folder.mkdir(exist_ok=True, parents=True)
    if w["平台"] == "小红书":
        render(
            w["标题"],
            t["评测"],
            [w[q] for q in QUESTIONS],
            folder,
            demo=demo,
            preview=preview,
        )
    prefix = "【演示数据】" if demo else ("【待审核】" if preview else "")
    (folder / "正文.md").write_text(
        prefix
        + "# "
        + w["标题"]
        + "\n\n"
        + w["正文"]
        + "\n"
        + ("\n## 资料来源\n\n" + w["出处"] if w["平台"] == "公众号" else ""),
        encoding="utf8",
    )
    (folder / "核稿.md").write_text(
        prefix
        + "\n\n"
        + evidence.check(w, brief(db, t["编号"])["items"])
        + "\n\n"
        + "\n\n".join(f"## {q}\n\n{w[q]}" for q in QUESTIONS + ["备选标题", "出处"]),
        encoding="utf8",
    )
    return folder


def local(value):
    dt = datetime.fromisoformat(value)
    return dt.astimezone(CN) if dt.tzinfo else dt.replace(tzinfo=CN)


def schedule(db, key, account, at):
    w, t, sig = checked(db, key)
    a = db.require("账号库", account)
    if not a.get("启用") or (
        w["平台"] != a["平台"] and not (account == "mirror" and w["平台"] == "小红书")
    ):
        raise ValueError("请核对账号和作品平台")
    at = local(at).isoformat(timespec="minutes")
    pid = uid("P", key, account)
    for p in db.rows("发布记录"):
        if p.get("账号") != a["名称"]:
            continue
        if pid == p["编号"] and p.get("状态") == "已发布":
            raise ValueError("已登记发布")
        if p["编号"] != pid and p.get("计划时间") == at and p.get("状态") == "待发布":
            raise ValueError("此账号档期已被占用")
    db.put(
        "发布记录",
        pid,
        作品编号=key,
        账号=a["名称"],
        平台=a["平台"],
        计划时间=at,
        状态="待发布",
        审核指纹=sig,
    )
    return pid


def published(db, pid, url, at=None):
    p = db.require("发布记录", pid)
    w, t, sig = checked(db, p["作品编号"])
    canonical(url)
    if p.get("审核指纹") != sig or p["状态"] != "待发布":
        raise ValueError("请核对排期版本和发布状态")
    actual = local(at or now())
    if actual > local(now()) + timedelta(minutes=2):
        raise ValueError("实际发布时间不能在未来")
    db.put(
        "发布记录",
        pid,
        实际时间=actual.isoformat(timespec="minutes"),
        链接=url,
        状态="已发布",
    )
    db.put("选题库", t["编号"], 状态="已发布")


def recap(db, day, window="7天", csv_path=None):
    if csv_path:
        for r in review.parse_csv(Path(csv_path), db.rows("发布记录")):
            db.put("运营快照", r.pop("编号"), **r)
    data = {
        k: db.rows(k)
        for k in [
            "发布记录",
            "作品库",
            "选题库",
            "情报库",
            "信源库",
            "运营快照",
            "商单",
        ]
    }
    result = review.report(data, day, window)
    db.put("复盘", day + "-" + window, 日期=day, 观察期=window, 报告=result)
    return result


def board(db, day):
    today = datetime.fromisoformat(day).date()
    i = today.weekday()
    lines = [
        day + "  " + editor.SHORT_COLUMNS[i],
        "本周深度稿  "
        + editor.LONG_COLUMNS[((today - datetime(2027, 1, 4).date()).days // 7) % 4],
    ]
    for table, field, status in [
        ("选题库", "题目", "待处理"),
        ("作品库", "标题", "待审核"),
        ("任务", "任务", "待办"),
    ]:
        rows = [r for r in db.rows(table) if r.get("状态") == status]
        lines.append(f"{status} {len(rows)} 项")
        for r in rows[-5:]:
            lines.append(f"  {r['编号']}  {r.get(field, '')}")
    snapshots = {(r.get("发布编号"), r.get("观察期")) for r in db.rows("运营快照")}
    for p in db.rows("发布记录"):
        if p.get("状态") == "待发布":
            lines.append(f"待发 {p.get('计划时间')}  {p.get('账号')}  {p['编号']}")
        if p.get("状态") == "已发布" and p.get("实际时间"):
            for k, h in [("24小时", 24), ("7天", 168)]:
                if (p["编号"], k) not in snapshots and local(p["实际时间"]) + timedelta(
                    hours=h
                ) <= local(now()):
                    lines.append(f"待回填 {k}  {p['编号']}")
    for r in db.rows("信源库"):
        if "失败" in r.get("运行结果", ""):
            lines.append("检查信源 " + r["名称"])
    result = "\n".join(lines)
    db.put("工作台", "today", 日期=day, 今日安排=result)
    return result
