import json
from unittest.mock import patch

from hm import collect


def test_issues_exclude_private_body_users_pr_and_spam():
    source = {'kind': 'issues', 'url': 'https://api.github.com/repos/openai/codex/issues?state=all', 'role': '社区讨论', 'benchmark': ''}
    def issue(number, title, **kw):
        return {'number': number, 'title': title, 'html_url': f'https://github.com/openai/codex/issues/{number}', 'state': 'open', 'created_at': '2026-01-01T00:00:00Z', 'labels': [], 'body': 'PRIVATE BODY', 'user': {'login': 'PRIVATE USER'}, **kw}
    rows = [issue(1, 'Responses become slower after update'), issue(2, 'Fix crash', pull_request={}), issue(3, 'Crypto giveaway bug'), issue(4, 'Feature request'), issue(5, 'Execution fails', html_url='https://evil.example/issues/5')]
    with patch.object(collect, '_download', return_value=json.dumps(rows).encode()):
        news, scores = collect.fetch(source)
    assert len(news) == 1 and scores == []
    assert news[0]['原始链接'] == 'https://github.com/openai/codex/issues/1'
    assert 'PRIVATE' not in json.dumps(news)


def test_generic_feed_ai_filter_is_opt_in():
    payload = b'<rss><channel><item><title>Cooking pasta</title><link>https://example.org/1</link></item><item><title>Claude model performance</title><link>https://example.org/2</link></item></channel></rss>'
    source = {'kind': 'rss', 'url': 'https://example.org/feed', 'benchmark': ''}
    assert len(collect._news(payload, source)) == 2
    assert [row['标题'] for row in collect._news(payload, {**source, 'ai_only': True})] == ['Claude model performance']


def test_youtube_media_description_and_original_link():
    payload = b'''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/"><entry><title>Video</title><yt:videoId>abcdefghijk</yt:videoId><link href="https://example.org/other"/><media:group><media:description>Testing Claude performance</media:description></media:group></entry></feed>'''
    source = {'kind': 'rss', 'url': 'https://www.youtube.com/feeds/videos.xml', 'benchmark': '', 'video': True, 'ai_only': True}
    rows = collect._news(payload, source)
    assert rows[0]['原始链接'] == 'https://www.youtube.com/watch?v=abcdefghijk'
    assert rows[0]['摘要'] == 'Testing Claude performance'


def test_issue_feedback_requires_specific_signal_and_never_exports_labels():
    source = {'url': 'https://api.github.com/repos/openai/codex/issues', 'benchmark': ''}
    def issue(n, title, labels=(), state='open'):
        return {'number': n, 'title': title, 'html_url': f'https://github.com/openai/codex/issues/{n}', 'state': state, 'labels': [{'name': x} for x in labels], 'body': 'private'}
    rows = [issue(1, '[Bug] Error when running', ['bug']), issue(2, 'Crashes in v1.2.3', ['reproducible'], 'closed'), issue(3, 'Token usage doubled after update'), issue(4, 'Requests slower after update'), issue(5, 'v1.2.3 crashes'), issue(6, 'Reproducible crash')]
    result = collect._issues(json.dumps(rows).encode(), source)
    assert [x['原始链接'].rsplit('/', 1)[-1] for x in result] == ['2', '3', '4']
    assert [x['摘要'] for x in result] == ['用户指定版本故障反馈；问题已关闭，内容未经核实。', '用户费用或用量反馈；问题开放中，内容未经核实。', '用户性能变化反馈；问题开放中，内容未经核实。']
    assert 'reproducible' not in str(result)


def test_forum_feedback_filter_and_chinese_ai_word_boundary():
    titles = ['如何部署模型', '用AI写代码的实际使用体验', 'AI编程速度变慢', '用AI写菜谱', 'The performance of ordinary cooking']
    payload = ('<rss><channel>' + ''.join(f'<item><title>{title}</title><link>https://example.org/{n}</link><description>private user details</description></item>' for n, title in enumerate(titles)) + '</channel></rss>').encode()
    source = {'kind': 'rss', 'url': 'https://example.org/rss', 'benchmark': '', 'ai_only': True, 'feedback_only': True}
    rows = collect._news(payload, source)
    assert [x['标题'] for x in rows] == titles[1:3]
    assert rows[0]['摘要'] == '社区使用体验反馈，内容未经核实。'
    assert rows[1]['摘要'] == '社区性能变化反馈，内容未经核实。'
    assert 'private' not in str(rows)
