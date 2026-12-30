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
    assert reasons.AAC_SUMMARY.startswith(reasons.AAC_REASON)
    assert all(value in reasons.AAC_REASON for value in ("82.5", "45.8", "79.6", "55.6"))


def test_real_reading_notes_choose_results_and_rule_changes():
    import json
    from pathlib import Path
    notes = json.loads((Path(__file__).resolve().parents[1] / "registry/reading-notes.json").read_text())
    cases = {
        "https://arxiv.org/abs/2612.37917": "每款助手各规划 25 次，ChatGPT 有 21 次没犯严重错误，Claude 有 23 次，Gemini 有 3 次。",
        "https://github.com/xlang-ai/OSWorld/commit/c006040328834831b2d98e7dd2428ac42ad016ad": "检查 Writer 标题是否居中时，评分器也会读取标题从段落样式继承的对齐方式。",
        "https://github.com/xlang-ai/OSWorld/commit/2ccd7c965be6981dea8b02c0a9e4f612f663c95c": "评分器不再把列表标题算作一处地址。",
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


def test_missing_results_do_not_displace_test_changes():
    change = "维护者补测命令参数、损坏的归档文件和编码边界，修正参考实现的参数解析、换行和报错信息。"
    for missing in ("此次未公布模型得分变化。", "原文未报告模型成绩或比较结果。",
                    "提交内容为新增该命令，未报告测试结果、分数或排名变化。",
                    "是否优于单一推理模型及成本如何尚待检验。"):
        assert not reasons.for_row(row(中文摘要="【结果】" + missing, 推荐理由=missing))
        assert reasons.for_row(row(中文摘要="【过程】" + change + "【结果】" + missing,
                                   推荐理由=missing)) == change
    assert reasons.for_row(row(中文摘要="【结果】有42次没有出现严重错误。")) == "有42次没有出现严重错误。"


def test_replace_only_the_generated_paragraph():
    old = "此次未公布模型得分变化。"
    new = "验证会检查输出、退出状态及文件变化。"
    card = "标题\n\n【推荐理由】" + old + "\n\n原摘要\n涉及 2 个来源"
    assert reading.replace_reason(card, old, new) == card.replace(old, new)
    assert reading.replace_reason(card, old, "") == "标题\n\n原摘要\n涉及 2 个来源"
    edited = card.replace(old, "手工修订")
    assert reading.replace_reason(edited, old, new) == edited


def test_reports_user_requests_without_generation_disclaimer():
    fact = "TwIntent-Bench 收录 2,226 条多模态请求，平均对应 66.2 个已发布工具。"
    result = reasons.for_row(row(中文摘要="【过程】" + fact + "【结果】原文未报告模型成绩或比较结果。",
                                 事实摘录="2,226 requests, with 66.2 tools per request"))
    assert result == fact


def test_older_version_of_automatic_brief_matches_but_editor_changes_do_not():
    import json
    from hm import intake
    url = "https://arxiv.org/abs/2612.39507"
    note = json.loads((intake.ROOT / "registry/reading-notes.json").read_text(encoding="utf-8"))[url]
    old = row(信源编号=note["信源编号"], 原始链接=url,
              中文标题="20 项智能体评测复核，评分错误会颠倒模型名次",
              中文摘要="【背景】模型跑分更高，任务真的完成得更好吗？【过程】论文作者用带专家复核的独立评分流程，检查 17 个模型在 20 项评测中的约 5 万次运行。【结果】按作者的参照评分，官方评分器拒绝了 31% 的有效答案，通过的答案里有 20% 无效。作者发现 39 次有统计显著性的两两排名反转。参照评分本身也可能出错。")
    assert reading._reading_note(old) == note
    assert "23 款模型" in note["正文"] and "21%" in note["正文"]
    for edit in ({"摘要状态": "已校订"}, {"中文标题": "主编改过的标题"}, {"中文摘要": "手写稿。"}):
        assert not reading._reading_note({**old, **edit})
