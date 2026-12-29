import json

import pytest

from hm import flash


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
