import json

import pytest

from hm import collect, intake
from hm.store import Store


def test_directory_across_runs(monkeypatch, tmp_path):
    # 旧文、无日期旧条目不可在下一次轮询或短暂消失后刷屏。
    source = next(s for s in intake.config() if s["id"] == "aa-articles")
    monkeypatch.setattr(intake, "config", lambda: [source])
    monkeypatch.setattr(intake, "now", lambda: "2026-12-22T12:00:00+08:00")
    monkeypatch.setattr(collect, "_article_text", lambda _: "")
    db = Store(tmp_path / "db.json")
    intake.seed_sources(db)

    def run(html):
        monkeypatch.setattr(collect, "_download", lambda _: html.encode())
        return intake.collect(db, force=True)

    past = '<a href="/articles/past">old December 15, 2026</a>'
    undated = '<a href="/articles/no-date">old undated</a>'
    fresh = '<a href="/articles/fresh">today December 22, 2026</a>'
    assert not run(past + undated + fresh)
    assert [x["标题"] for x in db.rows("情报库")] == ["today"]
    db.save()
    db = Store(db.path)
    marker = db.require("信源库", source["id"])["上次目录"]
    assert run("<body></body>") == [source["id"]]
    assert db.require("信源库", source["id"])["上次目录"] == marker
    assert not run(past)
    html = undated + fresh + '<a href="/articles/next">new undated</a>'
    assert not run(html)
    assert not run(html)
    assert [x["标题"] for x in db.rows("情报库")] == ["today", "new undated"]
    assert not db.rows("情报库")[-1].get("发布时间")
    assert not db.rows("跑分档案")


@pytest.mark.parametrize("sid", ["drb-unified", "arena-image"])
def test_version_notices_preserve_history_and_do_not_assert_scores(sid, monkeypatch):
    source = next(s for s in intake.config() if s["id"] == sid)
    monkeypatch.setattr(intake, "config", lambda: [source])
    monkeypatch.setattr(intake, "now", lambda: "2026-12-22T12:00:00+08:00")
    db = Store()
    intake.seed_sources(db)
    for sha in ("a", "b", "b", "a"):
        date = "2026-12-22T01:00:00Z"
        data = [{"oid": sha * 40, "path": "text_to_image/latest-00000-of-00001.parquet",
                 "lastCommit": {"date": date}}] if sid == "arena-image" else {
                     "sha": sha * 40, "lastModified": date}
        monkeypatch.setattr(collect, "_download", lambda _: json.dumps(data).encode())
        assert not intake.collect(db, force=True)
        first = db.rows("情报库")[0]
        if not first.get("我的想法"):
            db.put("情报库", first["编号"], 我的想法="保留")
    first, second = db.rows("情报库")
    assert first["原始链接"] == second["原始链接"]
    assert first["我的想法"] == "保留" and not second.get("我的想法")
    assert "_revision" not in second and not db.rows("跑分档案")


def test_scheduled_collect_respects_feishu_blank_and_user_override(monkeypatch):
    db = Store()
    intake.seed_sources(db)
    db.require("信源库", "metr-blog").pop("启用")
    db.put("信源库", "openai", 启用=True)
    hits = []
    def fake(source):
        hits.append(source["id"])
        return [{"标题": "mock", "原始链接": "https://example.org/a"}], []
    monkeypatch.setattr(collect, "fetch", fake)
    assert not intake.collect(db, force=True)
    assert set(hits) == {s["id"] for s in intake.config() if s["enabled"]} - {"metr-blog"} | {"openai"}


def test_fresh_install_does_not_replay_legacy_rss(monkeypatch):
    streams = [s for s in intake.config() if s["id"] in ("arcp", "metr-blog")]
    monkeypatch.setattr(intake, "config", lambda: streams)
    monkeypatch.setattr(intake, "now", lambda: "2026-12-22T12:00:00+08:00")
    db = Store()
    intake.seed_sources(db)
    def feed(source):
        return [dict(标题="Past", 原始链接="https://example.org/old", 发布时间="2026-12-20"),
                dict(标题="New", 原始链接="https://example.org/" + source["id"], 发布时间="2026-12-22")], []
    monkeypatch.setattr(collect, "fetch", feed)
    for _ in range(2):
        assert not intake.collect(db, force=True)
        assert [r["标题"] for r in db.rows("情报库")] == ["New", "New"]
