import shutil

import pytest
from hm import desk, intake, work, columns, cloud
from hm.store import Store, SCHEMA, QUESTIONS
from tests.test_work import MemoryRemote


def ready(remote=None):
    db = Store(remote=remote)
    intake.seed(db)
    columns.seed(db)
    db.put(
        "情报库",
        "i",
        标题="TestBench research",
        状态="待处理",
        原始链接="https://example.com/test",
    )
    key = work.propose(
        db,
        [
            dict(
                题目="TestBench 如何测试？",
                评测="TestBench",
                情报编号="i",
                H=3,
                K=3,
                R=2,
                理由="测试",
                黄毛切入角度="真实场景差异",
            )
        ],
    )[0]
    assert "栏目" not in db.require("选题库", key)
    assert desk.today(db)["候选"][0]["编号"] == key
    db.put("选题库", key, 状态="已选", 常青=True)
    return db, key


def decision(mode, platform, column):
    return dict(
        制作模式=mode,
        平台=platform,
        栏目=column,
        黄毛切入角度="真实场景差异",
        核心观点="环境影响表现",
        入选素材="图一",
        行文大纲="先讲场景再讲方法",
        下一步="出稿",
    )


def copy():
    return {q: "有待进一步验证" for q in QUESTIONS} | dict(
        标题="TestBench 测什么",
        正文="测试正文",
        备选标题="标题二\n标题三",
        出处="https://example.com/test",
    )


@pytest.mark.parametrize(
    "mode,platform,column,minutes",
    [("深度", "公众号", "AI选型指导", 240), ("快速", "小红书", "黄毛小剧场", 60)],
)
def test_modes_and_child(mode, platform, column, minutes):
    db, t = ready()
    assert len(SCHEMA) == 18
    db.save()
    plan = desk.plan(db, t, mode, platform, column)
    assert not db.changes and sum(plan["分钟"].values()) == minutes
    desk.decide(db, t, decision(mode, platform, column))
    w = work.draft(db, t, platform, copy())
    work.approve(db, w)
    assert db.require("选题库", t)["可发存稿"]
    child = desk.derive(db, w, "下一篇")
    assert child == desk.derive(db, w, "下一篇")
    c = db.require("选题库", child)
    assert c["关联母稿"] == w and c["情报编号"] == "i"
    assert c["状态"] == "待处理" and not c["已核实"] and not c.get("栏目")
    assert db.require("选题库", t)["已核实"]
    assert (
        desk.plan(db, child, "快速", "小红书", "黄毛小剧场")["母稿"]["正文"] == "测试正文"
    )


def test_manual_cloud_authority_no_sync(monkeypatch, tmp_path):
    db, t = ready(MemoryRemote())
    desk.decide(db, t, decision("深度", "公众号", "AI选型指导"))
    key = work.draft(db, t, "公众号", copy())
    with pytest.raises(ValueError, match="云稿链接"):
        work.approve(db, key)
    db.put("选题库", t, 云稿链接="https://demo.feishu.cn/docx/abc")
    doc = dict(标题="TestBench 云端版", 正文="手动定稿", 版本="1")
    monkeypatch.setattr(cloud, "read", lambda api, url: doc)
    db.save()
    db = Store(remote=db.remote)
    work.approve(db, key)
    db.save()
    folder = work.export(db, key, tmp_path)
    assert "手动定稿" in (folder / "正文.md").read_text()
    assert db.require("作品库", key)["正文"] == "测试正文"
    doc["版本"] = "2"
    with pytest.raises(ValueError, match="重新审核"):
        work.export(db, key, tmp_path)
    assert not db.changes


def test_disabled_and_missing_decisions(tmp_path, monkeypatch):
    for name in ("columns", "profiles"):
        shutil.copytree(columns.ROOT / name, tmp_path / name)
    monkeypatch.setattr(columns, "ROOT", tmp_path)
    db, t = ready()
    values = decision("快速", "小红书", "黄毛小剧场")
    with pytest.raises(ValueError):
        desk.decide(db, t, {**values, "行文大纲": ""})
    desk.decide(db, t, values)
    active = tmp_path / "columns/active/huangmao-theater/column.md"
    active.rename(tmp_path / "columns/archive/huangmao-theater.md")
    with pytest.raises(ValueError, match="未启用"):
        work.draft(db, t, "小红书", copy())
    db.save()
    desk.upgrade(db)
    db.save()
    desk.upgrade(db)
    assert not db.changes
    assert "黄毛小剧场" not in columns.active(db, "小红书")


def test_local_proof_never_writes_or_reads_cloud_doc(tmp_path):
    db, t = ready(MemoryRemote())
    desk.decide(db, t, decision("快速", "小红书", "黄毛小剧场"))
    db.put("选题库", t, 云稿链接="https://demo.feishu.cn/docx/example")
    db.save()
    before = dict(db.require("选题库", t))
    folder = work.proof(db, t, "小红书", copy(), tmp_path)
    assert len(list(folder.glob("*.png"))) == 6
    assert not db.changes and not db.rows("作品库")
    assert db.require("选题库", t) == before
    title, body = (folder / "云稿底稿.md").read_text().split("\n\n", 1)
    assert cloud.apply({}, {"标题": title, "正文": body}) == {
        k: v for k, v in copy().items() if k != "备选标题"
    }
    revised = body.replace("测什么：有待进一步验证", "测什么：改了第一问")
    assert (
        cloud.apply(copy(), {"标题": title, "正文": revised})["测什么"] == "改了第一问"
    )
    with pytest.raises(ValueError, match="五问"):
        cloud.apply(copy(), {"标题": title, "正文": body.replace("测什么：", "")})


def test_enable_extra_column_from_directory(tmp_path, monkeypatch):
    for name in ("columns", "profiles"):
        shutil.copytree(columns.ROOT / name, tmp_path / name)
    monkeypatch.setattr(columns, "ROOT", tmp_path)
    db, t = ready()
    active = tmp_path / "columns/active/ai-startup-atlas/column.md"
    archive = tmp_path / "ai-startup-atlas-test.md"
    active.rename(archive)
    pitch = dict(
        题目="TestBench 对公司有何价值",
        评测="TestBench",
        情报编号="i",
        栏目="AI初创图鉴",
        H=3,
        K=2,
        R=2,
        理由="公司使用",
    )
    with pytest.raises(ValueError, match="启用"):
        work.propose(db, [pitch])
    archive.rename(active)
    with pytest.raises(ValueError, match="校验"):
        work.propose(db, [{**pitch, "H": 0}])
    (new,) = work.propose(db, [{**pitch, "H": 2}])
    assert "总分" not in desk.today(db)["候选"][0]
    assert desk.plan(db, new, "深度", "公众号", "AI初创图鉴")["配置"]["版本"] == "1"


def test_today_meeting_and_ongoing_carry_schedule_and_hide_private():
    db = Store()
    db.put("选题库", "m", 状态="选题会", 题目="讨论题", 栏目="AI选型指导", 载体平台="公众号", 排期="2027-01-03 10:30")
    db.put("选题库", "o", 状态="已选", 题目="续写题", 栏目="AI选型指导", 载体平台="公众号", 排期="2027-01-04 10:30")
    db.put("选题库", "p", 状态="选题会", 题目="公开题", 栏目="保密栏目", 排期="私密安排")
    result = desk.today(db)
    assert result["选题会总数"] == 2
    assert result["选题会"][0]["载体平台"] == "公众号"
    assert result["继续创作"][0]["排期"] == "2027-01-04 10:30"
    assert result["选题会"][1] == {"编号": "p", "状态": "选题会", "题目": "保密内容，请在原记录查看"}
