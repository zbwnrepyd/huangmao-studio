import shutil

import pytest

from hm import columns
from hm.store import Store, uid


def test_builtin_columns_and_scoped_guidance():
    db = Store()
    columns.seed(db)
    assert set(columns.active(db, '小红书')) == {'黄毛小剧场', 'Benchmark前沿'}
    assert set(columns.active(db, '公众号')) == {'AI选型指导', 'AI初创图鉴', 'Benchmark前沿'}
    guidance = columns.load(db, '黄毛小剧场', '小红书', 'xhs')
    assert guidance['版本'] == '1'
    assert '黄毛 Benchmark' in guidance['规范']
    assert '人物' in guidance['规范']
    assert 'AI Startups' not in guidance['规范']
    with pytest.raises(ValueError, match='未启用'):
        columns.load(db, '黄毛实测', '小红书', 'xhs')
    with pytest.raises(ValueError, match='不匹配'):
        columns.load(db, '黄毛小剧场', '小红书', 'wx')


def test_directory_versions_and_preserve_switches(tmp_path, monkeypatch):
    original = columns.ROOT
    for name in ('columns', 'profiles'):
        shutil.copytree(original / name, tmp_path / name)
    monkeypatch.setattr(columns, 'ROOT', tmp_path)
    db = Store()
    old_key = uid('COL', 'huangmao-theater', '1')
    db.put('知识库', old_key, 分类='栏目', 标题='黄毛小剧场', 版本='1', 关联编号='huangmao-theater', 启用=False)
    db.save()
    first = columns.load_desktop(db, '黄毛小剧场', '小红书', 'xhs')
    active = tmp_path / 'columns/active/huangmao-theater/column.md'
    archive = tmp_path / 'columns/archive/huangmao-theater-v1.md'
    active.rename(archive)
    with pytest.raises(ValueError, match='未启用'):
        columns.load_desktop(db, '黄毛小剧场', '小红书', 'xhs')
    active.write_text(archive.read_text().replace('version: 1', 'version: 2').replace('人物', '第二版人物'), encoding='utf8')
    second = columns.load_desktop(db, '黄毛小剧场', '小红书', 'xhs')
    assert second['版本'] == '2' and second['规范哈希'] != first['规范哈希']
    assert db.require('知识库', old_key)['启用'] is False
    assert not db.changes
    another = tmp_path / 'columns/active/duplicate'
    another.mkdir()
    (another / 'column.md').write_text(archive.read_text().replace('version: 1', 'version: 3'), encoding='utf8')
    with pytest.raises(ValueError, match='多个活动版本'):
        columns.active(db, '小红书')


def test_brand_first_and_migration_diff():
    db = Store()
    key = uid('COL', 'huangmao-theater', '1')
    db.put('知识库', key, 分类='栏目', 标题='黄毛小剧场', 版本='1', 关联编号='huangmao-theater', 启用=False)
    db.put('知识库', 'custom', 分类='栏目', 标题='自定义', 启用=True)
    db.save()
    before = list(db.rows('知识库'))
    item = columns.load(db, 'AI选型指导', '公众号', 'mirror', brand='黄毛 Benchmark')
    assert '黄毛 Benchmark' in item['规范'] and 'AI Startups' not in item['规范']
    with pytest.raises(ValueError, match='品牌'):
        columns.load(db, 'AI选型指导', '公众号', 'mirror', brand='AI Startups')
    diff = {r['编号']: r for r in columns.migration_diff(db)}
    assert diff[key]['旧开关'] is False and diff[key]['本地启用'] is True
    assert diff['custom']['旧开关'] is True and diff['custom']['本地启用'] is False
    columns.seed_pilot(db)
    assert db.rows('知识库') == before and not db.changes
