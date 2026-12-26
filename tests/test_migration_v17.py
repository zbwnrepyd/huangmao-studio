from urllib.parse import unquote
from copy import deepcopy

import pytest
from hm import columns, intake, layout, migration_v17 as migration, views, workspace
from tests.test_workspace import API


class Workspace(API):
    def __init__(self):
        super().__init__()
        self.schema[workspace.TABLE] = workspace.FIELDS
        self.data[workspace.TABLE] = {}
        self.data[migration.COMPANY] = {}
        self.intel = layout.NAMES["情报库"]
        self.schema[self.intel]["接着看"] = 7
        self.write(self.intel, [{"编号":"i", "学习内容":"保留", "晚上聊":True}])
        self.write(layout.NAMES["选题库"],[{"编号":"t", "记录类型":"选题","题目":"原题","状态":"待处理"}])
        self.write(layout.NAMES["信源库"],[{"编号":s["id"], "启用":not s["enabled"], "间隔小时":42}
                                      for s in intake.config()] + [{"编号":"manual"}])
        self.old = next(c for c in columns._catalog() if not c.default)
        self.write(layout.NAMES["知识库"],[{"编号":self.old.key,"分类":"栏目","标题":self.old.name,"启用":True},
                                            {"编号":"private","分类":"其他","标题":"不要动"}])
        for key, names in migration.OLD.items():
            for name in names | {"表格"}:
                self._call("POST","/" + layout.NAMES[key] + "/views",
                           {"view_name":name,"view_type":"form" if name=="随手记" else "grid"})
        self._call("POST","/" + self.intel + "/views",{"view_name":"丢一条灵感","view_type":"form"})
        specs = views.daily_specs()
        result = views.setup(self, True, specs_override={k:v for k,v in specs.items() if k in ("跑分档案","发布记录","工作台","选题素材")})
        assert result["failed"] == 0
        self.writes.clear()
        self.mutations.clear()

    def _pages(self, path):
        for key, view in self.saved.items():
            if key.rsplit("/",1)[0] == path:
                yield deepcopy(view)

    def _call(self, method, path, body=None):
        if method == "DELETE":
            if path == "/" + migration.COMPANY:
                del self.data[migration.COMPANY]
            elif unquote(path) == "/" + self.intel + "/fields/接着看":
                del self.schema[self.intel]["接着看"]
            else:
                del self.saved[path]
            self.mutations.append((method,path,body))
            return {}
        return super()._call(method,path,body)


def test_rehearsal_preserves_content_and_is_repeatable():
    api = Workspace()
    original = deepcopy(api.data)
    assert migration.launch(api) == 0
    for table in (api.intel, layout.NAMES["选题库"], "私人项目"):
        assert original[table] == api.data[table]
    assert migration.COMPANY not in api.tables()
    assert "接着看" not in api.schema[api.intel]
    assert all(50 <= len(s["信源简介"]) <= 70 for s in api.read(layout.NAMES["信源库"]))
    rows = api.read(layout.NAMES["知识库"])
    assert sum(r.get("启用") is True for r in rows) == 4
    assert rows[1]["标题"] == "不要动" and not rows[0]["启用"]
    assert len([m for m in api.mutations if m[0]=="DELETE" and "/views/" in m[1]]) == 9
    api.writes.clear()
    api.mutations.clear()
    assert migration.launch(api) == 0
    assert not api.writes and not api.mutations


@pytest.mark.parametrize("changed",["company","flag"])
def test_stops_before_writes_if_data_changed(changed):
    api = Workspace()
    if changed == "company":
        api.data[migration.COMPANY]["1"] = {"公司":"新增"}
    else:
        api.data[api.intel]["1"]["接着看"] = True
    with pytest.raises(ValueError):
        migration.launch(api)
    assert not api.mutations and not api.writes


def test_unrelated_view_difference_is_reported_but_not_modified(capsys):
    api = Workspace()
    path = next(p for p, v in api.saved.items() if v['view_name'] == '24小时回填')
    api.saved[path]['property']['hidden_fields'] = ['custom']
    original = deepcopy(api.saved[path])
    assert migration.launch(api) == 0
    assert api.saved[path] == original
    assert '其他视图差异数量 1' in capsys.readouterr().out


def test_private_marker_change_is_detected():
    api = Workspace()
    original_write = api.write

    def changed_write(table, rows):
        original_write(table, rows)
        if table == layout.NAMES['信源库']:
            api.data[api.intel]['1']['晚上聊'] = False

    api.write = changed_write
    with pytest.raises(ValueError, match='业务记录发生变化'):
        migration.launch(api)
