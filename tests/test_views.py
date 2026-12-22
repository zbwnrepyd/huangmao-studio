from copy import deepcopy

from hm import views
from hm.feishu import FeishuError


class FakeFeishu:
    def __init__(self):
        self.saved = {}
        self.mutations = []
        self.fail_patch = False
        self.ignore_patch = False

    def _table_path(self, table):
        return "/" + table

    def _fields(self, path):
        return {
            "编号": {"field_id": "primary", "type": 1, "is_primary": True},
            "情报分类": {"field_id": "ctype", "type": 1},
            "晚上聊": {"field_id": "star", "type": 7},
            "筛选反馈": {"field_id": "feedback", "type": 1},
            "笔记待聊": {"field_id": "note", "type": 7},
            "阅读中": {"field_id": "reading", "type": 7},
            "状态": {"field_id": "status", "type": 1},
            "可发存稿": {"field_id": "stock", "type": 7},
            "分类": {"field_id": "category", "type": 1},
            "H": {"field_id": "scoreH", "type": 2},
            "栏目": {"field_id": "series", "type": 1},
            "关联编号": {"field_id": "linked", "type": 1},
            "自定义列": {"field_id": "custom", "type": 1},
        }

    def _pages(self, path):
        for key, view in self.saved.items():
            if key.rsplit("/", 1)[0] == path:
                yield {"view_id": view["view_id"], "view_name": view["view_name"]}

    def _call(self, method, path, body=None):
        if method == "GET":
            return {"view": deepcopy(self.saved[path])}
        self.mutations.append((method, path, deepcopy(body)))
        if method == "POST":
            assert set(body) == {"view_name", "view_type"}
            view = {**body, "view_id": str(len(self.saved) + 1)}
            self.saved[path + "/" + view["view_id"]] = view
            return {"view": deepcopy(view)}
        assert method == "PATCH"
        if self.fail_patch and path == "/选题库/views/1":
            raise FeishuError(
                "飞书接口 PATCH secret-view HTTP 400（业务码 1254018，日志 ID secret-log）"
            )
        if self.ignore_patch and path == "/选题库/views/1":
            return {}
        prop = deepcopy(body["property"])
        for condition in prop.get("filter_info", {}).get("conditions", []):
            condition["condition_id"] = "server-generated"
        self.saved[path]["property"] = prop
        return {}


def test_setup_creates_and_verifies_seven_views_then_is_read_only():
    api = FakeFeishu()
    report = views.setup(api)
    assert (report["created"], report["verified"], report["failed"]) == (7, 7, 0)
    properties = {view["view_name"]: view["property"] for view in api.saved.values()}
    assert (
        properties["今日待处理"]["filter_info"]["conditions"][0]["value"]
        == '["待处理"]'
    )
    assert properties["存稿库"]["filter_info"]["conditions"][0]["value"] == "[true]"
    assert properties["栏目管理"]["filter_info"]["conditions"][0]["value"] == '["栏目"]'
    assert set(properties["栏目看板"]["hidden_fields"]) == {"scoreH", "stock"}
    assert {view["view_type"] for view in api.saved.values()} == {"grid"}

    api.mutations.clear()
    report = views.setup(api)
    assert (report["created"], report["verified"], report["conflicts"]) == (0, 7, 0)
    assert api.mutations == []


def test_same_name_user_views_are_preserved():
    api = FakeFeishu()
    api.saved["/选题库/views/user"] = {
        "view_id": "user",
        "view_name": "今日待处理",
        "view_type": "kanban",
    }
    original = deepcopy(api.saved["/选题库/views/user"])
    report = views.setup(api)
    assert (report["created"], report["verified"], report["conflicts"]) == (6, 6, 1)
    assert api.saved["/选题库/views/user"] == original
    assert all(path != "/选题库/views/user" for _, path, _ in api.mutations)


def test_failed_patch_is_sanitized_and_later_views_are_verified():
    api = FakeFeishu()
    api.fail_patch = True
    report = views.setup(api)
    assert (report["created"], report["verified"], report["failed"]) == (7, 6, 1)
    assert "业务码 1254018" in str(report)
    assert "secret-" not in str(report)

    api.mutations.clear()
    report = views.setup(api)
    assert report["conflicts"] == 1
    assert api.mutations == []


def test_successful_patch_without_persisted_settings_is_reported():
    api = FakeFeishu()
    api.ignore_patch = True
    report = views.setup(api)
    assert (report["created"], report["verified"], report["failed"]) == (7, 6, 1)
    assert "新视图回读设置有差异" in str(report)


def test_missing_filter_field_skips_creation():
    api = FakeFeishu()
    fields = api._fields("")
    del fields["可发存稿"]
    api._fields = lambda path: fields
    report = views.setup(api)
    assert (report["created"], report["verified"], report["failed"]) == (6, 6, 1)
    assert "缺少筛选字段「可发存稿」" in str(report)


def test_migrate_only_unchanged_legacy_views(monkeypatch):
    api = FakeFeishu()
    views.setup(api)
    custom = api.saved["/选题库/views/2"]["property"]
    custom["hidden_fields"].append("custom")
    old = api._fields
    monkeypatch.setattr(
        api, "_fields", lambda p: {**old(p), "总分": {"field_id": "total", "type": 2}}
    )
    result = views.setup(api)
    assert result["verified"] == 6 and result["conflicts"] == 1
    assert "total" in api.saved["/选题库/views/1"]["property"]["hidden_fields"]
    assert "total" not in api.saved["/选题库/views/2"]["property"]["hidden_fields"]
