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


def test_mobile_updates_only_cards_and_checks_before_view(monkeypatch):
    api, db = migrated()
    fake = RolloutAPI()
    views.rollout(fake, apply=True)
    for name in ("_fields", "_table_path", "_call", "_pages"):
        monkeypatch.setattr(api, name, getattr(fake, name), raising=False)
    monkeypatch.setattr(reader_setup.reading, "mobile_card", lambda row, names: "新卡片", raising=False)
    db.put("情报库", "active", 标题="公开", 原始链接="https://example.com/a",
           采集方式="自动", 阅读中=True, 晚上聊=True, 我的想法="保留", 手机速读="新卡片")
    db.save()
    writes = api.writes
    reader_setup.mobile(api)
    assert api.writes == writes
    result = reader_setup.mobile(api, True)
    assert result["通过"] and result["已核验链接数"] == 1
    row = Store(remote=layout.Remote(api)).require("情报库", "active")
    assert row["晚上聊"] and row["我的想法"] == "保留" and row["阅读中"]
    assert row["阅读链接"] == {"text": "查看原文", "link": "https://example.com/a"}
    writes = api.writes
    reader_setup.mobile(api, True)
    assert api.writes == writes


def test_mobile_does_not_migrate_view_if_readback_fails(monkeypatch):
    api, db = migrated()
    fake = RolloutAPI()
    views.rollout(fake, apply=True)
    path = next(p for p, v in fake.saved.items() if v["view_name"] == "白天读报")
    fake.saved[path]["property"] = views._properties(fake._fields('/' + layout.NAMES['情报库']),
        *views._compact_specs(legacy=True)['情报库']['白天读报'])
    fake.mutations.clear()
    for name in ("_fields", "_table_path", "_call", "_pages"):
        monkeypatch.setattr(api, name, getattr(fake, name), raising=False)
    monkeypatch.setattr(reader_setup.reading, "mobile_card", lambda row, names: "新卡片", raising=False)
    db.put("情报库", "a", 标题="公开", 原始链接="https://example.com/a", 阅读中=True)
    db.save()
    monkeypatch.setattr(api, "write", lambda *args: None)
    result = reader_setup.mobile(api, True)
    assert not result["卡片回读通过"] and not fake.mutations


def test_mobile_requires_all_current_links_before_view_migration(monkeypatch):
    api, db = migrated()
    fake = RolloutAPI()
    views.rollout(fake, apply=True)
    path = next(p for p, v in fake.saved.items() if v["view_name"] == "白天读报")
    fake.saved[path]["property"] = views._properties(fake._fields('/' + layout.NAMES['情报库']),
        *views._compact_specs(legacy=True)['情报库']['白天读报'])
    fake.mutations.clear()
    for name in ("_fields", "_table_path", "_call", "_pages"):
        monkeypatch.setattr(api, name, getattr(fake, name), raising=False)
    monkeypatch.setattr(reader_setup.reading, "mobile_card", lambda row, names: "卡片")
    for i in range(501):
        db.put("情报库", str(i), 标题="公开", 原始链接="https://example.com/a",
               阅读中=True, 我的想法="保留")
    db.save()
    read = api.read
    count = [0]
    def changing_attachment(table):
        count[0] += 1
        rows = read(table)
        for row in rows:
            row["附件"] = [{"tmp_url": str(count[0])}]
        return rows
    monkeypatch.setattr(api, "read", changing_attachment)
    result = reader_setup.mobile(api, True)
    assert result["实际更新"] == 500 and result["记录保留"]
    assert not result["读报链接通过"] and not fake.mutations


def test_mobile_pending_reasons_match_coverage(monkeypatch):
    api, db = migrated()
    fake = RolloutAPI()
    views.rollout(fake, apply=True)
    for name in ("_fields", "_table_path", "_call", "_pages"):
        monkeypatch.setattr(api, name, getattr(fake, name), raising=False)
    monkeypatch.setattr(reader_setup.reading, "mobile_card", lambda row, names: "卡片")
    for key, fields in {
        "empty": {},
        "failed": {"摘要": "English text", "摘要状态": "中文或证据校验未通过，原文已保留"},
        "other": {"摘要": "English text"},
        "covered": {"中文摘要": "有效中文摘要"},
    }.items():
        db.put("情报库", key, 采集方式="自动", 阅读中=True, **fields)
    db.save()
    result = reader_setup.mobile(api)
    assert result["仍待译"] == {"无正文": 1, "未通过校验": 1, "其他待译": 1}
    assert sum(result["仍待译"].values()) == result["中文覆盖"]["总数"] - result["中文覆盖"]["有效"]


def test_source_rollout_retries_and_preserves_private(monkeypatch):
    from datetime import datetime, timedelta, timezone
    api, db = migrated()
    fake = RolloutAPI()
    monkeypatch.setattr(api, '_fields', lambda path: {'手机速读': {'type': 1}, '阅读链接': {'type': 15}}, raising=False)
    monkeypatch.setattr(api, '_table_path', fake._table_path, raising=False)
    source = {'id': 'rollout-test', 'name': '测试', 'kind': 'rss', 'url': 'https://example.org/feed',
              'benchmark': '', 'enabled': True, 'interval': 6, 'first_hours': 24, 'role': '社区讨论', 'hosts': []}
    monkeypatch.setattr(intake, 'config', lambda: [source])
    db.put('情报库', 'private', 标题='old', 采集方式='人工', 我的想法='secret', 晚上聊=True,
           筛选反馈='不相关', 笔记待聊=True)
    db.save()
    def fail(_):
        raise TimeoutError('secret')
    monkeypatch.setattr('hm.collect.fetch', fail)
    report = reader_setup.source_rollout(api)
    assert report['失败类别'] == {'rollout-test': 'TimeoutError'} and report['私人标记保留']
    assert 'secret' not in str(report)
    after = Store(remote=layout.Remote(api))
    assert after.require('信源库', 'rollout-test')['连续失败'] == 1
    article = {'标题': 'New benchmark released', '原始链接': 'https://example.org/a',
               '发布时间': (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(), '摘要': 'This benchmark was released today.', '类型': '社区讨论', '评测': ''}
    monkeypatch.setattr('hm.collect.fetch', lambda _: ([article], []))
    result = reader_setup.source_rollout(api)
    assert result['通过'] and result['真实新增'] == 1 and result['有新增的源'] == 1
    assert (result['启用信源'], result['新源总数'], result['新源启用'], result['新源曾成功']) == (1, 1, 1, 1)
    assert result['卡片及数量通过'] and result['有效卡片'] == result['读报']
    assert result['需查看原文提示'] == 1 and result['有效中文'] == 0
    after = Store(remote=layout.Remote(api))
    row = next(r for r in after.rows('情报库') if r['编号'] != 'private')
    assert row['事件编号'] and row['证据角色'] and row['情报分类']
    assert after.require('情报库', 'private')['我的想法'] == 'secret'
    assert reader_setup.source_rollout(api)['真实新增'] == 0


def test_source_rollout_reports_origins_and_refreshes_without_new_sources(monkeypatch):
    api, db = migrated()
    fake = RolloutAPI()
    monkeypatch.setattr(api, '_fields', lambda path: {'手机速读': {'type': 1}, '阅读链接': {'type': 15}}, raising=False)
    monkeypatch.setattr(api, '_table_path', fake._table_path, raising=False)
    monkeypatch.setattr(intake, 'config', lambda: [])
    for key, sid, link in [('a', 'latent-main', 'https://latent.space/p/example'),
                           ('b', 'latent-blog', 'https://latent.space/p/example/')]:
        db.put('情报库', key, 标题='Same article', 原始链接=link, 信源编号=sid,
               采集时间=intake.now(), 采集方式='自动', 我的想法='保留')
    db.save()
    result = reader_setup.source_rollout(api)
    assert result['真实新增'] == 0 and result['过去24小时采集来源数'] == 2
    assert result['多源事件'] == 0 and result['私人标记保留'] and result['卡片及数量通过']
    assert result['读报'] == 1 and result['通过']
