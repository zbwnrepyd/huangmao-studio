import copy
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from hm import register
from hm.store import Store, uid


@pytest.fixture
def context(tmp_path, monkeypatch):
    key = 'L-' + 'a' * 20
    folder = tmp_path / key
    folder.mkdir()
    state = {'阶段': '预览', '版本': 3, '预览版本': 2, '品牌': '黄毛 Benchmark',
             '栏目': '评测拆解', '形式': '小红书图文', '情报编号': 'I-1',
             '页面': [{'title': 'PRIVATE', 'body': 'PRIVATE'}], '配文': 'PRIVATE',
             '作者原问': 'PRIVATE', '栏目版本': '1', '栏目指纹': uid('C', '规范')}
    monkeypatch.setattr(register.session, '_folder', lambda _: folder)
    monkeypatch.setattr(register.session, 'resume', lambda _: copy.deepcopy(state))
    load = Mock(return_value={'版本': '1', '规范': '规范'})
    monkeypatch.setattr(register.columns, 'load', load)
    db = Store()
    db.put('选题库', 'T-1', 情报编号='I-1', 状态='已选', 当前稿件='existing', 云稿链接='keep')
    db.changes.clear()
    return key, state, db, load


def test_index_is_private_safe_independent_and_idempotent(context):
    key, state, db, load = context
    result = register.draft(db, key, 3, 'T-1')
    w = db.require('作品库', result['作品编号'])
    assert w['状态'] == '本地预览' and 'v2' in w['标题']
    assert 'PRIVATE' not in json.dumps(w, ensure_ascii=False)
    assert db.require('选题库', 'T-1')['当前稿件'] == 'existing'
    assert db.require('选题库', 'T-1')['云稿链接'] == 'keep'
    load.assert_called_with(db, '评测拆解', '小红书', 'xhs', brand='黄毛 Benchmark')
    db.changes.clear()
    assert register.draft(db, key, 3, 'T-1') == result
    assert not db.changes
    w['状态'] = '已核实'
    with pytest.raises(ValueError, match='不一致'):
        register.draft(db, key, 3, 'T-1')
    assert w['状态'] == '已核实'


def test_stale_wrong_source_and_bad_format_do_not_write(context):
    key, state, db, _ = context
    with pytest.raises(ValueError, match='版本'):
        register.draft(db, key, 2, 'T-1')
    state['情报编号'] = 'I-2'
    with pytest.raises(ValueError, match='来源'):
        register.draft(db, key, 3, 'T-1')
    state['情报编号'] = 'I-1'
    state['形式'] = '未知'
    with pytest.raises(ValueError, match='形式'):
        register.draft(db, key, 3, 'T-1')
    assert not db.changes


def test_brand_and_platform_produce_distinct_indexes(context):
    key, state, db, load = context
    first = register.draft(db, key, 3, 'T-1')['作品编号']
    state.update({'品牌': 'AI Startups', '形式': '公众号长文', '标题': 'PRIVATE', '章节': ['PRIVATE']})
    second = register.draft(db, key, 3, 'T-1')['作品编号']
    assert first != second
    assert db.require('作品库', second)['平台'] == '公众号'
    assert 'PRIVATE' not in json.dumps(db.require('作品库', second), ensure_ascii=False)
    load.assert_called_with(db, '评测拆解', '公众号', 'wx', brand='AI Startups')


def test_confirmation_required_before_credentials(monkeypatch):
    with pytest.raises(SystemExit):
        register.main(['draft', 'L-x', '--version', '1', '--topic', 'T-x'])
    with pytest.raises(SystemExit):
        register.main(['discussed', 'I-x'])


def test_topic_validates_payload(context, monkeypatch):
    _, _, db, _ = context
    fn = Mock(return_value='T-1')
    monkeypatch.setattr(register.work, 'confirm_topic', fn)
    assert register.topic(db, 'I-1', {'问题': '为什么？'}, 'T-1') == {'选题编号': 'T-1'}
    fn.assert_called_once_with(db, 'I-1', '为什么？', 'T-1')
    with pytest.raises(ValueError):
        register.topic(db, 'I-1', {'问题': '为什么？', '备注': 'PRIVATE'})


def test_local_topic_binding_respected(context):
    key, state, db, _ = context
    state["选题编号"] = "T-2"
    with pytest.raises(ValueError, match="已关联其他选题"):
        register.draft(db, key, 3, 'T-1')
    assert not db.changes
