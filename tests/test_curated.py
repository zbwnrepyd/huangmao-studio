import json
import unittest

from hm import curated


class CuratedTest(unittest.TestCase):
    def test_link_types_and_no_navigation_or_duplicates(self):
        cases = [
            ("aa-articles", "https://artificialanalysis.ai/articles", "/articles/one"),
            ("vals-benchmarks", "https://www.vals.ai/benchmarks", "/benchmarks/one"),
            ("epoch-reviews", "https://epoch.ai/benchmarks/reviews", "/benchmarks/one/review"),
            ("andon-publications", "https://andonlabs.com/publications", "/blog/one"),
            ("superclue", "https://www.superclueai.com/", "/reports/one.pdf"),
            ("scale-leaderboards", "https://labs.scale.com/leaderboard", "/leaderboard/one"),
        ]
        for source_id, base, path in cases:
            with self.subTest(source_id=source_id):
                html = f'''<nav><a href="{path}">Navigation</a></nav>
                    <a href="{path}?foo=1"><h3>Actual title</h3><p>Actual description</p><time datetime="2026-01-02">Jan 2, 2026</time></a>
                    <a href="{path}">duplicate</a><a href="https://evil.example{path}">Fake</a>'''.encode()
                rows = curated.parse({"id": source_id, "url": base}, html)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["标题"], "Actual title")
                self.assertEqual(rows[0]["摘要"], "Actual description")
                self.assertTrue(rows[0]["发布时间"].startswith("2026-01-02"))

    def test_epoch_accessible_link_and_review_verdict(self):
        payload = b'<div class="benchmark cover-link-parent"><div><a class="cover-link" aria-labelledby="label" href="/benchmarks/a/review"></a><span id="label">Benchmark A</span><span>Flawed</span></div></div>'
        row = curated.parse({"id": "epoch-reviews", "url": "https://epoch.ai/benchmarks/reviews"}, payload)[0]
        self.assertEqual(row["标题"], "Benchmark A")
        self.assertIn("Flawed", row["摘要"])

    def test_empty_and_script_page_raise(self):
        with self.assertRaises(ValueError):
            curated.parse({"id": "superclue", "url": "https://www.superclueai.com/"}, b'<script><a href="/reports/a.pdf">Fake</a></script>')

    def test_huggingface_revision_and_date(self):
        source = {"id": "drb-unified"}
        row = curated.parse(source, json.dumps({"sha": "a" * 40, "lastModified": "2026-01-01T00:00:00Z"}).encode())[0]
        self.assertIn("a" * 10, row["摘要"])
        self.assertEqual(row["_revision"], "a" * 40)
        self.assertEqual(row["原始链接"], "https://huggingface.co/spaces/muset-ai/DeepResearch-Bench-Leaderboard")
        with self.assertRaises(ValueError):
            curated.parse(source, b'{}')

    def test_undated_title_and_date_in_text(self):
        source = {"id": "aa-articles", "url": "https://artificialanalysis.ai/articles"}
        rows = curated.parse(source, b'<a href="/articles/a">Real title December 21, 2026</a><a href="/articles/b">Other title</a>')
        self.assertEqual(rows[0]["标题"], "Real title")
        self.assertTrue(rows[0]["发布时间"].startswith("2026-12-21"))
        self.assertEqual(rows[1]["发布时间"], "")
