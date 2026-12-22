from copy import deepcopy

import pytest

from hm import learning, reading, views
from hm.store import Store
from tests.test_rollout import RolloutAPI


def test_handoff_preflight_idempotency_conflicts_and_fields(tmp_path):
    db = Store(path=tmp_path / 'store.json')
    db.put('情报库', 'i', 标题='公开材料', 我的想法='本人反馈', 晚上聊=True)
    db.save()
    preview = learning.handoff(db, 'i', '经授权的背景与来源')
    assert preview['状态'] == '待授权' and not db.changes
    with pytest.raises(ValueError, match='旧值'):
        learning.handoff(db, 'i', '经授权的背景与来源', apply=True, expected='old')
    result = learning.handoff(db, 'i', '经授权的背景与来源', apply=True, expected=preview['旧值指纹'])
    assert result['状态'] == '回读通过'
    row = db.require('情报库', 'i')
    assert row['我的想法'] == '本人反馈' and row['晚上聊'] is True
    assert learning.handoff(db, 'i', '经授权的背景与来源', apply=True, expected=result['旧值指纹'])['状态'] == '无需重写'
    assert not db.changes
    with pytest.raises(ValueError, match='旧值'):
        learning.handoff(db, 'i', '不同内容', apply=True, expected=preview['旧值指纹'])


def test_handoff_rejects_private_and_unstable():
    db = Store()
    db.put('情报库', 'i', 标题='公开', 备注='保密：内部')
    db.save()
    with pytest.raises(ValueError, match='保密'):
        learning.handoff(db, 'i', '摘要')
    db.get('情报库', 'i')['_blank'] = True
    with pytest.raises(ValueError, match='稳定'):
        learning.handoff(db, 'i', '摘要')


def test_learning_view_is_opt_in_and_custom_view_preserved():
    api = RolloutAPI()
    assert views.learning_view(api)['状态'] == '缺失，待授权创建'
    assert not api.mutations
    assert views.learning_view(api, apply=True)['状态'] == '回读通过'
    path = next(p for p, v in api.saved.items() if v['view_name'] == '接着看')
    api.saved[path]['property']['hidden_fields'].append('custom')
    old = deepcopy(api.saved[path])
    api.mutations.clear()
    assert views.learning_view(api, apply=True)['状态'] == '设置有差异，保留'
    assert api.saved[path] == old and not api.mutations


def test_explicit_discussion_order_and_legacy_notes():
    db = Store()
    db.put('情报库', 'a', 标题='A', 晚上聊=True, 采集时间='2026-01-02')
    db.put('情报库', 'b', 标题='B', 晚上聊=True, 我的想法='问题', 采集时间='2026-01-01')
    db.put('情报库', 'c', 标题='C', 我的想法='旧笔记')
    db.put('情报库', 'd', 标题='D', 晚上聊=True, 筛选反馈='不相关')
    assert [x['情报编号'] for x in reading.evening(db)] == ['b', 'a']
    assert [x['情报编号'] for x in reading.prior_notes(db)] == ['c']


def test_evening_view_migrates_only_unchanged_legacy_filter():
    api = RolloutAPI()
    views.rollout(api, apply=True)
    path = next(p for p, v in api.saved.items() if v['view_name'] == '晚上聊')
    fields = api._fields('/01 情报中心')
    desired = deepcopy(api.saved[path]['property'])
    api.saved[path]['property'] = views._legacy_evening(fields, desired)
    api.mutations.clear()
    assert views.rollout(api)['conflicts'] == 1 and not api.mutations
    assert views.rollout(api, apply=True)['updated'] == 1
    info = api.saved[path]['property']['filter_info']
    assert info['conjunction'] == 'and'
    assert [(x['field_id'], x['operator']) for x in info['conditions']] == [('晚上聊', 'is'), ('筛选反馈', 'isNot')]
    api.saved[path]['property'] = views._legacy_evening(fields, desired)
    api.saved[path]['property']['hidden_fields'].append('custom')
    old = deepcopy(api.saved[path])
    api.mutations.clear()
    assert views.rollout(api, apply=True)['conflicts'] == 1
    assert api.saved[path] == old and not api.mutations


def test_setup_and_rollout_evening_properties_match():
    api = RolloutAPI()
    fields = api._fields('/01 情报中心')
    setup_spec = views._active_specs()['情报库']['晚上聊']
    rollout_spec = views._compact_specs()['情报库']['晚上聊']
    assert views._evening_properties(fields, views._properties(fields, *setup_spec)) == views._evening_properties(fields, views._properties(fields, *rollout_spec))


def test_timeout_checks_remote_without_retry():
    class Remote:
        def __init__(self):
            self.row = {'编号': 'i', '_rid': 'r', '标题': '公开'}
            self.writes = 0
        def read(self, name):
            return [dict(self.row)]
        def write(self, name, rows):
            self.writes += 1
            self.row.update(rows[0])
            raise TimeoutError()
    remote = Remote()
    db = Store(remote=remote)
    token = learning.handoff(db, 'i', '获准摘要')['旧值指纹']
    assert learning.handoff(db, 'i', '获准摘要', apply=True, expected=token)['状态'] == '回读通过'
    assert remote.writes == 1


def test_local_changes_after_preview_are_detected(tmp_path):
    path = tmp_path / 'db.json'
    db = Store(path=path)
    db.put('情报库', 'i', 标题='公开')
    db.save()
    token = learning.handoff(db, 'i', '获准摘要')['旧值指纹']
    other = Store(path=path)
    other.put('情报库', 'i', 学习内容='另一份材料')
    other.save()
    with pytest.raises(ValueError, match='旧值'):
        learning.handoff(db, 'i', '获准摘要', apply=True, expected=token)
    assert Store(path=path).require('情报库', 'i')['学习内容'] == '另一份材料'


def test_evening_only_does_not_touch_other_views():
    api = RolloutAPI()
    assert views.rollout(api, evening_only=True)["missing"] == 1 and not api.mutations
    result = views.rollout(api, apply=True, evening_only=True)
    assert result["各视图"] == {"晚上聊": "回读通过"}
    assert len(api.saved) == 1
    assert learning.learning_fields(api) == {"状态": "回读通过", "缺少": []}


def test_feedback_is_scoped_and_private_notes_are_excluded():
    db = Store()
    db.put("情报库", "i", 我的想法="核对单位", 学习内容="不输出摘要")
    db.put("情报库", "j", 我的想法="保密")
    db.save()
    assert learning.feedback(db, "i") == {"情报编号": "i", "我的想法": "核对单位"}
    with pytest.raises(ValueError, match="保密"):
        learning.feedback(db, "j")
