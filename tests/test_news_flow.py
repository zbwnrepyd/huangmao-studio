"""从真实校订和英文原料走到飞书、读报快照。测试不访问线上系统。"""

import json

import pytest

from hm import collect, flash, intake, layout, mobile, public_reader, reading, translation
from hm.public_feed import public_feed
from hm.store import Store
from tests.test_layout import migrated


def source(sid):
    return next(s for s in intake.config() if s["id"] == sid)


def test_dated_directories_and_first_week_increment(monkeypatch):
    arena = source("arena-blog")
    stamp = "2026-12-29T00:00:00+00:00"
    monkeypatch.setattr(intake, "now", lambda: stamp)
    def card(i, day):
        return (f'<article><a href="/blog/report-{i}"><h2>Introducing Task{i}Bench</h2></a>'
                f'<p>We introduce a benchmark for AI coding agents that checks invoice totals.</p>'
                f'<time>{day} Dec 2026</time></article>')
    page = (card(0, 21) + "".join(card(i, 24) for i in range(1, 7))).encode()
    monkeypatch.setattr(collect, "_download", lambda _: page)
    calls = []
    monkeypatch.setattr(collect, "_article_text", lambda link: calls.append(link) or "The test evaluates 90 coding tasks.")
    db = Store()
    intake.seed_sources(db)
    assert not intake.collect(db, True, "arena-blog")
    assert len(db.rows("情报库")) == 6 == len(calls)
    assert len(translation.candidates(db)) == 6
    assert not intake.collect(db, True, "arena-blog")
    assert len(calls) == 6
    # 旧目录回取不需要先进入阅读中。
    assert translation.refresh_pending(db)["待核对"] == 6
    assert len(translation.candidates(db)) == 6
    assert all(r["发布时间"].startswith("2026-12-24") for r in db.rows("情报库"))


def test_six_new_tests_no_incidental_papers():
    s = source("papers")
    db = Store()
    ts = intake.now()
    items = [dict(标题=f"Introducing Task{i}Bench", 发布时间=ts,
                  原始链接=f"https://arxiv.org/abs/2612.{10000 + i}",
                  摘要="We introduce a new benchmark for AI agents. Tasks require matching totals on 100 invoices.")
             for i in range(6)]
    items.extend(dict(标题=f"Attention layer variant {i}", 发布时间=ts,
                      原始链接=f"https://arxiv.org/abs/2612.{20000 + i}",
                      摘要="Our new language model scores 70% on TestBench as part of routine evaluation.")
                 for i in range(100))
    db._translation_collected = []
    assert intake.batch(db, s, items, [], ts) == (6, 0)
    translation.capture(db, s, items, {})
    assert len(translation.candidates(db)) == 6
    assert all(flash.payload(r) for r in translation.candidates(db))


def test_existing_notes_through_feishu_and_both_filters(tmp_path):
    api, db = migrated()
    notes = json.loads((intake.ROOT / "registry/reading-notes.json").read_text())
    wanted = ("DeepRSI", "CADFlow", "RetakeBench", "Vibe 工具", "亚马逊 Ergo 一项")
    for needle in wanted:
        link, note = next((url, r) for url, r in notes.items() if needle in r["标题"] + r["正文"])
        raw = dict(标题=note["标题"], 摘要=note["正文"], 原始链接=link, 发布时间=intake.now())
        assert intake.batch(db, source(note["信源编号"]), [raw], [], intake.now()) == (1, 0)
    intake.annotate(db)
    assert reading.refresh(db, comparisons_only=True) == 4
    db.save()
    fresh = Store(remote=layout.Remote(api))
    assert reading.refresh(fresh, comparisons_only=True) == 4
    assert len(fresh.rows("情报库")) == 5
    assert not any("Vibe" in row["标题"] and row.get("阅读中") for row in fresh.rows("情报库"))
    events = public_feed(mobile.export(fresh.rows("情报库"), comparisons_only=True))
    assert len(events["events"]) == 4
    snap = tmp_path / "public.json"
    snap.write_text(json.dumps(events))
    index = public_reader._index(snap)
    for scope in ("all", "compare", "benchmark"):
        page = public_reader._page(index, "q=ergo&scope=" + scope)
        assert page["total"] == 1
        assert page["events"][0]["sources"][0]["scope"] == "both"
    retake, = [s for e in events["events"] for s in e["sources"] if "轨迹错误" in s["summary"]]
    assert (retake["label"], retake["basis"]) == ("评测争议", "作者报告")


@pytest.mark.parametrize("summary", [
    "【背景】Claude 参加编程测试。【过程】在 SWE-bench Verified 计算解决率。【结果】解决率为 75%。",
    "Claude 在 SWE-bench Verified 测试中解决了 75% 的编程任务。",
])
def test_english_record_to_physical_feishu_and_web(summary):
    api, db = migrated()
    s = source("metr-blog")
    raw = dict(标题="Claude scores 75% on SWE-bench Verified", 发布时间=intake.now(),
               原始链接="https://metr.org/blog/example", 摘要="Claude solved 75% of the coding tasks on SWE-bench Verified.")
    assert intake.batch(db, s, [raw], [], intake.now()) == (1, 0)
    intake.annotate(db)
    key = intake.article_id(raw)
    assert reading.refresh(db, comparisons_only=True, preview=True) == {key}
    assert reading.refresh(db, comparisons_only=True) == 0
    assert translation.pending_count(db) == 1
    body, prompt = flash.payload(db.require("情报库", key))
    assert len(body) <= 6000
    out = dict(标题="Claude 的编程测试解决率达到 75%", 摘要=summary, 摘录=[1])
    db.put("情报库", key, **flash.check_news(flash.validate(out, prompt), prompt, raw))
    db.put("情报库", key, 晚上聊=True, 我的想法="writer-only")
    assert reading.refresh(db, comparisons_only=True) == 1
    db.save()
    row, = api.read(layout.NAMES["情报库"])
    assert row["摘要"] == out["摘要"] and row["原文摘要"] == raw["摘要"]
    assert row["晚上聊"] and "模型跑分" in row["手机速读"]
    assert raw["原始链接"] in row["手机速读"]
    assert row["手机速读"].count(summary) == 1
    rows = Store(remote=layout.Remote(api)).rows("情报库")
    item, = public_feed(mobile.export(rows, comparisons_only=True))["events"]
    assert item["sources"][0]["scope"] == "benchmark" and "writer-only" not in str(item)
    assert item["sources"][0]["summary"] == summary


def test_vendor_body_and_hn_are_bounded_and_pinned(monkeypatch):
    short = "Introducing our latest model."
    fact = "Claude scored 78% on SWE-bench Verified across 120 coding tasks."
    body = " ".join(f"Prior work in section {n}." for n in range(400)) + " " + fact
    links = []
    monkeypatch.setattr(collect, "_article_text", lambda link: links.append(link) or body)
    raw = dict(标题="GPT-6", 原始链接="https://openai.com/index/model/", 摘要=short)
    collect.enrich_reports(source("openai"), [raw])
    assert fact in raw["摘要"] and len(raw["摘要"]) <= 4000
    rows = [dict(标题="SWE-bench coding benchmark", 引用链接=link, 摘要="") for link in
            ["https://metr.org/blog/agent", "https://metr.org.evil.example/test", "https://metr.org/blog/?token=x"]]
    collect.enrich_reports(source("hn"), rows)
    assert links == [raw["原始链接"], rows[0]["引用链接"]]
    assert fact in rows[0]["摘要"] and not rows[1]["摘要"]
