"""同一内容标准覆盖自动入库、旧闻补译与直达翻译的路径。"""
from unittest.mock import Mock
from datetime import date

import pytest
from hm import comparison, flash, intake, translation, digest
from hm.store import Store
from tests.test_work import MemoryRemote
from tests.test_flash import article, response


@pytest.mark.parametrize("title", [
    "Claude Code vs. Cursor: which is cheaper?",
    "Claude Opus 5.6 beats Claude Opus 5.5 on coding tasks.",
    "GPT-5 is faster than Gemini 3 Pro.",
    "DeepSeek 与 Qwen 哪个更适合写代码？",
    "Claude 和 ChatGPT 谁的性价比更高？",
    "亚马逊 Ergo 一项编程测试超过 Opus，另一项排倒数第二",
    "豆包比千问快 3 秒", "甲方比较「新产品甲」与「新产品乙」的费用",
    "产品甲与产品乙的优劣", "Model A outperforms Model B",
    "Gemini 4 Neon 得分 71%，GPT-6.3 Astra 得分 70%。",
    "ChatGPT: $20, Claude: $15", "OpenAI leads on cost but trails Anthropic on quality",
    "Cursor and Windsurf: price comparison",
    "Cubic comes first, followed by GitHub Copilot and CodeRabbit.",
    "VS Code vs Cursor for editing",
    "Claude 和 GPT-5 在合同审查上的差距",
])
def test_comparisons(title):
    assert comparison.comparable({"标题":title})


@pytest.mark.parametrize("title", [
    "OpenAI releases GPT-5", "OpenAI and Anthropic announce a partnership",
    "Claude Code 支持 GPT-5 和 Gemini", "ChatGPT 发布新功能，速度提高 40%",
    "OpenAI 和微软合作，推出更好的服务", "Claude 价格比去年低 30%",
    "New AI benchmark results", "Gemini 3 Pro vs Gemini 3 Pro",
    "Claude 解决率 77%，价格 $20", "GPT-5 scores 80% on SWE-bench",
    "Claude is faster than ever. Google announces Gemini.",
    "GitHub adds support for Claude and Gemini", "Claude 和 Gemini 已发布，未进行对比",
    "OpenAI 与 Anthropic 均参加大会", "METR evaluated agents on 42 tasks.",
    "API client for VS Code & Cursor", "OpenAI says more than 50 million people used ChatGPT.",
    "A tutorial. More from Tom’s Guide Claude vs Gemini",
    "London vs Paris", "Cats vs Dogs", "Claude Code now supports 3 new tools", "OpenAI：GPT-5 比过去更好了",
])
def test_no_comparison(title):
    assert not comparison.comparable({"标题":title, "我的想法":"Gemini vs Claude"})


def test_automated_ingress_and_backfill(monkeypatch):
    db = Store(remote=MemoryRemote())
    intake.seed(db)
    flash.provision(db)
    db.save()
    yes = article(标题="新进展", 摘要="Claude outperforms Gemini on long writing tasks.")
    no = article(1, 标题="OpenAI and Google launch a new lab")
    articles = [{k:r[k] for k in ("标题","摘要","原始链接")} for r in (no,yes)]
    monkeypatch.setattr("hm.collect.fetch", lambda source: (articles, []))
    assert not intake.collect(db, True, "metr-blog")
    assert [r["标题"] for r in db.rows("情报库")] == ["新进展"]
    assert len(db._translation_collected) == len(translation.candidates(db)) == 1
    db.put("情报库", "old", **no)
    db.save()
    old = dict(no, 编号="old", _old=True)
    assert not translation.matches(old,old)
    monkeypatch.setattr(flash, "_send", Mock())
    flash._run(db,[old],"unused")
    flash._send.assert_not_called()
    assert flash._read(db.require("工作台",flash.LEDGER),date.fromisoformat(intake.now()[:10]))["daily"] == 0


def test_budget_after_old_daily_cap(monkeypatch):
    db = Store(remote=MemoryRemote())
    flash.provision(db)
    monkeypatch.setenv("GITHUB_RUN_ID","999")
    sent=Mock(return_value=response())
    monkeypatch.setattr(flash,"_send",sent)
    rows=[]
    for i in (1,2):
        db.put("情报库",str(i),**article(i))
        rows.append(dict(article(i),编号=str(i)))
    flash._write(db,dict(version=2,day=intake.now()[:10],daily=675000,monthly=675000,keys=[],halt=False))
    db.save()
    flash._run(db,rows,"unused")
    assert sent.call_count == 1


def test_comparative_editorial_but_not_score_changes():
    from tests.test_score_updates import score, NEXT
    db=Store()
    story=dict(标题="Claude 比 Gemini 更适合写代码吗？", 原始链接="https://example.com/opinion")
    assert intake.batch(db, {"id":"metr-blog"}, [story], [score(0),score(1)], NEXT)==(1,0)
    assert db.rows("情报库")[0]["标题"]==story["标题"]
    assert not db.rows("跑分档案")


@pytest.mark.parametrize("day,limit", [
    ("2027-02-01",19600000), ("2028-02-29",20300000),
    ("2027-04-30",21000000), ("2026-12-31",21700000),
])
def test_calendar_months(day,limit):
    assert flash.month_limit(date.fromisoformat(day)) == limit


def test_validate_previous_month_before_rollover():
    data = dict(version=2,day="2027-01-31",daily=690000,monthly=21690000,keys=[],halt=False)
    new = flash._read({"预算账本":flash._pack(data)},date(2027,2,1))
    assert new["daily"] == new["monthly"] == 0
    data.update(day="2027-02-28", monthly=19600001)
    with pytest.raises(ValueError):
        flash._read({"预算账本":flash._pack(data)},date(2027,3,1))


def test_summary_evidence_and_native():
    from hm import reading
    line = "Claude outperformed Gemini on coding tasks."
    raw = "The company celebrated its anniversary. We tested 5 tasks. " + line
    _, evidence = flash.payload(article(标题="Team report",摘要=raw))
    assert evidence["片段"].splitlines() == [line,"We tested 5 tasks."]
    ok = dict(中文摘要="【背景】编程。 【过程】实测。 【结果】Claude 优于 Gemini。",事实摘录=line)
    flash.check_comparison(ok,evidence)
    for change in [dict(事实摘录="We tested 5 tasks."),dict(中文摘要="今天推出了新模型。")]:
        with pytest.raises(ValueError):
            flash.check_comparison({**ok,**change}, evidence)
    _, zh = reading.content(article(标题="编程工具实测",摘要="公司召开新品发布会。团队测试了相同的工单。Claude 比 Gemini 快了 5 秒。"))
    assert "发布会" not in zh and "5 秒" in zh and "相同的工单" in zh
    assert zh == "团队测试了相同的工单。Claude 比 Gemini 快了 5 秒。"
    plain = dict(中文摘要="编程测试中，Claude 优于 Gemini。", 事实摘录=line)
    assert flash.check_comparison(plain, evidence) == plain


def test_native_question_is_not_an_outcome():
    summary = comparison.native("合同审查工具实测", "Claude 和 Gemini 哪个更快？两者用了相同的合同。")
    assert not summary


@pytest.mark.parametrize("event,force", [("workflow_dispatch",True),("schedule",False)])
def test_manual_cycle_only_polls_enabled_sources_immediately(monkeypatch,event,force):
    from hm import __main__
    from types import SimpleNamespace
    db=Store()
    monkeypatch.setenv("ACTION","cycle")
    monkeypatch.setenv("GITHUB_ACTIONS","true")
    monkeypatch.setenv("GITHUB_EVENT_NAME",event)
    monkeypatch.delenv("HM_DEEPSEEK_API_KEY",raising=False)
    monkeypatch.setattr(__main__,"Feishu",lambda:object())
    monkeypatch.setattr(__main__,"Store",lambda **kwargs:db)
    collect=Mock(return_value=[])
    monkeypatch.setattr(intake,"collect",collect)
    __main__.execute(SimpleNamespace(cmd="cycle",online=True))
    collect.assert_called_once_with(db,force,None)


def test_empty_manual_cycle_repairs_ledger_label_without_charging(monkeypatch):
    db=Store(remote=MemoryRemote())
    monkeypatch.setenv("GITHUB_EVENT_NAME","workflow_dispatch")
    flash.provision(db)
    flash._write(db,dict(version=2,day=intake.now()[:10],daily=1321,monthly=6009,keys=[],halt=False))
    db.put("工作台",flash.LEDGER,今日安排="旧额度")
    db.save()
    before=db.require("工作台",flash.LEDGER)["预算账本"]
    with_send=Mock()
    monkeypatch.setattr(flash,"_send",with_send)
    flash._run(db,[],"unused")
    with_send.assert_not_called()
    ledger=db.require("工作台",flash.LEDGER)
    assert ledger["预算账本"]==before and "/0.70" in ledger["今日安排"]


def test_no_empty_comparison_even_if_the_source_title_compares():
    article = dict(标题="Claude vs Gemini", 片段="Claude vs Gemini")
    for placeholder in ("原文片段未说明。","未披露。","暂无数据。","未提供具体结果。"):
        blank = "".join(tag+placeholder for tag in ("【背景】","【过程】","【结果】"))
        assert not digest.ready("模型评测", blank)
        with pytest.raises(ValueError):
            flash.check_comparison(dict(中文摘要=blank,事实摘录=article["标题"]),article)


def test_feature_request_and_manual_notes_are_not_lost():
    from hm import reading
    db = Store()
    title = "Feature request: Let ChatGPT suggest better ways to use Dot, Work and Codex"
    assert not comparison.comparable(dict(标题=title))
    db.put("情报库","u",**article(标题=title,采集时间=intake.now(),阅读中=True,晚上聊=True,我的想法="个人问题"))
    db.put("情报库","v",**article(标题="Claude vs Gemini",采集时间=intake.now()))
    assert reading.refresh(db, preview=True, comparisons_only=True) == {"v"}
    assert reading.refresh(db, comparisons_only=True) == 0
    db.put("情报库", "v", 中文标题="编程对比", 中文摘要="未按比较内容摘录。")
    assert reading.refresh(db, comparisons_only=True) == 0
    db.put("情报库", "v", 中文摘要="【背景】编程工具。 【过程】同题测试。 【结果】Claude 优于 Gemini。")
    assert reading.refresh(db, comparisons_only=True) == 1
    row = db.require("情报库","u")
    assert not row["阅读中"] and row["晚上聊"] and row["我的想法"]=="个人问题"


def test_repair_matched_empty_machine_summary_only():
    from hm import reading
    row = article(信源编号="hn",原始链接="https://news.ycombinator.com/item?id=51068406",
                  标题="OpenZFS 2.4 vs. Bcachefs 1.40 vs. Linux 7.4",
                  中文标题="OpenZFS 2.4、Bcachefs 1.40 与 Linux 7.4 文件系统基准对比",
                  摘要状态="机器摘录，待核实",
                  中文摘要="【背景】原文片段未说明。 【过程】原文片段未说明。 【结果】原文片段未说明。")
    patch = reading._reusable_fields(row)
    assert "SQLite" in patch["中文摘要"] and "PostgreSQL" in patch["中文摘要"]
    assert not reading._reusable_fields({**row,**patch})
    for change in (dict(摘要状态="人工编辑"),dict(我的想法="保留"),dict(中文标题="手工改过"),dict(信源编号="other")):
        assert not reading._reusable_fields({**row,**change})


def test_native_comparison_retains_the_authors_limits_in_order():
    source = "在相同的任务中，Claude 比 Gemini 快了 5 秒。结果仅限这批样本。"
    assert comparison.native("工具比较", source) == source
