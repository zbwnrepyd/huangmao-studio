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
