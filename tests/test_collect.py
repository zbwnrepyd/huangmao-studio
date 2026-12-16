import io
import json
import unittest
from unittest.mock import patch

from hm import collect


def source(kind):
    return {"kind": kind, "url": "https://example.org/snapshot", "benchmark": "评测名"}


class CollectTest(unittest.TestCase):
    def test_verified_uses_submission_identity_and_percentage(self):
        row = {
            "folder": "original",
            "resolved": 75.2,
            "name": "模型",
            "agent": "代理",
            "date": "2026-01-01",
        }
        payload = json.dumps(
            {
                "leaderboards": [
                    {"name": "Lite", "results": [{**row, "folder": "lite"}]},
                    {
                        "name": "Verified",
                        "results": [row, {**row, "folder": "recheck", "checked": True}],
                    },
                ]
            }
        ).encode()
        with patch.object(collect, "_download", return_value=payload):
            news, scores = collect.fetch(source("swe_bench"))
        self.assertEqual(news, [])
        self.assertEqual(
            [score["外部编号"] for score in scores], ["original", "recheck"]
        )
        self.assertEqual([score["排名"] for score in scores], [1, 1])
        self.assertEqual(scores[0]["得分"], 75.2)
        self.assertEqual(scores[0]["单位"], "%")
        self.assertEqual(scores[1]["备注"], "官方核验标记为真")

    def test_metr_preserves_version_scaffold_and_separate_metrics(self):
        payload = b"""
benchmark_name: METR-Horizon-v1.1
results:
  model_a:
    benchmark_name: METR-Horizon-v1.0
    release_date: 2025-10-01
    scaffolds: [scaffold-a, null, scaffold-b]
    metrics:
      p50_horizon_length: {estimate: 59.6, ci_low: 13, ci_high: 75}
      p80_horizon_length: {estimate: 10}
"""
        with patch.object(collect, "_download", return_value=payload):
            news, scores = collect.fetch(source("metr_horizon"))
        self.assertEqual(news, [])
        self.assertEqual(
            [score["外部编号"] for score in scores],
            ["METR-Horizon-v1.0:model_a:p50", "METR-Horizon-v1.0:model_a:p80"],
        )
        self.assertEqual([score["得分"] for score in scores], [59.6, 10])
        self.assertEqual(scores[0]["单位"], "分钟")
        self.assertEqual(scores[0]["版本"], "v1.0")
        self.assertEqual(scores[0]["条件"], "scaffold-a / scaffold-b")
        self.assertEqual(scores[0]["日期"], "2025-10-01")

    def test_atom_opinion_requires_evaluation_term(self):
        payload = b"""
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><title>Benchmark notes</title><link href="/one"/>
  <updated>2026-03-12T12:00:00-04:00</updated>
  <summary type="html">&lt;p&gt;Independent notes&lt;/p&gt;</summary></entry>
  <entry><title>Other subject</title><link href="/two"/></entry>
  <entry><title>Eval notes</title><link href="/one"/></entry>
</feed>
"""
        with patch.object(collect, "_download", return_value=payload):
            news, scores = collect.fetch(source("rss_opinion"))
        self.assertEqual(scores, [])
        self.assertEqual(
            news,
            [
                {
                    "标题": "Benchmark notes",
                    "原始链接": "https://example.org/one",
                    "发布时间": "2026-03-12T16:00:00+00:00",
                    "摘要": "Independent notes",
                    "类型": "独立观点",
                    "评测": "评测名",
                }
            ],
        )

    def test_rss_publication_date(self):
        payload = b"""
<rss><channel><item><title>Research announcement</title>
<link>https://example.org/one</link>
<pubDate>Sat, 07 Mar 2026 11:00:00 GMT</pubDate>
</item></channel></rss>
"""
        with patch.object(collect, "_download", return_value=payload):
            news, scores = collect.fetch(source("rss"))
        self.assertEqual(scores, [])
        self.assertEqual(news[0]["发布时间"], "2026-03-07T11:00:00+00:00")
        self.assertEqual(news[0]["类型"], "机构动态")

    def test_download_honors_timeout_and_size_limit(self):
        class Response(io.BytesIO):
            def geturl(self):
                return "https://example.org/file"

        with (
            patch.object(collect, "MAX_RESPONSE_BYTES", 4),
            patch.object(
                collect, "urlopen", return_value=Response(b"12345")
            ) as open_url,
        ):
            with self.assertRaisesRegex(ValueError, "大小限制"):
                collect._download("https://example.org/file")
        self.assertEqual(open_url.call_args.kwargs["timeout"], collect.NETWORK_TIMEOUT)

    def test_download_has_deadline(self):
        class Response(io.BytesIO):
            def geturl(self):
                return "https://example.org/file"

        with (
            patch.object(collect.time, "monotonic", side_effect=[0, 0, 61]),
            patch.object(collect, "urlopen", return_value=Response(b"12345")),
        ):
            with self.assertRaises(TimeoutError):
                collect._download("https://example.org/file")
