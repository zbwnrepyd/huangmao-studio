from hm import intake, reading, translation
from hm.store import Store


def test_configured_hosts_are_exact_and_restricted(monkeypatch):
    monkeypatch.setattr(intake, 'config', lambda: [
        {'id': 'new', 'kind': 'rss', 'hosts': ['news.example']},
        {'id': 'empty', 'kind': 'rss', 'hosts': []},
        {'id': 'community', 'kind': 'rss', 'hosts': ['forum.example'], 'role': '社区讨论'},
        {'id': 'video', 'kind': 'rss', 'hosts': ['youtube.com']},
    ])
    def trusted(sid, url):
        return translation._trusted({'信源编号': sid, '原始链接': url})
    assert trusted('new', 'https://news.example/story')
    assert not trusted('new', 'https://sub.news.example/story')
    assert not trusted('new', 'https://news.example.evil/story')
    assert not trusted('empty', 'https://news.example/story')
    assert not trusted('community', 'https://forum.example/story')
    assert not trusted('video', 'https://youtube.com/story')
    assert trusted('metr-blog', 'https://metr.org/blog/story')


def test_multisource_and_evening_refreshes_public_peers(monkeypatch):
    monkeypatch.setattr(intake, 'config', lambda: [{'id': 'a', 'name': '甲媒体'}, {'id': 'b', 'name': '乙媒体'}])
    db = Store()
    base = {'采集方式': '自动', '事件编号': 'same', '采集时间': intake.now(), '发布时间': intake.now(), '摘要': '公开报道。'}
    db.put('情报库', 'a', **base, 标题='发布新的模型', 信源编号='a', 原始链接='https://example.org/a', 晚上聊=True)
    db.put('情报库', 'b', **base, 标题='评测人员提出质疑', 信源编号='b', 原始链接='https://example.org/b')
    reading.refresh(db)
    card = db.get('情报库', 'b')['手机速读']
    assert '涉及 2 个来源' in card and '甲媒体：发布新的模型' in card
    assert '乙媒体' in reading.evening(db)[0]['同题来源']
    db.put('情报库', 'b', 中文标题='保密：内部资料')
    assert '乙媒体' not in reading.evening(db)[0]['同题来源']


def test_translation_only_latest_event_representative(monkeypatch):
    monkeypatch.setattr(intake, 'now', lambda: '2026-12-19T20:00:00+08:00')
    db = Store()
    base = {'采集方式': '自动', '事件编号': 'same', '标题': 'Claude vs Gemini benchmark study',
            '摘要': 'Researchers evaluated several models on a public benchmark dataset.',
            '信源编号': 'metr-blog', '发布时间': '2026-12-18T12:00:00+08:00'}
    for key, hour in [('old', '12'), ('new', '13')]:
        db.put('情报库', key, **base, 原始链接=f'https://metr.org/{key}', 采集时间=f'2026-12-18T{hour}:00:00+08:00')
    db._translation_collected = [{**db.get('情报库', k), '_old': True} for k in ('old', 'new')]
    assert [r['编号'] for r in translation.candidates(db)] == ['new']
    db._translation_collected = db._translation_collected[:1]
    assert translation.candidates(db) == []


def test_old_translation_does_not_hide_new_representative(monkeypatch):
    monkeypatch.setattr(intake, 'now', lambda: '2026-12-19T20:00:00+08:00')
    db = Store()
    base = {'采集方式': '自动', '事件编号': 'same', '标题': 'Claude vs Gemini benchmark study',
            '摘要': 'Researchers evaluated several models on a public benchmark dataset.',
            '信源编号': 'metr-blog', '发布时间': '2026-12-18T12:00:00+08:00'}
    db.put('情报库', 'old', **base, 原始链接='https://metr.org/old', 采集时间='2026-12-18T12:00:00+08:00',
           中文摘要='研究人员评测多个模型。', 摘要状态='机器摘录，待核实')
    db.put('情报库', 'new', **base, 原始链接='https://metr.org/new', 采集时间='2026-12-18T13:00:00+08:00')
    db._translation_collected = [{**db.get('情报库', 'new'), '_old': False}]
    assert [item['编号'] for item in translation.candidates(db)] == ['new']
    db.put('情报库', 'old', 中文标题='多款模型接受公开测试', 摘要状态='机器摘录，待核实')
    assert [item['编号'] for item in translation.candidates(db)] == ['new']


def test_video_and_community_are_explicit(monkeypatch):
    monkeypatch.setattr(intake, 'config', lambda: [
        {'id': 'v', 'name': '视频源', 'kind': 'rss', 'video': True, 'hosts': ['example.org']},
        {'id': 'c', 'name': '讨论区', 'kind': 'issues'},
    ])
    assert not translation._trusted({'信源编号': 'v', '原始链接': 'https://example.org/a'})
    base = {'采集方式': '自动', '采集时间': intake.now(), '标题': 'Public release', '摘要': 'A public release is announced.'}
    video = reading.mobile_card({**base, '信源编号': 'v', '原始链接': 'https://example.org/v'}, {'v': '视频源'})
    discussion = reading.mobile_card({**base, '信源编号': 'c', '原始链接': 'https://example.org/c'}, {'c': '讨论区'})
    assert '视频内容未译' in video
    assert '社区反馈，未经核实' in discussion


def test_evening_without_flags_skips_clustering(monkeypatch):
    from hm import intel
    db = Store()
    monkeypatch.setattr(intel, 'clusters', lambda _: (_ for _ in ()).throw(AssertionError('unexpected clustering')))
    assert reading.evening(db) == []


def test_community_status_does_not_repeat_caution(monkeypatch):
    monkeypatch.setattr(intake, 'config', lambda: [{'id': 'issues', 'name': '讨论区', 'kind': 'issues'}])
    card = reading.mobile_card({'标题': '用户反馈', '摘要': '用户费用或用量反馈；问题开放中，内容未经核实。',
                                '信源编号': 'issues', '采集方式': '自动', '原始链接': 'https://example.org/a'}, {'issues': '讨论区'})
    assert card.count('未经核实') == 1


def test_long_chinese_summary_preserves_sentences_and_conditions():
    long_unpunctuated = '这是公开内容' * 500
    assert reading._summary({'摘要': long_unpunctuated}) == '摘要较长，请查看原文及完整条件。'
    text = '研究团队发布了模型评测结果。' + '这是背景内容。' * 30 + '结果仅适用于公开测试。'
    summary = reading._summary({'摘要': text})
    assert '结果仅适用于公开测试。' in summary
    assert '更多内容及条件请查看原文。' in summary
    assert len(summary) < 220
    too_many_limits = '这是主要结果。' + '结果仅适用于特定条件。' * 50
    assert reading._summary({'摘要': too_many_limits}) == '摘要较长，请查看原文及完整条件。'
