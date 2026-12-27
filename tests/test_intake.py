from unittest.mock import patch
import pytest
from hm import intake, work, editor
from hm.store import Store
from tests.test_work import MemoryRemote


def test_english_research_before_cutoff_and_repeat():
    db = Store()
    for i in range(48):
        db.put(
            "情报库",
            str(i),
            标题="New product",
            摘要="A passing reference to evaluation.",
            状态="待处理",
            采集时间="2026-12-16",
        )
    db.put(
        "情报库",
        "old",
        标题="Measuring AI Uplift on a Fixed Research Task",
        摘要="A fixed research task",
        原始链接="https://example.org/p",
        状态="待处理",
        采集时间="2026-12-15",
    )
    intake.annotate(db)
    assert db.get("情报库", "0").get("评测", "") == ""
    assert work.brief(db)["items"][0]["编号"] == "old"
    assert len(work.propose(db)) == 1
    db.put("情报库", "new", 事件编号=db.get("情报库", "old")["事件编号"], 状态="待处理")
    assert not work.propose(db)


def test_overflow_and_manual_interval(monkeypatch):
    d = Store()
    intake.seed(d)
    monkeypatch.setenv("HM_MAX_INTAKE", "1")
    feed = [
        dict(标题="Claude vs Gemini", 原始链接="https://example.org/" + str(i), 发布时间=intake.now()) for i in range(2)
    ]
    with patch("hm.collect.fetch", return_value=(feed, [])):
        assert intake.collect(d, only="metr-blog") == ["metr-blog"]
    assert not d.rows("情报库")
    assert not d.require("信源库", "metr-blog").get("最近成功")
    row = dict(最近成功="2026-12-10T00:00:00", 间隔小时=6, 连续无更新=3)
    assert not intake.due(row, "2026-12-10T05:59:00")
    assert intake.due(row, "2026-12-10T06:00:00")


def test_budget_across_saves():
    remote = MemoryRemote()
    d = Store(remote=remote)
    d.max_writes = 1
    d.put("情报库", "1", 标题="一")
    d.save()
    d.put("情报库", "2", 标题="二")
    with pytest.raises(RuntimeError):
        d.save()
    assert remote.writes == 1


def test_manual_link_preserved_without_external_ai():
    d = Store()
    d.put("人工收件箱", "inbox", 原始链接="https://example.org/secret")
    intake.manual(d)
    intake.annotate(d)
    b = work.brief(d)
    assert b["待补资料"] and not editor._public_items(b["items"])
    assert work.propose(d) == []


def test_fact_import_preview_and_approval_lock(tmp_path):
    from hm import demo

    demo.run(tmp_path)
    db = Store(tmp_path / "演示数据.json")
    w = db.rows("作品库")[0]
    tid = w["选题编号"]
    iid = db.require("选题库", tid)["情报编号"]
    db.put("情报库", iid, 摘要="两套系统各得 8 分。")
    draft = {k: w[k] for k in editor.DRAFT_FIELDS}
    draft["facts"] = [
        dict(情报编号=iid, 结论="各得 8 分", 原文摘录="两套系统各得 8 分。")
    ]
    wid = work.draft(db, tid, "公众号", draft)
    folder = work.export(db, wid, tmp_path, preview=True)
    assert "两套系统各得 8 分" in (folder / "核稿.md").read_text()
    work.approve(db, wid)
    work.checked(db, wid)
    db.put("作品库", wid, 事实依据="[]")
    with pytest.raises(ValueError, match="重新审核"):
        work.checked(db, wid)


def test_bad_source_settings_are_isolated(monkeypatch, capsys):
    sources = [s for s in intake.config() if not intake.board_only(s)][:6]
    monkeypatch.setattr(intake, 'config', lambda: sources)
    db = Store()
    values = [None, -1, 'invalid', 1, 1]
    for source, value in zip(sources, values):
        db.put('信源库', source['id'], 启用=True)
        db.data['信源库'][source['id']]['间隔小时'] = value
    db.data['信源库'][sources[3]['id']]['启用'] = 'invalid'
    with patch('hm.collect.fetch', return_value=([], [])) as fetch:
        failed = intake.collect(db, force=True)
    assert set(failed) == {s['id'] for s in sources if s != sources[4]}
    assert fetch.call_count == 1
    assert 'invalid' not in capsys.readouterr().out
