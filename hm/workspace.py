"""共享目录与运行回执。目录是只读展示用的投影，不从飞书执行指令。"""

import os
import re
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from . import layout, operations, views
from .review import BEIJING, _beijing

ROOT = Path(__file__).resolve().parents[1]
TABLE = "00 事业总览"
FIELDS = dict.fromkeys(
    (
        "名称 类型 稳定标识 所属Agent 服务项目 职责 读取 写入 触发方式 状态 "
        "本次开始 最近结束 最近成功 下次计划 产出 运行编号 人工备注"
    ).split(),
    1,
)
FIELDS.update(操作手册=15, 运行日志=15)
BASE = "https://github.com/zbwnrepyd/huangmao-studio"
SCHEDULED = ("cycle", "review", "month")


def manifest(path=ROOT / "agent.yaml"):
    spec = yaml.safe_load(path.read_text("utf8"))
    if spec.get("schema") != 1 or spec.get("enabled") is not True:
        raise ValueError("未启用的 Agent 或配置版本不支持")
    if not all(
        re.fullmatch(r"[a-z][a-z0-9_-]*", s) for s in [spec["id"], *spec["datasets"], *spec["flows"]]
    ):
        raise ValueError("标识无效")
    for logical, _ in spec["datasets"].values():
        if logical not in layout.ACTIVE:
            raise ValueError("只能登记已声明的业务表")
    for f in spec["flows"].values():
        if (set(f["reads"]) | set(f["writes"])) - spec["datasets"].keys():
            raise ValueError("工作流引用了未登记的数据表")
    return spec


def catalog(spec):
    owner = spec["id"]
    common = {"所属Agent": owner, "服务项目": "、".join(spec["projects"])}

    def guide(item):
        return {"link": BASE + "/blob/main/" + item["guide"], "text": "查看步骤"}

    yield {
        **common,
        "名称": spec["name"],
        "类型": "Agent",
        "稳定标识": owner,
        "职责": spec["purpose"],
        "操作手册": guide(spec),
    }
    datasets = spec["datasets"]
    for key, (logical, purpose) in datasets.items():
        yield {
            **common,
            "名称": layout.ACTIVE[logical],
            "类型": "数据表",
            "职责": purpose,
            "稳定标识": owner + "/data/" + key,
        }
    for key, f in spec["flows"].items():

        def titles(mode):
            return "、".join(layout.ACTIVE[datasets[x][0]] for x in f[mode]) or "无"

        yield {
            **common,
            "名称": f["name"],
            "类型": "工作流",
            "触发方式": f["trigger"],
            "稳定标识": owner + "/flow/" + key,
            "操作手册": guide(f),
            "读取": titles("reads"),
            "写入": titles("writes"),
        }


def next_run(flow, now):
    now = now.astimezone(BEIJING)
    if flow == "cycle":
        target = now.replace(hour=now.hour - now.hour % 2, minute=23, second=0, microsecond=0)
        return target if target > now else target + timedelta(hours=2)
    if flow == "review":
        target = now.replace(hour=19, minute=43, second=0, microsecond=0) + timedelta(
            days=6 - now.weekday()
        )
        return target if target > now else target + timedelta(days=7)
    if flow == "month":
        target = now.replace(day=1, hour=20, minute=43, second=0, microsecond=0)
        return target if target > now else (target + timedelta(days=32)).replace(day=1)
    raise ValueError("非定时流程")


def stamp(t):
    return t.astimezone(BEIJING).isoformat(timespec="seconds")


def health(row, now):
    status = row.get("状态", "待首次执行")
    if status == "执行中":
        started = _beijing(row.get("本次开始"))
        return status if started and now - started <= timedelta(minutes=20) else "超时待查"
    planned = _beijing(row.get("下次计划"))
    if planned and now > planned + timedelta(minutes=45):
        return "未按时收到结果"
    return status


def _existing(api, owner):
    rows = {}
    for row in api.read(TABLE):
        key = row.get("稳定标识", "")
        if key != owner and not key.startswith(owner + "/"):
            continue
        if key in rows or row.get("所属Agent") != owner or not row.get("_rid"):
            raise ValueError("总览标识重复或归属冲突")
        rows[key] = row
    return rows


def _delta(old, new):
    changes = {k: v for k, v in new.items() if old.get(k) != v}
    if old and changes:
        changes["_rid"] = old["_rid"]
    return changes


def sync(api, now, event=None):
    """同一 Agent 在 Actions 中串行。只更新自己的行，保留人工备注和其他 Agent。"""
    spec = manifest()
    owner = spec["id"]
    previous = _existing(api, owner)
    entries = list(catalog(spec))
    patches = []
    states = []
    for item in entries[1:]:
        key = item["稳定标识"]
        row = previous.get(key, {})
        if item["类型"] == "工作流":
            flow = key.split("/")[-1]
            if flow not in SCHEDULED:
                item["状态"] = "按需执行"
            else:
                item["状态"] = health(row, now)
                if not row.get("下次计划"):
                    item["下次计划"] = stamp(next_run(flow, now))
                if event and event["flow"] == flow:
                    run = event["run"]
                    old_run = row.get("运行编号", "")
                    if not re.fullmatch(r"\d+\.\d+", run):
                        raise ValueError("运行编号无效")
                    if event["phase"] == "start":
                        if old_run and tuple(map(int, old_run.split("."))) >= tuple(
                            map(int, run.split("."))
                        ):
                            return
                        item.update(
                            运行编号=run,
                            状态="执行中",
                            本次开始=stamp(now),
                            产出="等待结果",
                            运行日志={
                                "link": BASE + "/actions/runs/" + run.split(".")[0],
                                "text": "查看本轮",
                            },
                        )
                    elif old_run == run and row.get("状态") in ("执行中", "超时待查"):
                        ok = event["phase"] == "success"
                        item.update(
                            最近结束=stamp(now),
                            状态="成功" if ok else "失败",
                            下次计划=stamp(next_run(flow, now)),
                            产出=event["output"],
                        )
                        if ok:
                            item["最近成功"] = stamp(now)
                states.append(item["状态"])
        patch = _delta(row, item)
        if patch:
            patches.append(patch)
    agent = entries[0]
    agent["状态"] = next(
        (s for s in ("执行中", "超时待查", "失败", "未按时收到结果") if s in states),
        "等待下次执行" if "成功" in states else "待首次执行",
    )
    patch = _delta(previous.get(owner, {}), agent)
    if patch:
        patches.append(patch)
    if patches:
        api.write(TABLE, patches)


def directory_specs():
    visible = {
        "Agent": "名称 服务项目 职责 状态 操作手册 人工备注",
        "数据表": "名称 服务项目 所属Agent 职责 人工备注",
        "工作流": "名称 所属Agent 读取 写入 触发方式 状态 本次开始 最近结束 最近成功 下次计划 产出 操作手册 运行日志 人工备注",
    }
    return {
        TABLE: {
            name: ("类型", 1, name, " ".join(k for k in FIELDS if k not in fields.split()))
            for name, fields in visible.items()
        }
    }


def summary(api, now):
    """汇总时按执行者去重；未收到结束回执的过期任务不算执行中。"""
    agents = set()
    running = set()
    missing = 0
    for row in api.read(TABLE):
        owner = row.get("所属Agent")
        if not owner:
            continue
        if row.get("类型") == "Agent" and row.get("稳定标识") == owner:
            agents.add(owner)
        elif row.get("类型") == "工作流":
            state = health(row, now)
            if state == "执行中":
                running.add(owner)
            if state in ("超时待查", "未按时收到结果", "待首次执行"):
                missing += 1
    return {
        "已登记Agent": len(agents),
        "有执行中回执的Agent": len(running & agents),
        "待核对流程": missing,
    }


def setup(api):
    """仅补建目录、工作视图和必要的显示字段。绝不迁移未知表。"""
    tables = api.tables()
    if not set(layout.ACTIVE.values()).issubset(tables):
        raise ValueError("缺少业务表，请先核对工作室")
    if TABLE in tables:
        fields = api._fields(api._table_path(TABLE))
        if not {"名称", "稳定标识", "所属Agent"} <= fields.keys():
            raise ValueError("存在同名非目录表，未修改")
    api.setup({TABLE: FIELDS}, primary="名称")
    api.setup(
        {
            layout.NAMES["发布记录"]: {"编号": 1, **operations.POST_FIELDS},
            **{layout.NAMES[k]: layout.FIELDS[k] for k in ("选题库", "选题素材", "作品库")},
            layout.NAMES["信源库"]: {"编号": 1, "信源简介": 1},
            layout.NAMES["知识库"]: layout.FIELDS["知识库"],
        }
    )
    now = datetime.now(BEIJING)
    sync(api, now)
    if not {r["稳定标识"] for r in catalog(manifest())} <= _existing(api, manifest()["id"]).keys():
        raise ValueError("事业总览回读缺少记录")
    counts = operations.refresh(api, now)
    api.form(layout.NAMES["情报库"], "丢一条灵感")
    result = views.setup(
        api,
        compact=True,
        specs_override=views.daily_specs() | directory_specs(),
        names={**layout.ACTIVE, TABLE: TABLE},
    )
    return {**counts, **summary(api, now), **result}


def receipt(api, flow, phase, output=""):
    """任务信息是辅助功能。飞书展示异常不能破坏采集、预算和原任务退出码。"""
    if flow not in SCHEDULED or os.getenv("GITHUB_REF") != "refs/heads/main":
        return
    run = os.environ.get("GITHUB_RUN_ID")
    if not run:
        return
    now = datetime.now(BEIJING)
    try:
        if TABLE not in api.tables():
            return
        sync(
            api,
            now,
            {
                "flow": flow,
                "phase": phase,
                "run": run + "." + os.getenv("GITHUB_RUN_ATTEMPT", "1"),
                "output": output,
            },
        )
    except Exception:
        print("::warning::事业总览未更新，原任务照常执行")
        return
    if phase != "start":
        try:
            print("运营提醒", operations.refresh(api, now))
        except Exception:
            print("::warning::回填提示未刷新，请核对运营字段")
