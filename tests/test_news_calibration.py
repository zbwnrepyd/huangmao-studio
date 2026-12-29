"""回放与中文校订措辞不同的原始标题，覆盖远端保存、重新读取和公开筛选。"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from hm import collect, digest, flash, intake, layout, mobile, news_policy, reader_setup, reading, translation
from hm.feishu import Feishu, FeishuError
from hm.public_feed import public_feed
from hm.store import Store
from tests.test_feishu import ENV
from tests.test_layout import migrated


def test_english_source_and_verified_chinese_do_not_diverge(monkeypatch):
    api, db = migrated()
    sources = {s["id"]: s for s in intake.config()}
    examples = (
        ("papers", "https://arxiv.org/abs/2612.41441",
         "RetakeBench: A Benchmark for Camera Motion in Generated Video",
         "We introduce a benchmark for evaluating video generation models on 83 camera motion tasks.", "B01", "B06"),
        ("aa-articles", "https://artificialanalysis.ai/articles/deeprsi-v1-1",
         "Evaluating the limits of coding agents on DeepRSI",
         "We evaluate methods with real coding tasks and results over 48 hours.", "B08", "B01"),
        ("hn", "https://news.ycombinator.com/item?id=51050546",
         "Mistral 5: a new benchmark for coding AI",
         "We introduce an evaluation of coding agent tasks with Vibe.", "B01", "B09"),
        ("hn", "https://news.ycombinator.com/item?id=51063915",
         "Amazon Ergo vs Claude Opus in coding",
         "Programmers compare the two models.", "", "B03"),
    )
    now = datetime.now(timezone.utc)
    for i, (sid, url, title, summary, before, after) in enumerate(examples):
        ts = (now - timedelta(hours=26 if i == 1 else 2)).isoformat()
        row = dict(标题=title, 摘要=summary, 原始链接=url, 发布时间=ts)
        assert news_policy.decide(row, sources[sid])["code"] == before
        assert intake.batch(db, sources[sid], [row], [], ts) == (1, 0)
        stored = db.require("情报库", intake.article_id(row))
        assert reading.news_decision(stored)["code"] == after
        assert reading.news_decision({**stored, "摘要状态": "主编已修改"})["code"] == before
    db.put("信源库", "aa-articles", 启用=True, 最近成功=intake.now())
    db.save()
    monkeypatch.setattr(api, "_fields", lambda _: {"手机速读": {"type": 1}, "阅读链接": {"type": 15}}, raising=False)
    monkeypatch.setattr(api, "_table_path", lambda _: "test", raising=False)
    monkeypatch.setattr(intake, "config", lambda: [sources[s] for s in ("papers", "aa-articles", "hn")])
    monkeypatch.setattr(collect, "fetch", lambda _: ([], []))
    report = reader_setup.source_rollout(api)
    assert report["通过"] and report["回读一致"] == report["更新卡片"] == 3, report
    assert report["自动读报范围"] == {"benchmark": 1, "both": 1}
    rows = Store(remote=layout.Remote(api)).rows("情报库")
    assert not next(r for r in rows if "Mistral" in r["标题"]).get("阅读中")
    assert "新榜与更新" in next(r for r in rows if "DeepRSI" in r["标题"])["手机速读"]
    result = public_feed(mobile.export(rows, comparisons_only=True))
    articles = {s["url"]: s for event in result["events"] for s in event["sources"]}
    assert len(articles) == 3
    assert articles[examples[0][1]]["label"] == "评测争议"
    assert articles[examples[0][1]]["basis"] == "作者报告"
    assert articles[examples[3][1]]["scope"] == "both"
    assert reader_setup.source_rollout(api)["更新卡片"] == 0


def test_matching_machine_placeholder_is_repaired_without_touching_hand_edits():
    row = dict(标题="fix(writer): preserve paragraph text in tab-stop scoring (#937)",
               原始链接="https://github.com/xlang-ai/OSWorld/commit/5ae9c4e28ed14d40c320e79328c87b462ee4548b",
               中文标题="writer修复制表位评分保留段落文本",
               中文摘要="【背景】原文仅给出提交标题，涉及writer的制表位评分与段落文本保留，未说明具体使用场景和任务。"
                    "【过程】原文片段未说明与谁比较、测的是哪一步及方法条件。【结果】原文片段未说明各自表现、差距和适用边界。",
               摘要状态="机器摘录，待核实", 信源编号="osworld-code", 采集方式="自动")
    assert not digest.meaningful_news(row["中文摘要"])
    fields = reading._reusable_fields(row)
    assert "制表符" in fields["中文摘要"] and "未说明" not in fields["中文摘要"]
    assert not reading._reusable_fields({**row, **fields})
    for patch_fields in (dict(中文标题="已改标题"), dict(摘要状态="主编校订"), dict(我的想法="我的草稿")):
        assert not reading._reusable_fields({**row, **patch_fields})
    assert not reading.comparison_ready({**row, "原始链接": row["原始链接"][:-1]})


def test_current_feed_supplies_old_matched_items_without_extra_fetch(monkeypatch):
    now = "2026-12-29T13:00:00+08:00"
    monkeypatch.setattr(intake, "now", lambda: now)
    db = Store()
    intake.seed_sources(db)
    src = next(s for s in intake.config() if s["id"] == "arxiv-evals")
    item = dict(标题="Introducing MovieBench", 原始链接="https://arxiv.org/abs/2612.11111",
                摘要="We introduce MovieBench, a benchmark of 92 video tasks for AI models.",
                发布时间="2026-12-25T13:00:00+08:00")
    ts = "2026-12-26T13:00:00+08:00"
    assert intake.batch(db, src, [item], [], ts) == (1, 0)
    db.put("信源库", src["id"], 最近成功=now)
    calls = []
    def fetch(source):
        calls.append(source["id"])
        return [item, dict(item, 原始链接="https://arxiv.org/abs/2612.11112")], []
    monkeypatch.setattr(collect, "fetch", fetch)
    assert not intake.collect(db, True, src["id"])
    assert translation.refresh_pending(db)["源数"] == 0 and calls == [src["id"]]
    old, = translation.candidates(db)
    assert old["_old"] and old["原始链接"] == item["原始链接"]
    row, = db.rows("情报库")
    assert row["采集时间"] == ts and row["发布时间"] == item["发布时间"]
    db.put("情报库", row["编号"], 我的想法="私有")
    assert not intake.collect(db, True, src["id"])
    assert not translation.candidates(db)


def test_paper_evidence_keeps_results_but_omits_project_link():
    fact = "We introduce MovieBench, a benchmark of 92 video tasks for AI models."
    row = dict(标题="Introducing MovieBench", 摘要=fact + " Code at https://example.org/repository.",
               原始链接="https://arxiv.org/abs/2612.11111", 信源编号="arxiv-evals")
    body, data = flash.payload(row)
    assert data["片段"] == fact and b"example.org" not in body
    assert flash.payload(dict(row, 原始链接="https://untrusted.example/paper")) is None


def test_read_one_matches_whole_table_and_detects_wrong_record():
    with patch.dict("os.environ", ENV):
        api = Feishu()
    api._table_ids = {layout.NAMES["情报库"]: "tbl"}
    record = dict(record_id="rec1", fields={"编号": [{"text": "A"}], "摘要": "中文摘要", "原文摘要": "Original text."})
    remote = layout.Remote(api)
    with patch.object(api, "_call", side_effect=[
        {"items": [{"field_name": "编号", "type": 1}]}, {"items": [record]},
        {"record": record}, {"record": record},
    ]) as called:
        one, = remote.read("情报库")
        assert remote.read_one("情报库", "rec1") == one
        assert one["摘要"] == "Original text." and called.call_count == 3
        with pytest.raises(FeishuError):
            remote.read_one("情报库", "rec2")


def test_method_and_product_comparison_are_distinct():
    row = dict(标题="Testing multiple models on agent benchmarks",
               摘要="Official grading rejects 31% of valid solutions. DeepSeek's pass rate rises from 68% to 97% while true Oracle accuracy rises from 12% to 15%.")
    assert news_policy.decide(row)["code"] == "B06"
    assert news_policy.decide(row)["scope"] == "benchmark"
    assert news_policy.decide(dict(标题="EV trip planning", 摘要="ChatGPT and Claude produced usable plans: 21 and 23 of 25 answers had no critical failure."))["scope"] == "compare"
    assert not news_policy._scoring_defect("Our metric gives incorrect answers no credit.")
