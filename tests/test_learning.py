from copy import deepcopy

import pytest

from hm import learning, reading, views
from hm.store import Store
from tests.test_rollout import RolloutAPI


def test_explicit_discussion_order_and_legacy_notes():
    db = Store()
    db.put('情报库', 'a', 标题='A', 晚上聊=True, 采集时间='2026-01-02')
    db.put('情报库', 'b', 标题='B', 晚上聊=True, 我的想法='问题', 采集时间='2026-01-01')
    db.put('情报库', 'c', 标题='C', 我的想法='旧笔记')
    db.put('情报库', 'd', 标题='D', 晚上聊=True, 筛选反馈='不相关')
    assert [x['情报编号'] for x in reading.evening(db)] == ['b', 'a']
    assert [x['情报编号'] for x in reading.prior_notes(db)] == ['c']


def test_feedback_is_scoped_and_private_notes_are_excluded():
    db = Store()
    db.put("情报库", "i", 我的想法="核对单位", 学习内容="不输出摘要")
    db.put("情报库", "j", 我的想法="保密")
    db.save()
    assert learning.feedback(db, "i") == {"情报编号": "i", "我的想法": "核对单位"}
    with pytest.raises(ValueError, match="保密"):
        learning.feedback(db, "j")
