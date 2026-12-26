"""主编工作台。按需读取资料，决策只在用户确认后记录。"""

from . import columns, reading, ranks, editor
from .intake import now, score_limit
from .store import uid

DECISIONS = {
    "制作模式",
    "平台",
    "栏目",
    "黄毛切入角度",
    "核心观点",
    "入选素材",
    "行文大纲",
    "下一步",
}
BUDGETS = {
    "快速": {
        "扫情报": 15,
        "选题": 5,
        "核实与截图": 8,
        "集中讨论并起草": 12,
        "制作图片": 15,
        "发布与镜像": 5,
    },
    "深度": {
        "梳理来源": 45,
        "讨论大纲与取材": 30,
        "写作": 90,
        "核稿与排版": 30,
        "标题封面与排期": 30,
        "拆出卡片": 15,
    },
}


def today(db, offset=0, *, with_columns=False):
    if offset < 0:
        raise ValueError("偏移量不能为负数")
    rows = db.rows("选题库")

    def axes(keys):
        labels = []
        for key in keys.split(","):
            item = db.get("情报库", key.strip()) or {}
            if not item.get("跑分编号"):
                continue
            agent = item.get("摘要", "").partition("。")[2].partition(" / ")[0].partition("。")[0]
            kind = ranks.route(item.get("信源编号"), agent)
            if kind and ranks.LABELS[kind] not in labels:
                labels.append(ranks.LABELS[kind])
        return {"读榜主线": labels} if labels else {}

    # 只展示决策字段，避免把研究全文和个人备注带到开场。
    def compact(t):
        private = editor.PRIVATE.search(" ".join(str(t.get(k, "")) for k in ("题目", "亮点", "视觉抓手", "黄毛切入角度", "栏目", "载体平台", "排期", "下一步")))
        if private:
            return {"编号": t["编号"], "状态": t.get("状态"), "题目": "保密内容，请在原记录查看"}
        return {
            k: t[k]
            for k in (
                "编号",
                "题目",
                "状态",
                "亮点",
                "视觉抓手",
                "推荐平台",
                "黄毛切入角度",
                "栏目",
                "载体平台",
                "排期",
                "下一步",
                "当前稿件",
            )
            if t.get(k)
        } | axes(t.get("情报编号", ""))

    pending = sorted(
        [t for t in rows if t.get("状态") == "待处理"],
        key=lambda t: (
            str(t.get("创建时间", ""))[:10],
            t.get("创建时间", ""),
        ),
        reverse=True,
    )
    notes = reading.evening(db)
    pinned = {n["情报编号"] for n in notes}

    def related(t):
        return any(key.strip() in pinned for key in t.get("情报编号", "").split(","))

    for n in notes:
        item = db.require("情报库", n["情报编号"])
        if n.get("标题") != "保密标记，请在飞书原记录查看":
            source = db.get("信源库", item.get("信源编号", "")) or {}
            n.update({
                "出处": source.get("名称") or item.get("信源编号") or "人工线索，待确认出处",
                "发布日期": item.get("发布时间", "")[:10] or "待确认",
                "采集日期": item.get("采集时间", "")[:10] or "待确认",
                "证据缺口": "原文、来源及独立证据待核实",
                "下一步": "先确定要回答的读者问题，再决定是否登记选题",
            })
        else:
            n["下一步"] = "在原记录中处理保密内容"
        if item.get("_blank") or not (item.get("采集方式") or item.get("信源编号")):
            n["下一步"] = "请先在飞书保存这条灵感，再确认选题"
        n.update(axes(n["情报编号"]))
        n["关联选题"] = [
            t["编号"]
            for t in rows
            if n["情报编号"] in [k.strip() for k in t.get("情报编号", "").split(",")]
        ]
    meetings = [t for t in rows if t.get("状态") == "选题会"]
    ongoing = [t for t in rows if t.get("状态") in ("已选", "写作中", "已核实")]
    result = {
        "数据来源": "飞书" if db.remote else "本地",
        "日期": now()[:10],
        "待处理数": len(pending),
        "晚上聊": notes[offset:offset + 5],
        "近期随手记": reading.recent_manual(db, pinned) if offset == 0 else [],
        "旧笔记回看": reading.prior_notes(db, pinned) if offset == 0 else [],
        "标记总数": len(notes),
        "其余标记数": max(0, len(notes) - offset - 5),
        "下一页": f"today --offset {offset + 5}" if len(notes) > offset + 5 else "",
        "候选": [compact(r) for r in pending if not related(r) and not any(
            (db.get("情报库", key.strip()) or {}).get("筛选反馈") == "不相关"
            for key in r.get("情报编号", "").split(",") if key.strip()
        )][
            : max(0, 5 - len(notes)) if offset == 0 else 0
        ],
        "选题会": [compact(r) for r in meetings],
        "选题会总数": len(meetings),
        "继续创作": [compact(r) for r in ongoing[-5:]],
        "进行中总数": len(ongoing),
        "可发存稿数": sum(t.get("可发存稿") is True for t in rows),
    }
    if with_columns:
        try:
            result["启用栏目"] = columns.active_versions(db)
        except (ValueError, KeyError, RuntimeError, OSError):
            # 栏目配置异常不应阻断读报；建稿时仍须单独重新校验。
            pass
    if not db.remote or not notes:
        intel_rows = db.rows("情报库")
        dates = [str(r.get("采集时间") or "")[:10] for r in intel_rows
                 if r.get("采集方式") in ("自动", "自动+人工") and r.get("采集时间")]
        result["数据诊断"] = {
            "白天读报数": sum(r.get("阅读中") is True for r in intel_rows),
            "最近自动采集日期": max(dates, default="暂无"),
            "有待处理未编号手工行": any(
                r.get("_blank") and not (r.get("采集方式") or r.get("信源编号"))
                and r.get("状态") not in ("合并", "已处理", "忽略")
                for r in intel_rows
            ),
        }
    return result


def account_for(platform, column=None):
    if platform == "公众号" and column:
        entry = columns._enabled(None, platform).get(column)
        if entry and entry.brand == "黄毛 Benchmark":
            return "mirror"
    return {"小红书": "xhs", "公众号": "wx"}[platform]


def plan(db, topic, mode, platform, column, account=None):
    from .work import brief

    if mode not in BUDGETS or platform not in ("小红书", "公众号"):
        raise ValueError("请选快速或深度，平台为小红书或公众号")
    account = account or account_for(platform, column)
    if not db.require("账号库", account).get("启用"):
        raise ValueError("账号未启用")
    t = db.require("选题库", topic)
    config = columns.load(db, column, platform, account)
    source = brief(db, topic, platform)
    if t.get("关联母稿"):
        mother = db.require("作品库", t["关联母稿"])
        mother_topic = db.require("选题库", mother["选题编号"])
        from .work import document_url

        url = document_url(mother, mother_topic)
        source["母稿"] = {
            k: mother.get(k, "") for k in ("编号", "标题", "文档链接", "出处")
        }
        source["母稿"]["文档链接"] = url
        if not url:
            source["母稿"]["正文"] = mother.get("正文", "")
    return {
        **source,
        "分钟": BUDGETS[mode],
        "制作模式": mode,
        "配置": config,
        "讨论": "集中确认观点、素材、叙事顺序，再出稿"
        if mode == "快速"
        else "先核实正反证据与观点，再讨论素材取舍和行文脉络，确认后动笔",
        "核查重点": [
            "判断是否超出测试条件",
            "核实每个数字与原始出处",
            "说明无法推导的结论",
        ],
    }


def decide(db, topic, values):
    t = db.require("选题库", topic)
    if t.get("状态") not in ("已选", "写作中"):
        raise ValueError("请先选定此题；已发布作品请另建衍生稿")
    if (
        not isinstance(values, dict)
        or set(values) != DECISIONS
        or not all(isinstance(v, str) and v.strip() for v in values.values())
    ):
        raise ValueError("请完整记录已确认的 " + "、".join(sorted(DECISIONS)))
    platform = values["平台"]
    if values["制作模式"] not in BUDGETS or platform not in ("小红书", "公众号"):
        raise ValueError("请核对平台和制作模式")
    config = columns.load(db, values["栏目"], platform, account_for(platform, values["栏目"]))
    if (
        t.get("当前稿件")
        and db.get("作品库", t["当前稿件"])
        and db.require("作品库", t["当前稿件"]).get("状态") in ("已核实", "已定稿")
    ):
        raise ValueError("已审核版本请保留，修订或跨平台改编使用 derive")
    db.put(
        "选题库",
        topic,
        **values,
        状态="写作中",
        栏目版本=config["版本"],
        栏目指纹=uid("C", config["规范"]),
    )
    return topic


def derive(db, mother, title):
    w = db.require("作品库", mother)
    t = db.require("选题库", w["选题编号"])
    title = title.strip()
    if not title:
        raise ValueError("请输入衍生题目")
    key = uid("T", "衍生", mother, title)
    if not db.get("选题库", key):
        fields = {
            k: t[k] for k in ("评测", "情报编号", "H", "K", "R", "总分") if k in t
        }
        db.put(
            "选题库",
            key,
            **fields,
            题目=title,
            关联母稿=mother,
            状态="待处理",
            创建时间=now(),
            已核实=False,
            可发存稿=False,
            下一步="复查母稿来源，重新确定角度和选材",
            理由="沿用母稿线索，需独立核实",
        )
    return key


def refresh(db):
    """只维护列表投影。云稿的实时版本在用户要求核稿或导出时再读取。"""
    works = {w["编号"]: w for w in db.rows("作品库")}
    reserved = {
        p.get("作品编号")
        for p in db.rows("发布记录")
        if p.get("状态") in ("待发布", "已发布")
    }
    for t in db.rows("选题库"):
        key = t.get("当前稿件")
        w = works.get(key)
        if not w:
            continue
        ready = bool(
            t.get("常青")
            and t.get("已核实")
            and t.get("状态") in ("写作中", "已核实")
            and (w.get("状态") == "已核实" or (w.get("状态") == "已定稿" and w.get("审核指纹")))
            and key not in reserved
        )
        if ready != bool(t.get("可发存稿")):
            db.put("选题库", t["编号"], 可发存稿=ready)


def upgrade(db):
    columns.seed(db)
    for score in db.rows("跑分档案"):
        if score.get("不可推导边界"):
            continue
        boundary = score_limit(score.get("信源编号"))
        if boundary:
            db.put("跑分档案", score["编号"], 不可推导边界=boundary)
    works = {}
    for w in db.rows("作品库"):
        tid = w.get("选题编号")
        if tid not in works or w.get("创建时间", "") > works[tid].get("创建时间", ""):
            works[tid] = w
    for t in db.rows("选题库"):
        key = t["编号"]
        if t.get("状态") == "已核实":
            db.put("选题库", key, 状态="写作中")
        if (
            t.get("状态") == "待处理"
            and t.get("栏目")
            and not t.get("建议栏目")
            and not t.get("制作模式")
        ):
            db.put("选题库", key, 建议栏目=t["栏目"])
        if not t.get("当前稿件") and key in works:
            w = works[key]
            db.put(
                "选题库",
                key,
                当前稿件=w["编号"],
                平台=w.get("平台"),
                云稿链接=t.get("云稿链接") or w.get("文档链接"),
                常青=t.get("常青", w.get("常青")),
            )
    refresh(db)
