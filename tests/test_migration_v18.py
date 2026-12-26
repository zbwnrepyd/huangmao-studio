from copy import deepcopy

import pytest
from hm import column_switch, layout, migration_v18 as m, views, rehearse
from tests.test_workspace import API


class Legacy(API):
    def __init__(self):
        super().__init__()
        self.ids = super().tables()
        self.schema[m.OLD] = {f:t for k in m.GROUPS for f,t in layout.FIELDS[k].items()}
        self.schema[m.OLD]["备注"] = 1
        self.data[m.OLD] = {}
        self.write(m.OLD, [{"编号":"t", "题目":"保留", "记录类型":"选题", "状态":"待处理", "备注":"手动字段"},
                           {"编号":"p", "选题编号":"t", "记录类型":"素材", "takeaways":"判断"},
                           {"编号":"w", "选题编号":"t", "记录类型":"稿件", "正文":"正文",
                            "插图":[{"file_token":"image", "url":"temporary"}]}])
        for name in m.LIVE.values():
            del self.data[name]
        for name, e in column_switch.catalog()[0].items():
            v = self._call("POST", "/"+m.OLD+"/views", {"view_name":name, "view_type":"grid"})["view"]
            self.write(column_switch.TABLE, [column_switch._desired(e, v["view_id"])])
        views.setup(self, True, specs_override={"发布记录":views.daily_specs()["发布记录"]})
        self.mutations.clear()
        self.writes.clear()

    def tables(self):
        return {n:self.ids.setdefault(n, n) for n in self.data}

    def _call(self, method, path, body=None):
        if method == "DELETE" and path == "/" + m.RETIRING:
            del self.data[m.RETIRING]
            return {}
        if method == "PATCH" and "name" in body:
            old, new = path[1:], body["name"]
            self.data[new] = self.data.pop(old)
            self.schema[new] = self.schema.pop(old)
            self.ids[new] = self.ids.pop(old)
            for key in list(self.saved):
                if key.startswith(path+"/"):
                    self.saved[key.replace(path, "/"+new, 1)] = self.saved.pop(key)
            return {}
        if method == "POST" and path.endswith("/records"):
            self.write(path[1:-8], [body["fields"]])
            return {}
        return super()._call(method, path, body)


def test_split_isolated_repeatable(monkeypatch):
    api = Legacy()
    old = deepcopy(api.data[m.OLD])
    assert m.launch(api) == 0
    assert not api.writes and not api.mutations
    monkeypatch.setattr(rehearse, "run", lambda api, names: None)
    assert m.launch(api, True) == 0
    assert m.RETIRING not in api.data and m.OLD not in api.data
    assert api.read(m.LIVE["选题库"])[0]["备注"] == old["1"]["备注"]
    assert [api.read(n)[0]["编号"] for n in m.LIVE.values()] == ["t","p","w"]
    assert api.read(m.LIVE["作品库"])[0]["插图"] == [{"file_token":"image"}]
    assert len([v for path,v in api.saved.items() if path.startswith("/02 ")]) == 7
    api.data[m.LIVE["选题库"]]["1"]["题目"] = "主编更改"
    api.writes.clear()
    assert m.launch(api, True) == 0 and not api.writes


def test_source_change_blocks_cutover(monkeypatch):
    api = Legacy()
    monkeypatch.setattr(rehearse, "run", lambda api, names: api.data[m.OLD]["1"].update(题目="新题"))
    with pytest.raises(ValueError, match="原表发生变化"):
        m.launch(api, True)
    assert m.OLD in api.data and m.RETIRING not in api.data


def test_conflicts_and_unknown_types_stop_before_write():
    api = Legacy()
    api.data[m.LIVE["作品库"]] = {}
    with pytest.raises(ValueError):
        m.launch(api, True)
    assert not api.writes and not api.mutations
    with pytest.raises(ValueError):
        m.split([{"编号":"s","记录类型":"其他"}])
    with pytest.raises(ValueError):
        m.split([{"编号":"s"},{"编号":"s"}])


def test_operations_report_only_known_names():
    api = Legacy()
    v = next(v for v in api.saved.values() if v["view_name"] == "待发布")
    v["property"]["hidden_fields"] += ["主编私有", "状态"]
    assert m.operations_diff(api) == {"待发布": ["多隐藏 状态、自定义列"]}
    assert not api.writes and not api.mutations
