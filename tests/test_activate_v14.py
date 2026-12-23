import json
from copy import deepcopy

import pytest

from hm import activate_v14 as migration, columns, layout, rollout, views
from tests.test_layout import migrated
from tests.test_rollout import RolloutAPI


def test_explicit_activation_only(monkeypatch, tmp_path):
    path = tmp_path / "event.json"
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    path.write_text(json.dumps({"head_commit": {"message": "[studio-setup] routine"}}))
    assert not rollout.v14_push()
    path.write_text(json.dumps({"head_commit": {"message": "[studio-setup] [activate-v14] approved"}}))
    assert rollout.v14_push()
    monkeypatch.setenv("GITHUB_REF", "refs/heads/other")
    assert not rollout.v14_push()


def test_activation_reports_local_columns_and_never_writes_old_switches():
    api, db = migrated()
    api.data[layout.NAMES['知识库']]['custom'] = {'编号': 'custom', '分类': '栏目', '标题': '历史栏目', '启用': True, '_rid': 'custom'}
    before = deepcopy(api.data)
    writes = api.writes
    active = migration.activate_columns(api)
    assert {'一条评测', '同题合读'} <= active.keys()
    assert migration.activate_columns(api) == active
    assert api.data == before and api.writes == writes


def test_activation_catalog_error_never_changes_switches(monkeypatch):
    api, db = migrated()
    before = deepcopy(api.data)
    monkeypatch.setattr(columns, '_catalog', lambda: (_ for _ in ()).throw(ValueError('bad catalog')))
    with pytest.raises(ValueError):
        migration.activate_columns(api)
    assert before == api.data


def test_check_actual_views_and_retain_private_content(monkeypatch):
    api = RolloutAPI()
    views.rollout(api, apply=True)
    path = next(k for k,v in api.saved.items() if v["view_name"] == "晚上聊")
    original = api.saved[path]
    original["property"] = views._legacy_evening(api._fields("/01 情报中心"), original["property"])
    original["property"]["hidden_fields"].append("custom")
    rows = [{"_rid": "a", "晚上聊": True}, {"_rid": "b", "我的想法": "private"},
            {"_rid": "c", "晚上聊": True, "筛选反馈": "不相关"}]
    monkeypatch.setattr(api, "read", lambda t: rows, raising=False)
    original_call = api._call
    def feishu(method, url, body=None, query=None):
        if query:
            return {"items": [{"record_id":"a"}] if query["view_id"] == original["view_id"] else []}
        if method == "PATCH":
            body = {"property": {**api.saved[url].get("property", {}), **body["property"]}}
        return original_call(method, url, body)
    monkeypatch.setattr(api, "_call", feishu)
    assert migration.evening(api)
    assert "custom" in api.saved[path]["property"]["hidden_fields"]
    assert migration.check_learning(api)
    assert migration.hide_learning_fields(api)
    api.mutations.clear()
    assert migration.evening(api) and migration.check_learning(api)
    assert not api.mutations
