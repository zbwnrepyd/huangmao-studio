from hm.events import group


def row(number, **fields):
    return {
        "编号": number,
        "评测": "DemoBench",
        "标题": "DemoBench v2 发布",
        "摘要": "第二版增加多轮指标。",
        "发布时间": "2026-05-01",
        "原始链接": f"https://example.org/{number}",
        **fields,
    }


def test_reprint_and_followups_preserve_rows():
    original = row("original", 信源角色="评测组织方", 事件编号="existing")
    reprint = row("reprint", 标题="【转载】DemoBench v2 发布")
    retest = row("retest", 标题="DemoBench v2 独立复测", 发布时间="2026-05-10")
    critique = row("critique", 标题="DemoBench v2 质疑", 发布时间="2026-05-12")
    inputs = [reprint, critique, original, retest]
    results = group(inputs)
    assert [item["编号"] for item in results] == [item["编号"] for item in inputs]
    for old, new in zip(inputs, results):
        assert {key: new[key] for key in old} == old
    assert results[0]["事件编号"] == results[2]["事件编号"] == "existing"
    assert len({item["事件编号"] for item in results}) == 3
    assert results[1]["关联事件"] == results[3]["关联事件"] == "existing"
    assert group(results) == results


def test_does_not_merge_distinct_data_versions_scores_or_late_reprints():
    link = "https://example.org/leaderboard"
    original = row("original", 原始链接=link, 版本="v2", 数据集="公开测试集")
    inputs = [
        original,
        row("version", 原始链接=link, 版本="v3"),
        row("data", 原始链接=link, 数据集="保留测试集"),
        row("score", 原始链接=link, 跑分编号="R-1"),
        row("late", 原始链接=link, 发布时间="2026-05-16"),
    ]
    assert len({item["事件编号"] for item in group(inputs)}) == len(inputs)


def test_reprints_followups_and_revision_remain_distinct():
    from hm import intel, intake
    original = row('origin', 信源角色='评测组织方')
    reprints = [row(f'reprint-{n}', 标题='【转载】DemoBench v2 发布', 引用链接=original['原始链接'])
                for n in range(10)]
    critique = row('critique', 标题='DemoBench v2 评测遭质疑', 引用链接=original['原始链接'])
    withdraw = row('withdraw', 标题='DemoBench v2 撤回结果', 引用链接=original['原始链接'])
    grouped = group([original, *reprints, critique, withdraw])
    ids = [r['事件编号'] for r in grouped]
    assert len(set(ids[:11])) == 1
    assert len(set(ids)) == 3
    assert grouped[-1]['关联事件'] == grouped[-2]['关联事件'] == ids[0]
    clusters = intel.clusters(grouped)
    assert sorted(map(len, clusters)) == [1, 1, 11]
    assert intel.representative(next(g for g in clusters if len(g) == 11))['编号'] == 'origin'
    original_id = intake.article_id(original)
    correction = dict(original, 标题='DemoBench v2 更正 2026-05-03')
    assert intake.article_id(correction) != original_id
    assert intake.article_id(correction) == intake.article_id(dict(correction, 采集时间='2027-01-01'))
    assert len(intel.clusters(group([original, correction]))) == 2


def test_same_link_and_shared_event_id_never_merge_changed_test():
    from hm import intel
    base = row('a', 事件编号='old', 条件='工具 A', 原始链接='https://example.org/same')
    variants = [row('b', 事件编号='old', 条件='工具 B', 原始链接=base['原始链接']),
                row('c', 事件编号='old', 标题='DemoBench v3 发布', 原始链接=base['原始链接']),
                row('d', 事件编号='old', 标题='DemoBench v2 独立复测', 引用链接=base['原始链接']),
                row('e', 事件编号='old', 标题='DemoBench v2 质疑', 引用链接=base['原始链接'])]
    assert len(intel.clusters([base, *variants])) == 5


def test_title_explicit_tool_configuration_cannot_be_hidden_by_reference():
    from hm import intel
    a = row('a', 标题='DemoBench results with tool alpha', 原始链接='https://example.org/original')
    b = row('b', 标题='DemoBench results with tool beta', 引用链接=a['原始链接'])
    assert len(intel.clusters([a, b])) == 2
