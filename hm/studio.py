"""黄毛主编台。默认只读本地稿，晚间线索只在本次进程内保留。"""

import argparse
import errno
import json
from pathlib import Path
import subprocess
import sys
from threading import Thread

from . import editor, reader, studio_server


def brief(data):
    """只传递开工所需字段。不要把飞书响应、附件或凭据送进浏览器。"""
    if not isinstance(data, dict):
        raise ValueError("开工摘要须为 JSON 对象")
    result = {"日期": str(data.get("日期", "")), "晚上聊": [], "近期随手记": [], "旧笔记回看": []}
    for source, label, total in (("选题会", "选题会", "选题会总数"),
                                 ("候选", "今日待处理", "待处理数"),
                                 ("继续创作", "已定题", "进行中总数")):
        rows = data.get(source, [])
        if not isinstance(rows, list):
            raise ValueError("选题列表格式无效")
        topics = []
        for row in rows[:5]:
            if isinstance(row, dict):
                item = studio_server._take(row, "题目 栏目 载体平台 排期 状态")
                if item.get("题目"):
                    topics.append(item)
        result[label] = topics
        count = data.get(total)
        result[total] = max(len(topics), count if type(count) is int else 0)
    shown = []
    if isinstance(data.get("启用栏目"), list):
        fields = ("品牌", "栏目", "平台", "版本")
        result["启用栏目"] = [{k: r[k] for k in fields} for r in data["启用栏目"]
                            if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in fields)]
    for section in ("晚上聊", "近期随手记", "旧笔记回看"):
        if section == "旧笔记回看":
            shown = []
        rows = data.get(section, [])
        if not isinstance(rows, list):
            raise ValueError("开工线索须为列表")
        for row in rows:
            if len(shown) >= 5:
                break
            if not isinstance(row, dict):
                raise ValueError("开工线索格式无效")
            note = {k: row[k] for k in ("情报编号", "标题", "我的想法", "出处", "中文摘要", "发布日期", "追问", "备注")
                    if isinstance(row.get(k), str) and row[k].strip()}
            if "中文摘要" in note:
                note["中文摘要"] = note["中文摘要"][:180]
            if (editor.PRIVATE.search(" ".join(note.values())) or studio_server._SENSITIVE.search(" ".join(note.values()))
                    or not any(k in note for k in ("标题", "我的想法", "备注"))):
                continue
            url = reader._safe_url(row.get("原始链接")) if isinstance(row.get("原始链接"), str) else ""
            if url and studio_server._take({"出处": url}, "出处"):
                note["原始链接"] = url
            note.setdefault("追问", "原始材料能回答你的问题吗？" if note.get("我的想法")
                            else "哪条原始证据值得核对？")
            result[section].append(note)
            shown.append(note)
    shown = result["晚上聊"]
    more = data.get("其余标记数", 0)
    result["其余标记数"] = more if type(more) is int and more > 0 else 0
    if shown:
        recommendation = data.get("推荐")
        if (isinstance(recommendation, str) and recommendation.strip() and not editor.PRIVATE.search(recommendation)
                and not studio_server._SENSITIVE.search(recommendation) and len(shown) == len(data.get("晚上聊", []))):
            result["推荐"] = recommendation
            number = data.get("推荐序号", 1)
            result["推荐序号"] = number if type(number) is int and 1 <= number <= len(shown) else 1
        else:
            note = max(shown, key=lambda x: (bool(x.get("我的想法")), bool(x.get("原始链接"))))
            result["推荐序号"] = shown.index(note) + 1
            reason = "有你的原话" if note.get("我的想法") else "按标记顺序"
            if note.get("原始链接"):
                reason += "，有原文可核"
            result["推荐"] = f"建议先聊第 {shown.index(note) + 1} 条（{reason}）"
    return result


def read_tonight():
    try:
        proc = subprocess.run(["bash", "scripts/desktop.sh"], cwd=Path(__file__).resolve().parents[1],
                              capture_output=True, text=True, timeout=90)
        if proc.returncode == 0:
            return brief(json.loads(proc.stdout))
        if "钥匙串" in proc.stderr or "环境变量" in proc.stderr:
            return {"错误": "飞书凭据不可用。请检查本机环境变量或钥匙串。"}
    except subprocess.TimeoutExpired:
        return {"错误": "飞书读取超时，仍可继续本地稿。"}
    except (ValueError, OSError):
        pass
    return {"错误": "飞书暂时未连接。请在对话里说「重新读取飞书」，本地稿仍可打开。"}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=8766, help="本机端口，0 表示自动分配")
    p.add_argument("--open", action="store_true", help="在默认浏览器中打开")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--tonight", action="store_true", help="启动后只读一次飞书开工线索")
    mode.add_argument("--brief", action="store_true", help="从标准输入读取含追问和推荐的开工 JSON，不联网")
    args = p.parse_args(argv)
    if not 0 <= args.port <= 65535:
        p.error("端口须在 0 至 65535 之间")
    snapshot = None
    if args.brief:
        snapshot = brief(json.load(sys.stdin))
    if args.tonight:
        # 网络、认证和钥匙串等待均不阻塞本地续稿。轮询页面不会再次访问飞书。
        snapshot = {"提示": "正在读取飞书，已保存的作品可先打开。"}

        def fetch():
            nonlocal snapshot
            snapshot = read_tonight()

        Thread(target=fetch, daemon=True).start()
    try:
        studio_server.serve(args.port, lambda: snapshot, args.open)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            p.error("端口已占用，请使用已打开的主编台，或加 --port 0 自动分配端口")
        raise


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError):
        sys.exit("主编台未启动，请检查端口、目录或开工数据格式。")
