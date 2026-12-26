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


def test_daily_specs_filters_and_deprecated_views():
    from hm import columns, layout
    specs = views.daily_specs()
    assert {'今日读报', '今晚聊', '全部情报'} == set(specs['情报库'])
    assert not {'写作看板', '栏目看板', '存稿库', '稿件历史', '继续创作'} & set(specs['选题库'])
    assert '公司生死簿' not in specs
    for table, name in [('情报库', '今晚聊'), ('知识库', '栏目管理')]:
        fields = {k: {'field_id': k, 'type': v} for k, v in layout.FIELDS[table].items()}
        assert len(views.desired_properties(table, name, fields, specs[table][name])['filter_info']['conditions']) == 2
    assert specs['选题库']['选题会'][:3] == ('状态', 1, '选题会')
    assert specs['选题库']['今日待处理'][:3] == ('状态', 1, '待处理')
    assert specs['选题素材']['选题素材'][0] is None
    for column in columns._catalog():
        if column.default:
            fields = {k: {'field_id': k, 'type': v} for k, v in layout.FIELDS['作品库'].items()}
            filters = views.desired_properties('作品库', column.name, fields, specs['作品库'][column.name])['filter_info']['conditions']
            assert [(x['field_id'], x['operator']) for x in filters] == [('栏目', 'is'), ('状态', 'is')]
            assert [__import__('json').loads(x['value'])[0] for x in filters] == [column.name, '已定稿']


def test_deprecated_learning_does_not_create():
    from hm import learning, activate_v14
    api = FakeFeishu()
    assert learning.learning_fields(api, apply=True)['状态'] == '已停用'
    assert activate_v14.launch(api) == 1
    assert not api.mutations
