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
