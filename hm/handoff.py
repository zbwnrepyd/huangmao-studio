"""只读合并一次开工快照与本地未交接稿。"""
import argparse
import json
import sys
from pathlib import Path

from . import editor, session

PRIVATE_TITLE = "保密标记，请在飞书原记录查看"


def _private(*values):
    return any(editor.PRIVATE.search(str(v or "")) for v in values)


def _short(state, notes=None):
    title = state.get("标题") or state.get("作者原问") or "未命名作品"
    note = (notes or {}).get(state.get("情报编号"))
    if note and _safe_note(note).get("标题") == PRIVATE_TITLE:
        title = PRIVATE_TITLE
    elif _private(title):
        title = "保密内容，请查看本地原稿"
    else:
        title = " ".join(str(title).split())[:40]
    return {k: v for k, v in {"本地编号": state.get("本地编号"), "标题": title,
                               "阶段": state.get("阶段"), "步骤": state.get("步骤")}.items() if v is not None}


def _notes(snapshot):
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("晚上聊"), list):
        raise ValueError("开工 JSON 缺少晚上聊列表")
    found = {}
    for item in snapshot["晚上聊"]:
        if not isinstance(item, dict) or not isinstance(item.get("情报编号"), str) or not item["情报编号"].strip():
            raise ValueError("晚上聊存在无效情报编号")
        key = item["情报编号"]
        if key in found:
            raise ValueError("晚上聊存在重复情报编号，请核对")
        if "我的想法" in item and not isinstance(item["我的想法"], str):
            raise ValueError("我的想法须为文本")
        found[key] = item
    return found


def _safe_note(item):
    if item.get("标题") == PRIVATE_TITLE or _private(item.get("标题"), item.get("我的想法")):
        return {"情报编号": item["情报编号"], "标题": PRIVATE_TITLE, "提示": "在飞书原记录中处理"}
    return {k: item[k] for k in ("情报编号", "标题", "我的想法") if k in item}


def _selected(state, note, online, incomplete=False):
    if note and _safe_note(note).get("标题") == PRIVATE_TITLE:
        return {"类型": "续稿", "作品": {"本地编号": state.get("本地编号"), "标题": PRIVATE_TITLE},
                "想法核对": {"状态": "保密", "提示": "在飞书原记录中处理，不复述内容"}}
    result = {"类型": "续稿", "作品": _short(state)}
    fields = ("作者原问", "已确认", "建议", "待定", "下一步")
    flow = state.get("协作", {})
    topic = flow.get("成果", {}).get("1")
    recap = state.get("恢复说明")
    if _private(*(state.get(k) for k in fields), topic, recap):
        result["提示"] = "本地稿含保密或授权不明内容，请在本地原稿查看"
    else:
        progress = {k: state[k] for k in fields if k in state and state[k] not in ("无", "未定")}
        if topic:
            progress["当前选题"] = topic
        if recap:
            progress["恢复说明"] = recap
        if state.get("阶段") == "预览" and flow:
            progress["预览过期"] = not session.current_preview(state)
        result["当前进度"] = progress
    if not online:
        result["想法核对"] = {"状态": "未获取", "提示": "本次未读取飞书，无法判断手机是否有新内容"}
        return result
    if note is None:
        result["想法核对"] = {"状态": "未匹配", "提示": "尚有标记页未读取，不能判断手机是否更新" if incomplete else "当前开工页没有同编号的标记，不能判断手机是否更新"}
        return result
    old = state.get("飞书想法快照")
    if not isinstance(old, dict) or old.get("情报编号") != note["情报编号"] or not isinstance(old.get("我的想法"), str) or "我的想法" not in note:
        result["想法核对"] = {"状态": "无可比快照", "当前想法": note.get("我的想法", ""),
                             "提示": "无法判断是否新增；作者原问不等同于飞书想法，请核对原记录"}
    elif _private(old["我的想法"]):
        result["想法核对"] = {"状态": "保密", "提示": "旧想法含保密或授权不明内容，请在原记录核对"}
    elif old["我的想法"] != note["我的想法"]:
        result["想法核对"] = {"状态": "有变化", "原想法": old["我的想法"], "当前想法": note["我的想法"],
                             "提示": "请决定是补材料还是修改主线；旧决定保持不变"}
    else:
        result["想法核对"] = {"状态": "未变化"}
    return result


def handoff(snapshot, states, *, named=None, online=True):
    """合并桌面 today 字典和完整本地状态；只返回结果，不修改数据。

    online=False 表示未取得远端快照；named 为本地编号、完整情报编号或完整标题。
    """
    pages = snapshot if isinstance(snapshot, list) else [snapshot]
    notes = {}
    incomplete = False
    if online:
        for page in pages:
            page_notes = _notes(page)
            if notes.keys() & page_notes.keys():
                raise ValueError("跨页存在重复情报编号，请核对")
            notes.update(page_notes)
        incomplete = any(page.get("下一页") or page.get("其余标记数", 0) for page in pages[-1:])
        if not pages or any(page.get("数据来源") != "飞书" for page in pages):
            online = False
            notes = {}
    if not isinstance(states, list) or any(not isinstance(s, dict) for s in states):
        raise ValueError("本地进度须为列表")
    unfinished = [s for s in states if s.get("阶段") != "已交接"]
    if named:
        matches = [s for s in unfinished if named in (s.get("本地编号"), s.get("情报编号"), s.get("标题"), s.get("作者原问"))]
        if len(matches) > 1:
            return {"类型": "请选择作品", "作品": [_short(s, notes) for s in matches]}
        if matches:
            state = matches[0]
            return _selected(state, notes.get(state.get("情报编号")), online, incomplete)
        note_matches = [item for key, item in notes.items() if named == key or (named == item.get("标题") and _safe_note(item).get("标题") != PRIVATE_TITLE)]
        if len(note_matches) > 1:
            return {"类型": "请选择线索", "线索": [_safe_note(item) for item in note_matches]}
        if note_matches:
            item = note_matches[0]
            return _new(_safe_note(item), item)
        return {"类型": "未找到", "提示": "未在已读范围找到指定编号" + ("；尚有标记页未读取" if incomplete else "") }
    if len(unfinished) > 1:
        return {"类型": "请选择作品", "作品": [_short(s, notes) for s in unfinished]}
    if unfinished:
        state = unfinished[0]
        return _selected(state, notes.get(state.get("情报编号")), online, incomplete)
    for item in notes.values():
        safe = _safe_note(item)
        if safe.get("标题") != PRIVATE_TITLE:
            return _new(safe, item)
    return {"类型": "暂无推荐", "提示": "当前没有未交接稿或可用的已标记情报" if online else "当前没有未交接稿；未读取飞书"}


def _new(item, original):
    if item.get("标题") == PRIVATE_TITLE:
        return {"类型": "保密", "提示": "在飞书原记录中处理"}
    result = {"类型": "推荐线索", "线索": item, "提示": "仅供讨论；开始新稿须作者明确授权"}
    if isinstance(original.get("我的想法"), str):
        result["新稿可用的飞书想法快照"] = {"情报编号": original["情报编号"], "我的想法": original["我的想法"]}
    return result


def local_states():
    states = []
    for item in session.listing():
        if item.get("阶段") == "已交接":
            continue
        try:
            state = session._read(item["本地编号"])
            state.update({k: item[k] for k in ("标题", "步骤") if k in item})
            states.append(state)
        except (OSError, ValueError):
            states.append(item)
    return states


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读接续飞书开工快照和本地稿")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", action="append", help="开工 JSON 文件；可多次指定以合并各页，- 表示标准输入")
    source.add_argument("--offline", action="store_true", help="仅查看本地稿，不声称取得飞书新内容")
    parser.add_argument("--named", help="明确指定完整本地编号、情报编号或标题")
    args = parser.parse_args(argv)
    try:
        snapshot = None
        if not args.offline:
            if args.input.count("-") > 1:
                raise ValueError("标准输入只能使用一次")
            snapshot = [json.load(sys.stdin) if path == "-" else json.loads(Path(path).read_text(encoding="utf-8-sig")) for path in args.input]
        result = handoff(snapshot, local_states(), named=args.named, online=not args.offline)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, UnicodeError) as exc:
        reason = "文件无法读取" if isinstance(exc, OSError) else "输入不是有效的开工 JSON 或快照格式不符"
        print(f"无法接续：{reason}；以下仅为本地进度。", file=sys.stderr)
        try:
            print(json.dumps(handoff(None, local_states(), named=args.named, online=False), ensure_ascii=False, indent=2))
        except (ValueError, OSError):
            print("本地进度也无法读取，请人工核对。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
