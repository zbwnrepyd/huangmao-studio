import json

import pytest

from hm import digest, flash


def repo_row():
    return {"标题": "fix metrics: do not count title as address in task 7ff48d5b",
            "摘要": "fix metrics: do not count title as address in task 7ff48d5b",
            "信源编号": "osworld-code", "原始链接": "https://github.com/xlang-ai/OSWorld/commit/abc"}


def test_repo_context_and_actionable_card():
    row = repo_row()
    body, article = flash.payload(row)
    assert len(body) <= 6000
    assert article["来源上下文"] == "OSWorld 官方代码提交"
    assert json.loads(body)["max_tokens"] == 500
    fields = flash.validate({"标题": "OSWorld 修复地址计数指标", "摘要": "【背景】OSWorld 官方代码提交涉及任务 7ff48d5b 的指标。 【过程】提交修改地址计数。 【结果】标题不再计为地址。", "摘录": [1]}, article)
    assert flash.check_news(fields, article, row) == fields
    fields["中文摘要"] = "【背景】OSWorld 官方代码提交涉及指标。 【过程】原文片段未说明。 【结果】原文片段未说明。"
    with pytest.raises(ValueError, match="实质内容"):
        flash.check_news(fields, article, row)


def test_one_source_sentence_without_filler_or_borrowed_sample_numbers():
    row = repo_row()
    _, article = flash.payload(row)
    out = {"标题": "OSWorld 修正地址计数", "摘要": "评分器不再把列表标题算作一处地址。", "摘录": [1]}
    fields = flash.check_news(flash.validate(out, article), article, row)
    assert fields["推荐理由"] == out["摘要"] and fields["事实摘录"] == row["摘要"]
    with pytest.raises(ValueError):
        flash.validate({**out, "摘要": "评分器共检查了 42 个地址。"}, article)
    with pytest.raises(ValueError):
        flash.check_news({**fields, "中文摘要": "原文未说明结果。"}, article, row)


def test_untrusted_repo_gets_no_context():
    row = {**repo_row(), "原始链接": "https://example.com/commit/abc"}
    _, article = flash.payload(row)
    assert "来源上下文" not in article


def test_all_numbers_require_selected_lines():
    article = {"标题": "Model comparison", "片段": "Claude 3 scored 82% on benchmark tasks.\nGemini 2 scored 70% on benchmark tasks."}
    out = {"标题": "两款模型评测", "摘要": "【背景】两款模型接受评测。 【过程】使用基准任务。 【结果】Claude 3 得分 82%，Gemini 2 得分 70%。", "摘录": [1]}
    with pytest.raises(ValueError):
        flash.validate(out, article)
    out["摘录"] = [1, 2]
    assert flash.validate(out, article)["事实摘录"] == article["片段"]


def test_fragment_notice_is_not_a_brief_but_attributed_disputes_survive():
    title = "两款实时语音模型的测试结果"
    missing = "片段仅提到另一款工具，未提供两款模型的评测内容，证据不足。"
    assert not digest.ready(title, missing)
    assert not digest.meaningful_news(missing, evidence="An earlier article described another tool.")
    with pytest.raises(ValueError, match="实质内容"):
        flash.check_news({"中文摘要": missing, "事实摘录": "A different tool."}, {})
    for news in ("研究人员认为，现有证据不足以证明两款模型的成绩有差异。",
                 "片段只包含环境声，语音助手仍能识别敲门声。"):
        assert digest.ready(title, news)
        assert digest.meaningful_news(news, evidence=news)
