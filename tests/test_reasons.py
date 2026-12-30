from hm import flash, reasons, reading


def row(**changes):
    base = {"采集方式": "自动", "中文标题": "开发任务评测", "中文摘要": "【背景】研究者评测智能体。【过程】研究者测试开发任务。【结果】METR 测试了42个开发任务。", "事实摘录": "METR evaluated agents on 42 development tasks.", "摘要状态": "机器摘录，待核实"}
    return {**base, **changes}


def test_existing_facts_and_generated_preference():
    r = row(推荐理由="METR 测试了42个开发任务。")
    assert reasons.for_row(r) == "METR 测试了42个开发任务。"
    assert reasons.for_row(row()) == "METR 测试了42个开发任务。"
    assert reasons.for_row(row(事实摘录="METR evaluated agents on 12 development tasks.")) != "METR 测试了42个开发任务。"
    assert not reasons.for_row(row(采集方式="手动"))
    assert not reasons.for_row(row(中文摘要="【结果】值得关注这个结果。"))


def test_generated_reason_only_accepted_as_supported_summary_sentence():
    a = {"标题": "METR", "片段": "METR evaluated agents on 42 development tasks."}
    out = {"标题":"开发任务评测", "摘要":"METR 测试了42个开发任务。", "摘录":[1], "推荐理由":"METR 测试了42个开发任务。"}
    assert flash.validate(out, a)["推荐理由"] == out["推荐理由"]
    assert "推荐理由" not in flash.validate({**out, "推荐理由":"值得关注。"}, a)
    assert "推荐理由" not in flash.validate({**out, "推荐理由":"METR 测试了43个开发任务。"}, a)


def test_aac_correction_preserves_edits_and_uses_table_four():
    r = row(原始链接=reasons.AAC_URL, 信源编号="arxiv-evals", 中文标题=reasons.AAC_OLD_TITLE, 中文摘要=reasons.AAC_OLD_SUMMARY)
    assert reasons.aac_correction(r)["中文摘要"] == reasons.AAC_SUMMARY
    assert reasons.for_row(r) == reasons.AAC_REASON
    assert not reasons.aac_correction({**r, "中文摘要": r["中文摘要"] + "人工编辑。"})
    assert reasons.for_row({**r, "中文摘要": r["中文摘要"] + "人工编辑。"}) != reasons.AAC_REASON
    note = reading._reading_note(r)
    assert note and note["正文"] == reasons.AAC_SUMMARY
    assert 82.5 - 79.6 == __import__('pytest').approx(2.9)
    assert 55.6 - 45.8 == __import__('pytest').approx(9.8)


def test_real_reading_notes_choose_results_and_rule_changes():
    import json
    from pathlib import Path
    notes = json.loads((Path(__file__).resolve().parents[1] / "registry/reading-notes.json").read_text())
    cases = {
        "https://arxiv.org/abs/2612.37917": "作者报告，每款助手的 25 次规划中，Claude 有 23 次未出现严重错误，ChatGPT 有 21 次，Gemini 仅 3 次。",
        "https://github.com/xlang-ai/OSWorld/commit/c006040328834831b2d98e7dd2428ac42ad016ad": "从样式继承的居中效果也能被识别。",
        "https://github.com/xlang-ai/OSWorld/commit/2ccd7c965be6981dea8b02c0a9e4f612f663c95c": "有标题的正确列表可以通过计数检查，多写地址或重复列出同一地点仍会被判错。",
    }
    for url, expected in cases.items():
        note = notes[url]
        r = row(原始链接=url, 信源编号=note["信源编号"], 中文标题=note["标题"],
                中文摘要=note["正文"], 摘要状态="本地编译，待核实")
        assert reasons.for_row(r) == expected


def test_reject_dangling_and_generic_prefer_supported_result():
    summary = "【过程】研究人员对人工智能模型开展了多项测试。【结果】它在测试中获得42分。Atlas 模型在42道开发任务中完成了32道。"
    r = row(中文摘要=summary, 事实摘录="42 development tasks; completed 32.", 推荐理由="它在测试中获得42分。")
    assert reasons.for_row(r) == "Atlas 模型在42道开发任务中完成了32道。"
    assert not reasons.for_row(row(中文摘要="【结果】研究人员对人工智能模型开展了多项测试。"))
