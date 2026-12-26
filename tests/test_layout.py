import pytest

from hm import flash, intake, layout, views, work
from hm.store import SCHEMA, Store
from tests.test_views import FakeFeishu
from tests.test_work import MemoryRemote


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
    assert len(layout.PHYSICAL) == 9
    assert layout.NAMES["知识库"] in layout.PHYSICAL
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
    _api, db = migrated()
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
    assert result["verified"] == result["created"] == 20
    assert views.setup(api, compact=True)["created"] == 0
    assert len(layout.ARCHIVE) + len(layout.NAMES) == len(SCHEMA)


def test_rename_failure_restores_original_tables():
    api = Backend()
    original = api.tables()
    rename = api._call

    def interrupt(method, path, body):
        if body["name"] == layout.NAMES["工作台"]:
            raise RuntimeError("暂时失败")
        return rename(method, path, body)

    api._call = interrupt
    with pytest.raises(RuntimeError, match="暂时失败"):
        layout.migrate(api)
    assert api.tables() == original


def test_cycle_does_not_poll_archives(monkeypatch):
    import sys

    from hm import __main__, columns, desk

    api, db = migrated()
    intake.seed(db)
    columns.seed(db)
    db.save()
    api.reads.clear()
    monkeypatch.setattr(__main__, "Feishu", lambda: api)
    monkeypatch.setattr(intake, "due", lambda *a, **kw: False)
    monkeypatch.setattr(sys, "argv", ["hm", "--online", "cycle"])
    monkeypatch.delenv("HM_DEEPSEEK_API_KEY", raising=False)
    __main__.main()
    assert set(api.reads) == {
        layout.NAMES[x] for x in ("信源库", "情报库")
    }
    api.reads.clear()
    desk.today(Store(remote=layout.Remote(api)))
    assert set(api.reads) == {layout.NAMES[x] for x in ("情报库", "选题库")}


def test_upgrade_without_archives_keeps_only_active_schema():
    api, _ = migrated()
    for name in layout.ARCHIVE.values():
        api.data.pop(name)
        api.ids.pop(name)
    original = api.tables()
    layout.migrate(api)
    db = Store(remote=layout.Remote(api))
    intake.seed(db)
    db.save()
    assert api.tables() == original
    assert set(api.tables()) == set(layout.PHYSICAL) | {layout.NAMES["知识库"]}
    assert len(db.rows("账号库")) == 3
    assert not db.rows("作品库")
    assert not db.rows("运营快照")
    assert not db.rows("复盘")
    assert set(api.reads) <= layout.PHYSICAL.keys()


def test_mobile_reading_link_projection():
    remote = layout.Remote(None)
    remote.sources['a'] = {'原始链接': 'https://news.ycombinator.com/item?id=123'}
    assert remote._project({'编号': 'a', '手机速读': '摘要'})['阅读链接'] == {
        'text': '查看原文', 'link': 'https://news.ycombinator.com/item?id=123'
    }
    assert '阅读链接' not in remote._project({'编号': 'a', '备注': '私密'})
    assert remote._project({'编号': 'a', '手机速读': '新', '原始链接': 'http://example.com'})['阅读链接'] is None
    for url in ('https://localhost/a', 'https://127.0.0.1/a', 'https://user:pass@news.com/',
                'https://news.com/\n私密', 'https://internal.local/', 'https://news.com:8080/'):
        assert layout.public_link(url) is None
    assert layout.FIELDS['情报库']['阅读链接'] == 15


def test_separate_tables_and_legacy_guard():
    api, db = migrated()
    db.put("选题库", "t", 题目="选题")
    db.put("选题素材", "m", 选题编号="t")
    db.put("作品库", "w", 选题编号="t", 插图位置="[1, 3]")
    db.save()
    assert db.require("作品库", "w")["插图位置"] == "[1, 3]"
    for logical, key in (("选题库", "t"), ("选题素材", "m"), ("作品库", "w")):
        assert {row["编号"] for row in api.read(layout.NAMES[logical])} == {key}
    api.data["02 创作中心"] = {}
    api.ids["02 创作中心"] = "legacy"
    before = api.writes
    with pytest.raises(ValueError, match="迁移旧创作中心"):
        layout.migrate(api)
    assert api.writes == before
