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


def test_brief_notes_never_become_recommendations():
    notes = {"近期随手记": [{"备注": "想法"}], "旧笔记回看": [{"我的想法": "只读"}]}
    result = studio.brief({**notes, "推荐": "别推笔记"})
    assert "推荐" not in result and not result["晚上聊"]
    assert result["旧笔记回看"][0]["我的想法"] == "只读"
    result = studio.brief({**notes, "晚上聊": [{"标题": "第一条"}, {"标题": "第二条", "我的想法": "单位？"}]})
    assert result["推荐序号"] == 2 and "第 2 条" in result["推荐"]


def test_glossary_actual_template_and_delivery_controls(tmp_path, monkeypatch):
    from hm import columns, studio_server
    from hm.store import Store

    monkeypatch.chdir(tmp_path)
    db = Store()
    columns.seed(db)
    active = columns.load_desktop(db, "黄毛小剧场", "小红书", "xhs")
    monkeypatch.setattr(register, "main", lambda argv: active)
    start = {**session.DEFAULTS, "情报编号": "test", "作者原问": "低困惑度代表回答可信吗？",
             "栏目": "黄毛小剧场", "规则快照": active, "本篇要求": "科普新闻，保留一个算例"}
    saved = session.change("start-online", start)
    key = saved["本地编号"]

    def send(action, data):
        saved.update(session.change(action, data, key, saved["版本"]))

    def step(n, content, yes=False):
        send("step", {"步骤": n, "内容": content, "待决定": "复核单位", "确认": yes})

    for n, text in enumerate(["读者想读懂指标", "只看定义和误用", "简化示例，假设单独计分"], 2):
        step(n, text)
    step(5, "衡量预测文字，不直接判断事实", True)
    step(6, "新闻、算例、误用", True)
    step(7, "概率为一半时，单次困惑度为 2。")
    send("preview", {"页面": [{"title": "读懂困惑度", "body": "假设单独计分"}], "配文": "单次算例"})
    assert session.listing()[0]["标题"] == "读懂困惑度"
    send("context", {"复核提示": [{"位置": "配文", "原因": "核对单位", "影响范围": "标题", "阻止交付": True}]})
    state = session.resume(key)
    view = studio_server.project(state)
    assert view["规则快照"] == {"版本": "1", "协作方式": "解释型"}
    assert view["协作"]["研究"]["轮次"] == 0
    assert "预览" not in view and "规范路径" not in str(view)
    with pytest.raises(ValueError, match="阻止交付"):
        register.draft(db, key, saved["版本"], "topic")
    with pytest.raises(ValueError, match="阻止交付"):
        send("step", {"步骤": 10, "内容": "交付", "待决定": "", "跳过": True})
    send("context", {"复核提示": []})
    step(4, "新材料改变结论")
    assert session.resume(key)["预览过期"]
    with pytest.raises(ValueError, match="确认"):
        step(7, "不可使用原确认")
    assert "标题" not in session.listing()[0]


def test_project_nested_material_is_allowlisted():
    from hm.studio_server import project
    result = project({"预览": "/tmp/hidden", "建议": "保密资料", "本篇要求": "笔记 /Users/a/s",
                      "研究资料": {"问题": "问题", "证据": [{"事实": "可查", "附件": "不返回",
                                                     "出处": "https://example.org/?token=a"}]},
                      "页面": [{"title": "首图", "素材序号": 2}], "本篇要求历史": ["历史"]})
    assert result["研究资料"]["证据"] == [{"事实": "可查"}]
    assert result["页面"] == [{"title": "首图"}]
    assert not {"预览", "建议", "本篇要求", "本篇要求历史"} & result.keys()


def test_brief_includes_only_safe_editorial_decisions():
    brief = studio.brief({
        "选题会": [{"题目": "怎样挑选？", "栏目": "AI选型指导", "单一主线": "内部全文", "编号": "hide-me"},
                 {"题目": "保密笔记"}, {"题目": "路径 /tmp/private"}],
        "选题会总数": 3,
        "候选": [{"题目": "待处理题目", "素材编号": "hide-me"}],
        "继续创作": [{"题目": "发布前", "排期": "2027-01-02 11:00"}],
        "晚上聊": [{"标题": "公开标题", "原始链接": "https://example.org/?token=private"}],
    })
    assert brief["选题会"] == [{"题目": "怎样挑选？", "栏目": "AI选型指导"}]
    assert brief["选题会总数"] == 3 and brief["今日待处理"] == [{"题目": "待处理题目"}]
    assert brief["已定题"][0]["排期"] == "2027-01-02 11:00"
    assert not any(value in str(brief) for value in ("hide-me", "private", "内部全文"))
