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
