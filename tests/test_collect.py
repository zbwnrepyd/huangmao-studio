import io
import json
import unittest
from unittest.mock import patch

from hm import collect


def source(kind):
    return {"kind": kind, "url": "https://example.org/snapshot", "benchmark": "评测名"}


class CollectTest(unittest.TestCase):
    def test_latest_github_release_uses_stable_release_metadata(self):
        s = {"kind": "github_release", "url": "https://api.github.com/repos/openai/codex/releases/latest", "benchmark": ""}
        release = {"tag_name": "v1.0", "name": "Codex 1.0", "html_url": "https://github.com/openai/codex/releases/tag/v1.0", "published_at": "2026-01-01T00:00:00Z", "draft": False, "prerelease": False, "body": "Release notes"}
        with patch.object(collect, "_download", return_value=json.dumps(release).encode()):
            news, scores = collect.fetch(s)
        self.assertEqual(scores, [])
        self.assertEqual(news[0]["标题"], "Codex 1.0")
        self.assertEqual(news[0]["原始链接"], release["html_url"])
        for invalid in ({"prerelease": True}, {"draft": True}, {"html_url": "https://example.com/release"}):
            with patch.object(collect, "_download", return_value=json.dumps({**release, **invalid}).encode()):
                with self.assertRaises(ValueError):
                    collect.fetch(s)

    def test_models_use_configured_author_and_exclude_other_or_private_models(self):
        s = {"kind": "models", "url": "https://huggingface.co/api/models?author=moonshotai", "role": "厂商"}
        models = [{"id": "moonshotai/Kimi", "createdAt": "2026-01-01T00:00:00Z"},
                  {"id": "other/Kimi", "createdAt": "2026-01-01T00:00:00Z"},
                  {"id": "moonshotai/private", "private": True, "createdAt": "2026-01-01T00:00:00Z"}]
        news = collect._index_news(json.dumps(models).encode(), s)
        self.assertEqual([x["原始链接"] for x in news], ["https://huggingface.co/moonshotai/Kimi"])
        openbmb = {**s, "url": "https://huggingface.co/api/models?author=openbmb"}
        row = [{"id": "openbmb/MiniCPM", "createdAt": "2026-01-01T00:00:00Z"}]
        self.assertEqual(len(collect._index_news(json.dumps(row).encode(), openbmb)), 1)
        for query in ("", "?author=one&author=two", "?author=a%2Fb"):
            with self.assertRaises(ValueError):
                collect._index_news(b"[]", {**s, "url": "https://huggingface.co/api/models" + query})

    def test_release_filter_skips_prereleases_and_allows_empty_after_filter(self):
        payload = b'''<feed><entry><title>candidate</title><link href="https://github.com/x/y/releases/tag/v1.2.0-rc1"/></entry><entry><title>stable</title><link href="https://github.com/x/y/releases/tag/v1.1.0"/></entry><entry><title>nightly</title><link href="https://github.com/x/y/releases/tag/v1.3.0-nightly.2"/></entry></feed>'''
        s = {**source("rss"), "exclude_prereleases": True}
        self.assertEqual([x["标题"] for x in collect._news(payload, s)], ["stable"])
        only_pre = b'''<feed><entry><title>candidate</title><link href="https://github.com/x/y/releases/tag/v1.2.0-beta.1"/></entry></feed>'''
        with patch.object(collect, "_download", return_value=only_pre):
            self.assertEqual(collect.fetch(s), ([], []))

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

    def test_rss_uses_body_and_preserves_method_after_teaser_limit(self):
        introduction = "The report describes the experiment. " * 20
        payload = f"""
<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>
<title>Experiment notes</title><link>https://example.org/notes</link>
<description>Read the announcement.</description>
<content:encoded><![CDATA[<nav>Subscribe</nav><p>{introduction}</p>
<p>We compared <strong>three</strong> task suites with a held-out test set.</p>
<script>irrelevant()</script><footer>Contact</footer>]]></content:encoded>
</item></channel></rss>""".encode()
        news = collect._news(payload, source("rss_opinion"))
        self.assertEqual(len(news), 1)
        self.assertGreater(len(news[0]["摘要"]), 600)
        self.assertIn("three task suites with a held-out test set.", news[0]["摘要"])
        self.assertNotRegex(news[0]["摘要"], "Subscribe|irrelevant|Contact")

    def test_atom_preserves_xhtml_blocks(self):
        payload = b"""
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><title>Report</title><link href="/report"/>
  <content type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">
  <p>First finding.</p><p>Second finding.</p></div></content></entry>
</feed>
"""
        news = collect._news(payload, source("rss"))
        self.assertEqual(news[0]["摘要"], "First finding. Second finding.")

    def test_article_fallback_has_a_source_budget_and_rejects_other_origins(self):
        configured = {**source("rss"), "id": "trusted-feed"}
        urls = [
            "https://other.example/story",
            "http://example.org/insecure",
            "https://example.org:8443/foreign-port",
            "https://example.org/first",
            "https://example.org/second",
        ]
        entries = "".join(
            f'<entry><title>Report</title><link href="{url}"/></entry>' for url in urls
        )
        payload = f"<feed>{entries}</feed>".encode()
        with (
            patch.object(collect, "config", return_value=[configured]),
            patch.object(collect, "_download", return_value=payload),
            patch.object(collect, "MAX_ARTICLES_PER_FEED", 1),
            patch.object(
                collect, "_article_text", return_value="Study results"
            ) as article,
        ):
            news, _ = collect.fetch(configured)
            article.assert_called_once_with(urls[3])
            self.assertEqual(
                [item["摘要"] for item in news], ["", "", "", "Study results", ""]
            )
            article.reset_mock()
            collect.fetch(source("rss"))
            article.assert_not_called()

    def test_article_extracts_semantic_body_and_uses_a_timeout(self):
        from email.message import Message

        response = io.BytesIO(
            b"<header>Site menu</header><main><article>"
            b"<p>Test protocol</p><aside>Subscribe</aside>"
            b"</article></main><footer>Contact</footer>"
        )
        response.headers = Message()
        response.headers["Content-Type"] = "text/html; charset=utf-8"
        with patch.object(collect, "build_opener") as opener:
            opener.return_value.open.return_value = response
            self.assertEqual(
                collect._article_text("https://example.org/story"), "Test protocol"
            )
        redirect_handler = opener.call_args.args[0]
        self.assertIsNone(
            redirect_handler.redirect_request(
                None, None, 302, "", {}, "https://elsewhere.example"
            )
        )
        self.assertEqual(
            opener.return_value.open.call_args.kwargs["timeout"],
            collect.ARTICLE_TIMEOUT,
        )
