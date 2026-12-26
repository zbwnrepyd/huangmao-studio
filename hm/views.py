"""工作室视图的统一定义和安全创建。"""
import json
import re
from collections import Counter
from urllib.parse import quote
from .feishu import FeishuError

_TYPE = "grid"
_RESPONSE_ERRORS = (KeyError, TypeError, ValueError, AttributeError)

class _FieldError(ValueError):
    pass

def _properties(fields, field_name, field_type, value, hidden):
    result = {"hidden_fields": [fields[n]["field_id"] for n in hidden.split()
              if n in fields and not fields[n].get("is_primary")]}
    if field_name is not None:
        f = fields.get(field_name)
        if not f or not f.get("field_id") or f.get("type") != field_type:
            raise _FieldError(f"筛选字段「{field_name}」缺失或类型不符")
        result["filter_info"] = {"conjunction": "and", "conditions": [{
            "field_id": f["field_id"], "operator": "is", "value": json.dumps([value], ensure_ascii=False)}]}
    return result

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


def daily_specs():
    """所有受维护的工作视图；每次调用时读取当前启用栏目。"""
    from .layout import FIELDS
    from .columns import _catalog
    def spec(table, field, value, show):
        hidden = " ".join(k for k in FIELDS[table] if k not in show.split() and k != "编号")
        return field, FIELDS[table][field] if field else None, value, hidden
    groups = {
        "情报库": {
            "今日读报": spec("情报库", "阅读中", True, "手机速读 晚上聊 经典案例 我的想法 筛选反馈 阅读链接 同题来源 评测类型"),
            "今晚聊": spec("情报库", "晚上聊", True, "手机速读 标题 晚上聊 我的想法 备注 阅读链接 学习内容"),
            "全部情报": spec("情报库", None, None, "标题 手机速读 原始链接 阅读链接 晚上聊 我的想法 筛选反馈 备注 学习内容"),
        },
        "选题库": {
            "今日待处理": spec("选题库", "状态", "待处理", "题目 评测 情报编号 黄毛切入角度 亮点 视觉抓手 推荐平台 状态 下一步"),
            "选题素材": spec("选题库", "记录类型", "素材", "题目 标题 takeaways 栏目归属 低粉爆文拆解 情报编号 情绪钩子 爆点 行文范式 匹配理由 H K R 理由 原始链接 素材编号 素材类型 选题编号 状态"),
            "选题会": spec("选题库", "记录类型", "选题", "题目 栏目 载体平台 排期 单一主线 行文大纲 素材编号 下一步 状态"),
        },
        "发布记录": {
            "待发布": spec("发布记录", "状态", "待发布", "稿件标题 账号 平台 计划时间 状态 作品编号"),
            "待填数据": spec("发布记录", "待填数据", True, "稿件标题 账号 实际时间 链接 回填提示 " + " ".join(k for k in FIELDS["发布记录"] if k.startswith(("24小时", "7天")))),
            "已发复盘": spec("发布记录", "状态", "已发布", "稿件标题 账号 实际时间 链接 " + " ".join(k for k in FIELDS["发布记录"] if k.startswith(("24小时", "7天")))),
            "复盘报告": spec("发布记录", "记录类型", "复盘", "日期 观察期 报告 下周调整"),
        },
        "跑分档案": {"查跑分": spec("跑分档案", None, None, "评测 模型 得分 单位 日期 条件 不可推导边界 原始链接")},
        "工作台": {"预算用量": spec("工作台", "编号", "flash-budget-v1", "日期 今日安排")},
        "信源库": {"信源管理": spec("信源库", None, None, "名称 信源简介 信源分类 主要价值 启用 间隔小时 运行结果 最近检查 最近成功")},
        "知识库": {"栏目管理": spec("知识库", "分类", "栏目", "标题 品牌 载体平台 写作技能 版本 启用 内容 链接")},
    }
    for period in ("24小时", "7天"):
        groups["发布记录"][period + "回填"] = spec("发布记录", "状态", "已发布", "稿件标题 账号 实际时间 链接 " + " ".join(k for k in FIELDS["发布记录"] if k.startswith(period)))
    for column in _catalog():
        if column.default:
            groups["选题库"][column.name] = spec("选题库", "记录类型", "稿件", "文案 插图 标题 是否发布 载体平台 正文 平台 文档链接 状态 选题编号 栏目")
    return groups

def desired_properties(table, name, fields, spec):
    """统一生成筛选与隐藏列，供创建和迁移调用。"""
    desired = _properties(fields, *spec)
    extra = None
    if table == "情报库" and name == "今晚聊":
        extra = ("筛选反馈", 1, "isNot", "不相关")
    elif table == "选题库" and name == "选题会":
        extra = ("状态", 1, "isNot", "待处理")
    elif table == "选题库" and spec[0] == "记录类型" and spec[2] == "稿件":
        extra = ("栏目", 1, "is", name)
    elif table == "知识库" and name == "栏目管理":
        extra = ("启用", 7, "is", True)
    if extra:
        field, kind, op, value = extra
        condition = _properties(fields, field, kind, value, "")["filter_info"]["conditions"][0]
        condition["operator"] = op
        desired["filter_info"]["conditions"].append(condition)
    if table == "选题库" and spec[0] == "记录类型" and spec[2] == "稿件":
        condition = _properties(fields, "状态", 1, "本地预览", "")["filter_info"]["conditions"][0]
        condition["operator"] = "isNot"
        desired["filter_info"]["conditions"].append(condition)
    return desired

def _compact_specs(legacy=False):
    return daily_specs()

def _active_specs():
    return daily_specs()

def setup(api, compact=False, *, specs_override=None, names=None) -> dict:
    """创建缺少的视图，已有同名视图只回读、不修改，返回可写入 Actions 日志的结果。"""
    totals = Counter(created=0, verified=0, conflicts=0, failed=0)
    details = []

    def report(table, name, status, message):
        totals[status] += 1
        details.append(
            {"table": table, "view": name, "status": status, "message": message}
        )

    from .layout import NAMES

    groups = specs_override if specs_override is not None else daily_specs()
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
                desired = desired_properties(table, name, fields, spec)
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
                report(table, name, "verified", message)
            except _FieldError as exc:
                report(table, name, "failed", str(exc))
            except FeishuError as exc:
                report(table, name, "failed", phase + "失败，" + _api_error(exc))
            except _RESPONSE_ERRORS:
                report(table, name, "failed", phase + "时响应格式异常")

    return {**totals, "details": details}


def rollout(api, apply=False, *, reader_only=False, mobile_only=False, evening_only=False):
    """检查或创建统一配置；不覆盖已有自定义视图。"""
    from .layout import NAMES
    groups = daily_specs()
    if evening_only:
        groups = {"情报库": {"今晚聊": groups["情报库"]["今晚聊"]}}
    elif mobile_only:
        groups = {"情报库": {"今日读报": groups["情报库"]["今日读报"]}}
    elif reader_only:
        groups = {"情报库": groups["情报库"]}
    if apply:
        result = setup(api, compact=True, specs_override=groups)
        return {**result, "missing": 0, "updated": 0, "各视图": {d["view"]: d["message"] for d in result["details"]}}
    totals = Counter(verified=0, missing=0, conflicts=0, failed=0, created=0, updated=0)
    statuses = {}
    for table, specs in groups.items():
        try:
            path = api._table_path(NAMES[table]); fields = api._fields(path)
            existing = list(api._pages(path + "/views"))
            for name, spec in specs.items():
                hits = [v for v in existing if v.get("view_name") == name]
                if not hits:
                    totals["missing"] += 1; statuses[name] = "缺失"; continue
                if len(hits) != 1:
                    totals["conflicts"] += 1; statuses[name] = "重名冲突"; continue
                try:
                    desired = desired_properties(table, name, fields, spec)
                    read = api._call("GET", path + "/views/" + quote(hits[0]["view_id"], safe=""))["view"]
                    ok = _matches(read, name, desired)
                    totals["verified" if ok else "conflicts"] += 1
                    statuses[name] = "回读通过" if ok else "设置有差异"
                except (FeishuError, _FieldError, *_RESPONSE_ERRORS):
                    totals["failed"] += 1; statuses[name] = "读取失败"
        except (FeishuError, *_RESPONSE_ERRORS):
            totals["failed"] += len(specs)
            statuses.update({name: "读取失败" for name in specs})
    return {**totals, "各视图": statuses}

def simplify(api, apply=False):
    """只核对现役入口，旧版自动删除功能已退役。"""
    from .layout import NAMES
    expected = {"今日读报": "grid", "今晚聊": "grid", "全部情报": "grid", "丢一条灵感": "form"}
    current = list(api._pages(api._table_path(NAMES["情报库"]) + "/views"))
    missing = sum(sum(v.get("view_name") == n and v.get("view_type") == k for v in current) != 1
                  for n, k in expected.items())
    return {"缺失": missing, "失败": 0, "入口齐全": not missing}
