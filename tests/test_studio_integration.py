"""十步创作跨进程验收，不接触真实飞书、浏览器或作者文件。"""
import json
from pathlib import Path

import pytest

from hm import register, session, studio
from tests.test_four_stages import cli


START = {**session.DEFAULTS, "形式": "公众号长文", "情报编号": "example", "作者原问": "AI 写作指纹能说明什么？"}


def test_end_to_end_author_decisions_and_stale_preview(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    saved = cli(tmp_path, "hm.session", "start", payload=START)
    key = saved["本地编号"]

    def send(action, data, *extra, ok=True):
        result = cli(tmp_path, "hm.session", action, key, "--version", str(saved["版本"]),
                     *extra, payload=data, ok=ok)
        if ok:
            saved.update(result)
        else:
            assert saved["版本"] == session.resume(key)["版本"]

    def step(number, content, confirm=False, ok=True):
        send("step", {"步骤": number, "内容": content, "待决定": "待作者决定", "确认": confirm}, ok=ok)

    assert saved["步骤"] == 1
    step(2, "标题与封面")
    cli(tmp_path, "hm.session", "step", key, "--version", "1",
        payload={"步骤": 2, "内容": "旧对话", "待决定": ""}, ok=False)
    send("round", {"动作": "计划", "问题": ["是否有中文样本？"]})
    assert saved["步骤"] == 3
    send("round", {"动作": "计划", "问题": ["样本语言？"]})
    step(3, "只查语言范围", True)
    send("round", {"动作": "开始", "范围": ["R01"]})
    assert saved["步骤"] == 4
    step(5, "不能悄悄越过进行中的研究", ok=False)
    send("round", {"动作": "交回", "停止": True, "结果": [{
        "编号": "R01", "问题": "样本语言？", "回答": "未知", "反证": "未找到", "待核": "中文样本",
        "证据": [{"事实": "未列语言", "位置": "表 1", "局限": "仅此表", "出处": "https://example.org/"}]
    }]})
    step(5, "不外推到中文", True)
    step(6, "案例在前")
    step(7, "未确认不能写", ok=False)
    step(6, "案例在前", True)
    step(7, "正文")
    draft = {"标题": "写作指纹", "章节": [{"title": "样本", "body": "正文"}]}
    send("preview", draft, "--confirmed")
    path = Path(saved["预览"])
    assert path.exists() and "待作者决定" not in path.read_text()
    step(8, "视觉说明")
    step(9, "核稿结论")
    step(10, "交付清单")
    restored = cli(tmp_path, "hm.session", "resume", key)
    assert restored["协作"]["步骤"] == 10 and not restored["预览过期"]
    assert restored["协作"]["研究"]["轮次"] == 1
    assert restored["协作"]["确认"][-1]["内容"] == "案例在前"
    send("round", {"动作": "开始", "范围": ["R01"]}, ok=False)
    step(7, "手改的正文")
    assert session.resume(key)["预览过期"]
    with pytest.raises(ValueError, match="预览"):
        register.draft(None, key, saved["版本"], "example")
    cloud = {"云稿": "https://example.feishu.cn/docx/abc"}
    send("seal", cloud, "--confirmed", ok=False)
    draft["章节"][0]["body"] = "手改的正文"
    send("preview", draft, "--confirmed")
    assert not session.resume(key)["预览过期"]
    send("seal", cloud, "--confirmed")
    assert session.resume(key)["阶段"] == "已交接"
    step(8, "封存后拒绝修改", ok=False)


def test_interrupt_preserves_slot_and_only_explicit_extra(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    key = session.change("start", START)["本地编号"]
    session.change("step", {"步骤": 2, "内容": "标题", "待决定": "范围"}, key, 1)
    session.change("round", {"动作": "计划", "问题": ["问题"]}, key, 2)
    session.change("round", {"动作": "开始", "范围": ["R01"]}, key, 3)
    session.change("round", {"动作": "中止"}, key, 4)
    research = session.resume(key)["协作"]["研究"]
    assert research["轮次"] == 1 and "中止" in research["停止原因"]
    for action in ({"动作": "开始", "范围": ["R01"]}, {"动作": "计划", "问题": ["改名"]}):
        with pytest.raises(ValueError):
            session.change("round", action, key, 5)
    session.change("round", {"动作": "加一轮", "范围": ["R01"], "作者指令": "只给 R01 加一轮"}, key, 5)
    assert session.resume(key)["协作"]["研究"]["轮次"] == 2


def test_brief_limits_notes_and_strips_private_data():
    brief = studio.brief({"晚上聊": [{"标题": "保密记录"}, {"我的想法": "作者原话", "附件": "不传",
                       "原始链接": "https://example.org/a?key=secret"}],
                       "近期随手记": [{"备注": str(i)} for i in range(8)]})
    assert len(brief["近期随手记"]) == 4
    assert brief["晚上聊"][0]["我的想法"] == "作者原话"
    assert "推荐" in brief and all("追问" in n for n in brief["晚上聊"] + brief["近期随手记"])
    assert not any(v in json.dumps(brief, ensure_ascii=False) for v in ("不传", "保密记录", "secret"))
