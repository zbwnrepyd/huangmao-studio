from hm import board_evidence


def row(key='a', **kw):
    return dict({'编号': key, '标题': 'OSWorld 2.0 benchmark results show 20% success',
                 '摘要': 'OSWorld 2.0 benchmark evaluates AI agents on tasks; results show 20% success.',
                 '中文标题': 'OSWorld 2.0 评测显示任务成功率为两成',
                 '中文摘要': '【背景】研究人员评估智能体操作电脑。 【过程】OSWorld 2.0 使用桌面任务进行测试。 【结果】任务成功率为 20%。',
                 '摘要状态': '本地编译，待核实', '采集方式': '自动', '信源编号': 'metr-blog',
                 '原始链接': 'https://metr.org/blog/osworld', '采集时间': '2025-01-02T00:00:00Z',
                 '发布时间': '2025-01-01'}, **kw)


def board(**kw):
    return dict({'id': 'os', 'name': 'OSWorld 2.0', 'url': 'https://os-world.github.io/',
                 'meaning': '评估长流程能否全程交给电脑助手。', 'limits': '测试版本和预算会改变难度。'}, **kw)


def test_precise_version_and_concrete_selection_guidance():
    b, n = board_evidence.build([board(), board(id='os1', name='OSWorld 1.0')], [row()])
    assert n['a']['关联榜单'] == 'OSWorld 2.0'
    assert '测试版本和预算' in n['a']['选型参考']
    assert 'https://metr.org/blog/osworld' in b['os']['相关新闻']
    assert not b['os1']['相关新闻']
    assert not b['os']['采用与争议']


def test_privacy_and_untrusted_urls_are_not_exposed():
    rows = [row('private', 备注='保密', 我的想法='secret'), row('attachment', 附件='private'),
            row('manual', 采集方式='人工'), row('badurl', 原始链接='https://metr.org.evil.test/x'),
            row('secret', 原始链接='https://metr.org/blog/osworld?token=secret'),
            row('unreviewed', 摘要状态='')]
    b, n = board_evidence.build([board()], rows)
    assert not n and not b['os']['相关新闻']
    assert 'secret' not in str((b, n))


def test_new_benchmark_and_routine_update():
    fresh = row('new', 标题='Researchers introduce NovelBench benchmark for AI agent tasks',
                摘要='Researchers introduce NovelBench benchmark for AI agents, with 50 tasks and a scoring method.',
                中文标题='研究者推出 NovelBench 评测', 中文摘要='【背景】研究人员提出新的智能体评测。 【过程】NovelBench 使用 50 个任务进行测试。 【结果】研究团队公布了评测方法。')
    routine = row('routine', 标题='NovelBench updates task dataset', 摘要='NovelBench updates task dataset for AI agent evaluation.',
                  中文标题='NovelBench 例行更新任务集', 中文摘要='【背景】研究人员维护智能体评测。 【过程】NovelBench 更新评测任务集。 【结果】研究团队公布了更新内容。')
    _, news = board_evidence.build([], [fresh, routine])
    assert news['new']['新榜线索'] is True
    assert news['routine']['新榜线索'] is False


def test_no_fabricated_independent_opinion_or_vendor_name_match():
    other = row(标题='METR benchmark results for AI agents show 20% success',
                摘要='METR benchmark tests AI agents on tasks, showing 20% success.',
                中文标题='METR 评测发现智能体任务成功率为两成', 中文摘要='【背景】研究人员评估智能体。 【过程】研究团队使用任务进行测试。 【结果】任务成功率为 20%。')
    b, n = board_evidence.build([board(name='METR · Time Horizons')], [other])
    assert n['a']['关联榜单'] == ''
    assert not n['a']['各方回应'] and not b['os']['相关新闻']


def test_shared_source_url_does_not_cross_match_other_boards():
    first = board(id='one', name='AlphaBench', url='https://metr.org/blog/shared')
    second = board(id='two', name='BetaBench', url='https://metr.org/blog/shared')
    record = row(标题='AlphaBench benchmark results show 20% success for AI agents',
                 摘要='AlphaBench benchmark evaluates AI agents on tasks and reports 20% success.',
                 中文标题='AlphaBench 测试智能体成功率为两成',
                 中文摘要='【背景】研究团队评估智能体表现。 【过程】AlphaBench 测试电脑操作任务。 【结果】任务成功率为 20%。',
                 原始链接='https://metr.org/blog/shared')
    b, n = board_evidence.build([first, second], [record])
    assert n['a']['关联榜单'] == 'AlphaBench'
    assert b['one']['相关新闻'] and not b['two']['相关新闻']


def test_unlisted_new_version_remains_a_clue_when_old_version_is_mentioned():
    record = row(标题='OSWorld 3.0 updates benchmark dataset and scoring rules',
                 摘要='OSWorld 3.0 updates benchmark dataset and scoring rules for AI agent tasks. OSWorld 2.0 was the previous version.',
                 中文标题='OSWorld 3.0 更新任务集与评分规则',
                 中文摘要='【背景】OSWorld 2.0 用于智能体评测。 【过程】OSWorld 3.0 更新任务集与评分规则。 【结果】研究团队公布新版评测方法。')
    _, n = board_evidence.build([board()], [record])
    assert n['a']['新榜线索'] is True
    _, n = board_evidence.build([board(), board(id='os3', name='OSWorld 3.0')], [record])
    assert n['a']['新榜线索'] is False


def test_attributed_adoption_requires_first_hand_independent_evidence():
    record = row(标题='We independently tested AI agents using OSWorld 2.0 benchmark results',
                 摘要='We independently tested AI agents using OSWorld 2.0 benchmark tasks; our results show 20% success.',
                 中文标题='研究团队独立实测 OSWorld 2.0',
                 中文摘要='【背景】研究团队评估电脑操作智能体。 【过程】我们自行使用 OSWorld 2.0 进行独立实测。 【结果】任务成功率为 20%。')
    b, _ = board_evidence.build([board()], [record])
    assert '2025-01-01' in b['os']['采用与争议']
    assert 'https://metr.org/blog/osworld' in b['os']['采用与争议']
    b, _ = board_evidence.build([board()], [dict(record, 引用链接='https://other.example/report')])
    assert not b['os']['采用与争议']


def test_longer_board_name_does_not_implicitly_match_prefix_board():
    work = board(id='work', name='CUA-bench Work', url='https://metr.org/work')
    generic = board(id='generic', name='CUA-bench', url='https://metr.org/generic')
    r = row(标题='CUA-bench Work benchmark results show 20% success for AI agents',
            摘要='CUA-bench Work benchmark evaluates AI agents on tasks and reports 20% success.',
            中文标题='CUA-bench Work 测试智能体的任务成功率',
            中文摘要='【背景】研究团队评估智能体表现。 【过程】CUA-bench Work 测试电脑操作任务。 【结果】任务成功率为 20%。')
    b, n = board_evidence.build([generic, work], [r])
    assert n['a']['关联榜单'] == 'CUA-bench Work'
    assert not b['generic']['相关新闻']


def test_dynamic_name_can_be_mentioned_without_directory_brand():
    _, news = board_evidence.build([board(name="Vals AI · OSWorld 2.0", publisher="Vals AI")], [row()])
    assert news['a']['关联榜单'] == "Vals AI · OSWorld 2.0"


def test_untranslated_lead_is_internal_only():
    pending = row(标题='Researchers introduce NovelBench benchmark for AI agent tasks',
                  摘要='Researchers introduce NovelBench benchmark for AI agents, with 50 tasks and a scoring method.',
                  中文标题='', 中文摘要='', 摘要状态='待译')
    boards, items = board_evidence.build([board()], [pending])
    assert items['a'] == {"新榜线索":True, "关联榜单":"", "各方回应":"", "选型参考":""}
    assert not boards["os"]["相关新闻"]
    for change in ({"收件编号":"private"}, {"筛选反馈":"不相关"}, {"附件":"not-public"}):
        assert not board_evidence.build([board()], [dict(pending, **change)])[1]


def named_row(name, key='a', **kw):
    return row(key, 标题=f'{name} benchmark results show 20% success for AI agents',
               摘要=f'{name} benchmark tests AI agents and reports 20% success.',
               中文标题=f'{name} 评测显示智能体任务成功率为两成',
               中文摘要=f'【背景】研究人员评估智能体。 【过程】{name} 测试电脑操作任务。 【结果】任务成功率为 20%。', **kw)


def test_explicit_aliases_and_ambiguous_short_names():
    boards = [board(id='claim', name='Vals AI · Claim Bench', publisher='Vals AI'),
              board(id='sense', name="Scale AI · Humanity's Sixth Sense", publisher='Scale AI'),
              board(id='text', name='Arena · 文本对话', publisher='Arena'),
              board(id='vision', name='Arena · 看图问答', publisher='Arena')]
    rows = [named_row('ClaimBench', 'claim'), named_row('Humanity’s Sixth Sense', 'sense'),
            named_row('Chatbot Arena', 'text'), named_row('HSS', 'hss'),
            named_row('Scale AI', 'scale'), named_row('Chatbot Arena image', 'image'),
            named_row('ClaimBench 2.0', 'version')]
    _, n = board_evidence.build(boards, rows)
    assert n['claim']['关联榜单'] == 'Vals AI · Claim Bench'
    assert n['sense']['关联榜单'] == "Scale AI · Humanity's Sixth Sense"
    assert n['text']['关联榜单'] == 'Arena · 文本对话'
    assert all(not n[k]['关联榜单'] for k in ('hss', 'scale', 'image', 'version'))


def test_separator_variants_and_version_boundaries():
    boards = [board(id='work', name='CUA-bench Work'), board(id='base', name='CUA-bench'),
              board(id='os', name='OSWorld 2.0')]
    _, n = board_evidence.build(boards, [named_row('CUA bench Work', 'work'),
                                          named_row('OSWorld 2.0.1', 'version')])
    assert n['work']['关联榜单'] == 'CUA-bench Work'
    assert not n['version']['关联榜单']


def test_official_url_tracking_parameters_and_subboard_query():
    boards = [board(id='one', name='AlphaBench', url='https://metr.org/leaderboard?category=text'),
              board(id='two', name='BetaBench', url='https://metr.org/leaderboard?category=image')]
    records = [named_row('Model evaluation', 'text', 原始链接='https://metr.org/leaderboard?utm_source=news&category=text'),
               named_row('Model evaluation', 'unknown', 原始链接='https://metr.org/leaderboard?category=video')]
    _, n = board_evidence.build(boards, records)
    assert n['text']['关联榜单'] == 'AlphaBench'
    assert not n['unknown']['关联榜单']
