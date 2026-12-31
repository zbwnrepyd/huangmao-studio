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
            标题="智能体评测", 摘要="【背景】Claude 与 Gemini 的能力对比。 【过程】METR 测了 42 个开发任务。 【结果】原文片段未说明。", 摘录=[QUOTE]
        )
    )
    return dict(
        model="deepseek-flash",
        usage=dict(prompt_tokens=1000, completion_tokens=100),
        choices=[dict(finish_reason="stop", message=dict(content=content))],
    )


def article(i=0, **kwargs):
    row = dict(
        标题=f"SWE-bench benchmark study {i}: Claude vs Gemini",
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
    db._translation_collected = [dict(db.require("情报库", str(i)), _old=False)
                                 for i in range(start, n + start)]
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
        assert state["daily"] == flash.SLOT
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
        dict(原始链接="https://metr.org.fake.net/"),
        dict(标题="api_key confidential"),
        dict(信源编号="new-feed"),
        dict(摘要=QUOTE + " https://example.org/secret"),
    ],
)
def test_filter(setup, change):
    db, send = setup
    db.put("情报库", "x", **article(**change))
    db._translation_collected = [dict(db.require("情报库", "x"), _old=False)]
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
    flash.run(db, rows)
    assert send.call_count == 12
    state = flash._read(ledger(db), date(2026, 12, 18))
    assert state["daily"] == state["monthly"] == 12 * 2800
    flash.run(db, rows)
    assert send.call_count == 12
    assert flash.DAILY == 700000 and flash.month_limit(date(2026,12,18)) == 21700000 and flash.SLOT == 25000
    assert 10000 * 2 + flash.MAX_OUTPUT * 8 <= flash.SLOT


def test_month_rollover(setup, monkeypatch):
    db, send = setup
    monkeypatch.setattr(intake, "now", lambda: "2026-12-31")
    flash._write(db, dict(version=2, day="2026-12-30", keys=[], daily=2000,
                          monthly=21_680_000, halt=False))
    db.save()
    for i in range(3):
        db.put("情报库", str(i), **article(i, 采集时间="2026-12-31"))
    db._translation_collected = [dict(db.require("情报库", str(i)), _old=False) for i in range(3)]
    rows = flash.candidates(db)
    db.save()
    flash.run(db, rows)
    assert send.call_count == 0
    monkeypatch.setattr(intake, "now", lambda: "2027-01-01")
    flash.run(db, rows)
    assert send.call_count == 3
    state = flash._read(ledger(db), date(2027, 1, 1))
    assert state["monthly"] == state["daily"] == 8400


def test_legacy_migration_and_day_rollover():
    keys = [uid("F", i) for i in range(3)]
    old = dict(day="2026-12-18", keys=keys, count=2, halt=False)
    row = {"预算账本": flash._pack(old)}
    same = flash._read(row, date(2026, 12, 18))
    assert (same["daily"], same["monthly"], same["keys"]) == (50000, 75000, keys)
    next_day = flash._read(row, date(2026, 12, 19))
    assert (next_day["daily"], next_day["monthly"]) == (0, 75000)
    next_month = flash._read(row, date(2027, 1, 1))
    assert (next_month["daily"], next_month["monthly"], next_month["keys"]) == (0, 0, keys)


def test_rolling_dedup_does_not_erase_budget(setup):
    db, send = setup
    state = dict(version=2, day="2026-12-18", keys=[uid("F", i) for i in range(3000)],
                 daily=1000, monthly=100000, halt=False)
    flash._write(db, state)
    db.save()
    flash.run(db, fresh(db))
    after = flash._read(ledger(db), date(2026, 12, 18))
    assert len(after["keys"]) == 3000
    assert after["daily"] == 3800 and after["monthly"] == 102800
    assert len(ledger(db)["预算账本"]) < 95000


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
def test_unknown_cost_stops_and_recoverable_errors_are_bounded(setup, problem, capsys):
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
    state = json.loads(ledger(db)["预算账本"].split(" ", 1)[1])
    attempts = 3 if problem in ("quote", "new_number", "length") else (2 if problem == "timeout" else 1)
    expected = 2800 * attempts if attempts == 3 else flash.SLOT * attempts
    assert send.call_count == attempts and state["daily"] == state["monthly"] == expected
    assert not db.require("情报库", "0").get("中文摘要")
    if problem in ("model", "usage"):
        flash.run(db, fresh(db, 1, 1))
        assert send.call_count == 1
    assert "secret-leak" not in capsys.readouterr().out


def test_bad_result_does_not_block_next(setup):
    db, send = setup
    bad = response()
    bad["choices"][0]["message"]["content"] = "{}"
    send.side_effect = [bad, response(), response()]
    flash.run(db, fresh(db, 2))
    assert send.call_count == 3
    state = flash._read(ledger(db), date(2026, 12, 18))
    assert state["daily"] == state["monthly"] == 3 * 2800


def test_service_failure_breaks_circuit(setup):
    db, send = setup
    send.side_effect = TimeoutError("private")
    flash.run(db, fresh(db, 3))
    assert send.call_count == 1
    state = flash._read(ledger(db), date(2026, 12, 18))
    assert state["daily"] == flash.SLOT


def test_cached_result_ignores_full_budget(setup):
    db, send = setup
    rows = fresh(db)
    flash.run(db, rows)
    db.put("情报库", "copy", **article())
    copied = dict(db.require("情报库", "copy"), _old=False)
    state = flash._read(ledger(db), date(2026, 12, 18))
    state.update(daily=flash.DAILY, monthly=flash.month_limit(date.fromisoformat(state["day"])))
    flash._write(db, state)
    db.save()
    flash.run(db, [copied])
    assert send.call_count == 1
    assert db.require("情报库", "copy")["摘要状态"] == "机器摘录，待核实"


def test_complete_chinese_is_not_sent(setup):
    db, send = setup
    row = article(标题="智能体能力评估报告", 摘要="【背景】研究人员评估智能体的开发能力。 【过程】团队测试了编程任务。 【结果】团队公布了测试结果。")
    db.put("情报库", "chinese", **row)
    db.save()
    flash.run(db, [dict(row, 编号="chinese")])
    send.assert_not_called()
    assert flash.payload(row) is None


def test_soft_deadline_stops_new_requests(setup, monkeypatch):
    db, send = setup
    rows = fresh(db, 2)
    clock = iter([0, 0, 0, 301])
    monkeypatch.setattr(flash.time, "monotonic", lambda: next(clock))
    flash.run(db, rows)
    assert send.call_count == 1
    state = flash._read(ledger(db), date(2026, 12, 18))
    assert state["daily"] == 2800


def test_budget_skips_unique_material_without_stopping(setup, capsys):
    db, send = setup
    rows = fresh(db, 2)
    state = flash._read(ledger(db), date(2026, 12, 18))
    state.update(daily=flash.DAILY, monthly=flash.DAILY)
    flash._write(db, state)
    db.save()
    flash.run(db, [rows[0], rows[0], rows[1]])
    assert send.call_count == 0
    assert "预算跳过 2" in capsys.readouterr().out
    assert db.require("情报库", rows[1]["编号"])["标题"] == rows[1]["标题"]


def test_sent_prompt_prioritizes_readable_fact_and_preserves_space(setup):
    db, send = setup
    # 多个完整句子应尽量装入请求，提示词不能挤占过多原文空间。
    sentences = [f"Researchers evaluated system {i} on development tasks and reported results." for i in range(100)]
    flash.run(db, fresh(db))
    raw = send.call_args.args[1]
    request = json.loads(raw)
    prompt = request["messages"][0]["content"]
    assert flash._style() in prompt and "【背景】" not in prompt
    assert "摘录" in prompt and "对应原句" in prompt
    assert len(raw) <= flash.MAX_BYTES
    long_body, long_article = flash.payload(article(摘要=" ".join(sentences)))
    assert len(long_body) <= flash.MAX_BYTES
    assert len(long_article["片段"].splitlines()) <= 6
    # 对比在最后也不能被开头挤掉。
    long = " ".join(sentences) + " Claude is faster than Gemini."
    assert "Claude is faster than Gemini." in flash.payload(article(摘要=long))[1]["片段"]


def test_only_news_style_is_sent_and_updated_without_code_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(intake, "ROOT", tmp_path)
    style = tmp_path / "STYLE.md"
    for word in ("用原句", "保留作者归属"):
        style.write_text(f"# 编辑部\n其他说明\n## 读报快讯\n{word}\n### 样稿\n示例句\n## 公众号\n另一种写法", encoding="utf-8")
        prompt = json.loads(flash._encode({}))["messages"][0]["content"]
        assert prompt.endswith(word + "\n### 样稿\n示例句")
        assert "另一种写法" not in prompt and "其他说明" not in prompt
    style.write_text("## 公众号\n文章", encoding="utf-8")
    with pytest.raises(ValueError, match="读报快讯"):
        flash._encode({})


def test_fact_and_length_limits_remain_enforced():
    article_data = {"标题": "Agent study", "片段": QUOTE}
    valid = {"标题": "研究人员评测智能体", "摘要": "METR 在 42 个开发任务上评测智能体。", "摘录": [1]}
    assert flash.validate(valid, article_data)["事实摘录"] == QUOTE
    for change in (
        {"摘要": "METR 在 43 个开发任务上评测智能体。"},
        {"摘录": [2]},
        {"摘要": "测" * 221 + "。"},
        {"标题": "测" * 51},
    ):
        with pytest.raises(ValueError):
            flash.validate({**valid, **change}, article_data)


def test_single_model_benchmark_accepts_three_part_card_and_checks_quote():
    row = article(标题="Claude scores 82% on SWE-bench",
                  摘要="Claude scored 82% on SWE-bench coding tasks in the reported test.")
    body, data = flash.payload(row)
    assert len(body) <= 6000
    fields = flash.validate({"标题": "Claude 编程测试得分 82%",
                             "摘要": "【背景】Claude 接受编程任务评测。 【过程】团队使用 SWE-bench 测试。 【结果】报告得分 82%。",
                             "摘录": [1]}, data)
    assert flash.check_news(fields, data, row) == fields
    with pytest.raises(ValueError):
        flash.validate({"标题": "Claude 编程测试得分 83%",
                        "摘要": "【背景】Claude 接受编程任务评测。 【过程】团队使用 SWE-bench 测试。 【结果】报告得分 82%。",
                        "摘录": [1]}, data)


def test_complete_native_chinese_is_reused_without_translation():
    native = article(标题="Claude 编程评测结果", 摘要="【背景】Claude 接受编程任务评测。 【过程】团队使用 SWE-bench 测试。 【结果】报告得分 82%。")
    assert flash.payload(native) is None
    from hm import reading
    plain = dict(native, 摘要="Claude 在 SWE-bench 编程任务中取得 82% 的成绩。")
    assert flash.payload(plain) is None
    assert reading.content(plain) == (plain["标题"], plain["摘要"])
    assert reading.comparison_ready(plain)
    assert not reading.comparison_ready({**plain, "中文摘要":"这是一条未给出原始证据的改写。"})
    assert not reading.comparison_ready(dict(native, 摘要="今天公布了这个消息。"))


def test_benchmark_rejects_quote_unrelated_to_evidence():
    row = article(标题="Claude scores 82% on SWE-bench",
                  摘要="Claude scored 82% on SWE-bench coding tasks in the reported test. The company celebrated its anniversary.")
    _, data = flash.payload(row)
    fields = {"中文摘要": "【背景】Claude 参加编程测试。 【过程】团队使用 SWE-bench 评测。 【结果】团队公布成绩。",
              "事实摘录": "The company celebrated its anniversary."}
    with pytest.raises(ValueError, match="评测原句"):
        flash.check_news(fields, data, row)


@pytest.mark.parametrize("failed", [False, True])
def test_concurrent_private_mark_is_preserved_and_not_in_request(setup, failed):
    db, send = setup
    rows = fresh(db)
    def respond(key, body):
        assert "私密笔记" not in body.decode()
        remote = Store(remote=db.remote)
        remote.put("情报库", "0", 我的想法="私密笔记", 晚上聊=True)
        remote.save()
        if failed:
            raise TimeoutError("private")
        return response()
    send.side_effect = respond
    flash.run(db, rows)
    current = Store(remote=db.remote).require("情报库", "0")
    assert current["我的想法"] == "私密笔记" and current["晚上聊"] is True
    assert not current.get("中文摘要") and not current.get("摘要状态")


def test_same_event_is_charged_once_even_with_different_source_material(setup):
    db, send = setup
    first = article(0, 事件编号="event-a")
    second = article(1, 事件编号="event-a", 摘要=QUOTE + " It covered additional tasks.")
    for i, row in enumerate((first, second)):
        db.put("情报库", str(i), **row)
    db.save()
    rows = [dict(db.require("情报库", str(i)), _old=False) for i in range(2)]
    flash.run(db, rows)
    assert send.call_count == 1
    state = flash._read(ledger(db), date(2026, 12, 18))
    assert state["daily"] == state["monthly"] == 2800


def test_deadline_after_reservation_releases_unsent_work(setup, monkeypatch):
    db, send = setup
    rows = fresh(db)
    clock = iter([0, 0, 301])
    monkeypatch.setattr(flash.time, "monotonic", lambda: next(clock))
    flash.run(db, rows)
    state = flash._read(ledger(db), date(2026, 12, 18))
    assert send.call_count == 0
    assert state["daily"] == state["monthly"] == 0 and state["keys"] == []
    monkeypatch.setattr(flash.time, "monotonic", lambda: 0)
    flash.run(db, rows)
    assert send.call_count == 1


def test_output_rejects_private_text():
    data = {"标题": "Agent study", "片段": QUOTE}
    base = {"标题": "研究人员评测智能体", "摘要": "METR 在 42 个开发任务上评测智能体。", "摘录": [1]}
    with pytest.raises(ValueError):
        flash.validate({**base, "摘要": "METR 在 42 个开发任务上评测智能体，详细情况属于内部资料。"}, data)
