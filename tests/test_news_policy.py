"""离线验证新闻规则，证据必须逐字来自原文。"""
import json
from pathlib import Path

import pytest

from hm import comparison, news_policy

CASES = json.loads((Path(__file__).parent / "fixtures/news_v22.json").read_text())["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_news_cases(case):
    raw = case["input"]["raw"]
    assert comparison.comparable(raw) == case["baseline_a"]
    result = news_policy.decide(raw, case["input"]["source"])
    for key, expected in case["expected"].items():
        # 新版要求转载厂商自测时标明实际测试者。
        if case["id"] == "S24" and key == "basis":
            expected = "厂商自报"
        assert result[key] == expected, key
    if result["decision"] != "drop":
        assert result["evidence"]
        assert all(any(line in raw.get(key, "") for key in ("标题", "摘要")) for line in result["evidence"])


@pytest.mark.parametrize("title", [
    "模型评测是什么意思？",
    "请测试 AI 模型是否能正常对话。",
    "We introduce a new AI model for coding. We evaluated it on 10 tasks.",
    "发布新的 AI 对话测试功能",
    "The benchmark evaluates AI models.",
    "We tested the login page and fixed a bug.",
])
def test_ordinary_mentions_are_not_news(title):
    assert news_policy.decide({"标题": title, "信源编号": "papers"})["decision"] == "drop"


def test_paper_source_id_without_metadata():
    raw = {"标题": "New attention architecture for AI models", "摘要": "We introduce an attention layer. Our model scores 71% on TestBench as part of routine evaluation.", "信源编号": "papers"}
    assert news_policy.decide(raw)["decision"] == "drop"
    assert news_policy.decide(raw, {"id": "papers"})["decision"] == "drop"


def test_new_evaluation_without_scores():
    raw = {"标题": "We introduce a benchmark for AI agents", "摘要": "It tests invoice matching. A task passes only when all totals match."}
    result = news_policy.decide(raw)
    assert (result["decision"], result["code"]) == ("ready", "B01")
    assert news_policy.suspect(raw)


def test_original_author_attribution():
    notes = json.loads((Path(__file__).parents[1] / "registry/reading-notes.json").read_text())
    note = notes["https://arxiv.org/abs/2612.41441"]
    raw = {"标题": note["标题"], "摘要": note["正文"], "信源编号": note["信源编号"], "类型": "社区转载"}
    result = news_policy.decide(raw)
    assert (result["decision"], result["label"], result["basis"]) == ("ready", "评测争议", "作者报告")


@pytest.mark.parametrize("raw,source,expected", [
    ({"标题": "Introducing Atlas: A benchmark for long-horizon AI agents", "摘要": "We introduce Atlas, an evaluation of agents on 100 coding tasks. Each task is scored against tests."}, {"id": "papers"}, ("ready", "B01")),
    ({"标题": "Introducing Atlas: a test of AI agents on customer service calls", "摘要": "Agents must resolve a call and cite the relevant policy to pass."}, {"id": "papers"}, ("ready", "B01")),
    ({"标题": "Atlas: A benchmark for evaluating medical AI", "摘要": "We introduce Atlas, a benchmark that evaluates model triage decisions against clinical records."}, {"id": "papers"}, ("ready", "B01")),
    ({"标题": "Introducing the Arena 3D Leaderboard", "摘要": "Today we're launching a 3D leaderboard in Code Arena, along with an exploratory view at what separates the builds people choose."}, {"role": "评测组织方"}, ("ready", "B01")),
    ({"标题": "VIALS-AA v2 adds 50 private tasks for a 211-task life sciences evaluation"}, {"role": "评测组织方"}, ("ready", "B02")),
    ({"标题": "SubQ Savant 1.5 scores 51 on the Coding Agent Index"}, {}, ("ready", "B03")),
    ({"标题": "GPT-6.3 Astra tops the Vals Index. How should you use it?", "摘要": "GPT-6.3 Astra leads the Vals Index and set a new best on 9 of 23 benchmarks."}, {}, ("ready", "B03")),
    ({"标题": "Atlas 测试中，模型甲通过率达 78%"}, {}, ("ready", "B03")),
    ({"标题": "Atlas evaluation: the model might score 80%", "摘要": "No tests have yet been run."}, {}, ("archive", "B03")),
    ({"标题": "某模型在 Atlas 测试可能达到 80%", "摘要": "尚未测试。"}, {}, ("archive", "B03")),
])
def test_article_and_result_boundaries(raw, source, expected):
    result = news_policy.decide(raw, source)
    assert (result["decision"], result["code"]) == expected
    assert result["evidence"] and all(any(line in raw.get(k, "") for k in ("标题", "摘要")) for line in result["evidence"])


@pytest.mark.parametrize("title,body,expected", [
    ("Building Teen Mania Bench at the Vals AI Hackathon: How Chatbots Respond to Teen Mania", "Teen Mania Bench tested 12 Anthropic and OpenAI models on paired teen conversations showing hypomania, mania, and psychosis.", "B01"),
    ("TailNLG: A Multilingual Benchmark Addressing Verbalization of Long-Tail Entities", "We introduce TailNLG, a new multilingual benchmark in English, Italian, and Spanish. We evaluated large language models and compared their scores.", "B01"),
    ("How Mozilla used GPT-6 Cyber to find 146 Firefox bugs", "Mozilla reported finding 146 Firefox bugs in three weeks of testing with GPT-6 Cyber. Engineers review fixes.", ""),
    ("Product Error Networks: Probabilistic Bias Correction", "Our model reduces mean absolute error while improving probability score compared to established models.", ""),
    ("AI judge rewards broken charts", "The evaluator accepted reversed axes and gave the incorrect chart a high score.", "B06"),
])
def test_reported_events_have_correct_subject(title, body, expected):
    raw = {"标题": title, "摘要": body}
    result = news_policy.decide(raw)
    assert result["code"] == expected
    if expected:
        assert result["decision"] == "ready"
    else:
        assert result["decision"] == "drop"


@pytest.mark.parametrize("sid,title,expected", [
    ("terminal-bench-code", "fix(rs-archive-clone): improve verifier coverage and oracle accuracy", "B07"),
    ("osworld-v2-code", "fix(evaluator): verify the Task 100 setup session before scoring", "B07"),
    ("osworld-code", "fix(metrics): do not count a heading as an address in task 7ff48d5b", "B07"),
    ("matharena-code", "Update scoring rules for proof checking", "B02"),
    ("livecodebench-code", "fix: update meta-llama model infos in lm_styles.py", ""),
    ("osworld-v2-code", "fix(agent): reduce ASCII typing delays in Responses actions", ""),
])
def test_code_sources_and_source_id_consistency(sid, title, expected):
    raw = {"标题": title, "信源编号": sid}
    source = news_policy._SOURCES[sid]
    direct = news_policy.decide(raw, source)
    assert news_policy.decide(raw) == direct
    assert direct["code"] == expected
    assert direct["decision"] == ("ready" if expected else "drop")
    if expected:
        assert news_policy.suspect(raw)
        assert direct["evidence"] == [title]
