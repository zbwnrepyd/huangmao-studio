"""两种编辑对象，一份经审核的公开成绩快照。"""

from collections import defaultdict
from datetime import date
from functools import lru_cache
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1] / "registry"
SWE, METR = "swe-verified", "metr-horizon"
LABELS = {"model": "模型能力榜", "product": "产品实测榜"}


@lru_cache
def aliases(kind):
    data = json.loads((ROOT / (kind + ".json")).read_text("utf8"))
    index = {}
    for key, item in data.items():
        if not re.fullmatch("[a-z0-9-]+", key):
            raise ValueError("实体编号格式异常")
        for source, names in item["aliases"].items():
            for name in names:
                if not name or (source, name) in index or name in ("Multiple", "Undisclosed"):
                    raise ValueError("实体别名重复或不可归属")
                index[source, name] = (item["companyId"], key, item["displayName"])
    return index


def route(source, agent):
    if source == METR or (source == SWE and agent == "mini-SWE-agent"):
        return "model"
    if (source, agent) in aliases("products"):
        return "product"
    return ""


def angle(score):
    agent = (score.get("条件") or "").partition(" / ")[0]
    kind = route(score.get("信源编号"), agent)
    if kind == "model":
        return "模型能力榜｜同一测试配置下，换模型后结果怎样变化？"
    if kind == "product":
        return f"产品实测榜｜{agent} 搭配什么模型、用了几次尝试，完成了多少任务？"
    return "待核对｜查明测试对象和配置后再决定归属。"


def scope_label(scope):
    if scope.startswith("mini-SWE-agent / "):
        fields = scope.split(" / ")
        version = next((x[6:] for x in fields if x.startswith("Mini: ")), "")
        count = next((x.split(" - ")[-1] for x in fields if x.startswith("System: Attempts - ")), "")
        effort = next((x.split("=")[1] for x in fields if x.startswith("reasoning_effort=")), "")
        if count and version:
            level = {"high": "高", "medium": "中", "low": "低", "": "未披露"}.get(effort, effort)
            return f"mini-SWE-agent {version}  ·  尝试 {count} 次  ·  推理强度 {level}"
    return scope


def build(rows):
    buckets = defaultdict(list)
    for i, r in enumerate(rows):
        sid, agent = r["benchmark"], r["agent"]
        kind = route(sid, agent)
        cfg = r["conditions"]
        if not kind or not cfg or cfg in ("未注明", "未知") or not r["version"]:
            continue
        if kind == "model":
            if r["modelKind"] != "mapped":
                continue
            if sid == SWE and ("Mini: " not in cfg or "System: Attempts - " not in cfg):
                continue
            scope = cfg
        else:
            product = aliases("products")[sid, agent]
            r.update(productCompanyId=product[0], productId=product[1], product=product[2])
            attempts = re.search(r"(?:^| / )System: Attempts - (\d+\+?)(?: / |$)", cfg)
            if not attempts:
                continue
            scope = "尝试次数 " + attempts[1]
        buckets[kind, sid, r["version"], r["metric"], scope].append(i)
    result = {k: [] for k in LABELS}
    for (kind, sid, version, metric, scope), indices in buckets.items():
        if len({rows[i]["modelId" if kind == "model" else "productId"] for i in indices}) < 2:
            continue
        indices.sort(key=lambda i: (-rows[i]["value"], rows[i]["entry"]))
        result[kind].append(dict(benchmark=sid, version=version, metric=metric,
                                 scope=scope, label=scope_label(scope), rows=indices))
    for kind in result:
        result[kind].sort(key=lambda g: (g["benchmark"] != SWE, kind == "product" and g["scope"] != "尝试次数 1", -len(g["rows"]), g["metric"], g["scope"]))
    return result


def categories(boards):
    """公开分类索引。历史摘录与常规快照互不参与排序。"""
    data = json.loads((ROOT / "categories.json").read_text("utf8"))
    if set(data) != set(LABELS):
        raise ValueError("榜单类型不匹配")
    for kind, items in data.items():
        seen, assigned = set(), []
        for item in items:
            key = item["id"]
            if key in seen or not re.fullmatch("[a-z0-9-]+", key):
                raise ValueError("同一榜内分类编号重复或不合法")
            seen.add(key)
            study = item.get("study")
            if not study:
                item["groups"] = [i for i, group in enumerate(boards[kind])
                                  if group["benchmark"] == item["benchmark"]]
                assigned.extend(item["groups"])
                continue
            metrics, entries = study["metrics"], study["entries"]
            if "date" in study:
                try:
                    parsed = date.fromisoformat(study["date"])
                    if parsed.isoformat() != study["date"]:
                        raise ValueError
                except (TypeError, ValueError):
                    raise ValueError("测评日期格式不合法") from None
            if not (study["source"].startswith("https://") and study["credit"]
                    and metrics and len(entries) >= 2
                    and len({row[0] for row in entries}) == len(entries)):
                raise ValueError("历史样本缺少来源、指标或独立对象")
            for row in entries:
                if len(row) != len(metrics) + 1 or not all(
                    type(v) in (int, float) and 0 <= v <= 100 for v in row[1:]
                ):
                    raise ValueError("历史样本指标缺失或超出百分制范围")
        if sorted(assigned) != list(range(len(boards[kind]))):
            raise ValueError("每个比较组必须归入一个分类")
        data[kind] = [item for item in items if item.get("study") or item["groups"]]
    return data
