"""本地试稿与十步创作。线上建稿和明确迁移核对启用版，续稿可离线。"""

import argparse
from copy import deepcopy
import json
import os
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .store import uid

ROOT = Path("runtime") / "work"
PLAN = {"情报编号", "作者原问", "已确认", "建议", "待定", "依据", "下一步"}
HEADING = "# 黄毛 Benchmark · 评测拆解 · 小红书图文\n\n"
FENCE = chr(96) * 3
DEFAULTS = {"品牌": "黄毛 Benchmark", "栏目": "黄毛小剧场", "形式": "小红书图文"}
CN = timezone(timedelta(hours=8))
RECAP_FIELDS = {"选题缘由", "上次决定", "本次变化", "回来先看"}
REVIEW_FIELDS = {"位置", "原因", "影响范围", "阻止交付"}


def _thought_snapshot(snapshot, intel_id):
    from .editor import PRIVATE

    if (not isinstance(snapshot, dict) or set(snapshot) != {"情报编号", "我的想法"}
            or not isinstance(snapshot["情报编号"], str) or not snapshot["情报编号"].strip()
            or snapshot["情报编号"] != intel_id or not isinstance(snapshot["我的想法"], str)
            or PRIVATE.search(snapshot["我的想法"])):
        raise ValueError("飞书想法快照格式异常或情报编号不匹配")


def _context(data):
    if "本篇要求" in data and not isinstance(data["本篇要求"], str):
        raise ValueError("本篇要求必须是文本")
    if "恢复说明" in data:
        recap = data["恢复说明"]
        if not isinstance(recap, dict) or set(recap) != RECAP_FIELDS or any(not isinstance(v, str) for v in recap.values()):
            raise ValueError("恢复说明字段异常")
    if "复核提示" in data:
        flags = data["复核提示"]
        if not isinstance(flags, list) or any(not isinstance(f, dict) or set(f) != REVIEW_FIELDS or any(not isinstance(f[k], str) or not f[k].strip() for k in REVIEW_FIELDS - {"阻止交付"}) or type(f["阻止交付"]) is not bool for f in flags):
            raise ValueError("复核提示字段异常")


def _platform(state):
    return "小红书" if state["形式"] == "小红书图文" else "公众号"



def _fields(data, fields):
    if not isinstance(data, dict) or set(data) != fields or any(
        not isinstance(v, str) or not v.strip() for v in data.values()
    ):
        raise ValueError("请按格式提交非空文本字段：" + "、".join(sorted(fields)))


def _identity(data):
    _fields(data, set(DEFAULTS))
    if data["品牌"] not in ("黄毛 Benchmark", "AI Startups"):
        raise ValueError("品牌须为黄毛 Benchmark或AI Startups")
    if data["形式"] not in ("小红书图文", "公众号长文"):
        raise ValueError("形式须为小红书图文或公众号长文")
    if any("\n" in value or "\r" in value for value in data.values()):
        raise ValueError("品牌、栏目和形式不能包含换行")


def _resolve_active(snapshot, state):
    from . import columns, register
    checked = columns.resolve_snapshot(snapshot, state["品牌"], state["栏目"], _platform(state))
    active = register.main(["rules", "--brand", state["品牌"], "--column", state["栏目"],
                            "--platform", _platform(state)])
    if not isinstance(active, dict) or any(k not in active or checked[k] != active[k] for k in columns._SNAPSHOT_FIELDS):
        raise ValueError("所选栏目规范已变化，请重新查看当前启用版")
    return checked


def _folder(key):
    if not re.fullmatch(r"L-[0-9a-f]{20}", key):
        raise ValueError("请使用 list 返回的本地编号")
    folder = ROOT / key
    if any(d.is_symlink() for d in (ROOT.parent, ROOT, folder, folder / "STATE.md")):
        raise ValueError("工作目录或进度文件不能是符号链接")
    return folder


def _read(key):
    path = _folder(key) / "STATE.md"
    if not path.is_file():
        raise ValueError("未找到本地进度，请先查看 list")
    marker = FENCE + "json\n"
    post = "\n" + FENCE + "\n"
    raw = path.read_text(encoding="utf8")
    try:
        heading, sep, body = raw.partition(marker)
        if not sep or not raw.endswith(post):
            raise ValueError
        data = json.loads(body[:-len(post)])
        if not isinstance(data, dict):
            raise ValueError
        identity = {k: data.get(k, ("评测拆解" if k == "栏目" else v)) for k, v in DEFAULTS.items()}
        _identity(identity)
        expected = "# " + " · ".join(identity.values()) + "\n\n"
        if heading != expected:
            raise ValueError
        data.update(identity)
        if "选题编号" in data:
            _fields({"选题编号": data["选题编号"]}, {"选题编号"})
        if "研究编号" in data and (not isinstance(data["研究编号"], str) or not re.fullmatch(r"R-[0-9a-f]{20}", data["研究编号"])):
            raise ValueError
        if (not isinstance(data, dict) or data["本地编号"] != key
                or type(data["版本"]) is not int or data["版本"] < 1
                or data["阶段"] not in ("方案", "预览", "已交接")
                or not isinstance(data["更新时间"], str)):
            raise ValueError
        _context(data)
        if "飞书想法快照" in data:
            _thought_snapshot(data["飞书想法快照"], data["情报编号"])
        if "规则快照" in data:
            from . import columns
            columns.validate_snapshot(data["规则快照"], data["品牌"], data["栏目"], _platform(data))
        if data["阶段"] == "已交接":
            from .cloud import _document_id
            _document_id(data["云稿"])
        else:
            _fields({k: data[k] for k in PLAN}, PLAN)
            if "协作" in data:
                from . import workflow
                workflow.validate(data["协作"])
            version = data["预览版本"]
            if data["阶段"] == "方案" and version is not None:
                raise ValueError
            if data["阶段"] == "预览" and (
                type(version) is not int or not 1 <= version <= data["版本"]
            ):
                raise ValueError
        return data
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"{key} 进度格式异常，保留原文件，请人工核对") from None


def _write(folder, state):
    state["更新时间"] = datetime.now(CN).isoformat(timespec="seconds")
    body = json.dumps(state, ensure_ascii=False, indent=2)
    with NamedTemporaryFile(mode="w", dir=folder, encoding="utf8", delete=False) as tmp:
        heading = "# " + " · ".join(state[k] for k in DEFAULTS) + "\n\n"
        tmp.write(f"{heading}{FENCE}json\n{body}\n{FENCE}\n")
    os.replace(tmp.name, folder / "STATE.md")


def listing():
    items = []
    if ROOT.is_symlink() or ROOT.parent.is_symlink():
        raise ValueError("工作目录不能是符号链接")
    if not ROOT.is_dir():
        return items
    for path in ROOT.glob("L-*/STATE.md"):
        key = path.parent.name
        try:
            state = _read(key)
        except (OSError, ValueError):
            items.append({"本地编号": key, "阶段": "无法读取，请核对进度文件"})
            continue
        items.append({k: state[k] for k in (
            "本地编号", "品牌", "栏目", "形式", "情报编号", "选题编号", "研究编号", "作者原问", "阶段", "版本", "更新时间"
        ) if k in state})
        if state["阶段"] == "预览" and current_preview(state):
            try:
                src = _current(path.parent, state)
                article = state["形式"] == "公众号长文"
                content = json.loads((src / ("article.json" if article else "pages.json")).read_text(encoding="utf8"))
                title = content.get("标题") if article else content[0].get("title")
                if isinstance(title, str) and title.strip():
                    items[-1]["标题"] = title
            except (ValueError, OSError, IndexError, KeyError, TypeError, AttributeError):
                pass  # 预览损坏时仍可定位作品，打开时再报错。
        if "协作" in state:
            items[-1]["步骤"] = state["协作"]["步骤"]
    return sorted(items, key=lambda x: x.get("更新时间", ""), reverse=True)


def _current(folder, state):
    source = folder / f"v{state['预览版本']}"
    names = ("article.json", "index.html", "正文.md") if state["形式"] == "公众号长文" else ("pages.json", "index.html", "配文.md")
    for name in names:
        path = source / name
        if source.is_symlink() or path.is_symlink() or not path.is_file():
            raise ValueError("预览缺失或异常，请先核对本地文件")
    return source


def _research(key):
    from . import research
    try:
        return research.load(key)
    except (ValueError, OSError, UnicodeError) as exc:
        raise ValueError(f"研究档案 {key} 缺失或损坏，请核对；本地稿未更改") from exc


def _asset_indices(data, action, form, research_id):
    if action == "revise":
        entries = [data]
    elif isinstance(data, dict):
        entries = data.get("章节" if form == "公众号长文" else "页面", [])
    else:
        entries = []
    if not isinstance(entries, list):
        return
    for entry in entries:
        if isinstance(entry, dict) and "素材序号" in entry:
            index = entry["素材序号"]
            if type(index) is not int or index < 1:
                raise ValueError("素材序号必须是从 1 开始的整数")
            if not research_id:
                raise ValueError("使用素材须先关联研究档案")


def resume(key=None):
    if key is None:
        found = listing()
        if len(found) != 1:
            return {"提示": "有多份记录，请指定" if found else "没有已保存的本地进度", "记录": found}
        key = found[0]["本地编号"]
    state = _read(key)
    if state["阶段"] == "预览":
        src = _current(_folder(key), state)
        if state["形式"] == "公众号长文":
            state.update(json.loads((src / "article.json").read_text(encoding="utf8")))
        else:
            state.update(页面=json.loads((src / "pages.json").read_text(encoding="utf8")),
                         配文=(src / "配文.md").read_text(encoding="utf8"))
        state["预览"] = str((src / "index.html").absolute())
        if "协作" in state:
            state["预览过期"] = not current_preview(state)
    if "研究编号" in state:
        state["研究资料"] = _research(state["研究编号"])
    return state


def current_preview(state):
    """改动观点、提纲或正文后，旧预览仍可浏览，但不能冒充新版。"""
    if "协作" not in state:
        return True
    from .workflow import ready
    flow = state["协作"]
    versions = flow.get("成果版本", {})
    preview_version = state.get("预览版本") or 0
    return (ready(flow) and _body_current(flow, required="规则快照" in state)
            and all(versions.get(k, 0) <= preview_version for k in ("5", "6", "7"))
            and all(next(x["版本"] for x in reversed(flow["确认"]) if x["步骤"] == n)
                    <= preview_version for n in (5, 6)))


def _body_current(flow, required=False):
    body = flow["成果"].get("7", "")
    if not body.strip():
        return not required
    version = flow.get("成果版本", {}).get("7", 0)
    confirmed = [next(x["版本"] for x in reversed(flow["确认"]) if x["步骤"] == n) for n in (5, 6)]
    return version >= max(*confirmed, flow.get("证据更新版本", 0))


def require_current_preview(state):
    if not current_preview(state):
        raise ValueError("观点、提纲或成文已变，请重新确认并生成当前稿件的预览")


def change(action, data, key=None, version=0, page=None):
    # macOS / Linux 进程间串行更新。新预览和进度均准备好后才切换引用。
    import fcntl

    online_start = action == "start-online"
    starting = action in ("start", "start-online")
    if starting:
        if version != 0 or not isinstance(data, dict) or not {"情报编号", "作者原问", *DEFAULTS} <= data.keys():
            raise ValueError("开始作品需要情报编号、作者原问、品牌、栏目和形式")
        snapshot = data.get("规则快照")
        if "规则快照" in data and snapshot is None:
            raise ValueError("规则快照不能为空")
        if online_start and snapshot is None:
            raise ValueError("线上建稿须先查询并提供规则快照")
        context = {k: data[k] for k in ("本篇要求", "恢复说明", "复核提示") if k in data}
        _context(context)
        if "飞书想法快照" in data:
            _thought_snapshot(data["飞书想法快照"], data["情报编号"])
            context["飞书想法快照"] = deepcopy(data["飞书想法快照"])
        data = {"已确认": "未定", "建议": "无", "待定": "创作方向", "依据": "待核",
                "下一步": "确认选题后讨论策划", **data}
        data.pop("规则快照", None)
        for field in context:
            data.pop(field)
        action = "save"
    if action == "save":
        if not isinstance(data, dict) or not PLAN <= set(data) or set(data) - PLAN - set(DEFAULTS) - {"选题编号", "研究编号"}:
            raise ValueError("方案字段不完整或含有未知字段")
        _fields({k: data[k] for k in PLAN}, PLAN)
        if "选题编号" in data:
            _fields({"选题编号": data["选题编号"]}, {"选题编号"})
        if "研究编号" in data:
            key_value = data["研究编号"]
            if not isinstance(key_value, str) or not re.fullmatch(r"R-[0-9a-f]{20}", key_value):
                raise ValueError("研究编号格式无效")
            _research(key_value)
        identity = {k: data.get(k, v) for k, v in DEFAULTS.items()}
        _identity(identity)
        data = {**data, **identity}
        key = (uid("L", data["情报编号"].strip()) if identity == DEFAULTS else
               uid("L", data["情报编号"].strip(), *identity.values()))
    folder = _folder(key)
    if action == "save":
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (folder / ".lock").is_symlink():
        raise ValueError("锁文件不能是符号链接")
    with (folder / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        exists = (folder / "STATE.md").exists()
        old = _read(key) if exists else {}
        if old.get("阶段") == "已交接":
            raise ValueError("本地稿已封存，请从最新云稿另开修订版")
        if old.get("版本", 0) != version or (not exists and action != "save"):
            raise ValueError("进度已变化或不存在，请先 resume，禁止覆盖")
        if starting and old:
            raise ValueError("作品已存在，请先 resume，禁止重复开始覆盖")
        if (action == "save" and "选题编号" in old and "选题编号" in data
                and old["选题编号"] != data["选题编号"]):
            raise ValueError("已有选题编号，不能更换")
        if (action == "save" and "研究编号" in data and old.get("研究编号") != data["研究编号"]
                and old.get("阶段") == "预览"):
            raise ValueError("已有预览，不能更换研究编号")
        state = {**old, "本地编号": key, "版本": version + 1}
        if action == "save":
            state.update(data)
            if (old and "规则快照" in old and "协作" in old and "5" in old["协作"]["成果"]
                    and any(data[k] != old[k] for k in PLAN - {"下一步"})):
                state["协作"] = deepcopy(old["协作"])
                state["协作"]["证据更新版本"] = state["版本"]
                state["协作"]["待决定"] = "方案已变，请复查核心说明和提纲"
                state["下一步"] = state["协作"]["待决定"]
            if not old:
                state.update(阶段="方案", 预览版本=None)
            if starting:
                state.update(context)
                if snapshot is not None:
                    state["规则快照"] = _resolve_active(snapshot, state)
                from . import workflow
                workflow.apply(state, "step", {"步骤": 1, "内容": data["作者原问"], "待决定": data["下一步"]})
        elif action in ("step", "round"):
            from . import workflow
            workflow.apply(state, action, data)
            workflow.validate(state["协作"])
            state["下一步"] = state["协作"]["待决定"] or "等待作者决定"
        elif action == "bind-snapshot":
            if (not isinstance(data, dict) or set(data) != {"规则快照", "确认"}
                    or data["确认"] is not True):
                raise ValueError("迁移须明确确认并提供规则快照")
            if "规则快照" in old:
                raise ValueError("作品已有规则快照，不能覆盖")
            checked = _resolve_active(data["规则快照"], old)
            backup = folder / f"STATE.v{version}.md"
            if backup.exists() or backup.is_symlink():
                raise ValueError("迁移备份已存在，请人工核对")
            original = (folder / "STATE.md").read_bytes()
            fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as output:
                output.write(original)
            state["规则快照"] = checked
            from . import workflow
            state["协作"] = deepcopy(old.get("协作", workflow.initial()))
            state["协作"]["证据更新版本"] = state["版本"]
            state["协作"]["待决定"] = "规则已迁移，请重新确认核心说明和提纲"
            state["下一步"] = state["协作"]["待决定"]
        elif action == "context":
            if not isinstance(data, dict) or not data or set(data) - {"本篇要求", "恢复说明", "复核提示", "飞书想法快照"}:
                raise ValueError("上下文字段异常")
            _context(data)
            if "飞书想法快照" in data:
                _thought_snapshot(data["飞书想法快照"], old["情报编号"])
            if "本篇要求" in data and "本篇要求" in old and data["本篇要求"] != old["本篇要求"]:
                state.setdefault("本篇要求历史", []).append({"版本": version, "内容": old["本篇要求"]})
            state.update(data)
            if ("本篇要求" in data and data["本篇要求"] != old.get("本篇要求", "")
                    and "协作" in old and "5" in old["协作"]["成果"]):
                state["协作"] = deepcopy(old["协作"])
                state["协作"]["证据更新版本"] = state["版本"]
                state["协作"]["待决定"] = "本篇要求已变，请复查核心说明和提纲"
                state["下一步"] = state["协作"]["待决定"]
        elif action == "seal":
            from .cloud import _document_id
            _fields(data, {"云稿"})
            _document_id(data["云稿"])
            if old["阶段"] != "预览":
                raise ValueError("尚无本地预览，不能交接")
            require_current_preview(old)
            if any(f["阻止交付"] for f in old.get("复核提示", [])):
                raise ValueError("存在阻止交付的复核提示，请先处理")
            state = dict(本地编号=key, 阶段="已交接", 云稿=data["云稿"], 版本=version + 1,
                         **{k: old[k] for k in DEFAULTS})
            for field in ("选题编号", "研究编号", "规则快照", "本篇要求", "本篇要求历史", "恢复说明", "复核提示"):
                if field in old:
                    state[field] = old[field]
        elif action == "revise-caption":
            _fields(data, {"配文"})
            if old["阶段"] != "预览" or old["形式"] != "小红书图文":
                raise ValueError("仅可修改小红书有效预览的配文")
            require_current_preview(old)
            src = _current(folder, old)
            new = folder / f"v{version+1}"
            if new.exists() or new.is_symlink():
                raise ValueError("目标版本已存在，请核对未完成的本地保存")
            with TemporaryDirectory(dir=folder) as stage:
                target = Path(stage) / "output"
                if any(p.is_symlink() for p in src.rglob("*")):
                    raise ValueError("预览包含符号链接，请先核对")
                shutil.copytree(src, target)
                (target / "配文.md").write_text(data["配文"], encoding="utf8")
                for source in src.rglob("*"):
                    if source.is_file() and source.relative_to(src) != Path("配文.md"):
                        if source.read_bytes() != (target / source.relative_to(src)).read_bytes():
                            raise ValueError("预览文件复制不一致")
                target.rename(new)
                state.update(预览版本=version + 1, 下一步="查看本地预览，等待作者决定")
        elif action in ("preview", "revise"):
            from . import local_pages

            if "协作" in old:
                from . import workflow
                if not workflow.ready(old["协作"]):
                    raise ValueError("请先确认作者观点和提纲，再请求制作预览")
                if not _body_current(old["协作"], required="规则快照" in old):
                    raise ValueError("正文不是依据当前确认的内容，请先更新正文")
                if action == "revise" and old["阶段"] == "预览":
                    require_current_preview(old)
            research_id = old.get("研究编号")
            if research_id:
                _research(research_id)
            _asset_indices(data, action, old["形式"], research_id)
            research_kw = {"research_id": research_id} if research_id else {}
            with TemporaryDirectory(dir=folder) as stage:
                target = Path(stage) / "output"
                if old["形式"] == "公众号长文":
                    from . import local_article
                    if action == "preview":
                        local_article.build(target, data, **research_kw)
                    else:
                        if old["阶段"] != "预览":
                            raise ValueError("仅有方案，还没有可修改的章节")
                        local_article.revise(_current(folder, old), target, page, data, **research_kw)
                elif action == "preview":
                    if (not isinstance(data, dict) or set(data) != {"页面", "配文"}
                            or not isinstance(data["配文"], str) or not data["配文"].strip()):
                        raise ValueError("请提供页面和配文")
                    local_pages.build(target, data["页面"], brand=old["品牌"], column=old["栏目"], **research_kw)
                    caption = data["配文"]
                else:
                    if old["阶段"] != "预览":
                        raise ValueError("仅有方案，还没有可修改的图文页")
                    src = _current(folder, old)
                    local_pages.revise(src, target, page, data, brand=old["品牌"], column=old["栏目"], **research_kw)
                    caption = (src / "配文.md").read_text(encoding="utf8")
                if old["形式"] == "小红书图文":
                    (target / "配文.md").write_text(caption, encoding="utf8")
                new = folder / f"v{version+1}"
                if new.exists() or new.is_symlink():
                    raise ValueError("目标版本已存在，请核对未完成的本地保存")
                target.rename(new)
                state.update(阶段="预览", 预览版本=version + 1, 下一步="查看本地预览，等待作者决定")
                if "协作" in state:
                    state["协作"]["待决定"] = state["下一步"]
        else:
            raise ValueError("未知操作")
        _write(folder, state)
        result = dict(本地编号=key, 版本=state["版本"], 阶段=state["阶段"],
                      进度=str((folder / "STATE.md").absolute()))
        if "协作" in state:
            flow = state["协作"]
            result.update(步骤=flow["步骤"], 待决定=flow["待决定"])
            if action == "round":
                research = flow["研究"]
                result.update({k: research[k] for k in ("轮次", "上限", "状态")})
        if state.get("预览版本"):
            result["预览"] = str((_current(folder, state) / "index.html").absolute())
        return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    actions = p.add_subparsers(dest="action", required=True)
    actions.add_parser("list")
    actions.add_parser("resume").add_argument("key", nargs="?")
    actions.add_parser("save").add_argument("--version", type=int, default=0)
    actions.add_parser("start")
    actions.add_parser("start-online")
    for name in ("step", "round", "context", "bind-snapshot", "preview", "revise", "revise-caption", "seal"):
        sub = actions.add_parser(name)
        sub.add_argument("key")
        sub.add_argument("--version", type=int, required=True)
        if name == "revise":
            sub.add_argument("--page", type=int, required=True)
        elif name in ("preview", "seal", "bind-snapshot"):
            sub.add_argument("--confirmed", action="store_true", required=True)
    a = p.parse_args()
    if a.action == "list":
        return listing()
    if a.action == "resume":
        return resume(a.key)
    os.umask(0o077)
    return change(a.action, json.load(sys.stdin), getattr(a, "key", None),
                  getattr(a, "version", 0), getattr(a, "page", None))


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(f"本地操作未完成：{exc}")
