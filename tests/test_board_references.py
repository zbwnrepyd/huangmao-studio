import json

from hm import board_feed, board_profiles, board_sync, public_ranks
from hm import board_library as library
from tests.test_board_library import Workspace, STAMP


def test_reviewed_evidence_is_scoped_dated_and_attributed():
    refs = board_profiles.references()
    assert refs.keys() <= {b["id"] for b in board_feed.catalog()}
    for citations in refs.values():
        assert len({r["url"].rstrip("/") for r in citations}) == len(citations)
        assert all(r["url"].startswith("https://") for r in citations)
    lines = board_profiles.with_references("swe-verified", "")
    assert "厂商采用" in lines and "评测方停用" in lines and "发布方复查" in lines
    assert "平台回应" in board_profiles.with_references("arena-text", "")
    assert "论文质疑" in board_profiles.with_references("arena-text", "")
    assert not board_profiles.with_references("arena-vision", "")


def test_evidence_merge_preserves_new_news_and_avoids_double_counting():
    duplicate = board_profiles.references()["aider"][0]
    incoming = "2026-12-27 独立复测 https://example.org/article\n重复报道 " + duplicate["url"].rstrip("/")
    output = board_profiles.with_references("aider", incoming)
    assert output.startswith("2026-12-27 独立复测")
    assert "费用更正" in output and output.count(duplicate["url"].rstrip("/")) == 1
    assert "重复报道" not in output


def test_metr_parser_uses_page_header_not_latest_site_check_or_model_date():
    b = next(b for b in board_feed.catalog() if b["id"] == "metr-horizon")
    data = {"results":{k:{"metrics":{"p50_horizon_length":{"estimate":n}}}
                       for k,n in (("A",90),("B",33))}}
    header = '<h5>LAST UPDATED</h5>\n  <span class="post-date">September 8, 2026</span>'
    script = "const benchmarkDataV1_1 = " + json.dumps(data) + ";"
    old = board_feed.parse(b, get=lambda _:script)
    assert old["updated"] == "" and board_sync.due(b,dict(old,success=STAMP),STAMP)
    result = board_feed.parse(b, get=lambda _:header + script)
    assert result["updated"] == "2026-09-08" and result["rows"] == old["rows"]
    assert not board_sync.due(b, dict(result,success=STAMP),STAMP)


def test_rollout_preserves_news_boundary_and_existing_views(monkeypatch):
    api = Workspace()
    api.data[library.SOURCES] = []
    model = next(r for r in api.data[board_sync.TABLES["models"]] if r["_rid"] == "metr-horizon")
    original = board_sync.decode(model)[1]
    b = next(b for b in board_feed.catalog() if b["id"] == "metr-horizon")
    model.update(board_sync.render(b, dict(original,updated="2026-09-08")))
    monkeypatch.setattr(board_sync, "due", lambda *a:False)
    first = library.rollout(api)
    assert first["有据可查"] == len(board_profiles.references())
    assert first["停更提示"] == 1 and model["收录状态"] == "原页已停更"
    assert "各方回应" not in api.data[library.NEWS][0]
    assert first["已核实出处"] == len({r["url"] for rows in board_profiles.references().values() for r in rows})
    assert library.rollout(api)["榜单写入"] == 0


def test_public_references_stay_in_details_only():
    b = next(b for b in board_feed.catalog() if b["id"] == "aider")
    page = public_ranks.rank_html(b["kind"])
    cards, detail = page.split('<article class="detail"',1)
    url = "https://aider.chat/2025/05/07/gemini-cost.html"
    assert url not in cards and url in detail and "费用更正" in detail
    assert "采用与争议" not in cards and "采用与争议" in detail
