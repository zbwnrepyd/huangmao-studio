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
