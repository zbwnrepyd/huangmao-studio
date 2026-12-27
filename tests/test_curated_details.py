from hm import curated, intake
from hm.store import uid


class DB:
    def __init__(self, rows=None):
        self.data = rows or {}

    def get(self, table, key):
        return self.data.get(key)


def source():
    return {"id": "aa-articles", "url": "https://artificialanalysis.ai/articles", "kind": "curated"}


def item(n):
    return {"标题": str(n), "原始链接": f"https://artificialanalysis.ai/articles/{n}", "摘要": "目录"}


def test_details_limit_retry_and_existing(monkeypatch):
    calls = []
    monkeypatch.setattr("hm.collect._article_text", lambda url: calls.append(url) or "Measured 42% under test conditions.")
    items = [item(n) for n in range(5)]
    old = {uid("I", items[0]["原始链接"]): {"采集方式": "人工"}}
    db = DB(old)
    budget = [2]
    result = curated.enrich_new(source(), items, items, db, budget)
    assert len(calls) == 2 and budget == [0]
    assert len(result) == 4
    assert result[0]["摘要状态"] == "详情已采集"
    assert result[2]["摘要状态"] == "详情待采集"
    retry = item(3)
    db.data[uid("I", retry["原始链接"])] = {"采集方式": "自动", "信源编号": "aa-articles", "摘要状态": "详情待采集"}
    assert curated.enrich_new(source(), [], [retry], db, [12])[0]["摘要状态"] == "详情已采集"


def test_details_failure_and_cross_origin(monkeypatch):
    calls = []
    monkeypatch.setattr("hm.collect._article_text", lambda url: calls.append(url) or "")
    bad = item(1)
    bad["原始链接"] = "https://evil.example/articles/1"
    good = item(2)
    out = curated.enrich_new(source(), [bad, good], [], DB(), [12])
    assert out[0]["摘要状态"] == "详情地址不可信"
    assert out[1]["摘要状态"] == "详情采集失败"
    assert calls == [good["原始链接"]]


def test_initial_undated_directory_is_baseline():
    entries = [item(1)]
    accepted, baseline = intake.directory_delta(entries, {}, "2026-06-01T12:00:00+00:00")
    assert not accepted and baseline
    accepted, _ = intake.directory_delta(entries + [item(2)], {"上次目录": baseline, "最近成功": "2026-06-01T12:00:00+00:00"}, "2026-06-02T12:00:00+00:00")
    assert [x["标题"] for x in accepted] == ["2"]


def test_detail_to_summary_keeps_numbers_and_private_flags(monkeypatch):
    from hm import flash, translation
    from hm.store import Store
    from hm import collect

    title = 'Claude vs Gemini: Enterprise test results'
    row = dict(标题=title, 原始链接='https://labs.scale.com/leaderboard/agentic-co',
               摘要='', 发布时间=intake.now(), 类型='机构动态')
    sid = 'scale-leaderboards'
    db = Store()
    intake.seed_sources(db)
    text = 'We measured performance on enterprise tasks. ' + ''.join(
        f'The team defined this work process in appendix {i}. ' for i in range(120))
    text += 'Average score was 74.2%, but complete delivery was just 23.6%.'
    monkeypatch.setattr(collect, 'fetch', lambda src: ([dict(row)], []))
    monkeypatch.setattr(collect, '_article_text', lambda link: text)
    assert not intake.collect(db, only=sid, force=True)
    fresh, = translation.candidates(db)
    _, article = flash.payload(fresh)
    assert '74.2%' in article['片段'] and '23.6%' in article['片段']
    assert len(fresh['摘要']) <= 4000
    db.put('情报库', fresh['编号'], 经典案例=True, 我的想法='不要外发')
    assert not translation.candidates(db)


def test_retry_is_bounded_and_never_sends_directory_copy(monkeypatch):
    from hm import collect, translation
    from hm.store import Store
    db = Store()
    intake.seed_sources(db)
    calls = []
    article = {**item(7), '标题': 'Claude vs Gemini', '发布时间': intake.now(), '摘要': 'Only the public directory text, not the evidence.'}
    monkeypatch.setattr(collect, 'fetch', lambda src: ([dict(article)], []))
    monkeypatch.setattr(collect, '_article_text', lambda link: calls.append(link) or '')
    for expected in ['详情采集失败', '详情重试失败', '详情重试失败']:
        assert not intake.collect(db, only='aa-articles', force=True)
        assert db.rows('情报库')[0]['摘要状态'] == expected
        assert not translation.candidates(db)
    assert len(calls) == 2


def test_metrics_are_not_email_addresses():
    from hm import flash
    assert not flash.UNSAFE.search('The pass@1 score was 40% versus 79% on Pass@3.')
    for addr in ['pass@1.org', 'bob@1', 'x.pass@1', 'Pass@1-2', 'alice@school.org', 'token=sample']:
        assert flash.UNSAFE.search(addr)
