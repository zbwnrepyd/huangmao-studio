from copy import deepcopy

import pytest
from hm import layout, operations_views, views
from tests.test_workspace import API


class Cloud(API):
    def __init__(self):
        super().__init__()
        table = layout.NAMES['发布记录']
        fields = self._fields('/' + table)
        specs = views.daily_specs()['发布记录']
        for i, (name, (show, hide)) in enumerate(operations_views._DIFFS.items()):
            prop = views.desired_properties('发布记录', name, fields, specs[name])
            hidden = set(prop['hidden_fields'])
            hidden -= {fields[n]['field_id'] for n in show.split()}
            hidden |= {fields[n]['field_id'] for n in hide.split()}
            prop['hidden_fields'] = sorted(hidden)
            prop['custom_sort'] = {'field': 'user'}
            self.saved[f'/{table}/views/{i}'] = {'view_id':str(i), 'view_name':name, 'view_type':'grid', 'property':prop}

    def _call(self, method, path, body=None):
        if method == 'PATCH':
            self.mutations.append((method, path, deepcopy(body)))
            assert set(body) == {'property'} and set(body['property']) == {'hidden_fields'}
            self.saved[path]['property'].update(deepcopy(body['property']))
            return {}
        return super()._call(method, path, body)


def test_preflight_and_exact_repair():
    api = Cloud()
    initial = deepcopy(api.saved)
    assert operations_views.sync(api)['待修复'] == 5
    assert not api.mutations and initial == api.saved
    assert operations_views.sync(api, True)['已修复'] == 5
    for path, view in api.saved.items():
        assert {k:v for k,v in view['property'].items() if k != 'hidden_fields'} == {
            k:v for k,v in initial[path]['property'].items() if k != 'hidden_fields'}
    assert operations_views.sync(api, True)['已一致'] == 5
    assert len(api.mutations) == 5


def test_any_unexpected_difference_stops_all_writes():
    api = Cloud()
    last = list(api.saved)[-1]
    api.saved[last]['property']['hidden_fields'].append('unrelated')
    before = deepcopy(api.saved)
    with pytest.raises(ValueError, match='未确认差异'):
        operations_views.sync(api, True)
    assert not api.mutations and api.saved == before


def test_filter_conflict_stops_all_writes():
    api = Cloud()
    last = list(api.saved)[-1]
    api.saved[last]['property']['filter_info']['conditions'][0]['value'] = '["其他"]'
    with pytest.raises(ValueError, match='筛选条件'):
        operations_views.sync(api, True)
    assert not api.mutations


def test_readback_detects_mutated_custom_settings():
    api = Cloud()
    call = api._call
    def mutate(method, path, body=None):
        result = call(method, path, body)
        if method == 'PATCH':
            api.saved[path]['property']['custom_sort'] = {'field':'different'}
        return result
    api._call = mutate
    with pytest.raises(ValueError, match='回读不符'):
        operations_views.sync(api, True)
    assert len(api.mutations) == 1


def test_unordered_readback_keeps_config():
    api = Cloud()
    call = api._call
    def unordered(method, path, body=None):
        result = call(method, path, body)
        if method == "GET":
            prop = api.saved[path]["property"]
            prop["hidden_fields"].reverse()
            prop["filter_info"]["conditions"][0]["condition_id"] = str(len(api.mutations))
        return result
    api._call = unordered
    assert operations_views.sync(api, True)["已修复"] == 5
