import json
from hm import collect, intel, reading, intake, work, flash, views
from hm.store import Store
from tests.test_views import FakeFeishu


def item(sid, title, key, **kwargs):
    return dict(
        标题=title,
        信源编号=sid,
        采集方式="自动",
        原始链接=f"https://example.org/{key}",
        状态="待处理",
        发布时间="2026-12-17",
        摘要="Summary about the public release.",
        **kwargs,
    )


def test_collect_widely_but_do_not_pitch_funding_or_news():
    db = Store()
    db.put("情报库", "a", **item("tech-ai", "Robot startup raises $20M", "a"))
    db.put("情报库", "b", **item("openai", "Introducing our model", "b"))
    db.put("情报库", "c", **item("latent-main", "Working with agents", "c"))
    db.put("情报库", "d", **item("metr-blog", "How to measure capabilities", "d"))
    db.put("情报库", "e", **item("hn", "Benchmark cheating explained", "e"))
    db.put(
        "情报库",
        "f",
        **item("swe-verified", "SWE-bench", "f", 跑分编号="sc", 评测="SWE-bench"),
    )
    intake.annotate(db)
    assert set(r["情报分类"] for r in db.rows("情报库")) == set(intel.KINDS)
    assert reading.refresh(db) == 6
    (tid,) = work.propose(db)
    assert db.require("选题库", tid)["情报编号"] == "f"
    assert len(db.rows("情报库")) == 6


def test_distinct_versions_and_roles_remain_traceable():
    db = Store()
    for k, title, sid in [
        ("a", "GPT-5.2 results on SWE-bench", "openai"),
        ("b", "How GPT-5.2 handles SWE-bench", "simon-willison"),
        ("c", "GPT-5.3 results on SWE-bench", "openai"),
        ("d", "An independent review", "hn"),
    ]:
        db.put("情报库", k, **item(sid, title, k))
    db.put("情报库", "d", 引用链接="https://example.org/a?utm_medium=foo")
    db.put("情报库", "b", 我的想法="作者私人笔记")
    intake.annotate(db)
    assert reading.refresh(db) == 2
    assert db.require("情报库", "a")["阅读中"]
    parallel = db.require("情报库", "a")["同题来源"]
    assert "Simon" in parallel and "Hacker News" in parallel
    assert "5.3" not in parallel and "私人笔记" not in parallel
    assert db.require("情报库", "b")["笔记待聊"]
    assert "同题来源" in reading.evening(db)[0]
    assert len(set(r["事件编号"] for r in db.rows("情报库"))) == 4
    db.save()
    intake.annotate(db)
    reading.refresh(db)
    assert not db.changes
    db.put("情报库", "b", 收件编号="private")
    reading.refresh(db)
    assert "Simon" not in db.require("情报库", "a")["同题来源"]
    assert not db.require("情报库", "b")["手机速读"]


def test_news_api_formats_and_provenance():
    def parse(data, sid):
        return collect._index_news(
            json.dumps(data).encode(),
            next(s for s in intake.config() if s["id"] == sid),
        )

    ts = "2026-12-15T19:00:00.000Z"
    x = dict(
        objectID="42",
        title="Benchmark news",
        url="https://example.org/abc",
        created_at=ts,
        points=25,
    )
    (hn,) = parse(dict(hits=[x, {**x, "points": 8}]), "hn")
    assert hn["引用链接"] == x["url"] and hn["原始链接"].endswith("id=42")
    paper = dict(
        paper=dict(id="1234.56789"),
        title="MathBench",
        publishedAt=ts,
        summary="Some examples.",
    )
    (record,) = parse([paper, {**paper, "title": "New product"}], "papers")
    assert record["原始链接"].endswith("1234.56789")
    model = dict(id="Qwen/test", createdAt=ts)
    (rec,) = parse(
        [model, {**model, "private": True}, {**model, "id": "other/a"}], "qwen-hf"
    )
    assert rec["原始链接"] == "https://huggingface.co/Qwen/test"


def test_mobile_filters_and_manual_record():
    api = FakeFeishu()
    assert views.setup(api)["verified"] == 13
    filters = {
        x["view_name"]: x["property"].get("filter_info") for x in api.saved.values()
    }
    assert filters["晚上聊"]["conjunction"] == "or"
    for kind in intel.KINDS:
        assert json.loads(filters[kind]["conditions"][0]["value"]) == [kind]
    assert filters["全部情报"] is None
    db = Store()
    db.put("人工收件箱", "m", 备注="【商业信号】实测报告的采购启示")
    intake.manual(db)
    intake.annotate(db)
    assert db.rows("情报库")[0]["情报分类"] == "商业信号"
    assert not flash.candidates(db)
    assert not reading.refresh(db)


def test_bounded_highlights_and_public_podcast_only():
    db = Store()
    for i in range(15):
        db.put("情报库", str(i), **item("tech-ai", f"AI startup {i}", str(i)))
    public = item("latent-main", "Terminal-Bench and Harbor", "test")
    public["原始链接"] = "https://latent.space/p/harbor"
    db.put("情报库", "ls", **public)
    db.put(
        "情报库", "blocked", **{**public, "原始链接": "https://www.youtube.com/test"}
    )
    intake.annotate(db)
    assert [r["编号"] for r in flash.candidates(db)] == ["ls"]
    assert reading.refresh(db) == 12
    assert len(db.rows("情报库")) == 17
    assert any(
        r.get("阅读中") and r["信源编号"] == "latent-main" for r in db.rows("情报库")
    )


def test_named_launch_and_no_unrelated_diary_on_front():
    db = Store()
    for k, sid, title in [
        ("1", "openai", "Meet Cloudberry"),
        ("2", "the-decoder", "OpenAI's Cloudberry fails in the real world"),
        ("3", "tech-ai", "Meta's Cloudberry has launched"),
        ("4", "simon-willison", "Some photos of a pelican"),
        ("5", "the-decoder", "OpenAI's Cloudberry is back"),
    ]:
        db.put("情报库", k, **item(sid, title, k))
    db.put("情报库", "5", 发布时间="2026-12-01")
    intake.annotate(db)
    assert reading.refresh(db) == 3
    peer = db.require("情报库", "1")["同题来源"]
    assert "real world" in peer and "Meta" not in peer and "back" not in peer
    assert not db.require("情报库", "4").get("阅读中")
    assert len(db.rows("情报库")) == 5


def test_instructions_to_check_replication_are_not_evidence_of_replication():
    db = Store()
    db.put(
        "情报库",
        "ml",
        **item("mlcommons", "MLPerf methodology update", "ml", 证据角色="复测"),
    )
    db.put(
        "情报库",
        "comic",
        **{
            **item("simon-willison", "Internet comics", "comic"),
            "摘要": "A cartoon. Tags: ai, llms",
        },
    )
    db.put(
        "情报库",
        "ls",
        **{
            **item("latent-main", "Building AI agent evals", "episode"),
            "摘要": "A conversation about Terminal-Bench.",
        },
    )
    intake.annotate(db)
    reading.refresh(db)
    assert db.require("情报库", "ml")["证据角色"] == "一手"
    assert db.require("情报库", "ml")["情报分类"] == "评测研究"
    assert db.require("情报库", "ls")["评测"] == "Terminal-Bench"
    assert not db.require("情报库", "comic").get("阅读中")
