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


def test_activate_only_three_and_retry():
    api, db = migrated()
    columns.seed(db)
    db.save()
    table = api.data[layout.NAMES["知识库"]]
    for k in list(table):
        if table[k]["关联编号"] in migration.TARGETS and table[k]["版本"] == "2":
            del table[k]
    unrelated = {k: deepcopy(v) for k, v in table.items() if v["关联编号"] not in migration.TARGETS}
    # 虚构后端的新行用长度编号，避免模拟中复用已存在的编号。
    for i, v in enumerate(list(table.values())):
        v["_rid"] = str(i)
    rows = list(table.values())
    table.clear()
    table.update({v["_rid"]: v for v in rows})
    active = migration.activate_columns(api)
    assert len(active) == 3 and all(v.startswith("V2") for v in active.values())
    count = api.writes
    assert migration.activate_columns(api) == active and count == api.writes
    for v in unrelated.values():
        assert db.require(columns.TABLE, v["编号"])["启用"] == v["启用"]
    for e in columns._catalog():
        if e.slug in migration.TARGETS:
            assert db.require(columns.TABLE, e.key)["启用"] == (e.version == "2")


def test_rollback_on_failed_binding_check(monkeypatch):
    api, db = migrated()
    columns.seed(db)
    db.save()
    before = deepcopy(api.data)
    monkeypatch.setattr(columns, "load_desktop", lambda *a, **kw: {"版本": "1"})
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
