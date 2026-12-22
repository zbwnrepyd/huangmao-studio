"""V1.4 local state stays versioned and offline on resume."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hm import session


class SessionV14(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = patch.object(session, "ROOT", Path(self.tmp.name) / "runtime" / "work")
        self.root.start()
        self.addCleanup(self.root.stop)
        self.addCleanup(self.tmp.cleanup)
        self.start = {"情报编号": "i-14", "作者原问": "怎么解释？", "品牌": "黄毛 Benchmark",
                      "栏目": "词典", "形式": "小红书图文", "规则快照": {"fake": "snapshot"}}
        self.fields = patch("hm.columns._SNAPSHOT_FIELDS", {"fake"})
        self.fields.start()
        self.addCleanup(self.fields.stop)
        self.active = patch("hm.register.main", return_value={"fake": "snapshot"})
        self.active.start()
        self.addCleanup(self.active.stop)
        self.valid = patch("hm.columns.validate_snapshot", side_effect=lambda snap, *args: snap)
        self.resolve = patch("hm.columns.resolve_snapshot", side_effect=lambda snap, *args: snap)
        self.valid.start()
        self.resolve.start()
        self.addCleanup(self.valid.stop)
        self.addCleanup(self.resolve.stop)

    def test_snapshot_context_and_existing_start(self):
        saved = session.change("start", self.start)
        key = saved["本地编号"]
        recap = {"选题缘由": "背景", "上次决定": "保留例子", "本次变化": "", "回来先看": "算例"}
        flags = [{"位置": "配文", "原因": "数字待核", "影响范围": "说明", "阻止交付": True}]
        session.change("context", {"本篇要求": "短文", "恢复说明": recap, "复核提示": flags}, key, 1)
        session.change("context", {"本篇要求": "中篇"}, key, 2)
        state = session.resume(key)
        self.assertEqual(state["规则快照"], self.start["规则快照"])
        self.assertEqual(state["本篇要求历史"], [{"版本": 2, "内容": "短文"}])
        self.assertEqual(state["恢复说明"], recap)
        with self.assertRaises(ValueError):
            session.change("start", self.start)
        with self.assertRaises(ValueError):
            session.change("context", {"复核提示": [{"位置": "配文"}]}, key, 3)
        self.assertEqual(session.resume(key)["版本"], 3)

    def test_migration_requires_confirmation_preserves_original_and_invalidates_preview(self):
        legacy = dict(self.start)
        legacy.pop("规则快照")
        with self.assertRaisesRegex(ValueError, "线上建稿"):
            session.change("start-online", legacy)
        saved = session.change("save", {**legacy, "已确认": "未定", "建议": "无", "待定": "问题", "依据": "待核", "下一步": "决定"})
        key = saved["本地编号"]
        original = Path(saved["进度"]).read_bytes()
        with self.assertRaisesRegex(ValueError, "明确确认"):
            session.change("bind-snapshot", {"规则快照": self.start["规则快照"], "确认": False}, key, 1)
        session.change("bind-snapshot", {"规则快照": self.start["规则快照"], "确认": True}, key, 1)
        self.assertEqual((Path(saved["进度"]).parent / "STATE.v1.md").read_bytes(), original)
        restored = session.resume(key)
        self.assertEqual(restored["规则快照"], self.start["规则快照"])
        self.assertEqual(restored["协作"]["确认"], [])
        self.assertFalse(session.current_preview(restored))
        with self.assertRaisesRegex(ValueError, "已有规则快照"):
            session.change("bind-snapshot", {"规则快照": self.start["规则快照"], "确认": True}, key, 2)

    def test_activation_change_or_offline_never_creates_state(self):
        from hm import register
        with patch.object(register, "main", return_value={"fake": "new"}):
            with self.assertRaisesRegex(ValueError, "已变化"):
                session.change("start", self.start)
        self.assertFalse(list(session.ROOT.glob("L-*/STATE.md")))
        with patch.object(register, "main", side_effect=OSError("离线")):
            with self.assertRaises(OSError):
                session.change("start", self.start)
        self.assertFalse(list(session.ROOT.glob("L-*/STATE.md")))

    def test_stale_body_needs_new_step_and_caption_preserves_preview(self):
        saved = session.change("start", self.start)
        key = saved["本地编号"]
        def step(n, content, version, **extra):
            return session.change("step", {"步骤": n, "内容": content, "待决定": "", **extra}, key, version)
        step(5, "解释", 1, 跳过=True, 确认=True)
        step(6, "结构", 2, 确认=True)
        step(7, "正文", 3)
        step(5, "新解释", 4, 确认=True)
        step(6, "结构", 5, 确认=True)
        draft = {"页面": [{"title": "标题", "body": "内容"}], "配文": "旧配文"}
        with self.assertRaisesRegex(ValueError, "正文"):
            session.change("preview", draft, key, 6)
        step(7, "正文", 6)
        preview = session.change("preview", draft, key, 7)
        before = Path(preview["预览"]).parent
        updated = session.change("revise-caption", {"配文": "新配文"}, key, 8)
        after = Path(updated["预览"]).parent
        self.assertEqual((after / "配文.md").read_text(), "新配文")
        for path in before.iterdir():
            if path.is_file() and path.name != "配文.md":
                self.assertEqual(path.read_bytes(), (after / path.name).read_bytes())
        with self.assertRaises(ValueError):
            session.change("revise-caption", {"配文": "覆盖"}, key, 8)
        self.assertEqual((before / "配文.md").read_text(), "旧配文")


if __name__ == "__main__":
    unittest.main()
