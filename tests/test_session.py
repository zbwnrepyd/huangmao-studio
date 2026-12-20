"""从干净进程恢复，无 Codex 历史、飞书访问或真实凭据。"""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from hm import session

PLAN = {
    "情报编号": "i-1", "作者原问": "引用是否可靠？", "已确认": "解释指标",
    "建议": "按引用准确率排序", "待定": "需要展示引用量吗？",
    "依据": "https://example.org/table 表 1（演示）", "下一步": "请作者确认方案",
}
PAGES = [{"title": f"第 {n} 页", "body": "只作本地演练。"} for n in range(1, 5)]
DRAFT = {"页面": PAGES, "配文": "这是试稿，不要发布。"}
PAGE = {"title": "只改此页", "body": "引用是否支持这句话？"}


def run(folder, *args, payload=None, error=False):
    repo = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "hm.session", *args], cwd=folder,
        input=json.dumps(payload, ensure_ascii=False), text=True, capture_output=True,
        env={"PYTHONPATH": str(repo), "PATH": os.environ["PATH"], "HM_MODE": "feishu"},
    )
    if error:
        assert proc.returncode and not proc.stdout and "Traceback" not in proc.stderr
        return proc.stderr
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_resume_and_edit_across_clean_processes(tmp_path):
    assert run(tmp_path, "list") == [] and not (tmp_path / "runtime").exists()
    saved = run(tmp_path, "save", payload=PLAN)
    key = saved["本地编号"]
    path = Path(saved["进度"])
    assert path.name == "STATE.md" and not path.stat().st_mode & 0o077
    assert not list(tmp_path.rglob("*.png"))
    restored = run(tmp_path, "resume")
    assert restored["阶段"] == "方案" and "页面" not in restored
    assert all(restored[k] == v for k, v in PLAN.items())
    assert "仅有方案" in run(tmp_path, "revise", key, "--version", "1", "--page", "3",
                            payload=PAGE, error=True)
    run(tmp_path, "preview", key, "--version", "1", payload=DRAFT, error=True)
    first = run(tmp_path, "preview", key, "--version", "1", "--confirmed", payload=DRAFT)
    before = Path(first["预览"]).parent
    assert first["版本"] == 2
    assert "进度已变化" in run(tmp_path, "save", payload=PLAN, error=True)
    updated = dict(PLAN, 下一步="改第三页")
    run(tmp_path, "save", "--version", "2", payload=updated)
    assert run(tmp_path, "resume", key)["页面"] == PAGES
    second = run(tmp_path, "revise", key, "--version", "3", "--page", "3", payload=PAGE)
    after = Path(second["预览"]).parent
    assert before != after
    for i in range(1, 5):
        file = f"{i:02d}.png"
        assert ((before / file).read_bytes() == (after / file).read_bytes()) == (i != 3)
    restored = run(tmp_path, "resume", key)
    assert restored["页面"] == [*PAGES[:2], PAGE, PAGES[3]]
    assert restored["配文"] == DRAFT["配文"]
    assert restored["建议"] == PLAN["建议"] and restored["已确认"] == PLAN["已确认"]
    # 回到旧对话、页码越界、无效云稿均不移动当前指针。
    run(tmp_path, "revise", key, "--version", "3", "--page", "2", payload=PAGE, error=True)
    run(tmp_path, "revise", key, "--version", "4", "--page", "5", payload=PAGE, error=True)
    run(tmp_path, "seal", key, "--version", "4", "--confirmed",
        payload={"云稿": "https://example.com/docx/bad"}, error=True)
    assert run(tmp_path, "resume", key) == restored
    url = "https://sample.feishu.cn/docx/sample"
    run(tmp_path, "seal", key, "--version", "4", "--confirmed", payload={"云稿": url})
    assert run(tmp_path, "resume")["云稿"] == url
    assert "页面" not in run(tmp_path, "resume")
    assert "封存" in run(tmp_path, "save", "--version", "5", payload=PLAN, error=True)


def test_ambiguous_missing_and_invalid_state(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    session.change("save", PLAN)
    other = session.change("save", dict(PLAN, 情报编号="i-2"))
    result = session.resume()
    assert len(result["记录"]) == 2 and "指定" in result["提示"]
    path = Path(other["进度"])
    path.write_text("未保存完整")
    with pytest.raises(ValueError, match="格式异常"):
        session.change("save", dict(PLAN, 情报编号="i-2"), version=1)
    assert path.read_text() == "未保存完整"
    assert any("无法读取" in r["阶段"] for r in session.listing())
    with pytest.raises(ValueError):
        session.resume("../../fake")


def test_skip_symlink_and_incomplete_plan(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError):
        session.change("save", {**PLAN, "原文": "不能附带额外信息"})
    (tmp_path / "runtime").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="符号链接"):
        session.change("save", PLAN)
