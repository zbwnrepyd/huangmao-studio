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


def test_article_identity_preview_and_revision(tmp_path):
    default = run(tmp_path, "save", payload=PLAN)
    article_plan = {**PLAN, "品牌": "AI Startups", "栏目": "AI初创图鉴", "形式": "公众号长文"}
    article = run(tmp_path, "save", payload=article_plan)
    other_column = run(tmp_path, "save", payload={**article_plan, "栏目": "观察"})
    assert len({default["本地编号"], article["本地编号"], other_column["本地编号"]}) == 3
    key = article["本地编号"]
    assert {k: run(tmp_path, "resume", key)[k] for k in ("品牌", "栏目", "形式")} == {
        "品牌": "AI Startups", "栏目": "AI初创图鉴", "形式": "公众号长文"}
    assert all(all(k in item for k in ("品牌", "栏目", "形式")) for item in run(tmp_path, "list"))
    draft = {"标题": "标题<script>alert(1)</script>", "章节": [
        {"title": "一", "body": "第一节"}, {"title": "二", "body": "第二节"},
        {"title": "三", "body": "第三节"}]}
    first = run(tmp_path, "preview", key, "--version", "1", "--confirmed", payload=draft)
    html = Path(first["预览"]).read_text()
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert "default-src 'none'" in html
    assert (Path(first["预览"]).parent / "正文.md").is_file()
    assert run(tmp_path, "resume", key)["章节"] == draft["章节"]
    updated = {"title": "改第二节", "body": "新正文"}
    second = run(tmp_path, "revise", key, "--version", "2", "--page", "2", payload=updated)
    restored = run(tmp_path, "resume", key)
    assert restored["标题"] == draft["标题"]
    assert restored["章节"] == [draft["章节"][0], updated, draft["章节"][2]]
    assert second["版本"] == 3
    run(tmp_path, "revise", key, "--version", "2", "--page", "2", payload=updated, error=True)
    run(tmp_path, "revise", key, "--version", "3", "--page", "4", payload=updated, error=True)
    assert run(tmp_path, "resume", key) == restored
    run(tmp_path, "seal", key, "--version", "3", "--confirmed", payload={"云稿": "https://sample.feishu.cn/docx/sample"})
    assert run(tmp_path, "resume", key)["形式"] == "公众号长文"
    assert "封存" in run(tmp_path, "save", "--version", "4", payload=article_plan, error=True)


def test_old_state_is_read_with_default_identity(tmp_path):
    saved = run(tmp_path, "save", payload=PLAN)
    path = Path(saved["进度"])
    raw = path.read_text()
    for line in ('  "品牌": "黄毛 Benchmark",\n', '  "栏目": "评测拆解",\n', '  "形式": "小红书图文",\n'):
        raw = raw.replace(line, "")
    path.write_text(raw)
    restored = run(tmp_path, "resume", saved["本地编号"])
    assert restored["形式"] == "小红书图文" and restored["品牌"] == "黄毛 Benchmark"
    again = run(tmp_path, "save", "--version", "1", payload=PLAN)
    assert again["本地编号"] == saved["本地编号"]


def test_nondefault_image_and_topic_identity(tmp_path):
    plan = {**PLAN, "品牌": "AI Startups", "栏目": "创业<script>", "选题编号": "T-123"}
    saved = run(tmp_path, "save", payload=plan)
    key = saved["本地编号"]
    assert run(tmp_path, "list")[0]["选题编号"] == "T-123"
    without_topic = {k: v for k, v in plan.items() if k != "选题编号"}
    run(tmp_path, "save", "--version", "1", payload=without_topic)
    assert run(tmp_path, "resume", key)["选题编号"] == "T-123"
    assert "不能更换" in run(tmp_path, "save", "--version", "2", payload={**plan, "选题编号": "T-456"}, error=True)
    preview = run(tmp_path, "preview", key, "--version", "2", "--confirmed", payload=DRAFT)
    html = Path(preview["预览"]).read_text()
    assert "AI Startups" in html and "创业&lt;script&gt;" in html and "创业<script>" not in html
    revised = run(tmp_path, "revise", key, "--version", "3", "--page", "2", payload=PAGE)
    assert "AI Startups" in Path(revised["预览"]).read_text()
    assert (Path(preview["预览"]).parent / "01.png").read_bytes() == (Path(revised["预览"]).parent / "01.png").read_bytes()
    assert (Path(preview["预览"]).parent / "02.png").read_bytes() != (Path(revised["预览"]).parent / "02.png").read_bytes()
    run(tmp_path, "seal", key, "--version", "4", "--confirmed", payload={"云稿": "https://sample.feishu.cn/docx/sample"})
    assert run(tmp_path, "resume", key)["选题编号"] == "T-123"
    run(tmp_path, "save", payload={**PLAN, "选题编号": " "}, error=True)
