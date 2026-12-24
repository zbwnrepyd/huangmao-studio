"""补建编辑视图，并通过飞书接口回读核对。"""

import json
import re
from collections import Counter
from urllib.parse import quote

from .feishu import FeishuError
from .intel import KINDS

# OpenAPI 未公开视图分组配置。栏目看板以表格视图创建，可在飞书中手动分组。
_TYPE = "grid"
_SPECS = {
    "选题库": {
        "今日待处理": (
            "状态",
            1,
            "待处理",
            "总分 H K R 理由 创建时间 已核实 关联母稿 制作模式 当前稿件 云稿链接 常青 可发存稿 核心观点 入选素材 行文大纲 栏目版本 栏目指纹 建议栏目",
        ),
        "栏目看板": (
            None,
            None,
            None,
            "总分 H K R 理由 情报编号 创建时间 可发存稿 核心观点 入选素材 行文大纲 栏目版本 栏目指纹 建议栏目",
        ),
        "存稿库": (
            "可发存稿",
            7,
            True,
            "总分 H K R 理由 情报编号 创建时间 关联母稿 核心观点 入选素材 行文大纲 栏目版本 栏目指纹 建议栏目",
        ),
    },
    "知识库": {
        "栏目管理": ("分类", 1, "栏目", "关联编号"),
    },
    "情报库": {
        "白天读报": (
            "阅读中",
            7,
            True,
            "标题 采集时间 摘要 类型 评测 备注 信源编号 采集方式 收件编号 跑分编号 状态 信源角色 独立性 事件编号 关联事件 证据角色 筛选反馈 中文摘要 事实摘录 摘要状态 阅读中 已聊指纹 中文标题",
        ),
    },
}
_OLD_READING = _SPECS["情报库"]["白天读报"]
_COMPACT = _OLD_READING[3] + " 引用链接 笔记待聊 学习内容 接着看"
_SPECS["情报库"]["白天读报"] = (*_OLD_READING[:3], " ".join(x for x in _COMPACT.split() if x != "筛选反馈"))
for kind in KINDS:
    _SPECS["情报库"][kind] = ("情报分类", 1, kind, _COMPACT.replace("标题 ", "", 1))
_SPECS["情报库"]["晚上聊"] = ("晚上聊", 7, True, _COMPACT.replace("标题 ", "", 1))
_SPECS["情报库"]["接着看"] = ("接着看", 7, True, _COMPACT.replace(" 学习内容 接着看", "") + " 备注 附件 原文摘要")
_SPECS["情报库"]["全部情报"] = (None, None, None, "已聊指纹 阅读中 笔记待聊 学习内容 接着看")
_RESPONSE_ERRORS = (KeyError, TypeError, ValueError, AttributeError)


class _FieldError(ValueError):
    """固定字段诊断，可以直接出现在报告中。"""


def _properties(fields, field_name, field_type, value, hidden):
    hidden_ids = [
        fields[name]["field_id"]
        for name in hidden.split()
        if name in fields and not fields[name].get("is_primary")
    ]
    prop = {"hidden_fields": hidden_ids}
    if field_name is not None:
        field = fields.get(field_name)
        if not field or not field.get("field_id"):
            raise _FieldError(f"缺少筛选字段「{field_name}」，请先补齐表结构")
        if field.get("type") != field_type:
            raise _FieldError(f"筛选字段「{field_name}」类型不符，请在飞书核对")
        prop["filter_info"] = {
            "conjunction": "and",
            "conditions": [
                {
                    "field_id": field["field_id"],
                    "operator": "is",
                    "value": json.dumps([value], ensure_ascii=False),
                }
            ],
        }
    return prop



def _evening_properties(fields, desired):
    field = fields.get("筛选反馈")
    if not field or field.get("type") != 1 or not field.get("field_id"):
        raise _FieldError("缺少筛选字段「筛选反馈」或类型不符")
    desired["filter_info"]["conditions"].append({
        "field_id": field["field_id"], "operator": "isNot",
        "value": json.dumps(["不相关"], ensure_ascii=False),
    })
    return desired


def _legacy_evening(fields, desired):
    old = {**desired, "filter_info": {"conjunction": "or", "conditions": [
        _properties(fields, "晚上聊", 7, True, "")["filter_info"]["conditions"][0],
        _properties(fields, "笔记待聊", 7, True, "")["filter_info"]["conditions"][0],
    ]}}
    return old

def _matches(view, name, desired):
    if view.get("view_name") != name or view.get("view_type") != _TYPE:
        return False
    prop = view.get("property") or {}
    if set(prop.get("hidden_fields") or []) != set(desired["hidden_fields"]):
        return False

    actual = prop.get("filter_info") or {}
    target = desired.get("filter_info") or {}
    if actual.get("condition_omitted"):
        return False
    actual_conditions = actual.get("conditions") or []
    target_conditions = target.get("conditions") or []
    if len(actual_conditions) != len(target_conditions):
        return False
    if not target_conditions:
        return True
    return actual.get("conjunction", "and") == target["conjunction"] and all(
        read.get("field_id") == wanted["field_id"]
        and read.get("operator") == wanted["operator"]
        and json.loads(read["value"]) == json.loads(wanted["value"])
        for read, wanted in zip(actual_conditions, target_conditions)
    )



def _strict_matches(view, name, desired):
    """Only accept explicit, complete filter and hidden-column state."""
    prop = view.get("property")
    if not isinstance(prop, dict) or not isinstance(prop.get("hidden_fields"), list):
        return False
    if any(value not in (None, [], {}) for key, value in prop.items()
           if key not in {"hidden_fields", "filter_info"}):
        return False
    info = prop.get("filter_info")
    if not isinstance(info, dict) or not isinstance(info.get("conditions"), list):
        return False
    if any(value not in (None, [], {}, False) for key, value in info.items()
           if key not in {"conditions", "conjunction"}):
        return False
    try:
        return _matches(view, name, desired)
    except _RESPONSE_ERRORS:
        return False

def _api_error(exc):
    # FeishuError 可能含请求路径、业务标识或日志 ID。仅保留白名单状态格式。
    message = str(exc)
    status = re.search(r" HTTP ([1-5][0-9]{2})\b", message)
    code = re.search(r"业务码 (-?[0-9]{1,10})(?![0-9])", message)
    suffix = []
    if status:
        suffix.append("HTTP " + status[1])
    if code:
        suffix.append("业务码 " + code[1])
    return "飞书请求失败" + ("（" + "，".join(suffix) + "）" if suffix else "")


def _compact_specs(legacy=False):
    from .layout import FIELDS

    specs = {k: v.copy() for k, v in _SPECS.items()}
    specs["情报库"].pop("接着看", None)

    def grid(table, title, show, field=None, value=None):
        hidden = " ".join(
            k for k in FIELDS[table] if k not in show.split() and k != "编号"
        )
        specs.setdefault(table, {})[title] = (
            field,
            FIELDS[table][field] if field else None,
            value,
            hidden,
        )

    for title, spec in specs["情报库"].items():
        if title != "全部情报":
            specs["情报库"][title] = (*spec[:3], spec[3] + " 附件 原文摘要")
    grid(
        "情报库",
        "我的投稿",
        "标题 原始链接 备注 附件 评测 状态 晚上聊 我的想法",
        "采集方式",
        "人工",
    )
    grid(
        "选题库",
        "今日待处理",
        "题目 评测 黄毛切入角度 亮点 视觉抓手 推荐平台 状态 下一步",
        "状态",
        "待处理",
    )
    grid(
        "选题库",
        "栏目看板",
        "题目 栏目 状态 平台 制作模式 下一步 云稿链接",
        "记录类型",
        "选题",
    )
    grid(
        "选题库", "存稿库", "题目 栏目 平台 云稿链接 下一步 当前稿件", "可发存稿", True
    )
    grid(
        "选题库",
        "继续创作",
        "题目 栏目 制作模式 黄毛切入角度 核心观点 入选素材 行文大纲 下一步 云稿链接 已核实",
        "状态",
        "写作中",
    )
    grid(
        "选题库",
        "稿件历史",
        "标题 选题编号 创建时间 平台 状态 文档链接",
        "记录类型",
        "稿件",
    )
    grid(
        "发布记录",
        "待发布",
        "稿件标题 账号 平台 计划时间 状态 作品编号",
        "状态",
        "待发布",
    )
    for period in ("24小时", "7天"):
        grid(
            "发布记录",
            period + "回填",
            "稿件标题 账号 实际时间 链接 "
            + " ".join(k for k in FIELDS["发布记录"] if k.startswith(period)),
            "状态",
            "已发布",
        )
    grid("发布记录", "复盘报告", "日期 观察期 报告 下周调整", "记录类型", "复盘")
    grid("跑分档案", "查跑分", "评测 模型 得分 单位 日期 条件 不可推导边界 原始链接")
    grid("公司生死簿", "查公司", "公司 赛道 融资 日期 事件 来源 关联跑分")
    grid("工作台", "预算用量", "日期 今日安排", "编号", "flash-budget-v1")
    grid("信源库", "信源管理", "名称 信源分类 主要价值 启用 间隔小时 运行结果 最近检查 最近成功")
    if legacy:
        spec = specs["情报库"]["我的投稿"]
        specs["情报库"]["我的投稿"] = (*spec[:3], " ".join(x for x in spec[3].split() if x not in {"研究对象", "内容性质", "阅读链接"}))
    if not legacy:
        for name in (*KINDS, "我的投稿"):
            specs["情报库"].pop(name, None)
        spec = specs["情报库"]["白天读报"]
        shown = {"采集时间", "发布时间", "手机速读", "我的想法", "晚上聊", "筛选反馈", "研究对象", "内容性质"}
        specs["情报库"]["白天读报"] = (*spec[:3], " ".join(x for x in spec[3].split() if x not in shown) + " 情报分类")
    return specs


def _active_specs():
    specs = {table: items.copy() for table, items in _SPECS.items()}
    specs["情报库"].pop("接着看", None)
    # 两个入口使用完全相同的晚间视图定义。
    specs["情报库"]["晚上聊"] = _compact_specs()["情报库"]["晚上聊"]
    for name in KINDS:
        specs["情报库"].pop(name, None)
    spec = specs["情报库"]["白天读报"]
    shown = {"采集时间", "发布时间", "手机速读", "我的想法", "晚上聊", "筛选反馈", "研究对象", "内容性质"}
    specs["情报库"]["白天读报"] = (*spec[:3], " ".join(x for x in spec[3].split() if x not in shown) + " 情报分类")
    return specs


def _mobile_properties(fields, spec):
    """只在阅读链接可用时隐藏原始链接。"""
    field, kind, value, hidden = spec
    hidden = set(hidden.split()) | {"采集时间", "发布时间"}
    if fields.get("阅读链接", {}).get("type") == 15:
        hidden.add("原始链接")
        hidden.discard("阅读链接")
    return _properties(fields, field, kind, value, " ".join(hidden))


def _reading_defaults(fields):
    """接受旧默认及新增阅读链接后平台可能产生的两种列状态。"""
    specs = (_compact_specs(legacy=True)["情报库"]["白天读报"],
             _compact_specs()["情报库"]["白天读报"], _OLD_READING)
    link = fields.get("阅读链接", {}).get("field_id")
    for spec in specs:
        prop = _properties(fields, *spec)
        yield prop
        if link and link not in prop["hidden_fields"]:
            yield {**prop, "hidden_fields": [*prop["hidden_fields"], link]}


def daily_specs():
    """五个工作入口。旧视图与用户自定义列保留，维护视图可另行查询。"""
    from .layout import FIELDS

    def spec(table, field, value, show):
        hidden = " ".join(k for k in FIELDS[table] if k not in show.split() and k != "编号")
        return field, FIELDS[table][field], value, hidden

    return {
        "情报库": {
            "今日读报": spec("情报库", "阅读中", True, "手机速读 晚上聊 经典案例 我的想法 筛选反馈 阅读链接 同题来源 评测类型"),
            "今晚聊": spec("情报库", "晚上聊", True, "手机速读 标题 晚上聊 我的想法 备注 阅读链接"),
        },
        "选题库": {"写作看板": spec("选题库", "记录类型", "选题",
                                "题目 写作阶段 发布进度 栏目 平台 下一步 云稿链接")},
        "发布记录": {
            "待填数据": spec("发布记录", "待填数据", True, "稿件标题 账号 实际时间 链接 回填提示 " +
                          " ".join(k for k in FIELDS["发布记录"] if k.startswith(("24小时", "7天")))),
            "已发复盘": spec("发布记录", "状态", "已发布",
                         "稿件标题 账号 实际时间 链接 24小时阅读 24小时收藏 24小时分享 24小时涨粉 7天阅读 7天收藏 7天分享 7天涨粉"),
        },
    }


def setup(api, compact=False, *, specs_override=None, names=None) -> dict:
    """创建缺少的视图，仅迁移完全匹配旧默认值的视图，返回可写入 Actions 日志的结果。"""
    totals = Counter(created=0, verified=0, conflicts=0, failed=0)
    details = []

    def report(table, name, status, message):
        totals[status] += 1
        details.append(
            {"table": table, "view": name, "status": status, "message": message}
        )

    from .layout import NAMES

    groups = specs_override if specs_override is not None else (_compact_specs() if compact else _active_specs())
    if compact and specs_override is None:
        groups.pop("知识库", None)
    for table, specs in groups.items():
        try:
            path = api._table_path((names or NAMES)[table] if compact else table)
            fields = api._fields(path)
            views_path = path + "/views"
            existing = list(api._pages(views_path))
        except FeishuError as exc:
            for name in specs:
                report(
                    table,
                    name,
                    "failed",
                    "读取表结构或视图列表失败，" + _api_error(exc),
                )
            continue
        except _RESPONSE_ERRORS:
            for name in specs:
                report(table, name, "failed", "读取表结构或视图列表时响应格式异常")
            continue

        for name, spec in specs.items():
            phase = "检查字段与同名视图"
            try:
                same_name = [item for item in existing if item["view_name"] == name]
                if len(same_name) > 1:
                    report(table, name, "conflicts", "发现多个同名视图，请在飞书核对")
                    continue
                desired = (_mobile_properties(fields, spec) if table == "情报库" and name == "白天读报"
                           else _properties(fields, *spec))
                if compact and table == "信源库" and name == "信源管理":
                    shown = {"名称", "信源分类", "主要价值", "启用", "间隔小时", "运行结果", "最近检查", "最近成功"}
                    desired["hidden_fields"] = [f["field_id"] for n, f in fields.items() if n not in shown and not f.get("is_primary")]
                if name in ("晚上聊", "今晚聊"):
                    desired = _evening_properties(fields, desired)
                if same_name:
                    view = same_name[0]
                else:
                    phase = "创建视图"
                    view = api._call(
                        "POST", views_path, {"view_name": name, "view_type": _TYPE}
                    )["view"]
                    totals["created"] += 1

                phase = "读取视图标识"
                view_id = view["view_id"]
                if not isinstance(view_id, str) or not view_id:
                    raise ValueError("视图标识格式异常")
                view_path = views_path + "/" + quote(view_id, safe="")
                if not same_name:
                    phase = "配置新视图"
                    api._call("PATCH", view_path, {"property": desired})
                phase = "回读校验"
                read_back = api._call("GET", view_path)["view"]
                if compact and not specs_override and same_name and table == "情报库" and "原文摘要" in fields and "原文摘要" in spec[3]:
                    old = {**desired, "hidden_fields": [
                        f for f in desired["hidden_fields"] if f != fields["原文摘要"]["field_id"]
                    ]}
                    if _strict_matches(read_back, name, old):
                        api._call("PATCH", view_path, {"property": desired})
                        read_back = api._call("GET", view_path)["view"]
                if same_name and table == "情报库" and name == "白天读报":
                    if not _matches(read_back, name, desired) and any(_strict_matches(read_back, name, old) for old in _reading_defaults(fields)):
                        api._call("PATCH", view_path, {"property": desired})
                        read_back = api._call("GET", view_path)["view"]
                if same_name and table == "选题库" and "总分" in fields and not specs_override:
                    previous = _properties(
                        fields, *spec[:3], spec[3].removeprefix("总分 ")
                    )
                    if desired != previous and _strict_matches(read_back, name, previous):
                        phase = "隐藏旧版总分"
                        api._call("PATCH", view_path, {"property": desired})
                        read_back = api._call("GET", view_path)["view"]
                old_spec = _SPECS.get(table, {}).get(name)
                if (
                    compact
                    and same_name
                    and old_spec
                    and not _matches(read_back, name, desired)
                ):
                    previous = _properties(fields, *old_spec)
                    if name in ("晚上聊", "今晚聊"):
                        previous = _evening_properties(fields, previous)
                    if _strict_matches(read_back, name, previous):
                        phase = "精简默认视图"
                        api._call("PATCH", view_path, {"property": desired})
                        read_back = api._call("GET", view_path)["view"]
                if not _matches(read_back, name, desired):
                    if same_name:
                        report(
                            table, name, "conflicts", "同名视图设置有差异，请在飞书核对"
                        )
                    else:
                        report(
                            table, name, "failed", "新视图回读设置有差异，请在飞书核对"
                        )
                    continue
                message = "回读通过"
                if name == "栏目看板":
                    message += "，可在飞书工具栏按「栏目」分组"
                report(table, name, "verified", message)
            except _FieldError as exc:
                report(table, name, "failed", str(exc))
            except FeishuError as exc:
                report(table, name, "failed", phase + "失败，" + _api_error(exc))
            except _RESPONSE_ERRORS:
                report(table, name, "failed", phase + "时响应格式异常")

    return {**totals, "details": details}


def rollout(api, apply=False, *, reader_only=False, mobile_only=False, evening_only=False):
    """仅核验或补建上线所需视图；保留所有已有自定义设置。"""
    from .layout import FIELDS, NAMES

    compact = _compact_specs()
    targets = {
        "情报库": ("白天读报", "晚上聊", "全部情报"),
        "选题库": ("继续创作", "稿件历史"),
        "信源库": ("信源管理",),
    }
    if evening_only:
        targets = {"情报库": ("晚上聊",)}
    elif mobile_only:
        targets = {"情报库": ("白天读报",)}
    elif reader_only:
        targets = {"情报库": targets["情报库"]}
    show_sources = "名称 启用 间隔小时 运行结果 最近检查 最近成功".split()
    totals = Counter(verified=0, missing=0, conflicts=0, failed=0, created=0, updated=0)
    statuses = {}
    for table, names in targets.items():
        try:
            path = api._table_path(NAMES[table])
            fields = api._fields(path)
            existing = list(api._pages(path + "/views"))
            for name in names:
                statuses[name] = "失败"
                try:
                    same = [v for v in existing if v["view_name"] == name]
                    if len(same) > 1:
                        totals["conflicts"] += 1
                        statuses[name] = "重名冲突"
                        continue
                    if table == "信源库" and any(x not in fields for x in show_sources):
                        totals["failed"] += 1
                        continue
                    if name == "白天读报" and "筛选反馈" not in fields:
                        totals["failed"] += 1
                        continue
                    desired = (_mobile_properties(fields, compact[table][name]) if name == "白天读报"
                               else _properties(fields, *compact[table][name]))
                    if table == "信源库":
                        desired["hidden_fields"] = [f["field_id"] for n, f in fields.items() if n not in (*show_sources, "信源分类", "主要价值") and not f.get("is_primary")]
                    if name in ("晚上聊", "今晚聊"):
                        desired = _evening_properties(fields, desired)
                    if not same:
                        if not apply or mobile_only:
                            totals["missing"] += 1
                            statuses[name] = "缺失"
                            continue
                        view = api._call("POST", path + "/views", {"view_name": name, "view_type": _TYPE})["view"]
                        view_path = path + "/views/" + quote(view["view_id"], safe="")
                        api._call("PATCH", view_path, {"property": desired})
                        totals["created"] += 1
                    else:
                        view_path = path + "/views/" + quote(same[0]["view_id"], safe="")
                    read = api._call("GET", view_path)["view"]
                    if same and name == "白天读报":
                        if apply and not _matches(read, name, desired) and any(_strict_matches(read, name, old) for old in _reading_defaults(fields)):
                            api._call("PATCH", view_path, {"property": desired})
                            totals["updated"] += 1
                            read = api._call("GET", view_path)["view"]
                    legacy = _legacy_evening(fields, desired) if name == "晚上聊" else None
                    old_hidden = {fields[n]["field_id"] for n in ("学习内容", "接着看") if n in fields}
                    legacy_without_new = ({**legacy, "hidden_fields": [x for x in legacy["hidden_fields"] if x not in old_hidden]}
                                          if legacy else None)
                    if same and name == "晚上聊" and apply and any(
                        _strict_matches(read, name, candidate) for candidate in (legacy, legacy_without_new)
                    ):
                        api._call("PATCH", view_path, {"property": desired})
                        totals["updated"] += 1
                        read = api._call("GET", view_path)["view"]
                    if _matches(read, name, desired):
                        totals["verified"] += 1
                        statuses[name] = "回读通过"
                    else:
                        totals["conflicts" if same else "failed"] += 1
                        statuses[name] = "设置有差异"
                except (FeishuError, *_RESPONSE_ERRORS):
                    totals["failed"] += 1
        except (FeishuError, *_RESPONSE_ERRORS):
            totals["failed"] += len(names)
            statuses.update({name: "读取失败" for name in names})
    return {**totals, "各视图": statuses}


def simplify(api, apply=False):
    """只处理未改动的旧情报视图；不读取或修改记录。"""
    from .layout import NAMES

    names = (*KINDS, "我的投稿")
    result = {"可删除": 0, "已删除": 0, "缺失": 0, "保留": 0, "失败": 0,
              "入口齐全": False, "各视图": {}}
    statuses = result["各视图"]
    try:
        path = api._table_path(NAMES["情报库"])
        fields = api._fields(path)
        views_path = path + "/views"
        existing = list(api._pages(views_path))
        legacy = _compact_specs(legacy=True)["情报库"]
    except (FeishuError, *_RESPONSE_ERRORS):
        result["失败"] = len(names)
        statuses.update({name: "读取失败" for name in names})
        return result

    def entrances(items):
        for name, kind in (("白天读报", "grid"), ("晚上聊", "grid"),
                           ("随手记", "form"), ("全部情报", "grid")):
            found = [v for v in items if v.get("view_name") == name]
            if len(found) != 1 or found[0].get("view_type") != kind or not found[0].get("view_id"):
                return False
        return True

    result["入口齐全"] = entrances(existing)
    for name in names:
        try:
            same = [v for v in existing if v.get("view_name") == name]
            if not same:
                result["缺失"] += 1
                statuses[name] = "缺失"
                continue
            if len(same) != 1:
                result["保留"] += 1
                statuses[name] = "重名，保留"
                continue
            candidate = same[0]
            # 第一项可能是默认入口；不依赖服务端是否公开默认标记。
            if (candidate is existing[0] or candidate.get("is_default") is True
                    or candidate.get("view_type") != "grid" or not candidate.get("view_id")):
                result["保留"] += 1
                statuses[name] = "默认或类型不确定，保留"
                continue
            spec = legacy[name]
            desired = _properties(fields, *spec)
            view_path = views_path + "/" + quote(candidate["view_id"], safe="")
            read = api._call("GET", view_path)["view"]
            if read.get("view_id") != candidate["view_id"] or read.get("is_default") is True or not _strict_matches(read, name, desired):
                result["保留"] += 1
                statuses[name] = "设置有差异，保留"
                continue
            if not result["入口齐全"]:
                result["保留"] += 1
                statuses[name] = "保留入口不完整"
                continue
            if not apply:
                result["可删除"] += 1
                statuses[name] = "符合旧默认"
                continue
            fresh = list(api._pages(views_path))
            matches = [v for v in fresh if v.get("view_name") == name]
            if (not entrances(fresh) or len(matches) != 1 or matches[0].get("view_id") != candidate["view_id"]
                    or matches[0] is fresh[0] or matches[0].get("view_type") != "grid"
                    or matches[0].get("is_default") is True):
                result["保留"] += 1
                statuses[name] = "复核变化，保留"
                continue
            read = api._call("GET", view_path)["view"]
            if read.get("view_id") != candidate["view_id"] or read.get("is_default") is True or not _strict_matches(read, name, desired):
                result["保留"] += 1
                statuses[name] = "复核变化，保留"
                continue
            api._call("DELETE", view_path)
            result["已删除"] += 1
            statuses[name] = "已删除"
        except (FeishuError, *_RESPONSE_ERRORS):
            result["失败"] += 1
            statuses[name] = "检查或删除失败"
    return result


def learning_view(api, apply=False):
    """独立上线接着看；只建缺失视图，不覆盖已有视图。"""
    from .layout import NAMES
    path = api._table_path(NAMES["情报库"])
    fields = api._fields(path)
    if fields.get("学习内容", {}).get("type") != 1:
        raise ValueError("缺少学习内容文本字段")
    desired = _properties(fields, *_SPECS["情报库"]["接着看"])
    same = [v for v in api._pages(path + "/views") if v.get("view_name") == "接着看"]
    if len(same) > 1:
        return {"状态": "同名冲突"}
    if not same:
        if not apply:
            return {"状态": "缺失，待授权创建"}
        view = api._call("POST", path + "/views", {"view_name": "接着看", "view_type": _TYPE})["view"]
        view_path = path + "/views/" + quote(view["view_id"], safe="")
        api._call("PATCH", view_path, {"property": desired})
    else:
        view_path = path + "/views/" + quote(same[0]["view_id"], safe="")
    read = api._call("GET", view_path)["view"]
    return {"状态": "回读通过" if _matches(read, "接着看", desired) else "设置有差异，保留"}
