import json
import pytest
from PIL import Image
from hm import cards, site, ranks


def public():
    return site.build_public(json.loads(site.SNAPSHOT.read_text()))


def test_disjoint_comparison_groups():
    data = public()
    assert data["schemaVersion"] == 2
    refs = set()
    for kind, groups in data["boards"].items():
        assert groups
        for group in groups:
            rows = [data["results"][i] for i in group["rows"]]
            assert len(rows) > 1 and refs.isdisjoint(group["rows"])
            refs.update(group["rows"])
            assert len({(r["benchmark"], r["version"], r["metric"], r["unit"]) for r in rows}) == 1
            if kind == "model":
                assert len({r["conditions"] for r in rows}) == 1
                assert all(r["modelKind"] == "mapped" for r in rows)
            else:
                assert all(r["productId"] and r["productCompanyId"] for r in rows)
                assert all("Attempts - " + group["scope"].split()[-1] in r["conditions"] for r in rows)
    assert ranks.route("swe-verified", "unknown") == ""
    assert ranks.route("swe-verified", "OpenHands") == "product"
    assert ranks.route("metr-horizon", "Triframe") == "model"


def test_missing_configuration_and_aliases():
    data = public()
    row = data["results"][data["boards"]["model"][0]["rows"][0]]
    assert ranks.build([row, dict(row, conditions="", modelId="other")])["model"] == []
    assert ranks.aliases("models")["swe-verified", "DeepSeek V3.2"][0] == "deepseek"
    assert ("swe-verified", "DeepSeek") not in ranks.aliases("models")


def test_tied_score_retains_evidence(tmp_path):
    data = public()
    rows = data["boards"]["product"][0]["rows"]
    for i in rows[:2]:
        data["results"][i]["value"] = 99
    folder = cards.ranking(data,"product",1,0,tmp_path)
    assert len(json.loads((folder / "取证.json").read_text())) == 2
    with Image.open(folder / "榜单-01.png") as im:
        assert im.size == (1242,1656)
    assert "黄毛判断" in (folder / "核稿.md").read_text()


def test_evening_links_selected_evidence_to_two_questions():
    from hm import desk, work
    from hm.store import Store
    db = Store()
    for i, agent in enumerate(["OpenHands","mini-SWE-agent"]):
        db.put("跑分档案", f"s{i}", 条件=agent + " / test", 信源编号="swe-verified")
        db.put("情报库", f"e{i}", 摘要=f"x · 解决率 20%。{agent} / test",
               信源编号="swe-verified", 跑分编号=f"s{i}")
    db.put("选题库", "t", 题目="Compare", 情报编号="e0,e1", 状态="待处理")
    assert desk.today(db)["候选"][0]["读榜主线"] == ["产品实测榜","模型能力榜"]
    assert "OpenHands" in work.brief(db,"t")["items"][0]["读榜问题"]


def test_each_category_has_its_own_evidence():
    data = public()
    expected = {"model": {"coding", "office", "long", "reasoning", "knowledge", "multimodal"},
                "product": {"coding", "research", "browser", "audio"}}
    for kind, ids in expected.items():
        categories = data["categories"][kind]
        assert {c["id"] for c in categories} == ids
        indices = []
        for c in categories:
            if "study" in c:
                assert "groups" not in c
                assert c["study"]["source"].startswith("https://")
                continue
            assert c["groups"]
            for i in c["groups"]:
                assert data["boards"][kind][i]["benchmark"] == c["benchmark"]
                indices.append(i)
        assert sorted(indices) == list(range(len(data["boards"][kind])))
    study = next(c["study"] for c in data["categories"]["product"] if c["id"] == "research")
    assert max(study["entries"], key=lambda r: r[1])[0].startswith("Gemini")
    assert max(study["entries"], key=lambda r: r[2])[0].startswith("Perplexity")


def test_empty_snapshot_does_not_borrow_historical_scores():
    categories = ranks.categories({"model": [], "product": []})
    for group in categories.values():
        assert all("study" in c for c in group)


def test_new_studies_and_dates(monkeypatch, tmp_path):
    raw = json.loads((ranks.ROOT / "categories.json").read_text())
    office = next(c["study"] for c in raw["model"] if c["id"] == "office")
    audio = next(c["study"] for c in raw["product"] if c["id"] == "audio")
    assert office["date"] == "2026-12-03" and office["entries"][0][1] == 70.04
    assert audio["date"] == "2026-09-01" and len(audio["entries"]) == 5
    monkeypatch.setattr(ranks, "ROOT", tmp_path)
    office["date"] = "2026-02-30"
    (tmp_path / "categories.json").write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="日期"):
        ranks.categories({"model": [], "product": []})


def test_dynamic_category_requires_comparable_results():
    data = public()
    row = data["results"][data["boards"]["model"][0]["rows"][0]]
    one = ranks.build([row])
    assert not any(c["benchmark"] == row["benchmark"] for c in ranks.categories(one)["model"])
    two = ranks.build([row, dict(row, modelId="other", entry="other")])
    assert any(c["benchmark"] == row["benchmark"] for c in ranks.categories(two)["model"])
