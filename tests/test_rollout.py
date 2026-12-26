from copy import deepcopy

import pytest
from hm import layout, rollout, views
from tests.test_flash import article
from tests.test_views import FakeFeishu


class RolloutAPI(FakeFeishu):
    def _fields(self, path):
        logical = next(k for k, v in layout.NAMES.items() if path == '/' + v)
        return {name: {"field_id": name, "type": kind, "is_primary": name == "编号"}
                for name, kind in layout.FIELDS[logical].items()}

    def _pages(self, path):
        for key, view in self.saved.items():
            if key.rsplit('/', 1)[0] == path:
                yield {k: view[k] for k in ("view_id", "view_name", "view_type")}


def test_rollout_form_existing_is_untouched_and_summary_is_sanitized(monkeypatch):
    api = RolloutAPI()
    views.rollout(api, apply=True)
    path = '/' + layout.NAMES['情报库'] + '/views/form'
    api.saved[path] = {'view_id': 'form', 'view_name': '丢一条灵感', 'view_type': 'form'}
    api.read = lambda table: ([{'编号': 'secret', '阅读中': True, '中文摘要': 'private'}]
                              if table == layout.NAMES['情报库'] else [])
    api.form = lambda *args: (_ for _ in ()).throw(AssertionError('must not touch form'))
    monkeypatch.setattr(rollout.columns, 'by_brand', lambda db: {})
    monkeypatch.setattr(rollout.columns, 'seed_pilot', lambda db: None)
    api.mutations.clear()
    result = rollout.run(api, apply=True)
    assert result['视图回读']['表单通过'] == 1
    assert 'secret' not in str(result) and 'private' not in str(result)
    assert api.mutations == []


def test_summary_checks_reading_and_today_without_exposing_content(monkeypatch):
    api = RolloutAPI()
    api.saved['/' + layout.NAMES['情报库'] + '/views/form'] = {
        'view_id': 'form', 'view_name': '丢一条灵感', 'view_type': 'form'}
    rows = [
        article(编号='a', 阅读中=True, 中文摘要='待补中文摘要'),
        article(1, 编号='b', 阅读中=True, 中文标题='中文标题', 中文摘要='有效内容完整。', 手机速读='中文标题\n\n有效内容完整。'),
        article(2, 编号='c', 阅读中=False, 中文摘要='其他'),
        {'编号':'d', '阅读中':True, '采集方式':'人工'},
    ]
    api.read = lambda table: rows if table == layout.NAMES['情报库'] else []
    called = []
    monkeypatch.setattr(rollout.desk, 'today', lambda db: called.append(True))
    monkeypatch.setattr(rollout.columns, 'by_brand', lambda db: {})
    report = rollout.run(api)
    assert called == [True] and report['开工只读成功']
    assert report['中文摘要覆盖']['有效'] == 1
    assert report['中文摘要覆盖']['阅读中总数'] == 2
    assert sum(report['中文摘要覆盖']['待补原因'].values()) == 1
    assert '有效内容' not in str(report)
    assert api.mutations == []


def test_repair_reuses_current_card_without_mutating_notes_or_repeating():
    rows = [article(编号='a', _rid='ra', 阅读中=True, 标题='中文原题', 摘要='研究团队公开了用于对比不同模型的数据。'),
            article(1, 编号='b', _rid='rb', 阅读中=True, 我的想法='用户的私人想法', 标题='另一题', 摘要='一条有完整内容的消息。')]
    api = RolloutAPI()
    api.read = lambda table: deepcopy(rows)
    api.setup = lambda *_: None
    writes = []

    def apply(table, changes):
        assert table == layout.NAMES['情报库']
        assert len(changes) == 1 and changes[0]['_rid'] == 'ra'
        rows[0].update(changes[0])
        writes.append(changes)

    api.write = apply
    result = rollout.repair_reading(api)
    assert result['回读通过'] == 1 and '中文原题' not in str(result)
    assert rows[0]['原文摘要'] == rows[0]['中文摘要']
    assert rollout.repair_reading(api)['回读通过'] == 0
    assert len(writes) == 1 and '手机速读' not in rows[1]


def test_repair_stops_on_concurrent_author_change():
    api = RolloutAPI()
    original = article(编号='a', _rid='ra', 阅读中=True, 标题='中文原题', 摘要='研究团队公开了用于对比不同模型的数据。')
    replies = iter([[original], [dict(original, 中文标题='作者手改标题')]])
    api.read = lambda table: next(replies)
    api.write = lambda *a: pytest.fail('并发变更不能覆盖')
    with pytest.raises(ValueError, match="变化"):
        rollout.repair_reading(api)


@pytest.mark.parametrize("flag", ["--split", "--align-operations", "--migrate-v17", "--repair-reading"])
def test_retired_commands_and_push_cannot_write(monkeypatch, flag):
    monkeypatch.setattr(rollout, 'Feishu', lambda: pytest.fail('不应访问飞书'))
    monkeypatch.setenv('GITHUB_EVENT_NAME', 'push')
    monkeypatch.setenv('GITHUB_REF', 'refs/heads/main')
    monkeypatch.setattr('sys.argv', ['hm.rollout', flag])
    with pytest.raises(SystemExit):
        rollout.main()


def test_rollout_counts_real_columns_and_source_descriptions_only():
    api = RolloutAPI()
    active = [{"编号": e.key, "标题": e.name, "分类": "栏目", "启用": True}
              for e in rollout.columns._catalog() if e.default]
    sources = [{"编号": str(n), "信源简介": "字" * n} for n in (0, 49, 50, 70, 71)]
    api.read = lambda table: {layout.NAMES["知识库"]: active, layout.NAMES["信源库"]: sources}.get(table, [])
    checked = rollout.run(api)
    assert checked["信源简介"] == {"总数": 5, "符合长度": 2}
    assert checked["栏目已启用"] and checked["启用数"] == len(active)
    active[0]["标题"] = "未同步的栏目名"
    mismatch = rollout.run(api)
    assert not mismatch["栏目已启用"] and "未同步的栏目名" not in str(mismatch)
    assert not api.mutations
