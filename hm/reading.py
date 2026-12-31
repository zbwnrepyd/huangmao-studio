"""飞书阅读页和晚间接续。人工想法不进入摘要请求或自动评分。"""

import json
import hashlib
import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from . import editor, intake, intel, digest, news_policy, events
from .store import uid


def _note(row):
    return str(row.get("我的想法") or "").strip()


def note_updated(row):
    """旧版笔记变化，仅供回看，不代表讨论意图。"""
    return bool(_note(row)) and uid("N", _note(row)) != row.get("已聊指纹")


def flagged(row):
    return row.get("晚上聊") is True and row.get("筛选反馈") != "不相关"


def _spacing(text):
    # 不改写网址；中英文之间加空格，数字和单位保持原样。
    def space(part):
        part = re.sub(r"([\u4e00-\u9fff])([A-Za-z])", r"\1 \2", part)
        part = re.sub(r"([A-Za-z])([\u4e00-\u9fff])", r"\1 \2", part)
        return re.sub(r"([A-Za-z][A-Za-z0-9.-]*\d)([\u4e00-\u9fff])", r"\1 \2", part)
    return "".join(part if part.startswith(("http://", "https://")) else space(part)
                   for part in re.split(r"(https?://\S+)", str(text or "")))


def _native_summary(raw):
    """保留首两句和限制条件。长文不能原样写入摘要或截断关键条件。"""
    if not digest.chinese(raw) or len(re.findall(r"[一-龥]", raw)) < len(re.findall(r"[A-Za-z]", raw)):
        return ""
    if len(raw) <= 180:
        return raw
    parts = [p.strip() for p in re.split(r"(?<=[。！？])", raw) if p.strip()]
    if not parts or any(not re.search(r"[。！？]$", p) for p in parts):
        return ""
    selected = parts[:2] + [p for p in parts[2:] if re.search(
        r"局限|限制|不能|不可|不代表|不等于|尚未|未能|待核实|受.{0,20}影响|仅|条件|比较前", p)]
    excerpt = "".join(selected)
    return excerpt if len(excerpt) <= 180 else ""


def content(row):
    """选择当前记录自己的中文内容，不从同题的其他文章借用。"""
    title = str(row.get("中文标题") or "").strip()
    summary = str(row.get("中文摘要") or "").strip()
    note = _reading_note(row)
    if note and _public(row):
        title, summary = note["标题"], note["正文"]
    else:
        structured = digest.structured(row)
        if not digest.chinese(title) or re.match(r"^(?:待译|待补|未命名|暂无标题)", title):
            title = structured.get("中文标题") or str(row.get("标题") or "").strip()
        if not summary:
            raw = str(row.get("摘要") or "").strip()
            summary = structured.get("中文摘要") or digest.original_brief(row) or _native_summary(raw)
    return title, summary


def _summary(row):
    title, summary = content(row)
    raw = str(row.get("摘要") or "").strip()
    if len(raw) > 180 and digest.chinese(raw) and summary == _native_summary(raw):
        return summary + "更多内容及条件请查看原文。" if summary else "摘要较长，请查看原文及完整条件。"
    if digest.ready(title, summary):
        if "【" not in summary and (_reading_note(row) or digest.compiled_news(row)):
            return summary
        caution = digest.caution(raw) if summary != raw and not row.get("跑分编号") else ""
        return "\n".join(filter(None, (summary, caution)))
    if not raw:
        return digest.caution(raw)
    sentences = list(digest.sentences(" ".join(raw.split())))
    return "待译 · 原文片段：" + sentences[0] if sentences and len(sentences[0]) <= 180 else "待译 · 请查看原文。"


def _card_time(row):
    published = _time(row.get("发布时间"))
    collected = _time(row.get("采集时间"))
    tz = timezone(timedelta(hours=8))
    cross_year = published and collected and published.astimezone(tz).year != collected.astimezone(tz).year
    def date(stamp):
        local = stamp.astimezone(tz)
        year = f"{local.year}年" if cross_year else ""
        return f"{year}{local.month}月{local.day}日"
    def clock(stamp, value):
        # 纯日期没有可信的时分。
        return "" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value or "")) else stamp.astimezone(tz).strftime(" %H:%M")
    pub = date(published) + clock(published, row.get("发布时间")) + " 发布" if published else "发布时间未披露"
    if collected:
        same_day = published and date(published) == date(collected) and published.astimezone(tz).year == collected.astimezone(tz).year
        col = ("" if same_day else date(collected)) + clock(collected, row.get("采集时间")) + " 收录"
        col = col.strip()
    else:
        col = "收录时间未披露"
    return f"{pub} · {col}（北京时间）"


def _card(row, names, catalog=None):
    source = names.get(row.get("信源编号"), row.get("信源编号", ""))
    role = "厂商自报" if row.get("信源角色") == "厂商" else row.get("证据角色", "")
    if role == "独立解读" and (row.get("信源角色") == "独立观点" or source.endswith(" 独立观点")):
        role = "独立观点"
    if role and source.endswith(" " + role):
        source = source[:-(len(role) + 1)]
    title, _ = content(row)
    summary = _summary(row)
    note = _reading_note(row)
    if catalog is None:
        catalog = {s["id"]: s for s in intake.config()}
    source_config = catalog.get(row.get("信源编号"), {})
    is_discussion = (source_config.get("feedback_only") or source_config.get("kind") in ("hn", "issues")
                     or "社区" in str(source_config.get("role", ""))
                     or "社区" in str(row.get("类型", "")) or "社区" in str(row.get("信源角色", "")))
    if is_discussion and not note and "未经核实" not in summary:
        summary = "社区反馈，未经核实。\n" + summary
    if source_config.get("video") and not note and not digest.ready(*content(row)):
        summary = "视频内容未译，请查看原视频。"
    decision = news_decision(row, source_config)
    role = (decision.get("basis") or role) if decision.get("decision") == "ready" else role
    origin = " · ".join(dict.fromkeys(s for s in (source, role) if s))
    scope = decision.get("scope")
    tags = ("【产品比较】" if scope in ("compare", "both") else "") + (
        "【Benchmark】" if scope in ("benchmark", "both") else "")
    heading = " · ".join(filter(None, (tags + decision.get("label", ""),
                                        decision.get("basis", "") if tags else "")))
    url = (_public(row) or {}).get("原始链接", "") if tags else ""
    if tags and re.fullmatch(r"https://news\.ycombinator\.com/item\?id=\d+", row.get("原始链接") or ""):
        url = row["原始链接"]
    from .reasons import for_row
    reason = for_row(row) if tags else ""
    # 新稿首句就是推荐理由，在手机正文中只读一次。
    lead = "【推荐理由】" + _spacing(reason) if reason and not summary.startswith(reason) else ""
    return "\n\n".join(filter(None, (_spacing(heading), _spacing(title), lead, _spacing(summary),
                                    "\n".join(filter(None, (_spacing(origin), _card_time(row), url))))))


@lru_cache(maxsize=8)
def _reading_notes(path):
    try:
        notes = json.loads(path.read_text(encoding="utf-8"))
        return notes if isinstance(notes, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _copy_hash(title, summary):
    normalized = (re.sub(r"\s+", "", str(text or "")).replace("、", "，") for text in (title, summary))
    return hashlib.sha256("\n".join(normalized).encode("utf-8")).hexdigest()


def previous_copy(note, title, summary):
    """仅替换已知的自动稿，保留手工改动。"""
    fingerprint = _copy_hash(title, summary)
    return fingerprint in (note.get("旧稿指纹"), note.get("上版指纹"))


def _reading_note(row):
    # 只处理未编译或明确标为机器摘录的内容，保留人工编译结果。
    status = row.get("摘要状态") or ""
    empty = not digest.chinese(row.get("中文标题")) and not digest.chinese(row.get("中文摘要"))
    if row.get("采集方式") != "自动" or events.revision(row):
        return None
    path = Path(__file__).resolve().parents[1] / "registry" / "reading-notes.json"
    note = _reading_notes(path).get(row.get("原始链接"))
    if (not isinstance(note, dict) or note.get("信源编号") != row.get("信源编号")
            or note.get("原文出处") != row.get("原始链接")
            or not digest.ready(note.get("标题"), note.get("正文"))
            or editor.PRIVATE.search(note["标题"] + " " + note["正文"])):
        return None
    if note.get("原文指纹") and note["原文指纹"] != _copy_hash(row.get("标题"), row.get("摘要")):
        return None
    if (status in ("本地编译，待核实", "机器摘录，待核实")
            and (row.get("中文标题"), row.get("中文摘要")) == (note["标题"], note["正文"])):
        return note
    failed = (empty and not row.get("事实摘录") and status in (
        "中文或证据校验未通过，原文已保留", "仅据来源片段整理，完整上下文请查看原文。"))
    if ((empty and status in ("", "待补中文摘要", "详情已采集", "机器摘录，待核实"))
            or failed
            or (status in ("本地编译，待核实", "机器摘录，待核实")
                and previous_copy(note, row.get("中文标题"), row.get("中文摘要")))):
        return note
    return None


def news_decision(row, source=None):
    """原文决定准入。展示时，同一出处已核过的校订可补足短标题遗漏的评测事实。"""
    result = news_policy.decide(row, source)
    if result["decision"] == "drop" or not (note := _reading_note(row)):
        return result
    reviewed = news_policy.decide({"标题": note["标题"], "摘要": note["正文"],
                                   "信源编号": note["信源编号"]}, source)
    if reviewed["decision"] == "archive" and reviewed["code"] == "B09":
        # 工具变化只是猜测，未控制变量，不能当成已经跑过的对照实验。
        return reviewed
    if reviewed["decision"] != "ready" or result["decision"] != "ready":
        return result
    # 保留原文中的更正、争议和比较关系，校订没有复述不代表原文没有。
    code = reviewed["code"]
    if (result["code"] not in ("B07", "B05", "B06")
            and (code in ("B05", "B06", "B01", "B02") or (code and not result["code"]))):
        result = {**result, "code": code, "label": reviewed["label"], "basis": reviewed["basis"]}
    if result["code"] and (result["scope"] in ("compare", "both") or reviewed["scope"] in ("compare", "both")):
        result["scope"] = "both"
    return result


def mobile_card(row, names):
    """安全重排一条既有记录；不能公开时返回空字符串。"""
    if _manual_placeholder(row):
        return f"人工投稿\n\n点开原记录查看。\n\n{_card_time(row)}"
    if not row.get("标题") or not _public(row):
        return ""
    card = _card(row, names)
    # 只保留系统生成的计数行，不复制旧卡中的任何其他内容。
    lines = re.findall(r"(?m)^另有 \d+ 条相关记录，展开「同题来源」查看。$", str(row.get("手机速读") or ""))
    return card + ("\n" + lines[-1] if lines else "")


def replace_reason(card, previous, current):
    """只更新系统原样生成的事实句，保留同题来源和手工追加内容。"""
    old = "【推荐理由】" + _spacing(previous)
    paragraphs = card.split("\n\n")
    if previous and old in paragraphs:
        index = paragraphs.index(old)
        if current:
            paragraphs[index] = "【推荐理由】" + _spacing(current)
        else:
            paragraphs.pop(index)
    return "\n\n".join(paragraphs)


def _stamp(row):
    return row.get("发布时间") or row.get("采集时间") or ""



def _distinct_articles(rows, current=None):
    """仅隐藏已确认的两个 Latent Space 入口指向同一原文。"""
    seen = {}
    result = []
    def identity(row):
        sid = row.get("信源编号")
        if sid not in ("latent-main", "latent-blog") or row.get("跑分编号"):
            return "", ""
        return intel.article_key(row), sid
    if current:
        key, sid = identity(current)
        if key:
            seen.setdefault(key, set()).add(sid)
    for row in rows:
        key, sid = identity(row)
        if key and any(other != sid for other in seen.get(key, ())):
            continue
        if key:
            seen.setdefault(key, set()).add(sid)
        result.append(row)
    return result


def _parallel(rows, names):
    # 原文并排保留，不拼写成媒体共识。排除备注、私有条目和查询参数。
    parts = []
    for row in rows:
        source = names.get(row.get("信源编号"), "")
        policy = news_decision(row)
        role = (policy.get("basis") if policy.get("decision") == "ready" else "") or row.get("证据角色", "")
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


def _collected(row):
    return _time(row.get("采集时间"))


def _manual_placeholder(row):
    return bool(row.get("采集方式") == "人工" and row.get("收件编号")
                and not row.get("原始链接") and (row.get("备注") or row.get("附件")))


def comparison_ready(row, *, preview=False, catalog=None, decision=None):
    """两端共用新闻规则，先看原文，再检查中文内容。"""
    source = (catalog if catalog is not None else news_policy._SOURCES).get(row.get("信源编号"), {})
    if (decision if decision is not None else news_decision(row, source)).get("decision") != "ready":
        return False
    if preview:
        return True
    title, summary = content(row)
    return digest.ready(title, summary) and bool(
        _reading_note(row) or digest.compiled_news(row) or summary == digest.original_brief(row))


def refresh(db, *, preview=False, comparisons_only=False):
    """展示最近滚动 24 小时采集的公开事件，未译转载仅作为同题来源。"""
    rows = db.rows("情报库")
    now = datetime.now(timezone.utc)
    catalog = {s["id"]: s for s in intake.config()}
    names = {sid: s["name"] for sid, s in catalog.items()}
    public = []
    manual = []
    for row in rows:
        stamp = _collected(row)
        if (stamp is None or not timedelta(0) <= now - stamp <= timedelta(hours=24)
                or row.get("筛选反馈") == "不相关"
                or row.get("状态") in ("合并", "忽略")):
            continue
        if comparisons_only and row.get("采集方式") == "自动" and not comparison_ready(row, preview=True, catalog=catalog):
            continue
        if _manual_placeholder(row):
            manual.append(row)
        elif row.get("标题") and _public(row):
            public.append(row)
    groups = intel.clusters(public)
    for group in groups:
        group.sort(key=lambda r: (_collected(r), r["编号"]), reverse=True)
    def visible(row):
        return (preview or not comparisons_only or row.get("采集方式") != "自动"
                or comparison_ready(row, catalog=catalog))
    selected = {intel.representative(ready)["编号"] for group in groups
                if (ready := [r for r in group if visible(r)])}
    if preview:
        return selected
    selected.update(row["编号"] for row in manual)
    for row in manual:
        db.put("情报库", row["编号"], 阅读中=True, 同题来源="",
               手机速读=f"人工投稿\n\n点开原记录查看。\n\n{_card_time(row)}")
    for group in groups:
        for row in group:
            key = row["编号"]
            if not visible(row):
                continue
            values = {}
            values.update(_reusable_fields(row))
            display_row = {**row, **values}
            values["手机速读"] = _card(display_row, names, catalog)
            if (not display_row.get("中文摘要") and not row.get("摘要状态")
                    and (not row.get("摘要", "").strip() or digest.display(display_row).startswith("待译"))):
                values["摘要状态"] = digest.caution(row.get("摘要", "")) or "待补中文摘要"
            others = _distinct_articles((v for v in group if v["编号"] != key), row)
            values["同题来源"] = _parallel(others, names) if others else ""
            if others:
                # 仅计不同信源及不同原文地址；计数不代表独立核实或共识。
                sources, links = set(), set()
                for v in group:
                    sid, link = intel.origin(v), intel.article_key(v)
                    if sid and sid not in sources and link not in links:
                        sources.add(sid)
                        links.add(link)
                if sources:
                    values["手机速读"] += f"\n涉及 {len(sources)} 个来源（不代表独立核实）。"
                for peer in others:
                    name = names.get(peer.get("信源编号"), "")
                    peer_note = _reading_note(peer)
                    title = str((peer_note or {}).get("标题") or peer.get("中文标题") or peer.get("标题") or "").strip()
                    current_title = str(display_row.get("中文标题") or display_row.get("标题") or "").strip()
                    if (intel.origin(peer) != intel.origin(row) and name
                            and intel.article_key(peer) != intel.article_key(row)
                            and title != current_title and digest.chinese(title) and len(title) <= 45
                            and not editor.PRIVATE.search(name + title)):
                        values["手机速读"] += f"\n{name}：{_spacing(title)}"
                        break
                values["手机速读"] += f"\n另有 {len(others)} 条相关记录，展开「同题来源」查看。"
            values["阅读中"] = key in selected
            values["笔记待聊"] = note_updated(row)
            db.put("情报库", key, **values)
    current = {r["编号"] for r in public + manual if visible(r)}
    for row in rows:
        values = {}
        if row["编号"] not in current and row.get("阅读中"):
            values["阅读中"] = False
        pending = note_updated(row)
        if pending != bool(row.get("笔记待聊")):
            values["笔记待聊"] = pending
        if values:
            db.put("情报库", row["编号"], **values)
    return len(selected)


def _shown_note(row):
    note = _reading_note(row)
    if note and _public(row) and _spacing(note["正文"]) in str(row.get("手机速读") or ""):
        return note
    return None


def coverage_report(db):
    """只统计实际阅读中的自动记录，结果不包含原文或私人内容。"""
    rows = [r for r in db.rows("情报库") if r.get("阅读中") is True and r.get("采集方式") == "自动"]
    pending = {"无正文": 0, "未通过校验": 0, "其他待译": 0}
    count = 0
    for row in rows:
        title, summary = content(row)
        card = str(row.get("手机速读") or "")
        if (_public(row) and digest.ready(title, summary) and
                _spacing(title) in card and _spacing(summary) in card):
            count += 1
        elif not str(row.get("摘要") or "").strip():
            pending["无正文"] += 1
        elif "校验未通过" in str(row.get("摘要状态") or ""):
            pending["未通过校验"] += 1
        else:
            pending["其他待译"] += 1
    return {"有效": count, "阅读中总数": len(rows), "待补原因": pending}


def summary_coverage(db):
    report = coverage_report(db)
    return report["有效"], report["阅读中总数"]


def _reusable_fields(row):
    if (row.get("采集方式") != "自动" or not _public(row)
            or any(row.get(k) for k in ("收件编号", "附件", "备注", "我的想法"))):
        return {}
    title, summary = content(row)
    if not digest.ready(title, summary):
        return {}
    if (row.get("摘要状态") == "机器摘录，待核实" and (note := _reading_note(row))
            and note.get("旧稿指纹") and str(row.get("中文摘要") or "").startswith("【背景】")
            and not digest.meaningful_news(row["中文摘要"])):
        # 仅订正原始链接、来源、旧稿指纹均相符的空稿，保留手改内容。
        return dict(中文标题=title, 中文摘要=summary, 摘要状态="本地编译，待核实")
    values = {}
    if not row.get("中文标题"):
        values["中文标题"] = title
    if not row.get("中文摘要"):
        values["中文摘要"] = summary
    # 补单个字段不能把未经确认的手写内容变成可公开的编译稿。
    if "中文标题" in values and "中文摘要" in values and (
            not row.get("摘要状态") or _reading_note(row) or row.get("摘要状态") == "待补中文摘要"):
        values["摘要状态"] = "本地编译，待核实"
    return values


def repair(db):
    """仅补当前阅读中的安全本地内容；不调用翻译服务。"""
    names = {s["id"]: s["name"] for s in intake.config()}
    updated = completed = 0
    for row in db.rows("情报库"):
        if (row.get("阅读中") is not True or row.get("采集方式") != "自动"
                or not _public(row) or any(row.get(k) for k in ("收件编号", "附件", "备注", "我的想法"))):
            continue
        values = _reusable_fields(row)
        if not digest.ready(*content(row)):
            continue
        display_row = {**row, **values}
        card = mobile_card(display_row, names)
        if card and not str(row.get("手机速读") or "").startswith(_card(display_row, names)):
            values["手机速读"] = card
        if values:
            db.put("情报库", row["编号"], **values)
            updated += 1
            completed += int("中文标题" in values or "中文摘要" in values)
    return {"更新": updated, "补齐中文": completed}



def apply_verified_notes(db, *, now=None):
    """从原文重建已校对消息的摘录。只处理空稿或已核对指纹的机器稿。"""
    from . import translation
    now = now or datetime.now(timezone.utc)
    catalog = {s["id"]: s for s in intake.config()}
    names = {k: v["name"] for k, v in catalog.items()}
    count = 0
    for row in db.rows("情报库"):
        stamp = _collected(row)
        if (not stamp or not timedelta(0) <= now - stamp <= timedelta(days=7)
                or row.get("采集方式") != "自动" or any(row.get(k) for k in translation.BLOCKED)
                or row.get("状态") in ("合并", "忽略") or not _public(row)):
            continue
        note = _reading_note(row)
        if (not note or not note.get("原文指纹") or not note.get("摘录句")
                or not comparison_ready(row, catalog=catalog)
                or (row.get("中文标题"), row.get("中文摘要")) == (note["标题"], note["正文"])):
            continue
        if (row.get("中文标题") or row.get("中文摘要") or row.get("事实摘录")) and not (
                row.get("摘要状态") == "机器摘录，待核实"
                and previous_copy(note, row.get("中文标题"), row.get("中文摘要"))):
            continue
        lines = list(digest.sentences(row.get("摘要") or ""))
        if not all(type(i) is int and 1 <= i <= len(lines) for i in note["摘录句"]):
            continue
        patch = dict(中文标题=note["标题"], 中文摘要=note["正文"], 摘要状态="本地编译，待核实",
                     事实摘录="\n".join(lines[i-1] for i in note["摘录句"]),
                     推荐理由=note["正文"].split("。", 1)[0] + "。")
        if now - stamp > timedelta(hours=24):
            previous = str(row.get("手机速读") or "")
            if previous and (not row.get("中文摘要") or _spacing(row["中文摘要"]) not in previous
                             or not previous.endswith((_card_time(row), row["原始链接"]))):
                continue
            patch["手机速读"] = mobile_card({**row, **patch}, names)
        db.put("情报库", row["编号"], **patch)
        count += 1
    return count


def refresh_translated_cards(db, before_rows, now=None):
    """为本轮补译的旧自动稿刷新未被手改的卡片，不改变采集时间或阅读状态。

    before_rows 是补译前按编号索引的完整记录快照；不输出记录或内容。
    """
    from . import translation
    now = now or datetime.now(timezone.utc)
    catalog = {s['id']: s for s in intake.config()}
    names = {sid: source['name'] for sid, source in catalog.items()}
    updated = 0
    for key, before in before_rows.items():
        current = db.get('情报库', key)
        if not current or not isinstance(before, dict):
            continue
        stamp = _collected(current)
        if (not stamp or not timedelta(hours=24) < now - stamp <= timedelta(days=7)
                or not translation.matches(before, before, catalog)
                or any(current.get(k) for k in translation.BLOCKED)
                or any(current.get(k) != before.get(k) for k in translation.FIELDS)
                or current.get('采集时间') != before.get('采集时间')
                or current.get('手机速读') != before.get('手机速读')
                or current.get('摘要状态') != '机器摘录，待核实'
                or not comparison_ready(current, catalog=catalog)):
            continue
        previous_card = str(before.get('手机速读') or '')
        if previous_card and previous_card != _card(before, names, catalog):
            continue
        card = _card(current, names, catalog)
        if card != previous_card:
            db.put('情报库', key, 手机速读=card)
            updated += 1
    return updated

def evening(db):
    # 只交给本地开工命令，避免工作流日志、模型请求、工作台复述私人想法。
    rows = [r for r in db.rows("情报库") if flagged(r)]
    rows.sort(
        key=lambda r: (bool(_note(r)), r.get("采集时间") or "", r.get("编号") or ""), reverse=True
    )
    if not rows:
        return []
    result = []
    # 重新从当前公开记录生成出处，避免旧展示字段在权限变化后泄露内容。
    all_public = [r for r in db.rows("情报库") if r.get("标题") and _public(r)
                  and r.get("状态") not in ("合并", "忽略") and r.get("筛选反馈") != "不相关"]
    names = {s["id"]: s["name"] for s in intake.config()}
    peers = {r["编号"]: _distinct_articles((v for v in group if v["编号"] != r["编号"]), r)
             for group in intel.clusters(all_public) for r in group}
    for r in rows:
        title, summary = content(r)
        item = {
            "情报编号": r["编号"],
            "标题": title or r.get("评测", ""),
        }
        if editor.PRIVATE.search(
            " ".join([_note(r), str(r.get("备注", "")), item["标题"]])
        ):
            item.update(标题="保密标记，请在飞书原记录查看")
        else:
            item.update(
                我的想法=_note(r),
                情报分类=r.get("情报分类", ""),
                同题来源=_parallel(peers.get(r["编号"], []), names),
                中文摘要=summary if digest.ready(title, summary) else "",
                事实摘录=r.get("事实摘录", ""),
                原始链接=r.get("原始链接", ""),
            )
            note = _shown_note(r)
            if note:
                item.update(标题=_spacing(note["标题"]), 中文摘要=_spacing(note["正文"]))
                if note.get("视频出处"):
                    item["补充出处"] = note["视频出处"]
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


def prior_notes(db, exclude=()):
    """只读回看旧版仅凭笔记进入待聊的记录。"""
    rows = [r for r in db.rows("情报库") if r.get("编号") not in exclude
            and not flagged(r) and note_updated(r) and r.get("筛选反馈") != "不相关"]
    rows.sort(key=lambda r: (r.get("采集时间") or "", r.get("编号") or ""), reverse=True)
    result = []
    for row in rows:
        title = str(row.get("中文标题") or row.get("标题") or "未命名情报")
        if editor.PRIVATE.search(" ".join((_note(row), str(row.get("备注") or ""), title))):
            result.append({"情报编号": row["编号"], "标题": "保密标记，请在飞书原记录查看"})
        else:
            result.append({"情报编号": row["编号"], "标题": title, "我的想法": _note(row)})
    return result


def saved_cases(db, keyword=""):
    """只读回看，允许无链接的人工案例，隐藏私人笔记与链接参数。"""
    from . import research

    archives = {}
    for record in research.listing():
        if record.get("情报编号"):
            archives.setdefault(record["情报编号"], []).append(record["研究编号"])
    result = []
    for row in db.rows("情报库"):
        if row.get("经典案例") is not True:
            continue
        text = " ".join(str(row.get(k) or "") for k in (
            *editor.PUBLIC_FIELDS, "中文标题", "中文摘要", "评测类型", "备注", "我的想法"))
        if editor.PRIVATE.search(text) or keyword.strip().casefold() not in text.casefold():
            continue
        link = (_public(row) or {}).get("原始链接", "")
        result.append(dict(情报编号=row["编号"], 标题=row.get("中文标题") or row.get("标题", ""),
                           评测=row.get("评测", ""), 评测类型=row.get("评测类型", ""),
                           采集时间=row.get("采集时间", ""), 原始链接=link,
                           研究编号=archives.get(row["编号"], [])))
    return sorted(result, key=lambda row: row["采集时间"] or "", reverse=True)

