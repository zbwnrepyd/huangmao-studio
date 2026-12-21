"""首周本地试稿。显式保存才落盘，读取与生成预览均不连接飞书。"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .store import uid

ROOT = Path("runtime") / "work"
PLAN = {"情报编号", "作者原问", "已确认", "建议", "待定", "依据", "下一步"}
HEADING = "# 黄毛 Benchmark · 评测拆解 · 小红书图文\n\n"
FENCE = chr(96) * 3
DEFAULTS = {"品牌": "黄毛 Benchmark", "栏目": "评测拆解", "形式": "小红书图文"}
CN = timezone(timedelta(hours=8))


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
        identity = {k: data.get(k, v) for k, v in DEFAULTS.items()}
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
        if data["阶段"] == "已交接":
            from .cloud import _document_id
            _document_id(data["云稿"])
        else:
            _fields({k: data[k] for k in PLAN}, PLAN)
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
    if "研究编号" in state:
        state["研究资料"] = _research(state["研究编号"])
    return state


def change(action, data, key=None, version=0, page=None):
    # macOS / Linux 进程间串行更新。新预览和进度均准备好后才切换引用。
    import fcntl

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
        if (action == "save" and "选题编号" in old and "选题编号" in data
                and old["选题编号"] != data["选题编号"]):
            raise ValueError("已有选题编号，不能更换")
        if (action == "save" and "研究编号" in data and old.get("研究编号") != data["研究编号"]
                and old.get("阶段") == "预览"):
            raise ValueError("已有预览，不能更换研究编号")
        state = {**old, "本地编号": key, "版本": version + 1}
        if action == "save":
            state.update(data)
            if not old:
                state.update(阶段="方案", 预览版本=None)
        elif action == "seal":
            from .cloud import _document_id
            _fields(data, {"云稿"})
            _document_id(data["云稿"])
            if old["阶段"] != "预览":
                raise ValueError("尚无本地预览，不能交接")
            state = dict(本地编号=key, 阶段="已交接", 云稿=data["云稿"], 版本=version + 1,
                         **{k: old[k] for k in DEFAULTS})
            for field in ("选题编号", "研究编号"):
                if field in old:
                    state[field] = old[field]
        elif action in ("preview", "revise"):
            from . import local_pages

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
        else:
            raise ValueError("未知操作")
        _write(folder, state)
        result = dict(本地编号=key, 版本=state["版本"], 阶段=state["阶段"],
                      进度=str((folder / "STATE.md").absolute()))
        if state.get("预览版本"):
            result["预览"] = str((_current(folder, state) / "index.html").absolute())
        return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    actions = p.add_subparsers(dest="action", required=True)
    actions.add_parser("list")
    actions.add_parser("resume").add_argument("key", nargs="?")
    actions.add_parser("save").add_argument("--version", type=int, default=0)
    for name in ("preview", "revise", "seal"):
        sub = actions.add_parser(name)
        sub.add_argument("key")
        sub.add_argument("--version", type=int, required=True)
        if name == "revise":
            sub.add_argument("--page", type=int, required=True)
        else:
            sub.add_argument("--confirmed", action="store_true", required=True)
    a = p.parse_args()
    if a.action == "list":
        return listing()
    if a.action == "resume":
        return resume(a.key)
    os.umask(0o077)
    return change(a.action, json.load(sys.stdin), getattr(a, "key", None),
                  a.version, getattr(a, "page", None))


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(f"本地操作未完成：{exc}")
