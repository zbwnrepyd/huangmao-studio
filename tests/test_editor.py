import unittest
from unittest.mock import patch

from hm.editor import ANSWERS, DRAFT_FIELDS, TOPIC_FIELDS, draft, propose

ITEM = {
    "编号": "I1",
    "标题": "PilotBench 编程对比",
    "摘要": "比较编程推理指标和使用成本。",
    "类型": "榜单",
    "评测": "PilotBench",
    "原始链接": "https://example.com/bench",
    "发布时间": "2025-06-01",
}


class EditorTests(unittest.TestCase):
    def test_propose_caps_results_and_uses_exact_schema(self):
        items = [dict(ITEM, 编号=f"I{index}") for index in range(7)]
        result = propose(items)
        self.assertEqual(5, len(result))
        for topic in result:
            self.assertEqual(set(TOPIC_FIELDS), set(topic))
            self.assertIn(topic["评测"], topic["题目"])
            self.assertNotIn("K", topic)
            self.assertTrue(topic["黄毛切入角度"])
            self.assertTrue(topic["视觉抓手"])

    def test_draft_uses_placeholders_and_real_link(self):
        topic = propose([ITEM])[0]
        with patch.dict("os.environ", {}, clear=True):
            result = draft(topic, [ITEM], "小红书")
        self.assertEqual(set(DRAFT_FIELDS), set(result))
        self.assertEqual(2, len(result["备选标题"].splitlines()))
        self.assertEqual(ITEM["原始链接"], result["出处"])
        for field in ANSWERS:
            self.assertIn("【待补】", result[field])
            self.assertLessEqual(len(result[field]), 150)

    def test_public_items_exclude_private_sources_and_notes(self):
        private = dict(ITEM, 编号="I2", 备注="未公开")
        public = dict(
            ITEM, 备注="编辑安排", 原始链接="https://example.com/bench?session=3"
        )
        from hm.editor import _public_items

        data = {"items": _public_items([private, public])}
        self.assertEqual(["I1"], [row["编号"] for row in data["items"]])
        self.assertEqual(ITEM["原始链接"], data["items"][0]["原始链接"])
        self.assertNotIn("备注", data["items"][0])
        self.assertNotIn("feedback", data)
