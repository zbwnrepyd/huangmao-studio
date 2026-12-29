import json

from hm import board_feed, board_profiles, directory


def test_profiles_cover_catalog_and_keep_sources():
    boards = board_feed.catalog()
    categories = {'综合能力', '编程开发', '数学与推理', '办公与电脑操作', '搜索与深度研究',
                  '智能体与长任务', '图像与设计', '视频生成', '音频与语音', '专业领域', '前沿与其他'}
    assert len(boards) == 32
    for board in boards:
        assert board['category'] in categories
        assert all(board.get(key) for key in ('summary', 'method', 'meaning', 'limits'))
        result = board_profiles.profile(board)
        assert set(result) == {'分类', '机构简介', '评测方法', '选型参考', '适用局限'}
        assert all(isinstance(value, str) and value for value in result.values())
        assert result['评测方法'] == board['method']
    assert all(url.startswith('https://') for _, url in board_profiles.PUBLISHERS.values())
    assert directory.validate(json.loads(directory.REGISTRY.read_text('utf8'))) == boards


def test_new_board_reuses_directory_fields():
    board = {'category': '专业领域', 'publisher': 'Vals AI', 'method': '评估研究任务。',
             'meaning': '用于初筛。', 'limits': '覆盖有限。'}
    result = board_profiles.profile(board)
    assert result == {'分类': '专业领域', '机构简介': board_profiles.PUBLISHERS['Vals AI'][0],
                      '评测方法': '评估研究任务。', '选型参考': '用于初筛。', '适用局限': '覆盖有限。'}


def test_swe_profile_reflects_all_submissions():
    board = next(b for b in board_feed.catalog() if b['id'] == 'swe-verified')
    assert '不同智能体' in board['method']
    assert '组合' in board['limits']


def test_enrich_uses_exact_official_slug_and_preserves_identity_and_metric():
    board = {'id': 'new-finance', 'name': 'Finance Agent', 'kind': 'products',
             'source_id': 'source', 'publisher': 'Vals AI',
             'url': 'https://www.vals.ai/benchmarks/fabv2-1',
             'summary': '待补充', 'method': '按原榜准确率排序。', 'meaning': '参考金融分析。'}
    enriched = board_profiles.enrich(board)
    assert enriched is not board
    assert all(enriched[key] == board[key] for key in ('id', 'name', 'kind', 'source_id', 'url', 'method', 'meaning'))
    assert enriched['category'] == '专业领域'
    assert '金融分析师' in enriched['summary']
    assert enriched['limits']
    assert board['summary'] == '待补充'
    assert board_profiles.profile({'publisher': 'Scale AI'})['机构简介'].startswith('Scale AI')


def test_enrich_leaves_unknown_or_other_host_unchanged():
    for url in ('https://www.vals.ai/benchmarks/unknown',
                'https://example.com/benchmarks/fabv2-1',
                'https://www.vals.ai/benchmarks/fabv2-1/extra'):
        board = {'url': url, 'summary': '保留', 'limits': '保留'}
        assert board_profiles.enrich(board) == board
