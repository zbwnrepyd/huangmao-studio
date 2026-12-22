import copy
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hm import columns, register
from hm.store import Store, uid


class DesktopColumns(unittest.TestCase):
    def setUp(self):
        self.db = Store()
        columns.seed(self.db)
        self.snapshot = columns.load_desktop(self.db, "Benchmark词典", "小红书", "xhs", brand="黄毛 Benchmark")

    def switch(self, slug, version):
        for entry in columns._catalog():
            if entry.slug == slug:
                self.db.put("知识库", entry.key, 启用=entry.version == version)

    def test_opt_in_switch_and_offline_resolution(self):
        self.assertEqual(self.snapshot['版本'], '1')
        self.assertEqual(self.snapshot['协作方式'], '')
        self.switch('04-benchmark-glossary', '2')
        new = columns.load_desktop(self.db, 'Benchmark词典', '小红书', 'xhs', brand='黄毛 Benchmark')
        self.assertEqual(new['协作方式'], '解释型')
        self.assertEqual(columns.resolve_snapshot(self.snapshot, '黄毛 Benchmark', 'Benchmark词典', '小红书'), self.snapshot)
        self.assertEqual(columns.validate_snapshot(self.snapshot, '黄毛 Benchmark', 'Benchmark词典', '小红书'), self.snapshot)
        self.switch('01-weekly-rankings', '2')
        self.switch('13-benchmark-explained', '2')
        self.assertEqual(columns.load_desktop(self.db, '跑分周榜', '小红书', 'xhs')['协作方式'], '数据型')
        self.assertEqual(columns.load_desktop(self.db, '评测拆解', '公众号', 'wx')['协作方式'], '判断型')

    def test_tampering(self):
        for key, value in [('规范', '伪造'), ('品牌', 'AI Startups'), ('栏目编号', '../bad'), ('规范路径', 'columns/../bad'), ('协作方式', '判断型')]:
            altered = dict(self.snapshot, **{key: value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                columns.validate_snapshot(altered, '黄毛 Benchmark', 'Benchmark词典', '小红书')
        altered = dict(self.snapshot, 规范='伪造')
        altered['规范哈希'] = hashlib.sha256('伪造'.encode()).hexdigest()
        with self.assertRaises(ValueError):
            columns.resolve_snapshot(altered, '黄毛 Benchmark', 'Benchmark词典', '小红书')

    def test_registration_switch_retry_and_legacy(self):
        state = {'阶段': '预览', '版本': 1, '预览版本': 1, '品牌': '黄毛 Benchmark',
                 '栏目': 'Benchmark词典', '形式': '小红书图文', '情报编号': 'I-1',
                 '页面': [{'title': '标题'}], '配文': '正文', '规则快照': self.snapshot}
        self.db.put('选题库', 'T-1', 情报编号='I-1', 状态='已选')
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(register.session, '_folder', return_value=Path(temp)), \
                 patch.object(register.session, 'resume', side_effect=lambda _: copy.deepcopy(state)), \
                 patch.object(register.session, 'require_current_preview'):
                first = register.draft(self.db, 'L-one', 1, 'T-1')
                self.switch('04-benchmark-glossary', '2')
                self.assertEqual(register.draft(self.db, 'L-one', 1, 'T-1'), first)
                with self.assertRaisesRegex(ValueError, '不一致'):
                    register.draft(self.db, 'L-two', 1, 'T-1')
                del state['规则快照']
                with self.assertRaisesRegex(ValueError, '旧稿'):
                    register.draft(self.db, 'L-three', 1, 'T-1')
                self.switch('04-benchmark-glossary', '1')
                legacy = columns.load(self.db, 'Benchmark词典', '小红书', 'xhs', brand='黄毛 Benchmark')
                state.update({'栏目版本': legacy['版本'], '栏目指纹': uid('C', legacy['规范'])})
                self.assertEqual(register.draft(self.db, 'L-three', 1, 'T-1')['状态'], '本地预览')


if __name__ == '__main__':
    unittest.main()
