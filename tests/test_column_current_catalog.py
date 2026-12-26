from pathlib import Path

import pytest
from hm import columns


def test_current_catalog_and_accounts():
    expected = {('黄毛小剧场', '小红书', 'xhs'), ('AI初创图鉴', '公众号', 'wx'),
                ('AI选型指导', '公众号', 'mirror'), ('Benchmark前沿', '公众号', 'mirror'),
                ('Benchmark前沿', '小红书', 'xhs')}
    actual = set()
    for row in columns.active_versions(None):
        account = 'xhs' if row['平台'] == '小红书' else ('wx' if row['品牌'] == 'AI Startups' else 'mirror')
        snapshot = columns.load_desktop(None, row['栏目'], row['平台'], account)
        assert columns.resolve_snapshot(snapshot, row['品牌'], row['栏目'], row['平台']) == snapshot
        actual.add((row['栏目'], row['平台'], account))
    assert actual == expected
    with pytest.raises(ValueError):
        columns.load_desktop(None, 'AI选型指导', '公众号', 'wx')


def test_old_mirror_snapshot_survives_archive_move():
    old = next(c for c in columns._catalog() if c.slug == 'one-review')
    snapshot = columns._desktop_entry(old, '小红书', 'mirror')
    snapshot['规范路径'] = 'columns/active/one-review/column.md'
    assert columns.resolve_snapshot(snapshot, old.brand, old.name, '小红书') == snapshot


def test_standalone_skill_files():
    root = Path(__file__).resolve().parents[1]
    for col in (root / 'columns/active').glob('*/column.md'):
        entry = next(e for e in columns._catalog() if e.path == col)
        skill = root / '.agents/skills' / f'write-{entry.slug}'
        assert (skill / 'SKILL.md').is_file()
        assert (skill / 'references' / f'{entry.name}.md').is_file()
        assert (skill / 'references/example.md').is_file()
