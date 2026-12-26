from unittest.mock import patch

import pytest

from hm import demo, intake, work
from hm.store import SCHEMA, Store


class MemoryRemote:
    def __init__(self):
        self.tables = {t: {} for t in SCHEMA}
        self.writes = 0

    def read(self, t):
        return [r.copy() for r in self.tables[t].values()]

    def write(self, t, rows):
        for row in rows:
            key = row.get("_rid") or "rec" + str(len(self.tables[t]))
            self.tables[t].setdefault(key, {"_rid": key}).update(row)
            self.writes += 1


def test_remote_roundtrip_manual_and_unchanged():
    r = MemoryRemote()
    db = Store(remote=r)
    intake.seed(db)
    db.save()
    n = r.writes
    db = Store(remote=r)
    intake.seed(db)
    db.save()
    assert n == r.writes
    r.write(
        "人工收件箱",
        [
            {
                "原始链接": "https://example.org/a?utm_source=X",
                "备注": "用户说明",
                "附件": [{"name": "图"}],
            }
        ],
    )
    db = Store(remote=r)
    assert intake.manual(db) == 1
    db.save()
    assert intake.manual(db) == 0
    intake.batch(
        db,
        {"id": "feed"},
        [{"原始链接": "https://example.org/a", "标题": "原文"}],
        [],
        intake.now(),
    )
    db.save()
    assert len(db.rows("情报库")) == 1
    assert db.rows("情报库")[0]["备注"] == "用户说明"
    assert db.rows("人工收件箱")[0]["附件"]
    assert db.rows("情报库")[0]["采集方式"] == "自动+人工"


def test_update_score_reversion():
    db = Store()
    row = dict(
        外部编号="1",
        指标="分数",
        评测="榜",
        模型="A",
        得分=0,
        单位="%",
        原始链接="https://e.org",
    )

    def snap(i, value):
        return intake.batch(db, {"id": "s"}, [], [dict(row, 得分=value)], str(i))

    assert snap(1, 0) == (0, 1)
    assert snap(2, 0) == (0, 0)
    assert snap(3, 1) == (1, 1)
    assert snap(4, 0) == (1, 1)
    assert len(db.rows("跑分档案")) == 3


def test_demo_and_drift(tmp_path):
    demo.run(tmp_path)
    db = Store(tmp_path / "演示数据.json")
    assert len(list(tmp_path.rglob("*.png"))) == 6
    assert len(db.rows("发布记录")) == 1
    assert len(db.rows("运营快照")) == 1
    assert "| 黄毛小剧场 | 1 | 1 | 35.00 |" in db.rows("复盘")[0]["报告"]
    key = db.rows("作品库")[0]["编号"]
    work.checked(db, key)
    db.put("作品库", key, 正文="修改后")
    with pytest.raises(ValueError):
        work.checked(db, key)
    db.put("作品库", key, 商单合作=True)
    with pytest.raises(ValueError, match="合作"):
        work.approve(db, key)


def test_unverified_and_manual_selection():
    db = Store()
    intake.seed(db)
    db.put(
        "人工收件箱",
        "m",
        原始链接="https://example.org/",
        备注="关于编程成本对比的指标与测量",
        评测="TableBench",
    )
    intake.manual(db)
    (key,) = work.propose(db)
    assert not work.propose(db)
    with pytest.raises(ValueError, match="已选"):
        work.draft(db, key, "小红书")
    db.put("选题库", key, 状态="已选")
    wid = work.draft(db, key, "小红书")
    with pytest.raises(ValueError, match="待补"):
        work.approve(db, wid)
    with pytest.raises(ValueError, match="核实"):
        work.schedule(db, wid, "xhs", "2027-01-01 10:00")


def test_remote_duplicate_and_errors():
    r = MemoryRemote()
    r.write("情报库", [{"编号": "dup"}, {"编号": "dup"}])
    with pytest.raises(ValueError, match="重复编号"):
        Store(remote=r).rows("情报库")


def test_partial_feed_failure():
    db = Store()
    intake.seed(db)
    # This test needs two structured sources and one RSS source regardless of defaults.
    for source in intake.config():
        db.put("信源库", source["id"], 启用=source["id"] in {"swe-verified", "metr-horizon", "metr-blog"})
    with patch(
        "hm.collect.fetch",
        side_effect=[
            TimeoutError(),
            ([], []),
            ([dict(标题="文章", 原始链接="https://e.org", 发布时间=intake.now())], []),
            *[([], []) for _ in intake.config()[3:]],
        ],
    ):
        broken = intake.collect(db, force=True)
    assert broken == ["swe-verified", "metr-horizon"]
    assert len(db.rows("情报库")) == 1
    assert "最近成功" not in db.require("信源库", "swe-verified")


def test_column_approved_work_stays_visible_and_guarded():
    db = Store()
    db.put("选题库", "t", 状态="写作中", 当前稿件="w", 制作模式="栏目成稿",
           栏目="AI选型指导", 载体平台="公众号", 素材编号="m", 评测="测试", 情报编号="i")
    db.put("作品库", "w", 选题编号="t", 制作模式="栏目成稿", 状态="已定稿",
           栏目="AI选型指导", 平台="公众号", 标题="标题", 文案="文案", 正文="正文",
           出处="https://example.org/a")
    db.data["作品库"]["w"]["插图"] = [{"file_token": "image"}]
    with patch("hm.work.brief", return_value={"items": [{"原始链接": "https://example.org/a"}]}):
        work.approve(db, "w")
    assert db.require("作品库", "w")["状态"] == "已定稿"
    work.checked(db, "w")
    db.put("账号库", "account", 名称="测试账号", 平台="公众号", 启用=True)
    with patch("hm.work.columns.active", return_value=[]):
        post = work.schedule(db, "w", "account", "2027-01-03T10:30:00")
    work.published(db, post, "https://example.org/published")
    assert db.require("作品库", "w")["状态"] == "已定稿"
    assert db.require("作品库", "w")["是否发布"] is True
    db.put("作品库", "w", 正文="改动")
    with pytest.raises(ValueError, match="重新审核"):
        work.checked(db, "w")
