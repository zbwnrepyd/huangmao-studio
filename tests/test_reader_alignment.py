from datetime import datetime, timezone

from hm import comparison, mobile, public_feed, reading

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def row(**changes):
    result = dict(编号='one', 标题='Claude vs Gemini: Claude is faster than Gemini',
                  摘要='Claude is faster than Gemini in a coding test.', 信源编号='metr-blog',
                  采集方式='自动', 原始链接='https://metr.org/blog/test', 采集时间=NOW.isoformat(),
                  中文标题='两款助手速度对比',
                  中文摘要='【背景】两款助手处理同一任务。【过程】比较响应时间。【结果】Claude 更快。',
                  摘要状态='本地编译，待核实')
    result.update(changes)
    return result


def test_reporting_does_not_join_person_or_media_as_products():
    text = ('Meta AI chief Alexandr Wang told a private gathering that humans were stupid '
            'compared with AI, according to The New York Times.')
    assert not comparison.comparable({'摘要': text})
    assert comparison.comparable({'标题': 'Claude vs Gemini: Claude is faster than Gemini'})
    assert comparison.comparable({'标题': 'Claude scored 85%, Gemini 80%.'})
    assert comparison.comparable({'标题': 'Claude 得分 85%，Gemini 得分 80%。'})
    assert not comparison.comparable({'摘要': 'Meta 公司负责人王明表示，人类与 AI 相比很愚蠢，据纽约时报报道。'})
    assert not comparison.comparable({'标题': 'Claude scores 75% on SWE-bench Verified'})


def test_audit_reports_only_fixed_codes_for_ready_rows():
    good = row()
    private = row(编号='two', 附件='private')
    assert reading.comparison_ready(good) and reading.comparison_ready(private)
    assert public_feed.audit_ready_rows([good, private], NOW) == {
        'one': 'public', 'two': 'mobile_filtered'}


def test_private_gathering_exception_requires_original_and_no_private_data():
    # 模拟已经通过新闻准入的其他新闻中提及公开报道的聚会。
    original = 'The report says the comment was made at a private gathering.'
    item = row(摘要=original, 中文摘要='【背景】报道提到一次聚会。'
               '【过程】有关人士在私人聚会上发表看法。【结果】该说法引发讨论。')
    def visible(r):
        return public_feed.public_feed(mobile.export([r], NOW), NOW)['events']
    assert visible(item)
    assert not visible(dict(item, 摘要='The report discusses a gathering.'))
    assert not visible(dict(item, 中文摘要=item['中文摘要'] + '私人资料未公开。'))
    assert not visible(dict(item, 中文摘要=item['中文摘要'] + '私人聚会上的名单被披露。'))


def test_old_translated_card_refresh_keeps_time_and_hand_edits():
    from datetime import timedelta
    from hm.store import Store

    db = Store()
    before = row(采集时间=(NOW - timedelta(days=2)).isoformat(), 中文标题='', 中文摘要='', 摘要状态='')
    db.put('情报库', before['编号'], **{k: v for k, v in before.items() if k != '编号'})
    catalog = {s['id']: s for s in public_feed.intake.config()}
    names = {sid: s['name'] for sid, s in catalog.items()}
    before['手机速读'] = reading._card(before, names, catalog)
    db.put('情报库', 'one', 手机速读=before['手机速读'])
    translated = row(采集时间=before['采集时间'], 摘要状态='机器摘录，待核实')
    db.put('情报库', 'one', 中文标题=translated['中文标题'], 中文摘要=translated['中文摘要'], 摘要状态=translated['摘要状态'])
    assert reading.refresh_translated_cards(db, {'one': before}, NOW) == 1
    current = db.get('情报库', 'one')
    assert translated['中文摘要'] in current['手机速读']
    assert current['采集时间'] == before['采集时间'] and not current.get('阅读中')
    db.put('情报库', 'one', 手机速读=before['手机速读'] + '\n手写')
    assert reading.refresh_translated_cards(db, {'one': before}, NOW) == 0
    db.put('情报库', 'one', 手机速读=before['手机速读'], 我的想法='私有')
    assert reading.refresh_translated_cards(db, {'one': before}, NOW) == 0


def test_metric_does_not_disappear_on_mobile_or_public_export():
    from hm import flash
    for metric in ("pass@1", "Pass@10", "pass@k"):
        item = row(中文摘要=f"这项测试中，Claude 的 {metric} 成绩为 60%。",
                   事实摘录=f"Claude scored 60% on {metric}.", 摘要状态="机器摘录，待核实")
        assert reading.comparison_ready(item)
        assert public_feed.audit_ready_rows([item], NOW) == {"one": "public"}
    for address in ("pass@1.org", "bob@1", "x.pass@1", "Pass@1-2", "alice@school.org", "token=sample"):
        assert not mobile.clean(address) and flash.UNSAFE.search(address)


def test_verified_backfill_matches_source_and_old_copy_without_touching_notes(monkeypatch):
    from datetime import timedelta
    from hm.store import Store
    before = row(摘要状态="机器摘录，待核实", 采集时间=(NOW - timedelta(days=2)).isoformat())
    before["手机速读"] = reading.mobile_card(before, {"metr-blog": "METR"})
    url = before["原始链接"]
    note = {"信源编号": "metr-blog", "原文出处": url, "原文指纹": reading._copy_hash(before["标题"], before["摘要"]),
            "旧稿指纹": reading._copy_hash(before["中文标题"], before["中文摘要"]), "摘录句": [1],
            "标题": "两款编程助手的速度对比", "正文": "在这次编程测试中，Claude 比 Gemini 更快。"}
    monkeypatch.setattr(reading, "_reading_notes", lambda _: {url: note})
    db = Store()
    db.data["情报库"] = {"one": before.copy()}
    assert reading.apply_verified_notes(db, now=NOW) == 1
    actual = db.require("情报库", "one")
    assert actual["事实摘录"] == before["摘要"]
    assert actual["中文摘要"] == note["正文"] and note["标题"] in actual["手机速读"]
    assert actual["采集时间"] == before["采集时间"] and not actual.get("阅读中")
    assert reading.apply_verified_notes(db, now=NOW) == 0
    for change in ({"摘要": "Source revised."}, {"中文摘要": "手工改过。"}, {"晚上聊": True},
                   {"手机速读": before["手机速读"] + "补充"}, {"备注": "保留"}, {"采集方式": "人工"}):
        db.data["情报库"]["one"] = before | change
        assert reading.apply_verified_notes(db, now=NOW) == 0
        assert db.require("情报库", "one") == before | change


def test_analogy_is_not_a_result_but_real_ab_test_is_in_scope():
    from hm import news_policy
    example = "He compares it to Anthropic using its own models to write code."
    assert not comparison.comparable({"摘要": example})
    ab = {"标题": "New tools for coding agents",
          "摘要": "Google reports up to 50% fewer tokens. The team ran internal A/B tests on open-source repositories."}
    assert news_policy.decide(ab)["scope"] == "benchmark"
    assert news_policy.decide(dict(ab, 摘要="A/B tests on landing pages led to 50% more sales."))["decision"] == "drop"
