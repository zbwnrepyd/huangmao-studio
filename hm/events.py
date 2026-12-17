"""将情报归入事件，保留原记录及独立复测。"""

import re
import unicodedata
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .store import uid


_REPOST = re.compile(
    r"^(?:[【\[（(]\s*)?(?:转载|转发|编译|repost|reprint)(?:\s*[】\]）)]\s*|\s*[:：]\s*|\s+)",
    re.I,
)
_FOLLOWUP = (
    ("复测", re.compile(r"复测|重测|复现|\b(?:retest|replication)\b", re.I)),
    ("质疑", re.compile(r"质疑|争议|反驳|\b(?:critique|criticism|rebuttal)\b", re.I)),
    ("后续", re.compile(r"后续|更正|回应|\b(?:follow[- ]?up|correction)\b", re.I)),
)
_FACT_FIELDS = (
    "版本",
    "数据集",
    "数据版本",
    "模型",
    "测试方",
    "条件",
    "指标",
    "得分",
    "单位",
)


def _value(row, field):
    raw = row.get(field)
    return "" if raw is None else str(raw).strip()


def _normal(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _url(value):
    try:
        parts = urlsplit(value)
        if not parts.netloc or parts.scheme not in ("http", "https"):
            return ""
    except ValueError:
        return ""
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.casefold().startswith("utm_")
    ]
    return urlunsplit(
        (
            parts.scheme,
            parts.netloc.lower(),
            parts.path or "/",
            urlencode(sorted(query)),
            parts.fragment,
        )
    )


def _day(row):
    value = _value(row, "发布时间") or _value(row, "采集时间")
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _role(row):
    title = _value(row, "标题")
    # 独立性列是核查提醒，例如“核对复现条件”，不能据此判定文章已经复现。
    # 自动行的证据角色是派生值，避免旧分类反过来影响下一次分类。
    source = " ".join(_value(row, f) for f in ("信源角色", "类型"))
    if row.get("采集方式") not in ("自动", "自动+人工"):
        source += " " + _value(row, "证据角色")

    for label, pattern in _FOLLOWUP:
        if pattern.search(f"{source} {title}"):
            return label
    if _REPOST.match(title) or re.search(r"转载|转发|编译|\brepost\b", source, re.I):
        return "转载"
    if "人工线索" in source:
        return "人工线索"
    if re.search(r"独立|第三方|\bindependent\b", source, re.I) and not re.search(
        r"非独立|不独立", source
    ):
        return "独立解读"
    if re.search(
        r"一手|官方|原始|评测组织方|研究机构|厂商|\bprimary\b|\bofficial\b",
        source,
        re.I,
    ):
        return "一手"
    return "二手报道" if "二手媒体" in source else "待核实"


def _near(left, right, *, same_url=False):
    if not left or not right:
        return same_url
    return abs((left - right).days) <= 14


def _facts(row):
    return tuple(_normal(_value(row, field)) for field in _FACT_FIELDS)


def _same_event(left, right):
    a, a_role = left
    b, b_role = right
    a_bench, b_bench = (_normal(_value(r, "评测")) for r in (a, b))
    if (a_bench and b_bench and a_bench != b_bench) or _facts(a) != _facts(b):
        return False
    for row, other in ((a, b), (b, a)):
        score = _value(row, "跑分编号")
        if score and score != _value(other, "跑分编号"):
            return False

    a_url, b_url = (_url(_value(r, "原始链接")) for r in (a, b))
    same_url = bool(a_url and a_url == b_url)
    if not _near(_day(a), _day(b), same_url=same_url):
        return False
    followup = {label for label, _ in _FOLLOWUP}
    if a_role in followup or b_role in followup:
        return same_url and a_role == b_role

    a_title, b_title = (_normal(_REPOST.sub("", _value(r, "标题"))) for r in (a, b))
    if same_url:
        return a_title == b_title
    if not a_bench or a_bench != b_bench or "转载" not in (a_role, b_role):
        return False
    if "独立解读" in (a_role, b_role):
        return False

    linked = any(
        target and target == _url(_value(row, key))
        for row, target in ((a, b_url), (b, a_url))
        for key in ("转载自", "引用链接", "一手链接")
    )
    if linked:
        return True
    a_summary, b_summary = (_normal(_value(r, "摘要")) for r in (a, b))
    return bool(a_title and a_title == b_title and a_summary and a_summary == b_summary)


def _related(entry, event, groups):
    row, role = entry
    bench, day = _normal(_value(row, "评测")), _day(row)
    if (
        role not in {label for label, _ in _FOLLOWUP}
        or not bench
        or bench == "评测方法"
        or not day
    ):
        return ""
    candidates, linked = set(), set()
    references = {
        _url(_value(row, key)) for key in ("引用链接", "一手链接", "关联链接")
    } - {""}
    for identifier, members in groups.items():
        if identifier == event:
            continue
        for other, other_role in members:
            prior = _day(other)
            if (
                other_role in {"转载", "复测", "质疑", "后续"}
                or _normal(_value(other, "评测")) != bench
                or not prior
                or not 0 <= (day - prior).days <= 14
            ):
                continue
            candidates.add(identifier)
            if _url(_value(other, "原始链接")) in references:
                linked.add(identifier)
    previous = _value(row, "关联事件")
    if previous in (linked or candidates):
        return previous
    choices = linked or candidates
    return next(iter(choices)) if len(choices) == 1 else ""


def group(rows):
    """按输入顺序返回新字典。优先沿用可以复用的事件编号。"""
    entries = [(row, _role(row)) for row in rows]
    groups = {}
    by_key = {}
    event_ids = {}
    order = sorted(
        range(len(entries)),
        key=lambda i: (
            not bool(_value(entries[i][0], "事件编号")),
            entries[i][1] == "转载",
            _day(entries[i][0]) or date.max,
            _value(entries[i][0], "编号"),
        ),
    )
    reserved = {_value(row, "事件编号") for row, _ in entries} - {""}
    for i in order:
        row, _ = entry = entries[i]
        existing = _value(row, "事件编号")
        bench = _normal(_value(row, "评测"))
        key = (
            bench or _url(_value(row, "原始链接")) or row.get("编号"),
            _value(row, "跑分编号"),
        )
        bucket = by_key.setdefault(key, {})
        compatible = (
            []
            if existing and existing not in groups
            else [
                event
                for event, members in bucket.items()
                if all(_same_event(entry, member) for member in members)
            ]
        )
        if existing and (existing not in groups or existing in compatible):
            event = existing
        elif len(compatible) == 1:
            event = compatible[0]
        else:
            identity = _value(row, "编号") or row
            event = uid("EV", identity)
            if event in groups or event in reserved:
                event = uid("EV", identity, i)
        event_ids[i] = event
        groups.setdefault(event, []).append(entry)
        bucket[event] = groups[event]

    return [
        {
            **row,
            "事件编号": event_ids[i],
            "证据角色": role,
            "关联事件": _related((row, role), event_ids[i], groups),
        }
        for i, (row, role) in enumerate(entries)
    ]
