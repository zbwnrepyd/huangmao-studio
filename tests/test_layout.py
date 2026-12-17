import pytest
from hm import layout, intake, flash, views, work
from hm.store import Store, SCHEMA
from tests.test_work import MemoryRemote
from tests.test_views import FakeFeishu


class Backend(MemoryRemote):
    def __init__(self):
        super().__init__()
        self.data = self.tables
        del self.tables
        self.ids = {k: str(i) for i, k in enumerate(self.data)}
        self.reads = []
        self.write("账号库", layout.accounts())

    def tables(self):
        return self.ids.copy()

    def setup(self, schema):
        assert schema.keys() <= self.ids.keys()

    def read(self, name):
        self.reads.append(name)
        return [r.copy() for r in self.data[name].values()]

    def write(self, name, rows):
        for r in rows:
            key = r.get("_rid") or str(len(self.data[name]))
            self.data[name].setdefault(key, {"_rid": key}).update(r)
            self.writes += 1

    def _table_path(self, t):
        return self.ids[t]

    def _call(self, method, path, body):
        assert method == "PATCH"
        old = next(k for k, v in self.ids.items() if v == path)
        new = body["name"]
        self.ids[new] = self.ids.pop(old)
        self.data[new] = self.data.pop(old)


def migrated():
    api = Backend()
    layout.migrate(api)
    api.reads.clear()
    return api, Store(remote=layout.Remote(api))


def test_migrate_repeated():
    api = Backend()
    api.write("工作台", [{"编号": "ledger", "预算账本": "keep"}])
    api.write("选题库", [{"编号": "topic", "状态": "写作中"}])
    api.write("作品库", [{"编号": "w", "选题编号": "topic", "审核指纹": "keep"}])
    api.write("发布记录", [{"编号": "P-1", "状态": "已发布"}])
    api.write(
        "运营快照", [{"编号": "s", "发布编号": "P-1", "观察期": "7天", "阅读": 0}]
    )
    api.write("复盘", [{"编号": "周报", "报告": "keep"}])
    layout.migrate(api)
    n = api.writes
    layout.migrate(api)
    assert api.writes == n
    assert len(layout.PHYSICAL) == 8
    api.reads.clear()
    db = Store(remote=layout.Remote(api))
    assert db.require("工作台", "ledger")["预算账本"] == "keep"
    assert db.require("作品库", "w")["审核指纹"] == "keep"
    assert db.require("复盘", "周报")["报告"] == "keep"
    assert db.require("运营快照", "P-1-7天")["阅读"] == 0
    db.put("作品库", "w2", 选题编号="topic", 标题="修订")
    db.save()
    assert len(db.rows("作品库")) == 2 and len(db.rows("选题库")) == 1
    assert set(api.reads) <= layout.PHYSICAL.keys()
    with pytest.raises(ValueError):
        db.rows("商单")


def test_form_dedup():
    api, db = migrated()
    name = layout.NAMES["情报库"]
    api.write(
        name,
        [
            {"原始链接": "https://test.com/a", "附件": ["x"], "备注": "私密"},
            {"原始链接": "https://test.com/a", "备注": "另一个备注"},
        ],
    )
    assert intake.manual(db) == 2
    assert not flash.candidates(db)
    db.save()
    assert intake.manual(db) == 0
    assert len(db.rows("情报库")) == 2
    row = next(r for r in db.rows("情报库") if r.get("信源编号"))
    assert row["附件"] == ["x"] and "另一个备注" in row["备注"]
    assert intake.submit(db, "https://test.com/a", "再补充", "") == row["编号"]


def test_two_windows_one_post(tmp_path):
    api, db = migrated()
    db.put("发布记录", "P-1", 状态="已发布", 实际时间="2026-12-01", 账号="主号")
    db.save()
    csv = tmp_path / "test.csv"
    csv.write_text("发布编号,观察期,阅读,收藏\nP-1,24小时,99,0\nP-1,7天,300,5\n")
    work.recap(db, "2026-12-10", csv_path=csv)
    db.save()
    assert len(db.rows("发布记录")) == 1 and len(db.rows("复盘")) == 1
    db.put("运营快照", "P-1-7天", 阅读=350)
    db.save()
    assert db.require("运营快照", "P-1-7天")["收藏"] == 5
    assert db.require("运营快照", "P-1-24小时")["收藏"] == 0
    assert db.require("运营快照", "P-1-7天")["阅读"] == 350


def test_compact_views():
    api = FakeFeishu()
    api._fields = lambda path: {
        k: {"field_id": k, "type": v, "is_primary": k == "编号"}
        for k, v in layout.PHYSICAL[path[1:]].items()
    }
    result = views.setup(api, compact=True)
    assert result["verified"] == result["created"] >= 20
    assert views.setup(api, compact=True)["created"] == 0
    assert len(layout.ARCHIVE) + len(layout.NAMES) == len(SCHEMA)
