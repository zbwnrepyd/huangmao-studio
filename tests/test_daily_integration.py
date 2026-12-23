"""本地预览到飞书物理布局的贯通测试，不连接网络。"""
import copy
import json

from hm import columns, layout, register, session
from hm.store import Store, uid


class FakeAPI:
    def __init__(self):
        self.tables = {
            '01 情报中心': [{'编号': 'I-1', '采集方式': '自动', '我的想法': 'private-note', '_rid': 'intel'}],
            '02 创作中心': [{'编号': 'T-1', '记录类型': '选题', '情报编号': 'I-1',
                         '状态': '已选', '当前稿件': 'old', '_rid': 'topic'}],
            '90 设置 · 栏目': [],
        }
        self.writes = []

    def read(self, table):
        return copy.deepcopy(self.tables.get(table, []))

    def write(self, table, rows):
        self.writes.append((table, copy.deepcopy(rows)))
        for row in rows:
            self.tables.setdefault(table, []).append({**row, '_rid': f'r{len(self.writes)}'})


def test_two_previews_register_in_creation_center_without_private_content(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    api = FakeAPI()
    db = Store(remote=layout.Remote(api))
    columns.seed_pilot(db)
    db.save()
    plan = {'情报编号': 'I-1', '作者原问': 'private-note', '已确认': 'ok',
            '建议': 'ok', '待定': 'ok', '依据': 'ok', '下一步': 'ok'}
    short = session.change('save', plan)
    session.change('preview', {'页面': [{'title': 'secret-title', 'body': 'secret-body'}],
                               '配文': 'secret-caption'}, short['本地编号'], 1)
    long = session.change('save', {**plan, '形式': '公众号长文'})
    session.change('preview', {'标题': 'secret-title', '章节': [{'title': 'A', 'body': 'secret-body'}]},
                   long['本地编号'], 1)
    # 模拟可核对的旧稿：保留创建时旧版规范的版本和指纹。
    for item, platform, account in ((short, '小红书', 'xhs'), (long, '公众号', 'wx')):
        state = session.resume(item['本地编号'])
        old = columns.legacy_rules('评测拆解', platform, account, '黄毛 Benchmark', '1')
        state.update({'栏目': '评测拆解', '栏目版本': old['版本'], '栏目指纹': uid('C', old['规范'])})
        session._write(session._folder(item['本地编号']), state)
    first = register.draft(db, short['本地编号'], 2, 'T-1')
    second = register.draft(db, long['本地编号'], 2, 'T-1')
    assert first['作品编号'] != second['作品编号']
    count = len(api.writes)
    assert register.draft(db, short['本地编号'], 2, 'T-1') == first
    assert register.draft(db, long['本地编号'], 2, 'T-1') == second
    assert len(api.writes) == count
    writes = [rows for table, rows in api.writes if table == '02 创作中心']
    assert len(writes) == 2 and all(row[0]['记录类型'] == '稿件' for row in writes)
    assert {row[0]['平台'] for row in writes} == {'小红书', '公众号'}
    serialized = json.dumps(api.writes, ensure_ascii=False)
    assert all(s not in serialized for s in ('private-note', 'secret-title', 'secret-body', 'secret-caption', 'STATE.md'))
    assert api.tables['01 情报中心'][0]['我的想法'] == 'private-note'
    assert api.tables['02 创作中心'][0]['当前稿件'] == 'old'
