from hm import intake
from hm.store import Store


SOURCE = {"id": "swe-verified"}
FIRST = "2026-01-01T00:00:00+08:00"
NEXT = "2026-01-02T00:00:00+08:00"


def score(index):
    return dict(
        外部编号=str(index),
        评测="SWE-bench",
        版本="Verified",
        模型=f"Model {index}",
        指标="解决率",
        得分=50,
        单位="%",
        测试方="模型厂商",
        条件="代理 A",
        日期="2025-12-31",
        排名=1,
        原始链接="https://example.org/swe-verified",
    )


def test_bulk_metadata_updates_keep_history_without_news():
    db = Store()
    original = [score(i) for i in range(180)]
    assert intake.batch(db, SOURCE, [], original, FIRST) == (0, 180)
    first_ids = {row["外部编号"]: row["编号"] for row in db.rows("跑分档案")}

    corrected = [
        dict(row, 测试方="待核实", 条件="代理 B / 四次尝试", 日期="2026-01-01")
        for row in original
    ]
    assert intake.batch(db, SOURCE, [], corrected, NEXT) == (0, 180)
    corrections = {
        row["外部编号"]: row for row in db.rows("跑分档案") if row.get("上次编号")
    }
    assert len(corrections) == 180
    assert not db.rows("情报库")
    for item in corrected:
        identifier = item["外部编号"]
        revision = corrections[identifier]
        assert revision["上次编号"] == first_ids[identifier]
        assert all(revision[field] == value for field, value in item.items())

    assert intake.batch(db, SOURCE, [], corrected, NEXT) == (0, 0)
    corrected[0] = dict(corrected[0], 得分=51)
    assert intake.batch(db, SOURCE, [], corrected, NEXT) == (1, 1)
    assert intake.batch(db, SOURCE, [], corrected, NEXT) == (0, 0)
    [article] = db.rows("情报库")
    revision = db.require("跑分档案", article["跑分编号"])
    assert revision["上次编号"] == corrections["0"]["编号"]
    assert "51%" in article["摘要"]
    assert "前次记录 50%" in article["摘要"]


def test_result_definition_change_creates_news_at_same_score():
    for field, value in [("版本", "Pro"), ("模型", "Model C"), ("单位", "分"), ("评测", "新榜")]:
        db = Store()
        initial = score(0)
        assert intake.batch(db, SOURCE, [], [initial], FIRST) == (0, 1)
        updated = {**initial, field: value}
        assert intake.batch(db, SOURCE, [], [updated, score(1)], NEXT) == (2, 2), field
        assert intake.batch(db, SOURCE, [], [updated, score(1)], NEXT) == (0, 0), field
        by_title = {row["标题"]: row for row in db.rows("情报库")}
        revision = by_title[f"{updated['评测']} 修订记录 · {updated['模型']}"]
        assert db.require("跑分档案", revision["跑分编号"])[field] == value
        assert "SWE-bench 新增记录 · Model 1" in by_title


def test_ranking_revision_replays_at_same_timestamp():
    db = Store()
    initial = score(0)
    ranked = dict(initial, 排名=2)
    assert intake.batch(db, SOURCE, [], [initial], FIRST) == (0, 1)
    assert intake.batch(db, SOURCE, [], [ranked], FIRST) == (0, 1)
    assert intake.batch(db, SOURCE, [], [ranked], FIRST) == (0, 0)
    assert intake.batch(db, SOURCE, [], [initial], FIRST) == (0, 1)
    assert intake.batch(db, SOURCE, [], [initial], NEXT) == (0, 0)
    baseline, second, reverted = db.rows("跑分档案")
    assert [row["排名"] for row in (baseline, second, reverted)] == [1, 2, 1]
    assert second["上次编号"] == baseline["编号"]
    assert reverted["上次编号"] == second["编号"]
    assert not db.rows("情报库")
