"""修复已确认的运营视图隐藏列偏差。"""
from copy import deepcopy
from urllib.parse import quote

from . import layout, views

# 多显示：应隐藏而实际显示；多隐藏：应显示而实际隐藏。
_DIFFS = {
    "待发布": ("24小时缺测 7天缺测 回填提示 待填数据", ""),
    "复盘报告": ("24小时缺测 7天缺测 回填提示 待填数据", ""),
    "已发复盘": ("", "24小时备注 24小时点赞 24小时缺测 24小时评论 7天备注 7天点赞 7天缺测 7天评论"),
    "24小时回填": ("7天缺测 回填提示 待填数据", ""),
    "7天回填": ("24小时缺测 回填提示 待填数据", ""),
}


def _property(view):
    prop = view.get("property")
    if not isinstance(prop, dict) or not isinstance(prop.get("hidden_fields"), list):
        raise ValueError("视图属性不完整")
    hidden = prop["hidden_fields"]
    if any(not isinstance(x, str) or not x for x in hidden) or len(set(hidden)) != len(hidden):
        raise ValueError("隐藏列异常")
    return prop


def _same(view, before, desired, *, repaired=False):
    # 飞书返回隐藏字段的顺序不稳定，筛选条件还会附带服务端标识。
    if view.get("view_id") != before["view_id"]:
        return False
    expected = dict(desired)
    if not repaired:
        expected["hidden_fields"] = before["property"]["hidden_fields"]
    if not views._matches(view, before["view_name"], expected):
        return False
    def custom(v):
        return {k: value for k,value in _property(v).items()
                if k not in {"hidden_fields", "filter_info"} and value not in (None, [], {})}
    return custom(view) == custom(before)


def sync(api, apply=False):
    """预检全部五个视图；仅接受已知差异并原样保留其他设置。"""
    path = api._table_path(layout.NAMES["发布记录"])
    fields = api._fields(path)
    specs = views.daily_specs()["发布记录"]
    listed = list(api._pages(path + "/views"))
    prepared = []
    for name, (extra_show, extra_hide) in _DIFFS.items():
        found = [v for v in listed if v.get("view_name") == name]
        if len(found) != 1 or not isinstance(found[0].get("view_id"), str) or not found[0]["view_id"]:
            raise ValueError("运营视图缺失或重名")
        url = path + "/views/" + quote(found[0]["view_id"], safe="")
        actual = api._call("GET", url)["view"]
        if actual.get("view_id") != found[0]["view_id"]:
            raise ValueError("运营视图标识不符")
        prop = _property(actual)
        desired = views.desired_properties("发布记录", name, fields, specs[name])
        # 将隐藏列替换后校验名称、类型和筛选条件，不改变其他属性。
        comparable = deepcopy(actual)
        comparable["property"]["hidden_fields"] = desired["hidden_fields"]
        try:
            matches = views._matches(comparable, name, desired)
        except (KeyError, TypeError, ValueError, AttributeError):
            matches = False
        if not matches:
            raise ValueError("运营视图筛选条件或类型不符")
        ids = {}
        for field in (extra_show + " " + extra_hide).split():
            entry = fields.get(field, {})
            if not entry.get("field_id") or entry.get("type") != layout.FIELDS["发布记录"].get(field):
                raise ValueError("运营字段缺失或类型不符")
            ids[field] = entry["field_id"]
        if len(set(ids.values())) != len(ids):
            raise ValueError("运营字段标识重复")
        current = set(prop["hidden_fields"])
        target = set(desired["hidden_fields"])
        if current != target and (target - current != {ids[f] for f in extra_show.split()}
                                  or current - target != {ids[f] for f in extra_hide.split()}):
            raise ValueError("运营视图隐藏列存在未确认差异")
        prepared.append((url, deepcopy(actual), desired, current != target))
    if not apply:
        return {"待修复": sum(changed for _, _, _, changed in prepared), "已一致": sum(not changed for _, _, _, changed in prepared), "已修复": 0}
    # 再次核对全部视图，防止预检期间发生更改。
    for url, before, desired, _ in prepared:
        if not _same(api._call("GET", url)["view"], before, desired):
            raise ValueError("预检期间视图发生变化")
    repaired = 0
    for url, before, desired, changed in prepared:
        if not changed:
            continue
        if not _same(api._call("GET", url)["view"], before, desired):
            raise ValueError("修复前视图发生变化")
        api._call("PATCH", url, {"property": {"hidden_fields": desired["hidden_fields"]}})
        after = api._call("GET", url)["view"]
        if not _same(after, before, desired, repaired=True):
            raise ValueError("运营视图回读不符")
        repaired += 1
    return {"待修复": 0, "已一致": len(prepared) - repaired, "已修复": repaired}
