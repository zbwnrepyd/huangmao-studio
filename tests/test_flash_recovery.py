import json
from datetime import date

from hm import flash
from hm.store import Store, uid
from tests.test_flash import setup, fresh, ledger, response  # reuse isolated remote fixture


def bad_response():
    result = response()
    result['choices'][0]['message']['content'] = '{}'
    return result


def test_immediate_retry_reserves_budget_and_reports_reason(setup):
    db, send = setup
    rows = fresh(db)
    observed = []
    def send_result(key, body):
        state = flash._read(ledger(Store(remote=db.remote)), date(2026, 12, 18))
        observed.append((state['daily'], json.loads(body)))
        return bad_response() if len(observed) == 1 else response()
    send.side_effect = send_result
    flash.run(db, rows)
    assert [v[0] for v in observed] == [flash.SLOT, 2800 + flash.SLOT]
    assert '上次输出未通过校验' in observed[1][1]['messages'][0]['content']
    assert db.require('情报库', '0')['摘要状态'] == '机器摘录，待核实'
    assert db._flash_stats['按源']['metr-blog']['请求'] == 2
    assert db._flash_stats['按源']['metr-blog']['成功'] == 1
    flash.run(db, rows)
    assert send.call_count == 2


def test_legacy_failure_recovered_once_and_privacy_blocks(setup):
    db, send = setup
    row = fresh(db)[0]
    _, article = flash.payload(row)
    state = flash._read(ledger(db), date(2026, 12, 18))
    state['keys'] = [uid('F', article), uid('F', 'event', row.get('事件编号') or row['编号'])]
    state['daily'] = state['monthly'] = 2800
    flash._write(db, state)
    db.put('情报库', row['编号'], 摘要状态='中文或证据校验未通过，原文已保留', 备注='人工')
    db.save()
    flash.run(db, [row])
    assert send.call_count == 0
    db.put('情报库', row['编号'], 备注='')
    db.save()
    flash.run(db, [row])
    assert send.call_count == 1
    assert db.require('情报库', '0')['摘要状态'] == '机器摘录，待核实'
    flash.run(db, [row])
    assert send.call_count == 1


def test_json_wrapper_and_trailing_punctuation():
    article = {'标题': 'METR benchmark', '片段': 'METR evaluated agents on 42 development tasks.'}
    result = response()
    result['choices'][0]['message']['content'] = '```json\n' + json.dumps({
        '标题': ' 智能体评测 ', '摘要': ' METR 在 42 个开发任务上评测智能体 ', '摘录': [1]
    }, ensure_ascii=False) + '\n```'
    fields = flash._content(result, article)
    assert fields['中文摘要'] == 'METR 在 42 个开发任务上评测智能体。'
    assert fields['事实摘录'] == article['片段']


def test_comparison_rejects_swapped_numbers_and_direction():
    import pytest
    source = 'Claude scored 80% and Gemini scored 70%. Claude outperformed Gemini.'
    with pytest.raises(ValueError, match='数字'):
        flash._check_claims('Claude 得分 70%，Gemini 得分 80%。', source)
    with pytest.raises(ValueError, match='方向'):
        flash._check_claims('Gemini 超过 Claude。', source)
    flash._check_claims('Claude 得分 80%，Gemini 得分 70%。', source)


def test_service_failure_recovered_once_next_run(setup):
    db, send = setup
    rows = fresh(db)
    send.side_effect = TimeoutError('private message')
    flash.run(db, rows)
    assert send.call_count == 1
    send.side_effect = None
    send.return_value = response()
    flash.run(db, rows)
    assert send.call_count == 2
    assert db._flash_stats['回补'] == 1
    assert db._flash_stats['回补成功'] == 1
    assert db.require('情报库', '0')['摘要状态'] == '机器摘录，待核实'


def test_attempt_limit_survives_removed_dedup_keys(setup):
    db, send = setup
    rows = fresh(db)
    send.return_value = bad_response()
    flash.run(db, rows)
    flash.run(db, rows)
    state = flash._read(ledger(db), date(2026, 12, 18))
    state['keys'] = []
    flash._write(db, state)
    db.save()
    flash.run(db, rows)
    assert send.call_count == 3


def test_compare_does_not_accept_unrelated_product_launch(monkeypatch):
    import pytest
    from hm import news_policy
    monkeypatch.setattr(news_policy, 'decide', lambda row: {'scope': 'compare'})
    monkeypatch.setattr(flash.intake, 'comparable', lambda row: True)
    fields = {'中文摘要': '某产品正式发布。', '事实摘录': 'Claude outperformed Gemini in a test.'}
    with pytest.raises(ValueError, match='比较结果'):
        flash.check_news(fields, {'标题': 'Claude vs Gemini', '片段': fields['事实摘录']})


def test_payload_leaves_space_for_reason(setup, monkeypatch):
    db, send = setup
    rows = fresh(db)
    original_style = flash._style()
    monkeypatch.setattr(flash, '_style', lambda: original_style + '\n' + 'x' * 3000)
    body, _ = flash.payload(rows[0])
    assert len(body) <= flash.MAX_BYTES - 256
    send.side_effect = [bad_response(), response()]
    flash.run(db, rows)
    assert send.call_count == 2
    assert len(send.call_args.args[1]) <= flash.MAX_BYTES


def test_escaped_percent_and_group_separators_must_keep_value_and_unit():
    import pytest
    quote = r"The audit covered 2,119 entries, and 98.6\% of perfect entries failed a test."
    article = {"标题": "Auditing app benchmarks", "片段": quote}
    data = {"标题": "应用评测审计", "摘要": "团队核查了 2119 份记录，98.6% 的满分应用仍有测试未通过。", "摘录": [1]}
    assert flash.validate(data, article)["事实摘录"] == quote
    for bad in ("98.7%", "98.6", "9.86%"):
        with pytest.raises(ValueError, match="摘要数字缺少"):
            flash.validate(dict(data, 摘要=data["摘要"].replace("98.6%", bad)), article)


def test_no_version_confusion_with_percentages():
    import pytest
    from hm import comparison
    source = r"Claude scored 80\% and Gemini scored 70 %."
    assert comparison.comparable({"摘要": "Claude 80%，Gemini 70%。"})
    for summary in ("Claude 70%，Gemini 80%。", "Claude 得分70%，Gemini 得分80%。"):
        with pytest.raises(ValueError, match="数字"):
            flash._check_claims(summary, source)
    assert flash._comparison_claims("Claude 3.5 得分80%。")[0] == {"claude3.5": "80%"}


def test_public_report_discards_whole_link_sentence_only():
    row = dict(标题="An AI benchmark", 摘要="TinyASR beat Whisper on 193 of 197 test sets. Demo at https://example.org/demo.",
               信源编号="marktechpost", 原始链接="https://www.marktechpost.com/demo/")
    body, article = flash.payload(row)
    assert "193" in article["片段"] and b"example.org" not in body
    assert not flash.payload(dict(row, 摘要=row["摘要"] + " Confidential."))
    assert not flash.payload(dict(row, 原始链接="https://notmarktechpost.com/"))


def test_late_benchmark_result_is_grounded_in_original_not_just_first_six_lines():
    import pytest
    quote = r"Of 2,119 entries, 98.6\% of perfect-score entries still failed a business test."
    lead = " ".join(f"Researchers evaluated benchmark tasks with method {i}." for i in range(8))
    raw = dict(标题="Claude scores 82% on SWE-bench", 摘要=lead + " " + quote)
    article = {"标题": raw["标题"], "片段": quote}
    fields = flash.validate(dict(标题="应用评测审计", 摘要="满分应用中，98.6% 仍有业务测试未通过。", 摘录=[1]), article)
    assert flash.check_news(fields, article, raw) == fields
    other = "The company added 20% more seats in its office."
    with pytest.raises(ValueError, match="没有引用"):
        flash.check_news(dict(fields, 事实摘录=other), article, dict(raw, 摘要=lead + " " + other))
