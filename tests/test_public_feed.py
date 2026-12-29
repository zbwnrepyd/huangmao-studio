from datetime import datetime, timedelta, timezone

from hm.public_feed import public_feed

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def source(**changes):
    return {'title': '公开研究', 'summary': '研究报告了测试结果。', 'source': 'METR 研究动态',
            'published': NOW.isoformat(), 'collected': NOW.isoformat(),
            'url': 'https://metr.org/blog/test?token=secret', 'original': 'Original text',
            'status': '机器摘录，待核实', 'rid': 'recSECRET', **changes}


def feed(*sources):
    return {'generated': 'secret', 'record_links': True, 'events': [
        {'title': '内部资料', 'category': '评测研究', 'collected': 'secret',
         'sources': list(sources), 'extra': 'secret'}]}


def test_whitelist_and_sanitization():
    result = public_feed(feed(source()), NOW)
    event = result['events'][0]
    assert set(result) == {'generated', 'events'}
    assert set(event) == {'title', 'category', 'collected', 'sources'}
    item = event['sources'][0]
    assert set(item) == {'title', 'summary', 'source', 'published', 'collected', 'url'}
    assert item['url'] == 'https://metr.org/blog/test'
    assert item['summary'] == '研究报告了测试结果。'
    assert 'secret' not in str(result).lower()
    assert event['title'] == item['title']


def test_raw_and_private_text_never_shown():
    result = public_feed(feed(source(summary='原始材料', original='原始材料'),
                              source(summary='原始片段', status='中文原文片段'),
                              source(summary='私人资料'),
                              source(title='recABC123')), NOW)
    assert result['events'] == []


def test_long_original_is_not_published_as_summary():
    original = '研究人员公布了结果。' * 25
    assert not public_feed(feed(source(summary=original, original=original)), NOW)['events']


def test_reject_bad_urls_future_and_malformed_entries():
    bad = ['https://127.0.0.1/', 'https://metr.org.evil.test/', 'https://user@metr.org/',
           'https://metr.org:444/', 'https://metr.org/token/abc', 'https://foo.feishu.cn/']
    rows = [source(url=u) for u in bad]
    assert public_feed(feed(source(collected=(NOW - timedelta(days=90)).isoformat())), NOW)['events']
    rows += [source(collected=(NOW + timedelta(seconds=1)).isoformat()), source(source='未知')]
    assert public_feed(feed(*rows, None), NOW)['events'] == []
    assert public_feed({'events': [None, {'sources': 'bad'}]}, NOW)['events'] == []


def test_public_fallbacks_and_no_raw_text():
    url = 'https://metr.org/blog/2026-12-22-amazon-ergo/'
    event = public_feed(feed(source(url=url, summary='英文内容', original='英文内容',
                                    status='中文原文片段')), NOW)['events'][0]
    assert 'Amazon Ergo' in event['title']
    assert '问卷' in event['sources'][0]['summary']
    assert '英文内容' not in str(event)
    assert public_feed(feed(source(title='推荐推荐 Recommendation')), NOW)['events']
    assert not public_feed(feed(source(url='https://metr.org/blog/recTEST123')), NOW)['events']


def test_public_source_destinations_and_required_identifiers():
    cases = [
        ('MathArena · 数学竞赛', 'https://matharena.ai/?comp=imo_2025&ref=track', 'https://matharena.ai/?comp=imo_2025'),
        ('Hugging Face 评测论文', 'https://arxiv.org/abs/2412.12345?tracking=1', 'https://arxiv.org/abs/2412.12345'),
        ('Hacker News 评测讨论', 'https://news.ycombinator.com/item?id=123&ref=track', 'https://news.ycombinator.com/item?id=123'),
        ('Arena · 图像榜', 'https://arena.ai/leaderboard/image/text-to-image', 'https://arena.ai/leaderboard/image/text-to-image'),
        ('Anthropic YouTube', 'https://www.youtube.com/watch?v=abcdefghijk&feature=share', 'https://www.youtube.com/watch?v=abcdefghijk'),
        ('Latent Space', 'https://www.youtube.com/watch?v=abcdefghijk', 'https://www.youtube.com/watch?v=abcdefghijk'),
    ]
    from hm import intake
    latent = next(x['name'] for x in intake.config() if x['id'] == 'latent-main')
    for name, url, expected in cases:
        name = latent if name == 'Latent Space' else name
        events = public_feed(feed(source(source=name, url=url)), NOW)['events']
        assert events and events[0]['sources'][0]['url'] == expected
    for url in ('https://www.youtube.com/watch?v=abcdefghijk&v=zzzzzzzzzzz',
                'https://www.youtube.com/watch?v=bad',
                'https://www.youtube.com/watch?token=secret'):
        assert not public_feed(feed(source(source='Anthropic YouTube', url=url)), NOW)['events']


def test_only_complete_chinese_sources_survive_and_become_representative():
    older = source(title="研究团队复测了智能体", collected="2025-12-21T09:00:00Z")
    for pending in [source(title="v2.1.355"), source(title="Release notes"),
                    source(summary=""), source(summary="暂无中文摘要，可直接查看原文。"),
                    source(summary="公开研究。"), source(summary="待补中文摘要。")]:
        assert public_feed(feed(pending), NOW)["events"] == []
        event, = public_feed(feed(pending, older), NOW)["events"]
        assert len(event["sources"]) == 1
        assert event["title"] == older["title"]
        assert event["collected"].startswith("2025-12-21")


def test_local_digest_reaches_public_site_without_original_or_notes():
    from hm import mobile
    row = dict(编号="one", 标题="Test", 信源编号="metr-blog", 采集方式="自动",
               原始链接="https://metr.org/blog/test", 采集时间=NOW.isoformat(),
               中文标题="研究人员比较三种工具", 中文摘要="三种工具中有两种能完成任务。",
               摘要状态="本地编译，待核实", 摘要="Raw article excerpt.", 我的想法="editor-only")
    result = public_feed(mobile.export([row], NOW), NOW)
    event, = result["events"]
    assert event["title"] == row["中文标题"]
    assert event["sources"][0]["summary"] == row["中文摘要"]
    assert "editor-only" not in str(result) and "Raw article" not in str(result)
    # Unapproved overrides must stay private.
    row["摘要状态"] = ""
    assert not public_feed(mobile.export([row], NOW), NOW)["events"]


def test_recomputed_score_does_not_authorize_edited_fields():
    from hm import intake, mobile
    url = next(s["url"] for s in intake.config() if s["id"] == "swe-verified")
    row = dict(编号="one", 标题="SWE", 信源编号="swe-verified", 采集方式="自动",
               原始链接=url, 采集时间=NOW.isoformat(), 跑分编号="sample",
               摘要="Alpha · 解决率 50%。", 摘要状态="榜单字段整理，待核实")
    assert public_feed(mobile.export([row], NOW), NOW)["events"]
    for key in ("中文标题", "中文摘要"):
        changed = dict(row, **{key: "这份改写尚未确认可以外发。"})
        assert not public_feed(mobile.export([changed], NOW), NOW)["events"]


def test_handwritten_title_does_not_inherit_raw_summary_status():
    from hm import mobile
    row = dict(编号="one", 标题="原版中文标题", 信源编号="metr-blog", 采集方式="自动",
               原始链接="https://metr.org/blog/test", 采集时间=NOW.isoformat(),
               摘要="研究人员对比了两个不同的版本。")
    assert public_feed(mobile.export([row], NOW), NOW)["events"]
    row["中文标题"] = "改写的中文标题"
    assert not public_feed(mobile.export([row], NOW), NOW)["events"]


def test_live_public_reader_requires_original_comparison_and_finished_digest():
    from hm import mobile, reading
    row = dict(编号="one", 标题="Claude vs Gemini: Claude is faster than Gemini", 信源编号="metr-blog",
               采集方式="自动", 原始链接="https://metr.org/blog/test",
               采集时间=(NOW - timedelta(days=4)).isoformat(), 中文标题="两款助手的响应速度对比",
               中文摘要="【背景】两款助手处理同一任务。【过程】比较首字响应时间。【结果】Claude 更快。",
               摘要状态="本地编译，待核实", 摘要="Raw article excerpt.", 我的想法="editor-only")
    for original, keep in ((row,True), (dict(row,标题="Weekly release"),False),
                           (dict(row,中文摘要="只有普通摘要，没有比较过程。"),False)):
        assert reading.comparison_ready(original) is keep
        result = public_feed(mobile.export([original], NOW, comparisons_only=True), NOW)
        assert bool(result["events"]) is keep
        assert "editor-only" not in str(result)


def test_corrected_benchmark_reaches_public_feed():
    from hm import mobile, reading
    row = dict(编号='retake', 标题='RetakeBench evaluates video models: metrics give high scores to wrong camera trajectory and distorted objects',
               摘要='RetakeBench study tests 7 video models on 83 examples and finds metrics give high scores to incorrect camera trajectories.',
               信源编号='papers', 采集方式='自动', 原始链接='https://arxiv.org/abs/2612.41441', 采集时间=NOW.isoformat())
    assert reading.comparison_ready(row)
    item, = public_feed(mobile.export([row], NOW, comparisons_only=True), NOW)['events']
    source, = item['sources']
    assert source['scope'] in ('benchmark', 'both')
    assert source['label'] == '评测争议'
    assert '轨迹错误' in source['summary']
    assert set(source) == {'title', 'summary', 'source', 'published', 'collected', 'url', 'scope', 'label', 'basis'}


def test_single_model_result_is_readable_as_benchmark():
    from hm import comparison, mobile, reading
    row = dict(编号='single', 标题='Claude scores 75% on SWE-bench Verified',
               摘要='Anthropic reports Claude solved 75% of SWE-bench Verified coding tasks.',
               信源编号='metr-blog', 采集方式='自动', 原始链接='https://metr.org/blog/single',
               采集时间=NOW.isoformat(), 中文标题='Claude 在编程测试中解决四分之三任务',
               中文摘要='【背景】Claude 参加 SWE-bench Verified 编程测试。【过程】Anthropic 报告任务解决率。【结果】解决率达到 75%。',
               摘要状态='本地编译，待核实')
    assert not comparison.comparable(row)
    assert reading.comparison_ready(row)
    item, = public_feed(mobile.export([row], NOW, comparisons_only=True), NOW)['events']
    assert item['sources'][0]['scope'] == 'benchmark'
    assert item['sources'][0]['label'] == '模型跑分'
