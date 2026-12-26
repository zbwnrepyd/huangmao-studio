import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hm import columns
from hm.store import Store


class DesktopColumns(unittest.TestCase):
    def setUp(self):
        self.db = Store()

    def test_directory_controls_and_modes(self):
        self.db.put('知识库', 'old', 分类='栏目', 标题='黄毛小剧场', 启用=False)
        self.assertEqual(columns.load_desktop(self.db, '黄毛小剧场', '小红书', 'xhs')['协作方式'], '解释型')
        self.assertEqual(columns.load_desktop(self.db, 'AI选型指导', '公众号', 'mirror')['协作方式'], '判断型')
        self.assertIn('AI初创图鉴', columns.active(self.db, '公众号'))
        self.assertNotIn('评测拆解', columns.active(self.db, '公众号'))
        self.assertFalse(any(e['旧开关'] for e in columns.migration_diff(self.db)))
        self.assertEqual(len(self.db.changes['知识库']), 1)

    def test_historical_snapshot_and_tampering(self):
        entry = next(e for e in columns._catalog() if e.slug == '13-benchmark-explained' and e.version == '2')
        snap = columns._desktop_entry(entry, '公众号', 'wx', legacy=True)
        snap['规范路径'] = 'columns/13-benchmark-explained-v2.md'
        # 原仓库文件生成的 V1.4 快照哈希，防止迁移时悄悄改写旧规则。
        self.assertEqual(snap['规范哈希'], '0a51e20b4e94fffc4d10287c002252788b786ae2cb3d5a0cf406dece688638e6')
        self.assertEqual(columns.resolve_snapshot(snap, entry.brand, entry.name, '公众号'), snap)
        bad = dict(snap, 规范='伪造', 规范哈希=hashlib.sha256('伪造'.encode()).hexdigest())
        with self.assertRaises(ValueError):
            columns.resolve_snapshot(bad, entry.brand, entry.name, '公众号')

    def test_historical_non_snapshot_rules(self):
        rules = columns.legacy_rules('评测拆解', '公众号', 'wx', '黄毛 Benchmark', '1')
        entry = next(e for e in columns._catalog() if e.slug == '13-benchmark-explained' and e.version == '1')
        old = [columns.ROOT / 'profiles/legacy/platforms/common.md', columns.ROOT / 'profiles/legacy/platforms/wx.md',
               columns.ROOT / 'profiles/legacy/accounts/xhs.md']
        with entry.path.open(encoding='utf8') as stream:
            columns._header(stream, entry.path)
            body = stream.read().strip()
        self.assertEqual(rules['规范'], '\n\n'.join([*(p.read_text(encoding='utf8').strip() for p in old), body]))

    def test_active_snapshot_resolves_after_archive(self):
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('columns', 'profiles'):
                shutil.copytree(columns.ROOT / name, root / name)
            with patch.object(columns, 'ROOT', root):
                snap = columns.load_desktop(self.db, '黄毛小剧场', '小红书', 'xhs')
                (root / 'columns/active/huangmao-theater/column.md').rename(root / 'columns/archive/huangmao-theater.md')
                self.assertEqual(columns.resolve_snapshot(snap, '黄毛 Benchmark', '黄毛小剧场', '小红书'), snap)
                self.assertNotIn('黄毛小剧场', columns.active(self.db, '小红书'))

    def test_no_remote_column_reads(self):
        class Remote:
            def read(self, name):
                raise AssertionError(name)
        db = Store(remote=Remote())
        self.assertTrue(columns.by_brand(db))
        self.assertTrue(columns.load_desktop(db, '黄毛小剧场', '小红书', 'xhs'))

    def test_move_controls_availability(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(columns, 'ROOT', root):
                active = root / 'columns/active/item'
                active.mkdir(parents=True)
                text = '---\nid: sample\nname: 测试\nbrand: 黄毛 Benchmark\nplatform: 小红书\nversion: 1\n---\n正文'
                (active / 'column.md').write_text(text, encoding='utf8')
                self.assertEqual(columns.active(self.db, '小红书'), ['测试'])
                archive = root / 'columns/archive'
                archive.mkdir()
                (active / 'column.md').rename(archive / 'sample.md')
                self.assertEqual(columns.active(self.db, '小红书'), [])


if __name__ == '__main__':
    unittest.main()
