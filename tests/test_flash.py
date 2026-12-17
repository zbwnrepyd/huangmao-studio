import json
from datetime import date
from unittest.mock import Mock

import pytest

from hm import flash, intake, work
from hm.store import Store, uid
from tests.test_work import MemoryRemote

QUOTE = "METR evaluated agents on 42 development tasks."


def response():
    content = json.dumps(
        dict(
            标题="智能体评测", 摘要="METR 在 42 个开发任务上评测智能体。", 摘录=[QUOTE]
        )
    )
    return dict(
        model="deepseek-flash",
        usage=dict(prompt_tokens=1000, completion_tokens=100),
        choices=[dict(finish_reason="stop", message=dict(content=content))],
    )


def article(i=0, **kwargs):
    row = dict(
        标题=f"SWE-bench benchmark study {i}",
        摘要=QUOTE,
        评测="SWE-bench",
        采集方式="自动",
        信源编号="metr-blog",
        原始链接=f"https://metr.org/a{i}?q=private",
        状态="待处理",
        采集时间="2026-12-18",
    )
    return {**row, **kwargs}


@pytest.fixture()
def setup(monkeypatch):
    for k, v in dict(
        GITHUB_ACTIONS="true",
        GITHUB_REF="refs/heads/main",
        GITHUB_RUN_ID="101",
        GITHUB_EVENT_NAME="schedule",
        ACTION="cycle",
        HM_DEEPSEEK_API_KEY="fake",
    ).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(intake, "now", lambda: "2026-12-18T15:00:00+08:00")
    send = Mock(return_value=response())
    monkeypatch.setattr(flash, "_send", send)
    db = Store(remote=MemoryRemote())
    flash.provision(db)
    db.save()
    return db, send


def fresh(db, n=1, start=0):
    for i in range(start, n + start):
        db.put("情报库", str(i), **article(i))
    rows = flash.candidates(db)
    db.save()
    return rows


def ledger(db):
    return db.require("工作台", flash.LEDGER)


def test_pipeline_only_new_rss(monkeypatch, setup):
    db, send = setup
    intake.seed(db)
    db.save()
    record = {k: article()[k] for k in ("标题", "摘要", "评测", "原始链接")}
    monkeypatch.setattr("hm.collect.fetch", lambda _: ([record], []))
    intake.collect(db, True, "metr-blog")
    batch = flash.candidates(db)
    db.save()

    def verify(key, body):
        state = flash._read(ledger(Store(remote=db.remote)), date(2026, 12, 18))
        assert state["count"] == 1
        return response()

    send.side_effect = verify
    flash.run(db, batch)
    body = json.loads(send.call_args.args[1])
    assert json.loads(body["messages"][1]["content"]) == dict(
        标题=record["标题"], 片段=QUOTE
    )
    assert body["thinking"] == {"type": "disabled"} and body["max_tokens"] == 500
    assert body["model"] == "deepseek-flash" and len(send.call_args.args[1]) <= 6000
    row = db.rows("情报库")[0]
    assert row["事实摘录"] == row["摘要"] == QUOTE and "42" in row["中文摘要"]
    assert work.brief(db)["items"][0]["摘要状态"] == "机器摘录，待核实"
    intake.collect(db, True, "metr-blog")
    assert not flash.candidates(db)
    assert len(work.propose(db)) == 1
    assert db.rows("选题库")[0]["已核实"] is False and send.call_count == 1


@pytest.mark.parametrize(
    "change",
    [
        dict(采集方式="自动+人工"),
        dict(采集方式="人工"),
        dict(收件编号="m"),
        dict(备注="内部"),
        dict(跑分编号="R"),
        dict(摘要="私密" + QUOTE),
        dict(摘要="https://example.org"),
        dict(评测=""),
        dict(原始链接="https://metr.org.fake.net/"),
        dict(标题="api_key confidential"),
        dict(信源编号="new-feed"),
        dict(摘要=QUOTE + " https://example.org/secret"),
    ],
)
def test_filter(setup, change):
    db, send = setup
    db.put("情报库", "x", **article(**change))
    rows = flash.candidates(db)
    db.save()
    flash.run(db, rows)
    send.assert_not_called()


@pytest.mark.parametrize(
    "env",
    dict.fromkeys(
        [
            "GITHUB_REF",
            "GITHUB_ACTIONS",
            "ACTION",
            "HM_DEEPSEEK_API_KEY",
            "GITHUB_RUN_ID",
            "GITHUB_EVENT_NAME",
        ]
    ).keys(),
)
def test_off_by_default(monkeypatch, setup, env):
    db, send = setup
    monkeypatch.delenv(env)
    flash.run(db, fresh(db))
    send.assert_not_called()


def test_limits_and_dedup(setup, monkeypatch):
    db, send = setup
    rows = fresh(db, 12)
    for i in range(6):
        flash.run(db, rows)
        assert send.call_count == min((i + 1) * 2, 8)
    assert "0.200/0.20" in ledger(db)["今日安排"]
    monkeypatch.setattr(intake, "now", lambda: "2026-12-19")
    flash.run(db, rows)
    assert send.call_count == 10
    assert flash.DAILY == 200000 and flash.MONTHLY == 5000000 and flash.SLOT == 25000
    assert (flash.MAX_BYTES + 4000) * 2 + flash.MAX_OUTPUT * 8 < flash.SLOT


def test_month_rollover(setup, monkeypatch):
    db, send = setup
    monkeypatch.setattr(intake, "now", lambda: "2026-12-31")
    flash._write(
        db,
        dict(
            day="2026-12-30",
            keys=[uid("F", i) for i in range(199)],
            count=1,
            halt=False,
        ),
    )
    db.save()
    rows = fresh(db, 3)
    flash.run(db, rows)
    assert "5.000/5" in ledger(db)["今日安排"]
    assert send.call_count == 1
    monkeypatch.setattr(intake, "now", lambda: "2027-01-01")
    flash.run(db, rows)
    assert send.call_count == 3
    assert "0.050/5" in ledger(db)["今日安排"]


def test_fail_closed(setup, monkeypatch):
    db, send = setup
    rows = fresh(db)
    old = ledger(db).copy()
    with monkeypatch.context() as m:
        m.setattr(db.remote, "write", lambda *a: None)
        flash.run(db, rows)
    assert ledger(db) == old
    db.put("工作台", flash.LEDGER, 预算账本="损坏")
    db.save()
    flash.run(db, rows)
    del db.remote.tables["工作台"][old["_rid"]]
    flash.provision(db)
    db.save()
    flash.run(db, rows)
    send.assert_not_called()


@pytest.mark.parametrize(
    "problem", ["timeout", "missing", "quote", "new_number", "length", "model", "usage"]
)
def test_unknown_cost_or_bad_evidence_never_retried(setup, problem, capsys):
    db, send = setup
    r = send.return_value
    choice = r["choices"][0]
    if problem == "timeout":
        send.side_effect = TimeoutError("secret-leak")
    if problem == "missing":
        del r["usage"]
    if problem == "quote":
        choice["message"]["content"] = json.dumps(
            dict(标题="测试", 摘要="无", 摘录=["invented evidence"])
        )
    if problem == "new_number":
        choice["message"]["content"] = json.dumps(
            dict(标题="测试", 摘要="评测 43 项", 摘录=[QUOTE])
        )
    if problem == "length":
        choice["finish_reason"] = "length"
    if problem == "model":
        r["model"] = "different"
    if problem == "usage":
        r["usage"]["prompt_tokens"] = 10001
    rows = fresh(db)
    flash.run(db, rows)
    flash.run(db, rows)
    assert send.call_count == 1 and "0.025" in ledger(db)["今日安排"]
    assert not db.require("情报库", "0").get("中文摘要")
    if problem in ("model", "usage"):
        flash.run(db, fresh(db, 1, 1))
        assert send.call_count == 1
    assert "secret-leak" not in capsys.readouterr().out
