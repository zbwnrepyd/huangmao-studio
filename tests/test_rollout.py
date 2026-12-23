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


def test_rollout_creates_only_requested_views_and_preserves_customizations():
    api = RolloutAPI()
    first = views.rollout(api)
    assert first["missing"] == 6 and api.mutations == []
    first = views.rollout(api, apply=True)
    assert first["created"] == first["verified"] == 6
    path = next(p for p, v in api.saved.items() if v['view_name'] == '白天读报')
    assert '筛选反馈' not in api.saved[path]['property']['hidden_fields']
    api.saved[path]['property']['hidden_fields'].append('自定义')
    original = deepcopy(api.saved[path])
    api.mutations.clear()
    report = views.rollout(api, apply=True)
    assert report['conflicts'] == 1 and not api.mutations
    assert api.saved[path] == original


def test_rollout_only_changes_old_reading_default():
    api = RolloutAPI()
    views.rollout(api, apply=True)
    path = next(p for p, v in api.saved.items() if v['view_name'] == '白天读报')
    api.saved[path]['property'] = views._properties(api._fields('/' + layout.NAMES['情报库']), *views._compact_specs(legacy=True)['情报库']['白天读报'])
    api.mutations.clear()
    report = views.rollout(api, apply=True)
    assert report['updated'] == 1 and report['verified'] == 6
    assert len(api.mutations) == 1 and api.mutations[0][1] == path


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


def test_standard_compact_setup_does_not_rehide_feedback():
    api = RolloutAPI()
    views.rollout(api, apply=True)
    path = next(p for p, v in api.saved.items() if v['view_name'] == '白天读报')
    views.setup(api, compact=True)
    assert '筛选反馈' not in api.saved[path]['property']['hidden_fields']


def test_simplify_only_deletes_exact_legacy_views_after_entry_checks():
    api = RolloutAPI()
    views.rollout(api, apply=True)
    base = '/' + layout.NAMES['情报库'] + '/views'
    api.saved[base + '/form'] = {'view_id': 'form', 'view_name': '随手记', 'view_type': 'form'}
    fields = api._fields('/' + layout.NAMES['情报库'])
    legacy = views._compact_specs(legacy=True)['情报库']
    for index, name in enumerate((*views.KINDS, '我的投稿')):
        api.saved[base + '/old' + str(index)] = {'view_id': 'old' + str(index), 'view_name': name, 'view_type': 'grid',
                                       'property': views._properties(fields, *legacy[name])}
    custom = views.KINDS[0]
    api.saved[base + '/old0']['property']['hidden_fields'].append('custom')
    call = api._call
    def deleting(method, path, body=None):
        if method == 'DELETE':
            api.mutations.append((method, path, body))
            del api.saved[path]
            return {}
        return call(method, path, body)
    api._call = deleting
    api.mutations.clear()
    preview = views.simplify(api)
    assert preview['可删除'] == 6 and preview['保留'] == 1 and not api.mutations
    del api.saved[base + '/form']
    assert views.simplify(api, apply=True)['已删除'] == 0
    api.saved[base + '/form'] = {'view_id': 'form', 'view_name': '随手记', 'view_type': 'form'}
    result = views.simplify(api, apply=True)
    assert result['已删除'] == 6 and result['保留'] == 1
    assert all(method == 'DELETE' for method, _, _ in api.mutations)
    assert views.simplify(api, apply=True)['缺失'] == 6


def test_simplify_preserves_duplicates_and_unknown_view_settings():
    api = RolloutAPI()
    views.rollout(api, apply=True)
    base = '/' + layout.NAMES['情报库'] + '/views'
    api.saved[base + '/form'] = {'view_id': 'form', 'view_name': '随手记', 'view_type': 'form'}
    name = views.KINDS[0]
    prop = views._properties(api._fields('/' + layout.NAMES['情报库']), *views._compact_specs(legacy=True)['情报库'][name])
    prop['sort_info'] = {'unexpected': True}
    api.saved[base + '/custom'] = {'view_id': 'custom', 'view_name': name, 'view_type': 'grid', 'property': prop}
    result = views.simplify(api, apply=True)
    assert result['保留'] == 1 and result['已删除'] == 0
    assert api.saved[base + '/custom']['property']['sort_info'] == {'unexpected': True}
    api.saved[base + '/duplicate'] = {'view_id': 'duplicate', 'view_name': name, 'view_type': 'grid', 'property': prop}
    assert views.simplify(api, apply=True)['各视图'][name] == '重名，保留'


def test_mobile_default_and_migration_variants(monkeypatch):
    monkeypatch.setitem(layout.FIELDS['情报库'], '阅读链接', 15)
    for legacy in (False, True):
        for auto_hidden in (False, True):
            api = RolloutAPI()
            views.rollout(api, apply=True)
            path = next(p for p, v in api.saved.items() if v['view_name'] == '白天读报')
            fields = api._fields('/' + layout.NAMES['情报库'])
            old = views._properties(fields, *views._compact_specs(legacy=legacy)['情报库']['白天读报'])
            if auto_hidden:
                old['hidden_fields'].append('阅读链接')
            api.saved[path]['property'] = old
            api.mutations.clear()
            report = views.rollout(api, apply=True, mobile_only=True)
            assert report['updated'] == report['verified'] == 1
            assert len(api.mutations) == 1 and api.mutations[0][1] == path
            hidden = set(api.saved[path]['property']['hidden_fields'])
            assert {'采集时间', '发布时间', '原始链接'} <= hidden
            assert not hidden.intersection({'筛选反馈', '手机速读', '晚上聊', '我的想法', '同题来源', '研究对象', '内容性质', '阅读链接'})
            api.mutations.clear()
            assert views.rollout(api, apply=True, mobile_only=True)['verified'] == 1
            assert not api.mutations


def test_mobile_only_preserves_custom_and_never_creates(monkeypatch):
    monkeypatch.setitem(layout.FIELDS['情报库'], '阅读链接', 15)
    api = RolloutAPI()
    assert views.rollout(api, apply=True, mobile_only=True)['missing'] == 1
    assert not api.mutations
    views.rollout(api, apply=True)
    path = next(p for p, v in api.saved.items() if v['view_name'] == '白天读报')
    fields = api._fields('/' + layout.NAMES['情报库'])
    prop = views._properties(fields, *views._compact_specs()['情报库']['白天读报'])
    prop['filter_info']['conditions'][0]['value'] = '[false]'
    api.saved[path]['property'] = prop
    api.mutations.clear()
    assert views.rollout(api, apply=True, mobile_only=True)['conflicts'] == 1
    assert not api.mutations and api.saved[path]['property'] == prop


def test_mobile_keeps_original_without_usable_reading_link(monkeypatch):
    for kind in (None, 1, 15):
        if kind is None:
            monkeypatch.delitem(layout.FIELDS['情报库'], '阅读链接', raising=False)
        else:
            monkeypatch.setitem(layout.FIELDS['情报库'], '阅读链接', kind)
        api = RolloutAPI()
        views.rollout(api, apply=True, reader_only=True)
        path = next(p for p, v in api.saved.items() if v['view_name'] == '白天读报')
        hidden = api.saved[path]['property']['hidden_fields']
        assert ('原始链接' in hidden) == (kind == 15)


def test_compact_setup_migrates_current_default_with_auto_hidden_link(monkeypatch):
    monkeypatch.setitem(layout.FIELDS['情报库'], '阅读链接', 15)
    api = RolloutAPI()
    views.rollout(api, apply=True)
    path = next(p for p, v in api.saved.items() if v['view_name'] == '白天读报')
    fields = api._fields('/' + layout.NAMES['情报库'])
    old = views._properties(fields, *views._compact_specs()['情报库']['白天读报'])
    old['hidden_fields'].append('阅读链接')
    api.saved[path]['property'] = old
    views.setup(api, compact=True)
    hidden = api.saved[path]['property']['hidden_fields']
    assert '原始链接' in hidden and '阅读链接' not in hidden
    assert '采集时间' in hidden and '发布时间' in hidden
