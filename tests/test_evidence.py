import json

import pytest

from hm.evidence import check, pack


SOURCE = {
    "编号": "I1",
    "标题": "评测结果",
    "原始链接": "https://example.org/results",
    "摘要": "Claude 3.5 达到 91.5%，测试 80 项。",
    "备注": "另有一份保密记录。",
}
DRAFT = {
    "标题": "Claude 3.5 达到 91.5%",
    "备选标题": "Claude 3.7 的表现\n一次看懂 92%",
    "测什么": "测试 81 项。",
    "正文": "Gemini 2.5 Pro 曾达到 70%。",
    "出处": "https://example.org/results?utm_source=test",
}
FACT = {
    "结论": DRAFT["标题"],
    "情报编号": SOURCE["编号"],
    "原文摘录": "Claude 3.5 达到 91.5%",
}


def test_pack_preserves_structured_evidence_and_accepts_legacy_drafts():
    assert pack(DRAFT, [SOURCE]) == ""
    assert json.loads(pack({**DRAFT, "facts": [FACT]}, [SOURCE])) == [FACT]


@pytest.mark.parametrize(
    ("draft", "fact", "message"),
    [
        (DRAFT, {**FACT, "情报编号": "I9"}, "不属于本选题"),
        (DRAFT, {**FACT, "原文摘录": "92%"}, "逐字对应"),
        (DRAFT, {**FACT, "原文摘录": "保密记录"}, "逐字对应"),
        (DRAFT, {**FACT, "结论": "测试 80 项"}, "出现在稿件中"),
        ({**DRAFT, "出处": "https://example.org/"}, FACT, "列入出处"),
    ],
)
def test_pack_rejects_untraceable_evidence(draft, fact, message):
    with pytest.raises(ValueError, match=message):
        pack({**draft, "facts": [fact]}, [SOURCE])


def test_check_flags_titles_answers_and_body():
    stored = pack({**DRAFT, "facts": [FACT]}, [SOURCE])
    result = check({**DRAFT, "事实依据": stored}, [SOURCE])
    assert "\n- 标题的" not in result
    assert "备选标题的数字缺少对应摘录。92%" in result
    assert "备选标题的英文模型名称缺少对应摘录。Claude 3.7" in result
    assert "测什么的数字缺少对应摘录。81" in result
    assert "正文的数字缺少对应摘录。70%" in result
    assert "正文的英文模型名称缺少对应摘录。Gemini 2.5 Pro" in result


def test_check_falls_back_to_manual_review_when_source_changes():
    stored = pack({**DRAFT, "facts": [FACT]}, [SOURCE])
    result = check({**DRAFT, "事实依据": stored}, [{**SOURCE, "摘要": "已更新"}])
    assert "事实依据校验失败" in result
    assert "标题的数字缺少对应摘录。91.5%" in result
