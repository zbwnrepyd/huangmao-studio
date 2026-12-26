from copy import deepcopy
from dataclasses import replace
import pytest
from hm import column_switch as switch, columns
from tests.test_workspace import API


class Cloud(API):
    def _call(self, method, path, body=None):
        if method == "DELETE":
            del self.saved[path]
            return {}
        return super()._call(method, path, body)


def test_switch_roundtrip_and_isolation(monkeypatch):
    api = Cloud()
    api.data[switch.TOPICS]["old"] = {"编号":"w", "正文":"不能修改", "栏目":"黄毛小剧场"}
    api.data[switch.TABLE]["user"] = {"编号":"manual", "标题":"其他", "启用":True}
    before = deepcopy(api.data)
    assert switch.sync(api)["新增视图"] == 4
    assert not api.mutations and api.data == before
    switch.sync(api, True)
    count = len(api.mutations)
    assert switch.sync(api, True)["更新配置"] == 0 and len(api.mutations) == count
    entries = columns._catalog()
    monkeypatch.setattr(columns, "_catalog", lambda:[replace(e, default=False) if e.name == "黄毛小剧场" else e for e in entries])
    assert switch.sync(api, True)["撤下视图"] == 1
    assert len(api.saved) == 3
    assert api.data[switch.TOPICS] == before[switch.TOPICS]
    assert api.data[switch.TABLE]["user"] == before[switch.TABLE]["user"]
    assert all(name == switch.TABLE for name, _ in api.writes)


def test_conflict_and_rollback():
    api = Cloud()
    api.saved["/" + switch.TOPICS + "/views/custom"] = {"view_name":"AI选型指导","view_type":"grid","view_id":"custom"}
    with pytest.raises(ValueError, match="自定义"):
        switch.sync(api, True)
    assert not api.mutations and not api.writes
    api.saved.clear()
    call = api._call
    def fail(method, path, body=None):
        if method == "PATCH" and path.endswith("/2"):
            raise RuntimeError()
        return call(method, path, body)
    api._call = fail
    with pytest.raises(RuntimeError):
        switch.sync(api, True)
    assert not api.saved and not api.writes
