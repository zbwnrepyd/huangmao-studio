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


def test_bulk_score_updates_have_no_side_effects():
    db = Store()
    db.put("跑分档案","old", **score(0), 信源编号=SOURCE["id"])
    old = db.require("跑分档案","old").copy()
    for change in ({"得分":61}, {"排名":2}, {"条件":"代理 B"}, {"测试方":"机构"}, {"模型":"新版"}, {"得分":"NA"}):
        scores = [dict(score(i), **change) for i in range(180)]
        assert intake.batch(db, SOURCE, [], scores, NEXT) == (0,0)
        assert db.rows("跑分档案") == [old]
        assert db.rows("情报库") == []


def test_no_machine_poll_or_table_scan(monkeypatch):
    db = Store()
    intake.seed_sources(db)
    for src in intake.config():
        db.put("信源库",src["id"],启用=intake.board_only(src))
    def forbidden(*args, **kwargs):
        raise AssertionError("不应轮询原始榜单")
    monkeypatch.setattr("hm.collect.fetch", forbidden)
    rows = db.rows
    def check(name):
        assert name != "跑分档案"
        return rows(name)
    monkeypatch.setattr(db,"rows", check)
    assert not intake.collect(db,force=True)
    assert not intake.collect(db,force=True,only=SOURCE["id"])
