from itertools import permutations

from hm.intel import clusters


def row(key, title, day="2026-01-01", **fields):
    return {"编号": key, "事件编号": key, "标题": title, "信源编号": key,
            "发布时间": day, "原始链接": f"https://example.org/{key}", **fields}


def groups(rows):
    return {frozenset(r["编号"] for r in group) for group in clusters(rows)}


def test_bilingual_release_and_versions():
    a = row("a", "OpenAI发布GPT-5.2模型")
    b = row("b", "OpenAI launches GPT-5.2")
    c = row("c", "OpenAI launches GPT-5.3")
    assert groups([a, b, c]) == {frozenset("ab"), frozenset("c")}


def test_benchmark_and_conflicting_facts():
    a = row("a", "GPT-5.2在SWE-bench评测结果", 评测="SWE-bench", 条件="verified")
    b = row("b", "GPT-5.2 results on SWE-bench", 评测="SWE-bench", 条件="verified")
    c = row("c", "GPT-5.2 results on SWE-bench", 评测="SWE-bench", 条件="different")
    assert groups([a, b, c]) == {frozenset("ab"), frozenset("c")}


def test_no_chain_or_time_drift_and_deterministic():
    rows = [row("a", "发布GPT-5.2", "2026-01-01"),
            row("b", "GPT-5.2 launches", "2026-01-03"),
            row("c", "GPT-5.2 released", "2026-01-05")]
    expected = groups(rows)
    assert sorted(map(len, expected)) == [1, 2]
    assert all(groups(list(order)) == expected for order in permutations(rows))


def test_different_action_and_inferred_related_event():
    a = row("a", "GPT-5.2发布")
    b = row("b", "GPT-5.2出现故障", 关联事件="a")
    c = row("c", "GPT-5.2故障再次出现")
    assert len(groups([a, b, c])) == 3


def test_explicit_citation_preserves_opinion_and_scores():
    a = row("a", "GPT-5.2发布", 跑分编号="score")
    b = row("b", "对发布的批评", 引用链接=a["原始链接"], 我的想法="保留")
    result = clusters([a, b])
    assert len(result) == 1 and result[0][1]["我的想法"] == "保留"
    assert {r["编号"] for r in result[0]} == {"a", "b"}


def test_distinct_issues_scores_and_test_conditions():
    pairs = [
        ("GPT-5.2 SWE-bench issue #101", "GPT-5.2 SWE-bench issue #102"),
        ("GPT-5.2 SWE-bench score 87", "GPT-5.2 SWE-bench score 91"),
        ("GPT-5.2 SWE-bench Pass@1", "GPT-5.2 SWE-bench Pass@5"),
    ]
    for first, second in pairs:
        assert len(groups([row("a", first, 评测="SWE-bench"),
                           row("b", second, 评测="SWE-bench")])) == 2


def test_candidate_index_does_not_compare_unrelated_rows(monkeypatch):
    from hm import intel

    calls = 0
    original = intel._automatic_match

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(intel, "_automatic_match", counted)
    rows = [row(str(i), f"Distinct independent topic number {i}") for i in range(2000)]
    assert len(intel.clusters(rows)) == 2000
    assert calls < 2000


def test_similar_non_model_news_and_opposite_or_different_facts():
    for a, b in [
        ("微软收购动视暴雪交易正式完成", "微软收购动视暴雪交易正式完成的消息"),
        ("Adobe上调创意云产品价格", "Adobe上调创意云产品价格消息"),
        ("OpenAI发布全新评测HumanityBench", "OpenAI发布全新评测HumanityBench消息"),
        ("Microsoft acquires Activision Blizzard", "Microsoft acquires Activision Blizzard today"),
    ]:
        assert len(groups([row("a", a), row("b", b)])) == 1
    for a, b in [
        ("微软收购动视暴雪交易正式完成", "微软收购另一游戏公司交易完成"),
        ("Adobe上调创意云产品价格", "Adobe下调创意云产品价格"),
        ("微软以100亿美元收购动视暴雪", "微软以200亿美元收购动视暴雪"),
    ]:
        assert len(groups([row("a", a), row("b", b)])) == 2


def test_github_distinct_issue_urls_never_merge():
    a = row("a", "GPT-5.2 results on SWE-bench", 评测="SWE-bench", 原始链接="https://github.com/example/project/issues/42")
    b = row("b", "GPT-5.2 results on SWE-bench", 评测="SWE-bench", 原始链接="https://github.com/example/project/issues/43")
    assert len(groups([a, b])) == 2


def test_replaced_subject_and_price_direction_remain_distinct():
    cases = [
        ("OpenAI发布新的编程工具", "OpenAI发布新的办公工具"),
        ("微软发布全新办公助手", "微软发布全新编程助手"),
        ("谷歌收购先进芯片公司", "谷歌收购先进软件公司"),
        ("Adobe宣布上调创意云价格", "Adobe宣布下调创意云价格"),
    ]
    for a, b in cases:
        assert len(groups([row("a", a), row("b", b)])) == 2
