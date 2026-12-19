from unittest.mock import patch

from hm import intake, reading
from hm.store import Store
from tests.test_flash import article
from tests.test_layout import migrated


def test_formal_prefers_completed_chinese_and_preview_finds_new():
    _, db = migrated()
    db.put('情报库', 'old', **article(事件编号='same', 证据角色='报道', 中文标题='中文标题', 中文摘要='团队发布了评测结果。'))
    db.put('情报库', 'new', **article(事件编号='same', 证据角色='一手', 中文标题='新标题'))
    assert reading.refresh(db, preview=True) == {'new'}
    assert reading.refresh(db) == 1
    assert db.get('情报库', 'old')['阅读中']
    assert not db.get('情报库', 'new').get('阅读中')
    db.put('情报库', 'old', 中文摘要='   ')
    assert reading.refresh(db) == 0


def test_collect_skips_bad_links_and_handles_bad_dates():
    db = Store()
    intake.seed(db)
    db.put('信源库', 'metr-blog', 最近成功='2026-01-10T00:00:00+00:00')
    rows = [
        dict(标题='Bad', 原始链接='http://[bad', 发布时间='2026-01-12T00:00:00+00:00'),
        dict(标题='Good', 原始链接='https://example.org/good', 发布时间='nonsense'),
        dict(标题='Old', 原始链接='https://example.org/old', 发布时间='2020-01-01T00:00:00'),
    ]
    with patch('hm.collect.fetch', return_value=(rows, [])):
        assert intake.collect(db, force=True, only='metr-blog') == []
    assert [x['标题'] for x in db.rows('情报库')] == ['Good']


def test_empty_index_is_valid_and_empty_rss_parser_fails():
    from hm.collect import fetch

    db = Store()
    intake.seed(db)
    catalog = intake.config()
    rss = next(x for x in catalog if x['kind'] == 'rss')
    index = next(x for x in catalog if x['kind'] == 'hn')
    with patch('hm.collect._download', return_value=b'<rss><channel/></rss>'):
        try:
            fetch(rss)
            assert False, 'empty RSS should fail'
        except ValueError:
            pass
    with patch('hm.collect.fetch', return_value=([], [])):
        assert intake.collect(db, force=True, only=index['id']) == []


def test_topics_require_specific_subject_and_signal():
    from hm import screen
    assert screen.topic('SpreadsheetBench') == '办公表格'
    assert screen.topic('New Excel agent tool released') == '办公表格'
    assert screen.topic('文生视频模型发布') == '视频生成'
    assert screen.topic('We tested speech synthesis models') == '音频生成'
    assert not screen.topic('A music festival releases its programme')
    assert not screen.topic('A video about a new model')
    assert not screen.identify({'标题': '文生视频模型发布'})


def test_filtered_feeds_accept_topics_and_skip_invalid_link():
    from hm.collect import _news, _index_news
    import json
    src = dict(kind='rss_opinion', url='https://example.org/feed', benchmark='', role='独立观点')
    feed = b'''<rss><channel>
      <item><title>Bad video generation model release</title><link>http://[bad</link></item>
      <item><title>Video generation model released</title><link>https://example.org/good</link></item>
      <item><title>Music festival programme</title><link>https://example.org/music</link></item>
    </channel></rss>'''
    assert [x['标题'] for x in _news(feed, src)] == ['Video generation model released']
    paper = {'paper': {'id': '1234', 'title': 'Speech synthesis model evaluation'}, 'publishedAt': '2026-01-01'}
    src.update(kind='papers')
    assert len(_index_news(json.dumps([paper]).encode(), src)) == 1
    src.update(kind='hn')
    hn = {'hits': [{'objectID': '123', 'title': 'New Excel model tested', 'points': 30, 'created_at': '2026-01-01'}]}
    assert len(_index_news(json.dumps(hn).encode(), src)) == 1


def test_topic_cards_reserve_space_with_chinese_summary():
    _, db = migrated()
    for i in range(15):
        db.put('情报库', str(i), **article(标题=f'Ordinary AI release {i}', 事件编号=str(i), 中文摘要='这是中文摘要。', 发布时间='2026-01-10T00:00:00+00:00'))
    for key, title in [('sheet', 'SpreadsheetBench evaluation'), ('video', 'Video generation model release'), ('audio', 'Speech synthesis model release')]:
        db.put('情报库', key, **article(标题=title, 事件编号=key, 中文摘要='这是中文摘要。', 发布时间='2026-01-09T00:00:00+00:00'))
    assert reading.refresh(db) == 12
    for key, label in [('sheet', '办公表格'), ('video', '视频生成'), ('audio', '音频生成')]:
        assert db.get('情报库', key)['阅读中']
        assert label in db.get('情报库', key)['手机速读']
