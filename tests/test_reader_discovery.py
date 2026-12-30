"""由 01 原始英文情报经飞书双榜到公开读报，核对可见字段和重试行为。"""
import json

import pytest

from hm import board_library as lib, board_sources, board_sync, intake, layout, mobile
from hm import public_feed, public_reader, public_ranks, reasons, research_queue
from tests.test_board_evidence import row
from tests.test_board_library import MODEL, STAMP, Workspace
from tests.test_board_sources import OFFICIAL


class ResearchWorkspace(Workspace):
    def write(self, name, rows):
        if name != lib.NEWS:
            return super().write(name, rows)
        for change in rows:
            assert set(change) <= {"_rid", *lib.NEWS_FIELDS, "中文摘要", "中文标题", "摘要状态",
                                   "摘要", "原文摘要", "手机速读"}
            self.writes.append(change)
            next(r for r in self.data[name] if change["_rid"] == r["_rid"]).update(change)


def workspace(monkeypatch):
    api = ResearchWorkspace()
    api.data[lib.SOURCES] = [{"编号": "arxiv-evals", "启用": True}]
    api.data[lib.NEWS] = [row(
        _rid="recPrivate", 信源编号="arxiv-evals", 原始链接=reasons.AAC_URL,
        标题="AAC-Bench: Benchmarking Audio as Context for Proactive Voice Agents",
        摘要="We introduce AAC-Bench, a benchmark of 2254 speech clips. Gemini scores 45.8 versus 55.6 for MiMo.",
        中文标题=reasons.AAC_OLD_TITLE, 中文摘要=reasons.AAC_OLD_SUMMARY,
        我的想法="仅供主编创作", 晚上聊=True)]
    monkeypatch.setattr(intake, "now", lambda: STAMP)
    monkeypatch.setattr(board_sync, "due", lambda *args: False)
    monkeypatch.setattr(board_sources, "get", lambda url: OFFICIAL)
    return api


def publish(api, path):
    rows = layout.Remote(api).read("情报库")
    feed = public_reader.validate(public_feed.public_feed(mobile.export(rows, comparisons_only=True)))
    data = board_sync.from_feishu(api)
    path.mkdir(parents=True, exist_ok=True)
    (path / "public.json").write_text(json.dumps(feed, ensure_ascii=False), encoding="utf8")
    (path / "standings.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    return feed


def test_projection_and_repeat(monkeypatch, tmp_path):
    api = workspace(monkeypatch)
    before = api.data[lib.NEWS][0]["摘要"]
    stats = lib.sync(api, verify=True)
    assert stats["AAC模型数"] == 7 and stats["新收录"] == stats["关联新闻"] == 1
    assert api.data[MODEL][-1][board_sync.RESEARCH] and not api.data[MODEL][-1].get(board_sync.AUTO)
    news = api.data[lib.NEWS][0]
    assert news["关联榜单"] == "AAC-Bench" and not news.get("新榜线索")
    assert news["原文摘要"] == before and news["摘要"] == news["中文摘要"] == reasons.AAC_SUMMARY
    assert news["我的想法"] == "仅供主编创作" and news["晚上聊"] is True
    assert news["推荐理由"] == reasons.AAC_REASON
    api.writes.clear()
    assert not lib.sync(api)["新收录"] and not api.writes
    feed = publish(api, tmp_path)
    assert all(s not in str(feed) for s in ("仅供主编创作", "recPrivate", "fingerprint", "入榜记录"))
    index = public_reader._index(tmp_path / "public.json")
    page = public_reader._page(index, "")
    assert not public_reader._links(page, {})["events"][0]["sources"][0].get("boards")
    cat = public_reader._catalog(tmp_path / "standings.json")
    public = public_reader._links(page, cat)["events"][0]["sources"][0]
    assert public["reason"] == reasons.AAC_REASON and "board_ids" not in public
    assert public["boards"] == [dict(id="auto-aac-bench", kind="models", name="AAC-Bench", count=7)]
    html = public_ranks.rank_html("models", snapshot=tmp_path / "standings.json", related=public_reader._related(index))
    assert "MiMo-V2.6-Flash" in html and reasons.AAC_TITLE in html and "全部排名" in html
    feed["events"][0]["sources"][0]["board_ids"] = ["https://example.org/"]
    with pytest.raises(ValueError):
        public_reader.validate(feed)


def test_unverified_table_recovers_and_private_rows_stay_out(monkeypatch):
    api = workspace(monkeypatch)
    calls = []
    def bad(url):
        calls.append(url)
        return "no data"
    monkeypatch.setattr(board_sources, "get", bad)
    assert not lib.sync(api)["新收录"]
    news = api.data[lib.NEWS][0]
    assert news["新榜线索"] and research_queue.read_note(news).get("missing")
    assert not lib.sync(api)["查证线索"] and len(calls) == 1
    monkeypatch.setattr(board_sources, "get", lambda url: OFFICIAL)
    monkeypatch.setattr(intake, "now", lambda: "2026-12-29T19:00:00+08:00")
    assert lib.sync(api)["新收录"] == 1 and not news["新榜线索"]
    assert not research_queue.read_note(news).get("missing")
    for kw in [dict(采集方式="手动"), dict(收件编号="private"), dict(筛选反馈="不相关")]:
        assert not research_queue._source(dict(news, **kw))


def test_new_parser_checks_misses_without_reopening_verified_rows(monkeypatch):
    api = workspace(monkeypatch)
    news = api.data[lib.NEWS][0]
    _, progress, _ = research_queue.offer([news], {"arxiv-evals"}, STAMP)
    progress["a"].pop("parser")
    news["入榜记录"] = research_queue.status(news, [], progress["a"], {}, STAMP)
    assert lib.sync(api)["新收录"] == 1
    note = research_queue.read_note(news)
    note.pop("parser")
    news["入榜记录"] = json.dumps(note)
    assert lib.sync(api)["查证线索"] == 0
