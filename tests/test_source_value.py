from hm.review import report


def test_source_value_windows_clusters_privacy_and_latest_failure():
    data = {
        "信源库": [
            {"编号": "a", "名称": "甲", "最近检查": "2026-06-29", "运行结果": "采集失败 ValueError"},
            {"编号": "b", "名称": "乙"},
        ],
        "情报库": [
            {"编号": "1", "标题": "秘密标题", "信源编号": "a", "采集时间": "2026-06-29", "原始链接": "https://example.com/a", "我的想法": "私人想法"},
            {"编号": "2", "标题": "另一标题", "信源编号": "b", "采集时间": "2026-06-10", "引用链接": "https://example.com/a"},
            {"编号": "3", "标题": "独立标题", "信源编号": "a", "采集时间": "2026-06-30", "晚上聊": True},
            {"编号": "4", "标题": "将来", "信源编号": "b", "采集时间": "2026-07-01"},
            {"编号": "5", "标题": "无日期", "信源编号": "b"},
        ],
    }
    week = report(data, "2026-06-30")
    assert "| 甲 | 2 | 1 | 2 | 1 | 是 |" in week
    assert "| 乙 |" not in week
    assert "秘密标题" not in week and "私人想法" not in week
    assert "只保存最近结果" in week
    month = report(data, "2026-06-30", "30天")
    assert "| 乙 | 1 | 0 | 0 | 0 | — |" in month
    assert "2026-06-01 至 2026-06-30，按采集时间" in month


def test_empty_source_value():
    result = report({}, "2026-06-30")
    assert "| 暂无记录 | 0 | 0 | 0 | 0 | — |" in result
