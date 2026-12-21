from hm import flash, intake, layout, reader_setup, views
from hm.store import Store
from tests.test_layout import migrated
from tests.test_rollout import RolloutAPI


def test_upgrade_idempotent_and_private(monkeypatch):
    api, db = migrated()
    fake = RolloutAPI()
    views.rollout(fake, apply=True)
    path = "/" + layout.NAMES["情报库"] + "/views/form"
    fake.saved[path] = dict(view_id="form", view_name="随手记", view_type="form")
    for name in ("_fields", "_table_path", "_call", "_pages"):
        monkeypatch.setattr(api, name, getattr(fake, name), raising=False)
    flash.provision(db)
    for src in intake.config():
        if not src.get("first_hours") or src["id"] == "claude-code":
            db.put("信源库", src["id"], 启用=False, 间隔小时=7)
    db.put("情报库", "secret", 标题="Test", 采集时间=intake.now(),
           原始链接="https://metr.org/a", 采集方式="自动", 信源编号="claude-code",
           我的想法="private note", 晚上聊=True, 研究对象="公司")
    db.save()
    writes = api.writes
    assert not reader_setup.run(api)["通过"] and api.writes == writes
    result = reader_setup.run(api, True)
    assert result["通过"] and result["新增信源"] > 20
    assert result["近24小时"] == 1 and "private note" not in str(result)
    writes = api.writes
    assert reader_setup.run(api, True)["新增信源"] == 0 and api.writes == writes
    check = Store(remote=layout.Remote(api))
    row = check.require("情报库", "secret")
    assert row["晚上聊"] and row["我的想法"] == "private note"
    assert row["研究对象"] == "公司" and row["内容性质"] == "动态"
    source = check.require("信源库", "claude-code")
    assert source["启用"] is False and source["间隔小时"] == 7


def test_recent_only_for_new_sources_and_no_second_run_flood(monkeypatch):
    db = Store()
    intake.seed(db)
    stamp = ["2026-12-21T12:00:00+08:00"]
    monkeypatch.setattr(intake, "now", lambda: stamp[0])
    rows = [dict(标题=f"Version {i}", 原始链接=f"https://github.com/anthropics/claude-code/releases/tag/{i}",
                 发布时间=t) for i, t in enumerate(("2026-12-20T12:00:00+08:00", "2026-12-20T11:59:59+08:00", "", "2026-12-28"))]
    monkeypatch.setattr("hm.collect.fetch", lambda _: (rows, []))
    for t in ("2026-12-21T12:00:00+08:00", "2026-12-22T12:00:00+08:00"):
        stamp[0] = t
        assert intake.collect(db, True, "claude-code") == []
        row, = db.rows("情报库")
        assert (row["标题"], row["研究对象"], row["内容性质"]) == ("Version 0", "产品", "动态")
