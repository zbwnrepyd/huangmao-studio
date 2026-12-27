import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hm import session, workflow


class DraftGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = patch.object(session, "ROOT", Path(self.tmp.name) / "work")
        self.root.start()
        self.addCleanup(self.root.stop)
        result = session.change("start", {
            "情报编号": "test", "作者原问": "旧选题", "品牌": "AI Startups",
            "栏目": "AI初创图鉴", "形式": "公众号长文",
        })
        self.key, self.version = result["本地编号"], result["版本"]
        self.step(5, "观点", confirm=True)
        self.step(6, "提纲", confirm=True)
        self.step(7, "正文")
        self.article = {"标题": "标题", "章节": [
            {"title": "一", "body": "第一节"}, {"title": "二", "body": "旧第二节"}]}
        self.change("preview", self.article)

    def change(self, action, data, **kwargs):
        result = session.change(action, data, self.key, self.version, **kwargs)
        self.version = result["版本"]
        return result

    def step(self, number, text, confirm=False):
        return self.change("step", {"步骤": number, "内容": text, "待决定": "继续",
                                   "确认": confirm, "跳过": True})

    def test_topic_change_requires_both_confirmations_and_new_body(self):
        self.step(1, "新选题")
        self.assertTrue(session.resume(self.key)["预览过期"])
        with self.assertRaises(ValueError):
            self.change("revise", {"title": "二", "body": "不可修改旧预览"}, page=2)
        self.assertEqual(session.resume(self.key)["章节"][1]["body"], "旧第二节")
        with self.assertRaisesRegex(ValueError, "确认观点和提纲"):
            self.step(7, "正文")
        self.step(5, "观点", confirm=True)
        with self.assertRaisesRegex(ValueError, "确认观点和提纲"):
            self.step(7, "正文")
        self.step(6, "提纲", confirm=True)
        self.step(7, "新正文")
        self.assertTrue(session.resume(self.key)["预览过期"])
        self.step(1, "新选题")
        self.step(7, "新正文")
        self.change("preview", self.article)
        self.assertFalse(session.resume(self.key)["预览过期"])

    def test_reconfirming_viewpoint_requires_reconfirming_outline(self):
        self.step(5, "观点", confirm=True)
        self.assertFalse(workflow.ready(session.resume(self.key)["协作"]))
        self.step(6, "提纲", confirm=True)
        self.assertTrue(session.resume(self.key)["预览过期"])
        with self.assertRaisesRegex(ValueError, "正文不是依据当前确认"):
            self.change("preview", self.article)

    def test_revisions_continue_from_latest_preview(self):
        self.change("revise", {"title": "二", "body": "修改后的第二节"}, page=2)
        current = session.resume(self.key)
        self.assertFalse(current["预览过期"])
        self.assertEqual(current["章节"][1]["body"], "修改后的第二节")
        self.change("revise", {"title": "一", "body": "修改后的第一节"}, page=1)
        current = session.resume(self.key)
        self.assertEqual([x["body"] for x in current["章节"]], ["修改后的第一节", "修改后的第二节"])
        self.step(7, "合并局部修改后的正文")
        self.assertTrue(session.resume(self.key)["预览过期"])
        self.change("preview", {"标题": current["标题"], "章节": current["章节"]})
        self.assertEqual(session.resume(self.key)["章节"][1]["body"], "修改后的第二节")

    def test_thought_snapshot_is_explicit_and_validated(self):
        base = {"情报编号": "another", "作者原问": "题目", "品牌": "AI Startups",
                "栏目": "AI初创图鉴", "形式": "公众号长文"}
        for invalid in ({"情报编号": "other", "我的想法": ""},
                        {"情报编号": "another", "我的想法": None},
                        {"情报编号": "another", "我的想法": "", "多余": 1}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                session.change("start", {**base, "飞书想法快照": invalid})
        snapshot = {"情报编号": "another", "我的想法": ""}
        result = session.change("start", {**base, "飞书想法快照": snapshot})
        key, version = result["本地编号"], result["版本"]
        state = session.resume(key)
        self.assertEqual(state["飞书想法快照"], snapshot)
        plan = {k: state[k] for k in session.PLAN | set(session.DEFAULTS)}
        result = session.change("save", plan, version=version)
        self.assertEqual(session.resume(key)["飞书想法快照"], snapshot)
        with self.assertRaises(ValueError):
            session.change("context", {"飞书想法快照": {"情报编号": "test", "我的想法": "错"}}, key, result["版本"])
        updated = {"情报编号": "another", "我的想法": "新的想法"}
        session.change("context", {"飞书想法快照": updated}, key, result["版本"])
        state = session.resume(key)
        self.assertEqual(state["飞书想法快照"], updated)
        self.assertEqual(state["作者原问"], "题目")
        self.assertEqual(state["协作"]["成果"]["1"], "题目")

    def test_missing_topic_version_requires_explicit_reconfirmation(self):
        state = session.resume(self.key)
        flow = state["协作"]
        del flow["成果版本"]["1"]
        self.assertFalse(workflow.ready(flow))
        workflow.apply(state, "step", {"步骤": 1, "内容": "旧选题", "待决定": "重审"})
        self.assertEqual(state["协作"]["成果版本"]["1"], state["版本"])
        self.assertFalse(workflow.ready(state["协作"]))


if __name__ == "__main__":
    unittest.main()
