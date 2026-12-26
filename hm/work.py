"""编辑、审核、排期与复盘。无社交平台写入接口。"""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from . import ranks, editor, review, evidence, cloud, columns, desk
from .intake import CN, canonical, now
from .store import QUESTIONS, uid, Store


def ids(value):
    return [x.strip() for x in value.split(",") if x.strip()]


def brief(db, topic=None, platform="小红书"):
    def public(row):
        return {
            k: v
            for k, v in row.items()
            if not k.startswith("_")
            and k
            not in (
                "附件",
                "我的想法",
                "已聊指纹",
                "阅读中",
                "晚上聊",
                "手机速读",
                "同题来源",
                "笔记待聊",
            )
        }

    if topic:
        row = db.require("选题库", topic)
        items = [public(db.require("情报库", x)) for x in ids(row["情报编号"])]
        for r in items:
            if r.get("跑分编号"):
                r["跑分记录"] = public(db.require("跑分档案", r["跑分编号"]))
                r["读榜问题"] = ranks.angle(r["跑分记录"])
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


def propose(db, pitches=None):
    automatic = pitches is None
    if automatic:
        used = sum(x.get("创建时间", "")[:10] == now()[:10] for x in db.rows("选题库"))
        if used >= 5:
            return []
        b = brief(db)
        pitches = editor.propose(b["items"], b["feedback"])[: 5 - used]
    if not isinstance(pitches, list) or len(pitches) > 5:
        raise ValueError("需要不超过五条的选题数组")
    valid = {r["编号"] for r in db.rows("情报库")}
    keys = []
    for value in pitches:
        if not isinstance(value, dict):
            raise ValueError("请检查提案格式")
        p = dict(value)
        angle = p.pop("黄毛切入角度", "")
        if automatic:
            options = columns.by_brand(db).get("黄毛 Benchmark", {})
            preference = "Benchmark前沿"
            p["栏目"] = preference if preference in options else ""
        suggested = p.get("栏目")
        extra = list(options) if automatic else []
        if suggested and not automatic:
            short = columns.active(db, "小红书")
            long = columns.active(db, "公众号")
            if suggested not in short + long:
                raise ValueError("请使用已启用的栏目，也可以暂不填栏目")
            extra = short + long
        if not isinstance(angle, str) or not editor._valid_topic(p, valid, extra):
            raise ValueError("选题未通过校验，请核对栏目、评测、情报编号、亮点或平台")
        suggestion = p.pop("栏目", "")
        if suggestion:
            p["建议栏目"] = suggestion
            if not automatic:
                p["栏目"] = suggestion
        if angle:
            p["黄毛切入角度"] = angle
        key = uid("T", p["题目"], sorted(ids(p["情报编号"])))
        if not db.get("选题库", key):
            db.put(
                "选题库",
                key,
                **p,
                下一步="核查原文与角度，再决定做、换角度或弃用",
                总分=sum(p[k] for k in "HKR") if "H" in p else None,
                状态="待处理",
                已核实=False,
                创建时间=now(),
            )
        for i in ids(p["情报编号"]):
            if db.require("情报库", i).get("状态") == "待处理":
                db.put("情报库", i, 状态="已提案")
        keys.append(key)
    return keys


def confirm_topic(db, intel_id, angle, topic=None):
    """记录作者明确选定的单个问题，沿用既有选题且保留历史稿件。"""
    item = db.require("情报库", intel_id)
    if item.get("_blank") or not (item.get("采集方式") or item.get("信源编号")):
        raise ValueError("请先处理人工记录并保存，取得稳定情报编号")
    angle = angle.strip()
    if not angle or "\n" in angle:
        raise ValueError("请输入一个明确选定的角度或问题")
    if editor.PRIVATE.search(" ".join(str(item.get(k, "")) for k in ("标题", "备注", "我的想法"))) or editor.PRIVATE.search(angle):
        raise ValueError("保密内容请在原记录中处理")
    related = [t for t in db.rows("选题库") if intel_id in ids(t.get("情报编号", ""))]
    if topic:
        related = [t for t in related if t["编号"] == topic]
        if not related:
            raise ValueError("指定选题未关联该情报")
    if len(related) > 1:
        raise ValueError("存在多个关联选题，请用 --topic 明确选择")
    if related:
        t = related[0]
        if t.get("状态") == "待处理" and not t.get("当前稿件"):
            db.put("选题库", t["编号"], 状态="已选", 黄毛切入角度=angle,
                   下一步="核对来源，讨论观点、素材与结构")
        elif t.get("状态") not in ("已选", "写作中"):
            raise ValueError("该选题已有历史版本，请选择或建立衍生选题")
        elif t.get("黄毛切入角度") != angle:
            raise ValueError("已有选题的角度不同，请先处理原选题或建立衍生选题")
        if item.get("状态") == "待处理":
            db.put("情报库", intel_id, 状态="已提案")
        return t["编号"]
    key = uid("T", "确认", intel_id, angle)
    db.put("选题库", key, 题目=angle, 评测=item.get("评测") or "待核实",
           情报编号=intel_id, 黄毛切入角度=angle, 状态="已选", 创建时间=now(),
           已核实=False, 下一步="核对来源，讨论观点、素材与结构")
    if item.get("状态") == "待处理":
        db.put("情报库", intel_id, 状态="已提案")
    return key


def draft(db, topic, platform, copy=None):
    b = brief(db, topic, platform)
    t = b["topic"]
    if t.get("状态") not in ("已选", "写作中", "已核实", "已发布"):
        raise ValueError("请主编先在选题库改为已选，或使用 select")
    if db.remote and not t.get("制作模式"):
        raise ValueError("请先确认选材、观点和大纲，使用 decide 记录制作方案")
    if t.get("制作模式"):
        if t.get("状态") == "已发布":
            raise ValueError("请从已发布稿件衍生新选题")
        if platform != t.get("平台"):
            raise ValueError("平台与已确认方案不符，跨平台请从母稿衍生")
        selected = columns.load(db, t["栏目"], platform, desk.account_for(platform, t["栏目"]))
        if (
            t.get("栏目指纹") != uid("C", selected["规范"])
            or t.get("栏目版本") != selected["版本"]
        ):
            raise ValueError("栏目规范有变化，请重新确认制作方案")
    if copy is None:
        copy = editor.draft({**t, "评测": ""} if t.get("评测") == "待核实" else t, b["items"], platform)
    if not isinstance(copy, dict):
        raise ValueError("稿件须为对象")
    facts = evidence.pack(copy, b["items"])
    copy = {k: v for k, v in copy.items() if k != "facts"}
    benchmark = t["评测"] if t["评测"] != "待核实" else ""
    if not editor._valid_draft(copy, benchmark, platform):
        raise ValueError("检查标题、两行备选标题、评测名、五问、正文、出处和字数")
    if facts:
        copy["事实依据"] = facts
    for field in ("栏目", "栏目版本", "栏目指纹", "制作模式", "关联母稿"):
        if t.get(field):
            copy[field] = t[field]
    key = uid("W", topic, platform, copy)
    if not db.get("作品库", key):
        db.put(
            "作品库",
            key,
            选题编号=topic,
            平台=platform,
            常青=bool(t.get("常青")),
            **copy,
            状态="待审核",
            创建时间=now(),
        )
        if t.get("状态") != "已发布":
            db.put(
                "选题库",
                topic,
                状态="写作中",
                当前稿件=key,
                平台=platform,
                已核实=False,
                可发存稿=False,
                下一步="核稿并手动更新云端",
            )
    return key


def proof(db, topic, platform, copy, root):
    """以已确认的制作方案在内存中试排本地稿，不更新表或已关联云文档。"""
    t = db.require("选题库", topic)
    if not t.get("制作模式"):
        raise ValueError("请先确认制作方案")
    scratch = Store()
    scratch.data["选题库"] = {topic: {**t, "云稿链接": ""}}
    for key in ids(t["情报编号"]):
        item = db.require("情报库", key)
        scratch.data.setdefault("情报库", {})[key] = item
        if score := item.get("跑分编号"):
            scratch.data.setdefault("跑分档案", {})[score] = db.require(
                "跑分档案", score
            )
    key = draft(scratch, topic, platform, copy)
    folder = export(scratch, key, root, preview=True)
    w = scratch.require("作品库", key)
    (folder / "云稿底稿.md").write_text(
        w["标题"] + "\n\n" + cloud.document_body(w), encoding="utf8"
    )
    return folder


def document_url(w, t):
    if t.get("当前稿件") == w.get("编号") and t.get("云稿链接"):
        return t["云稿链接"]
    return w.get("文档链接", "")


def signature(w, t):
    fields = (*editor.DRAFT_FIELDS, "平台", "选题编号", "商单合作", "标注已检查")
    fields += tuple(
        k
        for k in ("事实依据", "栏目指纹", "栏目版本", "云稿地址", "云稿版本")
        if w.get(k)
    )
    parts = [w.get(k) or "" for k in fields]
    if w.get("制作模式") == "栏目成稿":
        parts.extend([w.get("文案"), w.get("栏目"), [f.get("file_token") for f in w.get("插图", [])]])
        if w.get("插图位置"):
            parts.append(w["插图位置"])
    return uid("V", *parts, t.get("评测"), t.get("情报编号"))


def content(db, key):
    w = db.require("作品库", key)
    t = db.require("选题库", w["选题编号"])
    url = document_url(w, t)
    if url:
        if not db.remote:
            raise ValueError("已关联云稿，须连接飞书读取最终版本")
        snapshot = cloud.read(db.remote, url)
        w = {**cloud.apply(w, snapshot), "云稿地址": url, "云稿版本": snapshot["版本"]}
    return w, t, signature(w, t)


def approve(db, key):
    w, t, _ = content(db, key)
    if t.get("状态") == "弃用":
        raise ValueError("此题已经弃用")
    if t.get("制作模式") and t.get("当前稿件") != key:
        raise ValueError("请审核当前版本")
    if db.remote and t.get("制作模式") and not w.get("云稿地址"):
        raise ValueError("请先手动更新飞书文档并填写云稿链接")
    is_column = w.get("制作模式") == "栏目成稿"
    if is_column and (not w.get("插图") or not t.get("素材编号") or t.get("栏目") != w.get("栏目")
                      or t.get("载体平台") != w.get("平台") or w.get("编号") != t.get("当前稿件")):
        raise ValueError("请核对已审图文与选题会决定")
    required = ("标题","文案","正文","出处") if is_column else editor.DRAFT_FIELDS
    if not all(
        str(w.get(k, "")).strip() and "待补" not in w[k] for k in required
    ):
        raise ValueError("待补或缺失内容不能核实")
    if not is_column and not editor._valid_draft(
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
    sign = signature({**w, "标注已检查": True}, t)
    db.put("作品库", key, 状态="已定稿" if is_column else "已核实", 审核指纹=sign)
    if t.get("状态") != "已发布":
        db.put(
            "选题库",
            t["编号"],
            状态="写作中",
            已核实=True,
            下一步="安排发布",
            可发存稿=bool(t.get("常青")),
        )
    return sign


def checked(db, key):
    w, t, sig = content(db, key)
    if (
        t.get("状态") == "弃用"
        or ((t.get("制作模式") or w.get("制作模式") == "栏目成稿") and t.get("当前稿件") != key)
        or not t.get("已核实")
        or w.get("状态") != ("已定稿" if w.get("制作模式") == "栏目成稿" else "已核实")
        or sig != w.get("审核指纹")
    ):
        raise ValueError("稿件未核实或内容已变，请重新审核")
    return w, t, sig


def limits(db, t):
    lines = []
    for r in brief(db, t["编号"])["items"]:
        score = r.get("跑分记录")
        if score:
            lines.append(
                "不可推导边界 · "
                + (score.get("不可推导边界") or "尚未填写，请核实目前证据能支持的结论")
            )
    return ("\n\n".join(lines) + "\n\n") if lines else ""


def export(db, key, root, demo=False, preview=False):
    from .cards import render

    w, t, signature = (content if preview else checked)(db, key)
    folder = Path(root) / ("预览" if preview else "成稿") / signature
    is_column = w.get("制作模式") == "栏目成稿"
    if not is_column:
        folder.mkdir(exist_ok=True, parents=True)
    if w["平台"] == "小红书" and not is_column:
        render(
            w["标题"],
            t["评测"],
            [w[q] for q in QUESTIONS],
            folder,
            demo=demo,
            preview=preview,
        )
    prefix = "【演示数据】" if demo else ("【待审核】" if preview else "")
    body = w["正文"]
    if is_column:
        images = w.get("插图") or []
        if images and not db.remote:
            raise ValueError("栏目插图须连接飞书下载")
        positions = json.loads(w["插图位置"]) if w.get("插图位置") else None
        length = len("".join(body.split()))
        if positions is not None and (not isinstance(positions, list) or len(positions) != len(images)
                or any(type(p) is not int or p < 1 or p > length for p in positions)
                or any(a >= b for a, b in zip(positions, positions[1:]))):
            raise ValueError("插图位置无效")
        from io import BytesIO
        from PIL import Image
        links, downloads = [], []
        for i, item in enumerate(images, 1):
            token = item.get("file_token") if isinstance(item, dict) else None
            if not token:
                raise ValueError("插图附件缺少文件标识")
            data = db.remote.api.download_illustration(token)
            if not isinstance(data, bytes) or len(data) > 20 * 1024**2:
                raise ValueError("插图数据无效或过大")
            with Image.open(BytesIO(data)) as image:
                fmt = image.format
                image.verify()
            extension = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}.get(fmt)
            if not extension:
                raise ValueError("插图格式无效")
            name = f"插图{i:02d}.{extension}"
            downloads.append((name, data))
            links.append(f"![插图{i}]({name})")
        if positions is None:
            body += "\n\n" + "\n\n".join(links) if links else ""
        else:
            offsets, count = [], 0
            for index, char in enumerate(body):
                if not char.isspace():
                    count += 1
                    if count in positions:
                        offsets.append(index + 1)
            for offset, link in reversed(list(zip(offsets, links))):
                body = body[:offset] + "\n\n" + link + "\n\n" + body[offset:]
    folder.mkdir(exist_ok=True, parents=True)
    if is_column:
        for name, data in downloads:
            (folder / name).write_bytes(data)
    (folder / "正文.md").write_text(
        prefix
        + "# "
        + w["标题"]
        + "\n\n"
        + body
        + "\n"
        + ("\n## 资料来源\n\n" + w["出处"] if w["平台"] == "公众号" else ""),
        encoding="utf8",
    )
    (folder / "核稿.md").write_text(
        prefix
        + "\n\n"
        + limits(db, t)
        + evidence.check(w, brief(db, t["编号"])["items"])
        + "\n\n"
        + "\n\n".join(f"## {q}\n\n{w[q]}" for q in (["文案", "出处"] if is_column else QUESTIONS + ["备选标题", "出处"])),
        encoding="utf8",
    )
    return folder


def local(value):
    dt = datetime.fromisoformat(value)
    return dt.astimezone(CN) if dt.tzinfo else dt.replace(tzinfo=CN)


def schedule(db, key, account, at=None):
    w, t, sig = checked(db, key)
    a = db.require("账号库", account)
    enabled = w.get("栏目") in columns.active(db, w["平台"])
    if w.get("制作模式") == "栏目成稿" and not enabled:
        raise ValueError("该栏目已停用或不支持此平台，不能新增排期")
    if enabled and account != desk.account_for(w["平台"], w["栏目"]):
        raise ValueError("账号与栏目不匹配")
    if not a.get("启用") or (
        w["平台"] != a["平台"] and not (account == "mirror" and w["平台"] == "小红书")
    ):
        raise ValueError("请核对账号和作品平台")
    at = at or (t.get("排期") if w.get("制作模式") == "栏目成稿" else None)
    if not at:
        raise ValueError("请提供发布时间")
    at = local(at).isoformat(timespec="minutes")
    if w.get("制作模式") == "栏目成稿":
        if not t.get("排期") or t.get("载体平台") != w["平台"] or local(t["排期"]).isoformat(timespec="minutes") != at:
            raise ValueError("发布安排与主编确认的栏目排期不符")
    pid = uid("P", key, account)
    for p in db.rows("发布记录"):
        if p.get("账号") != a["名称"]:
            continue
        if pid == p["编号"] and p.get("状态") == "已发布":
            raise ValueError("已登记发布")
        if p["编号"] == pid and p.get("状态") == "待发布" and (p.get("计划时间") != at or p.get("审核指纹") != sig):
            raise ValueError("已有发布安排不同，请先核对")
        if p["编号"] != pid and p.get("计划时间") == at and p.get("状态") == "待发布":
            raise ValueError("此账号档期已被占用")
    db.put(
        "发布记录",
        pid,
        作品编号=key,
        选题编号=t["编号"],
        稿件标题=w["标题"],
        账号=a["名称"],
        平台=a["平台"],
        计划时间=at,
        状态="待发布",
        审核指纹=sig,
    )
    db.put("选题库", t["编号"], 可发存稿=False, 下一步="按排期人工发布")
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
    db.put("作品库", w["编号"], 是否发布=True)
    db.put(
        "选题库", t["编号"], 状态="已发布", 可发存稿=False, 下一步="按观察期回填数据"
    )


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
        ]
    }
    result = review.report(data, day, window)
    db.put("复盘", day + "-" + window, 日期=day, 观察期=window, 报告=result)
    return result


def board(db, day):
    active = columns.by_brand(db)
    lines = [day]
    for brand in ("黄毛 Benchmark", "AI Startups"):
        lines.append(brand + "  " + ("、".join(active.get(brand, {})) or "暂无已启用栏目"))
    def label(row, field):
        text = str(row.get(field) or "未命名")
        return "请在飞书查看保密记录" if editor.PRIVATE.search(text) else text

    for table, field, status in [
        ("选题库", "题目", "选题会"),
        ("选题库", "题目", "待处理"),
        ("作品库", "标题", "待审核"),
    ]:
        rows = [r for r in db.rows(table) if r.get("状态") == status]
        lines.append(f"{status} {len(rows)} 项")
        for r in rows[-5:]:
            lines.append("  " + label(r, field))
    from .operations import due
    snapshots = {}
    for row in db.rows("运营快照"):
        snapshots.setdefault(row.get("发布编号"), {})[row.get("观察期")] = row
    for p in db.rows("发布记录"):
        if p.get("状态") == "待发布":
            lines.append(f"待发 {p.get('计划时间')}  {p.get('账号')}  {label(p, '稿件标题')}")
        if p.get("状态") == "已发布" and p.get("实际时间"):
            for period, fields in due(p, snapshots.get(p["编号"], {}), local(now())).items():
                lines.append(f"待回填 {period}  {label(p, '稿件标题')}  缺{'、'.join(fields)}")
    for r in db.rows("信源库"):
        if "失败" in r.get("运行结果", ""):
            lines.append("检查信源 " + r["名称"])
    result = "\n".join(lines)
    return result
