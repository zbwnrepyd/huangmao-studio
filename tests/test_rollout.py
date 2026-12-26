from copy import deepcopy

from hm import layout, rollout, views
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
        {'编号': 'a', '阅读中': True, '中文摘要': '待补中文摘要'},
        {'编号': 'b', '阅读中': True, '中文摘要': '有效内容'},
        {'编号': 'c', '阅读中': False, '中文摘要': '其他'},
    ]
    api.read = lambda table: rows if table == layout.NAMES['情报库'] else []
    called = []
    monkeypatch.setattr(rollout.desk, 'today', lambda db: called.append(True))
    monkeypatch.setattr(rollout.columns, 'by_brand', lambda db: {})
    report = rollout.run(api)
    assert called == [True] and report['开工只读成功']
    assert report['中文摘要覆盖'] == {'有效': 1, '阅读中总数': 2}
    assert '有效内容' not in str(report)
    assert api.mutations == []
