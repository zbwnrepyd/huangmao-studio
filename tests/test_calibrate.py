import pytest

from hm.calibrate import evaluate


def test_metrics_exclude_unlabeled_and_reset_duplicates_each_day(monkeypatch):
    def propose(items):
        return [
            {"题目": item["题目"], "情报编号": item["引用"]}
            for item in items
            if "引用" in item
        ]

    monkeypatch.setattr("hm.calibrate.propose", propose)
    items = [
        {"编号": "a", "题目": "有效", "引用": "a"},
        {"编号": "b", "题目": "负例", "引用": "b"},
        {"编号": "c", "题目": "未知", "引用": "b, c"},
        {"编号": "d", "题目": "合并", "引用": "a, c"},
        {"编号": "e", "题目": "未知", "引用": "e"},
        {"编号": "f", "题目": "第六项", "引用": "f"},
    ]
    report = evaluate(
        [
            {"items": items, "relevant": ["a", "f"], "irrelevant": ["b"]},
            {"items": items[:1], "relevant": ["a"]},
        ]
    )

    assert report["前五有效率"] == 3 / 4
    assert report["漏选率"] == 1 / 3
    assert report["重复率"] == 3 / 6
    assert report["覆盖率"] == 4 / 6


def test_empty_samples_have_undefined_rates():
    report = evaluate([])
    assert report["样本天数"] == 0
    assert all(
        report[key] is None for key in ("前五有效率", "漏选率", "重复率", "覆盖率")
    )


def test_conflicting_labels_rejected():
    with pytest.raises(ValueError, match="同时标为"):
        evaluate([{"items": [{"编号": "a"}], "relevant": ["a"], "irrelevant": ["a"]}])


def test_duplicate_detection_prioritizes_event_ids(monkeypatch):
    items = [
        {"编号": "a", "事件编号": "1"},
        {"编号": "b", "事件编号": "1"},
        {"编号": "c", "事件编号": "2"},
    ]
    monkeypatch.setattr(
        "hm.calibrate.propose",
        lambda _: [
            {"题目": "相同题目", "情报编号": "a"},
            {"题目": "另一题目", "情报编号": "b"},
            {"题目": "相同题目", "情报编号": "c"},
        ],
    )
    assert evaluate([{"items": items}])["重复率"] == 1 / 3
