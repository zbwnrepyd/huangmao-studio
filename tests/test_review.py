import tempfile
import unittest
from pathlib import Path

from hm.review import parse_csv, report


def post(key, work, actual, platform="小红书", state="已发布"):
    return {
        "编号": key,
        "作品编号": work,
        "账号": "工作室",
        "平台": platform,
        "计划时间": "2026-06-02",
        "实际时间": actual,
        "状态": state,
    }


class ReviewTests(unittest.TestCase):
    def test_csv_validates_and_preserves_blank(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "回填.csv"
            posts = [post("P1", "W1", "2026-06-06")]
            header = "发布编号,观察期,阅读,收藏,备注\n"
            path.write_text(header + "P1,7天,0,,补录\n", encoding="utf-8-sig")
            self.assertEqual(
                parse_csv(path, posts),
                [
                    {
                        "编号": "P1-7天",
                        "发布编号": "P1",
                        "观察期": "7天",
                        "阅读": 0,
                        "收藏": None,
                        "点赞": None,
                        "涨粉": None,
                        "分享": None,
                        "评论": None,
                        "备注": "补录",
                    }
                ],
            )
            for content, error in [
                ("P1,7天,2,,\nP1,7天,3,,\n", "重复"),
                ("P2,24小时,5,,\n", "已发布"),
                ("P1,7天,-1,,\n", "非负整数"),
                ("P1,7天,2,,一,二\n", "列数"),
                ("P1,30天,2,,\n", "观察期须"),
            ]:
                with self.subTest(content=content):
                    path.write_text(header + content, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, error):
                        parse_csv(path, posts)

    def test_report_uses_beijing_actual_time_and_deduplicates(self):
        data = {
            "发布记录": [
                post("P1", "W1", "2026-05-31T16:00:00Z"),
                post("P2", "W1", "2026-06-03", "公众号"),
                post("P3", "W1", "2026-06-30", state="待发布"),
                post("P4", "W1", "2026-05-31T15:59:59Z"),
                post("P5", "W1", "2026-06-29"),
            ],
            "作品库": [
                {"编号": "W1", "选题编号": "T1", "状态": "已核实", "常青": True},
                {"编号": "W2", "状态": "已核实", "常青": True},
            ],
            "选题库": [{"编号": "T1", "栏目": "工具", "情报编号": "E1, E2"}],
            "情报库": [{"编号": f"E{i}", "信源编号": "S1"} for i in (1, 2)],
            "信源库": [{"编号": "S1", "名称": "官方"}],
            "运营快照": [
                {"发布编号": "P1", "观察期": "7天", "阅读": 100, "收藏": 10, "涨粉": 2},
                {"发布编号": "P1", "观察期": "7天", "阅读": 100, "收藏": 10},
                {"发布编号": "P2", "观察期": "7天", "阅读": 200, "分享": 10, "收藏": 4},
                {
                    "发布编号": "P5",
                    "观察期": "7天",
                    "阅读": 100,
                    "收藏": 99,
                    "涨粉": 99,
                },
            ],
            "商单": [
                {
                    "编号": "B1",
                    "类型": "商单",
                    "实收": "12.50",
                    "回款日期": "2026-06-30",
                },
                {
                    "编号": "B2",
                    "类型": "分佣",
                    "实收": 8,
                    "成本": 0,
                    "回款日期": "2026-06-03",
                },
            ],
        }
        result = report(data, "2026-06-30", "30天")
        for expected in (
            "2026-06-01 至 2026-06-30",
            "共 3 篇",
            "收藏率 10.00%（1）",
            "分享率 5.00%（1）",
            "| 工具 | 2 | 1 | 12.00 |",
            "| 官方 | 1 |",
            "还差 4 套",
            "| 商单 | 1 | 12.50（1） | — |",
            "| 分佣 | 1 | 8.00（1） | 0.00（1） |",
            "有效样本未满 15 篇",
        ):
            self.assertIn(expected, result)

    def test_report_uses_weighted_rate_and_requires_three_samples_for_feedback(self):
        data = {
            "发布记录": [],
            "运营快照": [],
            "作品库": [],
            "选题库": [
                {"编号": "T1", "栏目": "高分小样本"},
                {"编号": "T2", "栏目": "固定栏目"},
            ],
        }
        for key, topic, reads, favorites, followers in [
            ("1", "T1", 100, 90, 20),
            ("2", "T2", 1000, 10, 0),
            ("3", "T2", 1000, 10, 1),
            ("4", "T2", 1000, 10, 2),
        ]:
            data["发布记录"].append(post(f"P{key}", f"W{key}", "2026-06-01"))
            data["作品库"].append({"编号": f"W{key}", "选题编号": topic})
            data["运营快照"].append(
                {
                    "发布编号": f"P{key}",
                    "观察期": "7天",
                    "阅读": reads,
                    "收藏": favorites,
                    "涨粉": followers,
                }
            )
        result = report(data, "2026-06-30")
        self.assertIn("收藏率 3.87%（4）", result)
        self.assertIn("只试验标题和封面", result)
        self.assertNotIn("优先试做", report(data, "2026-06-30", "30天"))
        for i in range(11):
            data["发布记录"].append(post(f"extra{i}", f"we{i}", "2026-06-01"))
            data["作品库"].append({"编号": f"we{i}", "选题编号": "T2"})
            data["运营快照"].append(
                dict(发布编号=f"extra{i}", 观察期="7天", 阅读=100, 收藏=5, 涨粉=1)
            )
        self.assertIn("优先试做「固定栏目」", report(data, "2026-06-30", "30天"))
        self.assertNotIn("优先试做", report(data, "2026-06-30"))
        self.assertLess(result.index("| 高分小样本 |"), result.index("| 固定栏目 |"))

    def test_report_excludes_conflicting_metric_only(self):
        data = {
            "发布记录": [post("P1", "W1", "2026-06-01")],
            "运营快照": [
                {"发布编号": "P1", "观察期": "7天", "阅读": 100, "收藏": 10},
                {"发布编号": "P1", "观察期": "7天", "阅读": 100, "收藏": 20},
            ],
        }
        self.assertIn(
            "| 小红书 | 工作室 | 1 | 0 | 1 | 收藏率待补 |", report(data, "2026-06-30")
        )


if __name__ == "__main__":
    unittest.main()


def test_source_value_combines_origins_but_keeps_entry_counts():
    from datetime import datetime, timezone
    from hm.review import _source_value

    start = datetime(2026, 6, 1, tzinfo=timezone.utc)
    end = datetime(2026, 6, 8, tzinfo=timezone.utc)
    data = {
        '信源库': [{'编号': 'latent-main', '名称': '主入口'}, {'编号': 'latent-blog', '名称': '博客入口',
                  '最近检查': '2026-06-03T00:00:00Z', '运行结果': '采集失败 TimeoutError'}],
        '情报库': [
            {'编号': 'a', '标题': 'Same article', '信源编号': 'latent-main', '采集时间': '2026-06-02T00:00:00Z', '原始链接': 'https://latent.space/p/example'},
            {'编号': 'b', '标题': 'Same article', '信源编号': 'latent-blog', '采集时间': '2026-06-03T00:00:00Z', '原始链接': 'https://latent.space/p/example/'},
            {'编号': 'c', '标题': 'Another unrelated article', '信源编号': 'latent-blog', '采集时间': '2026-06-03T00:00:00Z', '原始链接': 'https://latent.space/p/another'},
        ],
    }
    result = '\n'.join(_source_value(data, start, end))
    assert '| 主入口 | 1 | 1 | 0 | 0 | — |' in result
    assert '| 博客入口 | 2 | 1 | 0 | 0 | 是 |' in result
    assert '不同入口合并计一次' in result


def test_wechat_columns_keep_accounts_separate_and_respect_missing_periods():
    posts = [post(str(i), "w", "2026-06-01", "公众号") for i in range(5)]
    from hm.operations import missing

    posts[0]["平台"] = "微信公众号"
    assert missing(posts[0], "7天", {"阅读": 0, "涨粉": 0}) == ["分享"]
    posts[1]["7天缺测"] = True
    posts[2]["账号"] = "另一账号"
    posts[3]["实际时间"] = "2026-06-29"
    data = {
        "发布记录": posts,
        "作品库": [{"编号": "w", "栏目": "Benchmark前沿"}],
        "运营快照": [
            {"发布编号": str(i), "观察期": "7天", "阅读": reads, "分享": shares, "涨粉": gains}
            for i, (reads, shares, gains) in enumerate([
                (100, 5, 2), (100, 50, 10), (0, 0, 0), (200, 80, 10), (300, 3, 0)
            ])
        ],
    }
    summary = report(data, "2026-06-30")
    assert "| 工作室 | Benchmark前沿 | 4 | 2 | 2.00% | 2 |" in summary
    assert "| 另一账号 | Benchmark前沿 | 1 | 1 | — | 0 |" in summary
    assert "分享率 2.00%（2）" in summary
    assert posts[0]["平台"] == "微信公众号"
    assert "小红书栏目" not in summary
