import hashlib
import json
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit


CATALOG = Path(__file__).resolve().parents[1] / "sources.json"


def sources():
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def test_source_catalog_has_unique_identifiers_names_and_addresses():
    rows = sources()
    for field in ("id", "name", "url"):
        values = [row[field].rstrip("/") if field == "url" else row[field] for row in rows]
        assert len(values) == len(set(values)), field
    for row in rows:
        url = urlsplit(row["url"])
        assert url.scheme == "https" and url.hostname and not url.username and not url.password
        assert not {key.lower() for key, _ in parse_qsl(url.query)} & {
            "token", "access_token", "api_key", "apikey", "key", "secret", "password"
        }


def test_new_catalog_sources_have_safe_destinations_and_collection_settings():
    for row in (s for s in sources() if "hosts" in s):
        assert row["first_hours"] == 24 and row["read_articles"] is False
        assert row["kind"] in {"rss", "issues"}
        assert row["category"] in {"商业信号", "评测研究", "观点解读", "厂商发布", "实测与争议"}
        assert row["role"] in {"二手媒体", "独立分析", "研究通讯", "研究机构", "厂商", "访谈媒体", "社区讨论"}
        if row["role"] == "社区讨论" or row.get("video"):
            assert row["hosts"] == []
            if row["kind"] == "rss" and row["role"] == "社区讨论":
                assert row.get("feedback_only") is True
        else:
            assert row["hosts"]
        for host in row["hosts"]:
            assert re.fullmatch(r"[a-z0-9]+(?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9]+(?:[a-z0-9-]*[a-z0-9])?)+", host)
            assert host not in {"share.transistor.fm", "podpage.com", "www.podpage.com"}


def test_default_selection_and_legacy_addresses_are_preserved():
    rows = sources()
    legacy = {row["id"]: row["url"] for row in rows[:100]}
    assert len(legacy) == 100 and len(rows) == 124
    snapshot = json.dumps(legacy, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(snapshot.encode()).hexdigest() == "c9b82de5facde97c120ae7f1bf561ebc151712ea8f4ab6342f87a239a5223559"
    enabled = {row["id"] for row in rows if row["enabled"]}
    assert len(enabled) == 80
    assert {"hn", "papers", "aimo", "matharena", "anthropic", "openai", "deepmind-blog"} <= enabled
    assert not {"yt-deepmind", "qbitai"} & enabled
    assert {"the-decoder", "tech-ai", "openrouter-news", "semianalysis", "zapier-blog",
            "product-hunt", "yc-blog", "yt-ai-explained", "toms-guide-ai", "marktechpost"} <= enabled
    assert {
        "metr-blog", "arcp", "hamel", "simon-evals", "aa-articles",
        "vals-benchmarks", "epoch-reviews", "andon-publications", "superclue",
        "scale-leaderboards", "arena-image", "drb-unified",
    } <= enabled


def test_curated_sources_and_simon_evals_configuration():
    rows = {row["id"]: row for row in sources()}
    expected = {
        "aa-articles": "https://artificialanalysis.ai/articles",
        "vals-benchmarks": "https://www.vals.ai/benchmarks",
        "epoch-reviews": "https://epoch.ai/benchmarks/reviews",
        "andon-publications": "https://andonlabs.com/publications",
        "superclue": "https://www.superclueai.com/",
        "scale-leaderboards": "https://labs.scale.com/leaderboard",
        "arena-image": "https://huggingface.co/api/datasets/lmarena-ai/leaderboard-dataset/tree/main/text_to_image?expand=true",
        "drb-unified": "https://huggingface.co/api/spaces/muset-ai/DeepResearch-Bench-Leaderboard",
    }
    for key, url in expected.items():
        row = rows[key]
        assert row["url"] == url and row["kind"] == "curated"
        assert "hosts" not in row
    assert rows["simon-evals"]["url"] == "https://simonwillison.net/tags/evals.atom"
    assert rows["simon-evals"]["kind"] == "rss"
    for key in (*expected, "simon-evals"):
        assert rows[key]["first_hours"] == 24
        assert rows[key]["read_articles"] is False


def test_every_source_has_a_substantive_intro():
    for row in sources():
        assert 50 <= len(row["intro"]) <= 70, row["id"]
        assert row["intro"].strip() == row["intro"]
