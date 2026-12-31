import pytest

from hm import intake, translation
from hm.store import Store, uid

ARTICLE = {"标题": "A public benchmark study: Claude vs Gemini", "摘要": "Researchers evaluated several models on a public benchmark dataset.",
           "原始链接": "https://metr.org/blog/study", "发布时间": "2026-12-17T12:00:00+08:00"}


def collect(db, monkeypatch, article=ARTICLE, source="metr-blog"):
    intake.seed(db)
    monkeypatch.setattr("hm.collect.fetch", lambda _: ([article], []))
    intake.collect(db, True, source)


def test_fresh_must_be_from_public_fetch(monkeypatch):
    monkeypatch.setattr(intake, "now", lambda: "2026-12-18T15:00:00+08:00")
    db = Store()
    db.put("情报库", "forged", **ARTICLE, 信源编号="metr-blog", 采集方式="自动")
    assert translation.candidates(db) == []
    collect(db, monkeypatch)
    rows = translation.candidates(db)
    assert len(rows) == 1 and rows[0]["标题"] == ARTICLE["标题"]


def test_chinese_source_excerpt_without_chinese_title_still_needs_translation(monkeypatch):
    monkeypatch.setattr(intake, "now", lambda: "2026-12-18T15:00:00+08:00")
    db = Store()
    article = {**ARTICLE, "摘要": "研究人员使用公开基准数据集评测多个模型，并报告各模型在不同任务中的表现和评估方法。"}
    collect(db, monkeypatch, article)
    rows = translation.candidates(db)
    assert len(rows) == 1 and rows[0]["标题"] == article["标题"]


@pytest.mark.parametrize("field", ["备注", "我的想法", "晚上聊", "附件", "收件编号", "跑分编号", "笔记待聊"])
def test_old_private_markers_block(monkeypatch, field):
    monkeypatch.setattr(intake, "now", lambda: "2026-12-19T20:00:00+08:00")
    db = Store()
    key = uid("I", intake.canonical(ARTICLE["原始链接"]))
    # Store's attachment field is read-only, so emulate a remote row.
    db.data["情报库"] = {key: {**ARTICLE, "编号": key, "信源编号": "metr-blog", "采集方式": "自动", "采集时间": "2026-12-18T12:00:00+08:00", field: "private"}}
    collect(db, monkeypatch)
    assert translation.candidates(db) == []


def test_old_only_idle_recent_and_exact_match(monkeypatch):
    clock = ["2026-12-18T15:00:00+08:00"]
    monkeypatch.setattr(intake, "now", lambda: clock[0])
    db = Store()
    collect(db, monkeypatch)
    db.save()
    collect(db, monkeypatch)
    assert len(translation.candidates(db)) == 1
    clock[0] = "2026-12-19T20:00:00+08:00"
    collect(db, monkeypatch)
    assert len(translation.candidates(db)) == 1
    key = uid("I", intake.canonical(ARTICLE["原始链接"]))
    db.data["情报库"][key]["摘要"] = "用户修改的摘要"
    assert not translation.candidates(db)
    clock[0] = "2026-12-27T20:00:00+08:00"
    db.data["情报库"][key]["摘要"] = ARTICLE["摘要"]
    assert not translation.candidates(db)


def test_domains_are_exact_and_hn_external_not_allowed():
    for url in ("https://evilmetr.org/x", "https://metr.org.evil.test/x", "https://user@metr.org/x"):
        assert not translation._trusted({"信源编号": "metr-blog", "原始链接": url})
    assert not translation._trusted({"信源编号": "hn", "原始链接": "https://example.com/story"})
    assert translation._trusted({"信源编号": "hn", "原始链接": "https://news.ycombinator.com/item?id=1"})
    assert not translation._trusted({"信源编号": "osworld", "原始链接": "https://github.com/other/project/releases/a"})


def test_cache_reuses_only_verified_public_rows():
    from hm import flash

    db = Store()
    text = "Researchers evaluated several models on a public benchmark dataset."
    source = {**ARTICLE, "摘要": text, "信源编号": "metr-blog", "采集方式": "自动",
              "中文标题": "公开基准评测", "中文摘要": "研究人员使用公开基准数据集评测多个模型。",
              "事实摘录": text, "摘要状态": "机器摘录，待核实"}
    db.put("情报库", "cached", **source)
    _, article = flash.payload(source)
    assert translation.cache_get(db, article)["中文标题"] == "公开基准评测"
    db.put("情报库", "cached", 备注="作者笔记")
    assert translation.cache_get(db, article) is None
    assert not db.changes.get("工作台")
    fields = {k: source[k] for k in ("中文标题", "中文摘要", "事实摘录", "摘要状态")}
    translation.cache_put(db, article, fields)
    assert translation.cache_get(db, article)["中文标题"] == "公开基准评测"
    assert not db.changes.get("工作台")


def test_all_configured_public_article_sources_have_restricted_destinations():
    for source in intake.config():
        if source["kind"] not in ("rss", "hn", "papers", "models") or source["id"] in translation.HOSTS:
            continue
        assert source["kind"] == "rss" and isinstance(source.get("hosts"), list)
        for host in translation._configured_hosts(source["id"]):
            assert translation._trusted({"信源编号": source["id"], "原始链接": f"https://{host}/article"})
            assert not translation._trusted({"信源编号": source["id"], "原始链接": f"https://sub.{host}/article"})
    assert translation._trusted({"信源编号": "claude-code", "原始链接": "https://github.com/anthropics/claude-code/releases/tag/v1"})
    assert not translation._trusted({"信源编号": "claude-code", "原始链接": "https://github.com/other/project/releases/tag/v1"})
    assert translation._trusted({"信源编号": "zai-hf", "原始链接": "https://huggingface.co/zai-org/model"})
    assert not translation._trusted({"信源编号": "zai-hf", "原始链接": "https://huggingface.co/other/model"})


def test_pending_uses_only_enabled_public_source_and_complete_sentences(monkeypatch):
    from hm import digest, flash
    monkeypatch.setattr(intake, "now", lambda: "2026-12-19T20:00:00+08:00")
    record = {**ARTICLE, "摘要": ARTICLE["摘要"] + " Unfinished …"}
    db = Store()
    collect(db, monkeypatch, record)
    key = db.rows("情报库")[0]["编号"]
    db.put("情报库", key, 阅读中=True, 摘要状态=digest.caution(record["摘要"]))
    db.put("信源库", "metr-blog", 地址="https://example.invalid/private")
    db._translation_collected = []
    requests = []
    def fetch(source):
        requests.append(source["url"])
        return [record, {**ARTICLE, "原始链接": "https://metr.org/other"}], []
    monkeypatch.setattr("hm.collect.fetch", fetch)
    assert translation.refresh_pending(db)["源数"] == 1
    row, = translation.candidates(db)
    assert row["_old"] and row["编号"] == key
    assert flash.payload(row)[1]["片段"] == ARTICLE["摘要"]
    assert translation.refresh_pending(db)["源数"] == 0
    db._translation_collected = []
    db.put("信源库", "metr-blog", 启用=False)
    assert translation.refresh_pending(db)["源数"] == 0
    db.put("信源库", "metr-blog", 启用=True)
    db.put("情报库", key, 我的想法="想法")
    assert translation.refresh_pending(db)["源数"] == 0
    assert requests == [next(r["url"] for r in intake.config() if r["id"] == "metr-blog")]
    db.put("情报库", key, 阅读中=False, 我的想法="")
    assert translation.refresh_pending(db, set())["源数"] == 1


def test_daytime_backfill_still_needs_a_recent_exact_public_match(monkeypatch):
    monkeypatch.setattr(intake, "now", lambda: "2026-12-18T15:00:00+08:00")
    db = Store()
    collect(db, monkeypatch)
    key = db.rows("情报库")[0]["编号"]
    db.save()
    collect(db, monkeypatch)
    assert [row["编号"] for row in translation.candidates(db)] == [key]
    db.put("情报库", key, 采集时间=intake.now(), 我的想法="私密")
    assert not translation.candidates(db)


def test_release_has_product_name_and_evidence_even_without_terminal_period():
    from hm import flash
    row = dict(标题="v2.1.355", 信源编号="claude-code",
               原始链接="https://github.com/anthropics/claude-code/releases/tag/v2.1.355",
               摘要="What's changed Bug fixes and reliability improvements")
    _, payload = flash.payload(row)
    assert payload == {"标题": "Claude Code v2.1.355", "片段": row["摘要"]}
    assert not flash.payload(dict(row, 原始链接="https://github.com/untrusted/other/releases/tag/v1"))
    assert not flash.payload(dict(row, 摘要=row["摘要"] + "…"))
    assert not flash.payload(dict(row, 摘要=row["摘要"] + " https://example.org"))


def test_revision_refetch_uses_correct_article_identity(monkeypatch):
    monkeypatch.setattr(intake, "now", lambda: "2026-12-19T20:00:00+08:00")
    revised = {**ARTICLE, "标题": "Correction v2.1: Claude vs Gemini benchmark study"}
    assert intake.article_id(revised) != intake.article_id(ARTICLE)
    db = Store()
    collect(db, monkeypatch, revised)
    key = intake.article_id(revised)
    assert db.get("情报库", key)
    db._translation_collected = []
    monkeypatch.setattr("hm.collect.fetch", lambda _: ([ARTICLE, revised], []))
    result = translation.refresh_pending(db)
    assert result["源数"] == 1
    assert [row["编号"] for row in translation.candidates(db)] == [key]


def test_recheck_rotates_sources_and_never_fetches_expired(monkeypatch):
    clock = ["2026-12-19T20:00:00+08:00"]
    monkeypatch.setattr(intake, "now", lambda: clock[0])
    db = Store()
    intake.seed(db)
    sources = [s for s in intake.config() if s["id"] in ("metr-blog", "openai", "deepmind-blog", "arcp")]
    links = {s["id"]: "https://" + translation.HOSTS[s["id"]] + "/test" for s in sources}
    for source in sources:
        row = {**ARTICLE, "原始链接": links[source["id"]], "信源编号": source["id"], "采集方式": "自动", "采集时间": clock[0]}
        db.put("情报库", intake.article_id(row), **row)
    expired = {**ARTICLE, "原始链接": "https://metr.org/expired", "发布时间": "2026-12-01T00:00:00+08:00", "信源编号": "metr-blog", "采集方式": "自动"}
    db.put("情报库", intake.article_id(expired), **expired)
    calls = []
    def fetch(source):
        calls.append(source["id"])
        return [], []
    monkeypatch.setattr("hm.collect.fetch", fetch)
    first = translation.refresh_pending(db)
    clock[0] = "2026-12-19T22:00:00+08:00"
    second = translation.refresh_pending(db)
    assert first["待核对"] == second["待核对"] == 4
    assert set(calls) == set(links)
    calls.clear()
    assert translation.refresh_pending(db, all_sources=True)["源数"] == 4
    assert set(calls) == set(links)


@pytest.mark.parametrize("why", ["中文或证据校验未通过", "请求超时", "HTTP 503", "HTTP 429"])
def test_only_recoverable_status_can_reenter_queue(monkeypatch, why):
    monkeypatch.setattr(intake, "now", lambda: "2026-12-18T15:00:00+08:00")
    db = Store()
    collect(db, monkeypatch)
    key = db.rows("情报库")[0]["编号"]
    db.put("情报库", key, 摘要状态=why + "，原文已保留")
    db._translation_collected *= 2
    assert len(translation.candidates(db)) == 1
    for status in ["用量未验证", "HTTP 401", "手工标记", "HTTP 403"]:
        db.put("情报库", key, 摘要状态=status + "，原文已保留")
        assert translation.candidates(db) == []
