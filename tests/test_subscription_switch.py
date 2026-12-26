from copy import deepcopy

import pytest

from hm import intake
from hm.store import Store
from tests.test_work import MemoryRemote


def source(sid, enabled):
    return dict(id=sid, name=sid, kind="rss", url="https://example.org/feed",
                benchmark="", enabled=enabled, interval=6)


def test_switch_preview_save_and_repeat_preserves_other_fields(monkeypatch):
    catalog = [source("on", True), source("off", False), source("missing", False)]
    monkeypatch.setattr(intake, "config", lambda: catalog)
    remote = MemoryRemote()
    remote.write("信源库", [
        {"编号": "on", "启用": False, "间隔小时": 31, "最近成功": "yesterday", "运行结果": "ok"},
        {"编号": "off", "启用": True, "连续失败": 3},
        {"编号": "manual", "启用": True, "名称": "人工"},
        {"编号": "extra", "启用": True, "名称": "自定义"},
    ])
    before = deepcopy(remote.tables)
    db = Store(remote=remote)
    expected = {"新增": 1, "启用": 1, "停用": 1, "不变": 0}
    assert intake.sync_sources(db, preview=True) == expected
    assert not db.changes and remote.tables == before
    assert intake.sync_sources(db) == expected
    db.save()
    fresh = Store(remote=remote)
    assert fresh.require("信源库", "on")["启用"] is True
    assert fresh.require("信源库", "on")["间隔小时"] == 31
    assert fresh.require("信源库", "on")["最近成功"] == "yesterday"
    assert fresh.require("信源库", "on")["运行结果"] == "ok"
    assert fresh.require("信源库", "off")["启用"] is False
    assert fresh.require("信源库", "off")["连续失败"] == 3
    assert fresh.require("信源库", "missing")["间隔小时"] == 6
    for key in ("manual", "extra"):
        assert fresh.require("信源库", key)["启用"] is True
    assert intake.sync_sources(fresh) == {"新增": 0, "启用": 0, "停用": 0, "不变": 3}
    assert not fresh.changes


def test_missing_checkbox_means_unchecked_and_seed_keeps_selection(monkeypatch):
    monkeypatch.setattr(intake, "config", lambda: [source("off", False), source("on", True)])
    remote = MemoryRemote()
    remote.write("信源库", [{"编号": "off", "间隔小时": 30},
                         {"编号": "on", "启用": False, "间隔小时": 12}])
    db = Store(remote=remote)
    assert intake.sync_sources(db, preview=True) == {"新增": 0, "启用": 1, "停用": 0, "不变": 1}
    intake.seed_sources(db)
    assert db.require("信源库", "on")["启用"] is False
    assert "启用" not in db.require("信源库", "off")
    assert db.require("信源库", "off")["间隔小时"] == 30


def test_invalid_catalog_rejected_before_changes(monkeypatch):
    monkeypatch.setattr(intake, "config", lambda: [source("same", True), source("same", False)])
    db = Store()
    with pytest.raises(ValueError):
        intake.sync_sources(db)
    assert not db.changes


@pytest.mark.parametrize("preview", [True, False])
def test_online_command_only_creates_field_when_applying(monkeypatch, preview, capsys):
    import sys
    from hm import __main__ as cli, layout

    calls = []

    class FakeAPI:
        def tables(self):
            return {layout.NAMES["信源库"]: "table"}

        def setup(self, schema):
            calls.append(schema)

    monkeypatch.setattr(cli, "Feishu", FakeAPI)
    monkeypatch.setattr(cli, "Store", lambda **kwargs: Store())
    monkeypatch.setattr(intake, "config", lambda: [source("new", True)])
    monkeypatch.setattr(sys, "argv", ["hm", "--online", "sync-sources"] + (["--dry-run"] if preview else []))
    cli.main()
    assert calls == ([] if preview else [{layout.NAMES["信源库"]: {"编号": 1, "上次目录": 1, "信源简介": 1}}])
    assert ("预览" if preview else "已按目录切换") in capsys.readouterr().out


def test_expand_keeps_extra_subscriptions_and_is_idempotent():
    db = Store()
    intake.seed_sources(db)
    db.put('信源库', 'papers', 启用=False, 间隔小时=9)
    db.put('信源库', 'openrouter-news', 启用=True, 间隔小时=17)
    db.save()
    expected = {'新增': 0, '启用': 1, '停用': 0, '不变': 59}
    assert intake.sync_sources(db, preview=True, enable_only=True) == expected
    assert not db.changes
    assert intake.sync_sources(db, enable_only=True) == expected
    assert set(db.changes['信源库']) == {'papers'}
    assert db.require('信源库', 'papers')['间隔小时'] == 9
    assert db.require('信源库', 'openrouter-news')['启用']
    db.save()
    assert intake.sync_sources(db, enable_only=True)['不变'] == 60
    assert not db.changes


def test_intro_sync_fills_missing_and_preserves_manual_values(monkeypatch):
    catalog = [dict(source("on", True), intro="目录简介"),
               dict(source("off", False), intro="停用简介"),
               dict(source("new", True), intro="新增简介")]
    monkeypatch.setattr(intake, "config", lambda: catalog)
    db = Store()
    db.put("信源库", "on", 启用=False, 信源简介="人工修改", 间隔小时=31)
    db.put("信源库", "off", 启用=True, 信源简介="", 主要价值="保留")
    db.put("信源库", "extra", 启用=True, 信源简介="自定义")
    db.save()
    intake.sync_sources(db, preview=True)
    assert not db.changes
    intake.sync_sources(db)
    assert db.require("信源库", "on")["信源简介"] == "人工修改"
    assert db.require("信源库", "on")["间隔小时"] == 31
    assert db.require("信源库", "off")["信源简介"] == "停用简介"
    assert db.require("信源库", "off")["主要价值"] == "保留"
    assert db.require("信源库", "new")["信源简介"] == "新增简介"
    assert db.require("信源库", "extra")["信源简介"] == "自定义"
    intake.seed_sources(db)
    assert db.require("信源库", "on")["信源简介"] == "人工修改"
    assert db.require("信源库", "off")["启用"] is False


def test_manual_intro_seed_preserves_existing(monkeypatch):
    monkeypatch.setattr(intake, "config", lambda: [])
    db = Store()
    intake.seed(db)
    assert db.require("信源库", "manual")["信源简介"] == intake.MANUAL_INTRO
    db.put("信源库", "manual", 信源简介="人工说明")
    intake.seed(db)
    assert db.require("信源库", "manual")["信源简介"] == "人工说明"
