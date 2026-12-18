"""两种编辑对象，一份经审核的公开成绩快照。"""

from collections import defaultdict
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
