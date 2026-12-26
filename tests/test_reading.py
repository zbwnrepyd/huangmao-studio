from datetime import datetime, timezone
import pytest

@pytest.fixture(autouse=True)
def reading_clock(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 18, 12, tzinfo=timezone.utc)
    monkeypatch.setattr("hm.reading.datetime", Clock)

import json
from hm import reading, desk, work, intake
from hm.store import Store
from tests.test_flash import article


def test_reading_projection_and_handoff_with_no_key():
    db = Store()
    for i in range(16):
        db.put(
            "情报库",
            str(i),
            **article(i, 事件编号=str(i), 发布时间=f"2026-12-{i + 1:02d}"),
        )
    db.put(
        "情报库", "15", 中文标题="中文名", 中文摘要="中文摘要片段", 事实摘录="原文证据"
    )
    db.put("情报库", "14", 事件编号="15")
    db.put("情报库", "13", 采集方式="自动+人工", 收件编号="m")
    db.put("情报库", "0", 晚上聊=True)
    db.put("情报库", "14", 我的想法="是否控制了工具变量？")
    assert reading.refresh(db) == 15
    assert not db.get("情报库", "14").get("阅读中")
    assert db.get("情报库", "13")["阅读中"]
    assert "中文名" in db.get("情报库", "15")["手机速读"]
    assert "原文片段" in db.get("情报库", "12")["手机速读"]
    db.save()
    reading.refresh(db)
    assert not db.changes
    for i in range(6):
        db.put("选题库", "t" + str(i), 情报编号=str(i), 状态="待处理", 题目="测试")
    db.save()
    result = desk.today(db)
    assert result["晚上聊"][0]["关联选题"] == ["t0"]
    assert result["旧笔记回看"][0]["我的想法"] == "是否控制了工具变量？"
    assert len(result["候选"]) == 4
    assert not any(t["编号"] == "t0" for t in result["候选"])
    assert not db.changes
    reading.done(db, "14")
    assert len(desk.today(db)["晚上聊"]) == 1
    assert db.get("情报库", "14")["我的想法"] == "是否控制了工具变量？"
    db.put("情报库", "14", 我的想法="又有新想法")
    assert len(desk.today(db)["晚上聊"]) == 1
    db.put("情报库", "14", 晚上聊=True)
    assert len(desk.today(db)["晚上聊"]) == 2
    db.put("情报库", "0", 我的想法="保密：内部数据")
    assert "内部数据" not in json.dumps(desk.today(db), ensure_ascii=False)
    assert "内部数据" not in json.dumps(work.brief(db), ensure_ascii=False)


def test_no_duplicate_or_gone_when_selected():
    db = Store()
    db.put("情报库", "fresh", **article(状态="已提案"), 晚上聊=True)
    assert reading.refresh(db) == 1
    reading.done(db, "fresh")
    assert not reading.evening(db)
    assert db.get("情报库", "fresh")["状态"] == "已提案"


def test_mobile_card_orders_content_and_preserves_limitations():
    row = dict(中文标题="新模型GPT-4发布", 中文摘要="模型在SWE-bench达到50%。结果受工具配置影响，不能直接比较。第二步进行人工复核。", 摘要="source", 信源编号="vendor", 信源角色="厂商", 发布时间="2026-12-20T07:56:00+08:00", 采集时间="2026-12-20T05:21:00Z")
    card = reading._card(row, {"vendor": "厂商官网"})
    assert card == ("新模型 GPT-4 发布\n\n模型在 SWE-bench 达到50%。结果受工具配置影响，不能直接比较。第二步进行人工复核。"
                    "\n\n厂商官网 · 厂商自报\n12月20日 07:56 发布 · 13:21 收录（北京时间）")
    assert row["中文标题"] == "新模型GPT-4发布"


def test_mobile_card_missing_dates_and_english_incomplete():
    row = dict(标题="Original title", 摘要="An unfinished sentence without an ending", 信源编号="src", 证据角色="独立解读", 信源角色="独立观点")
    card = reading._card(row, {"src": "Source"})
    assert card == "Original title\n\n待译 · 请查看原文。\n\nSource · 独立观点\n发布时间未披露 · 收录时间未披露（北京时间）"
    row["摘要"] = "First complete sentence. " + "Long unfinished text " * 30
    assert "First complete sentence." in reading._card(row, {})
    assert "Long unfinished" not in reading._card(row, {})


def test_mobile_card_cross_day_and_url_spacing():
    row = dict(标题="中文标题", 中文摘要="访问https://example.org/模型查看GPT-4。", 发布时间="2026-12-19T23:59:00+08:00", 采集时间="2026-12-20T00:01:00+08:00")
    card = reading._card(row, {})
    assert "https://example.org/模型查看GPT-4。" in card
    assert "12月19日 23:59 发布 · 12月20日 00:01 收录" in card


def test_mobile_card_real_source_and_long_english_sentence():
    row = dict(标题="English title", 摘要="A" * 181 + ".", 信源编号="simon-willison", 信源角色="独立分析", 证据角色="独立解读", 发布时间="2020-01-01", 采集时间="2026-12-18T19:00:00+08:00")
    card = reading._card(row, {"simon-willison": "Simon Willison 独立观点"})
    assert "Simon Willison · 独立观点" in card
    assert "独立解读" not in card
    assert "待译 · 请查看原文。" in card and "A" * 100 not in card
    assert "2020年1月1日 发布 · 2026年12月18日 19:00 收录" in card


def test_mobile_card_native_chinese_keeps_two_sentences_and_limitation():
    row = dict(标题="中文标题", 摘要="团队公布了结果。研究人员进行了人工复核。还开展了另一项实验。结果不能直接比较。")
    card = reading._card(row, {})
    assert row["摘要"] in card


def test_mobile_card_safe_reflow_and_related_count():
    row = article(中文标题="中文标题", 中文摘要="公开摘要。", 手机速读="旧内容\n另有 2 条相关记录，展开「同题来源」查看。", 我的想法="私人想法", 备注="私人备注")
    card = reading.mobile_card(row, {})
    assert card.endswith("另有 2 条相关记录，展开「同题来源」查看。")
    assert "私人" not in card and "旧内容" not in card
    assert not reading.mobile_card({**row, "原始链接": "http://example.org"}, {})
    manual = dict(采集方式="人工", 收件编号="m", 备注="私人备注")
    assert reading.mobile_card(manual, {}) == "人工投稿\n\n点开原记录查看。\n\n发布时间未披露 · 收录时间未披露（北京时间）"


def test_verified_note_is_limited_to_matching_automatic_source():
    url = "https://simonwillison.net/2026/Dec/19/datasette-io/"
    row = article(原始链接=url, 信源编号="simon-willison")
    original = row.copy()
    card = reading.mobile_card(row, {})
    assert "Claude Code 把视频做成了图文教程" in card
    assert "他看过预览，确认后才发布。" in card
    assert row == original
    for changed in ({"采集方式": "人工"}, {"信源编号": "other"}, {"原始链接": url + "?x=1"}, {"摘要状态": "本地编译，待核实"}, {"摘要状态": "", "中文摘要": "人工修改。"}):
        assert "把视频做成了图文教程" not in reading.mobile_card({**row, **changed}, {})
    db = Store()
    db.put("情报库", "verified", **row)
    reading.refresh(db)
    saved = db.get("情报库", "verified")
    names = {s["id"]: s["name"] for s in intake.config()}
    assert saved["手机速读"] == reading.mobile_card(row, names)
    assert saved["中文摘要"] and saved["原始链接"] == url


def test_missing_reading_notes_do_not_block(monkeypatch, tmp_path):
    monkeypatch.setattr(reading, "__file__", str(tmp_path / "hm" / "reading.py"))
    row = article(原始链接="https://simonwillison.net/2026/Dec/19/datasette-io/", 信源编号="simon-willison")
    assert reading.mobile_card(row, {})


def test_verified_old_draft_fingerprint_is_exact_and_cached(monkeypatch, tmp_path):
    import hashlib
    path = tmp_path / "registry"
    path.mkdir()
    url = "https://example.org/article"
    fingerprint = hashlib.sha256("原有标题\n原有，摘要。".encode()).hexdigest()
    (path / "reading-notes.json").write_text(json.dumps({url: {"信源编号": "src", "标题": "校订标题", "正文": "校订正文。", "原文出处": url, "旧稿指纹": fingerprint}}), encoding="utf-8")
    monkeypatch.setattr(reading, "__file__", str(tmp_path / "hm" / "reading.py"))
    row = article(原始链接=url, 信源编号="src", 中文标题="原有 标题", 中文摘要="原有、摘要。", 摘要状态="本地编译，待核实")
    assert "校订正文" in reading.mobile_card(row, {})
    for changed in ({"中文摘要": "原有、摘要。修改"}, {"信源编号": "another"}, {"采集方式": "人工"}, {"摘要状态": "人工编辑"}):
        assert "校订正文" not in reading.mobile_card({**row, **changed}, {})
    (path / "reading-notes.json").unlink()
    assert "校订正文" in reading.mobile_card(row, {})


@pytest.mark.parametrize("status", ["中文或证据校验未通过，原文已保留", "仅据来源片段整理，完整上下文请查看原文。"])
def test_verified_note_failed_status_and_coverage(status):
    url = "https://simonwillison.net/2026/Dec/19/datasette-io/"
    row = article(原始链接=url, 信源编号="simon-willison", 摘要状态=status, 阅读中=True)
    assert reading._reading_note(row)
    for fields in ({"中文摘要": "已有中文摘要"}, {"中文标题": "已有中文标题"}, {"事实摘录": "已有证据"}, {"采集方式": "人工"}, {"信源编号": "other"}):
        assert reading._reading_note({**row, **fields}) is None
    db = Store()
    db.put("情报库", "x", **row)
    assert reading.summary_coverage(db) == (0, 1)
    db.put("情报库", "x", 手机速读=reading.mobile_card(row, {}))
    assert reading.summary_coverage(db) == (1, 1)
    db.put("情报库", "x", 手机速读="旧卡")
    assert reading.summary_coverage(db) == (0, 1)


def test_translation_candidates_skip_verified_notes(monkeypatch):
    from hm import translation
    url = "https://simonwillison.net/2026/Dec/19/datasette-io/"
    row = article(原始链接=url, 信源编号="simon-willison", 摘要="A sufficiently long public source description to translate.", 编号="x")
    db = Store()
    db.put("情报库", "x", **{k: v for k, v in row.items() if k != "编号"})
    db._translation_collected = [{**row, "_old": False}]
    monkeypatch.setattr(intake, "now", lambda: "2026-12-18T15:00:00+08:00")
    assert translation.candidates(db) == []
    db.data["情报库"]["x"]["原始链接"] = url + "other"
    db._translation_collected[0]["原始链接"] = url + "other"
    assert len(translation.candidates(db)) == 1


def test_evening_uses_displayed_verified_note_without_mutation():
    url = "https://simonwillison.net/2026/Dec/19/datasette-io/"
    row = article(原始链接=url, 信源编号="simon-willison", 晚上聊=True)
    row["手机速读"] = reading.mobile_card(row, {})
    db = Store()
    db.put("情报库", "x", **row)
    db.save()
    before = db.get("情报库", "x").copy()
    item, = reading.evening(db)
    assert item["标题"] == "Claude Code 把视频做成了图文教程"
    assert "确认后才发布" in item["中文摘要"]
    assert item["补充出处"] == "https://datasette.io/videos/day-19-how-datasette-io-works?t=305"
    assert item["原始链接"] == url
    assert db.get("情报库", "x") == before and not db.changes
    db.put("情报库", "x", 手机速读="旧卡")
    assert "确认后才发布" in reading.evening(db)[0]["中文摘要"]
    assert "补充出处" not in reading.evening(db)[0]
    db.put("情报库", "x", 手机速读=row["手机速读"], 我的想法="保密：内部资料")
    assert "内部资料" not in json.dumps(reading.evening(db), ensure_ascii=False)
    assert "补充出处" not in reading.evening(db)[0]


def test_repair_reuses_only_safe_current_content_and_is_idempotent():
    url = "https://simonwillison.net/2026/Dec/19/datasette-io/"
    db = Store()
    db.put("情报库", "note", **article(原始链接=url, 信源编号="simon-willison", 阅读中=True))
    db.put("情报库", "private", **article(原始链接=url, 信源编号="simon-willison", 阅读中=True, 我的想法="保密"))
    db.put("情报库", "hidden", **article(原始链接=url, 信源编号="simon-willison", 阅读中=False))
    db.put("情报库", "human", **article(原始链接=url, 信源编号="simon-willison", 阅读中=True,
                                    中文标题="人工修改标题", 中文摘要="人工修改内容完整。", 摘要状态="机器摘录，待核实"))
    db.save()
    before_private = db.get("情报库", "private").copy()
    result = reading.repair(db)
    assert result["补齐中文"] == 1
    assert "确认后才发布" in db.get("情报库", "note")["中文摘要"]
    assert db.get("情报库", "private") == before_private
    assert not db.get("情报库", "hidden").get("中文摘要")
    assert db.get("情报库", "human")["中文摘要"] == "人工修改内容完整。"
    db.save()
    assert reading.repair(db) == {"更新": 0, "补齐中文": 0}
    assert not db.changes


def test_coverage_requires_visible_complete_independent_pair():
    db = Store()
    row = article(标题="中文标题", 摘要="这是一段完整的公开摘要。", 阅读中=True)
    row["手机速读"] = reading.mobile_card(row, {})
    db.put("情报库", "good", **row)
    db.put("情报库", "same", **article(标题="重复标题", 中文标题="重复标题", 中文摘要="重复标题。", 阅读中=True))
    db.put("情报库", "missing", **article(标题="缺失摘要", 中文摘要="内容未完成", 阅读中=True))
    db.put("情报库", "manual", 采集方式="人工", 阅读中=True)
    report = reading.coverage_report(db)
    assert report["有效"] == 1 and report["阅读中总数"] == 3
    assert sum(report["待补原因"].values()) == 2
    assert reading.summary_coverage(db) == (1, 3)


def test_repair_never_upgrades_unapproved_summary_or_copies_long_original():
    db = Store()
    raw = "研究人员正在测试多个模型的输出。" * 20 + "结论仅适用于小样本。"
    db.put("情报库", "native", **article(标题="中文原题", 摘要=raw, 阅读中=True))
    db.put("情报库", "human", **article(标题="中文原题", 中文摘要="用户自行编辑的内容。", 阅读中=True))
    reading.repair(db)
    summary = db.require("情报库", "native")["中文摘要"]
    assert len(summary) <= 180 and summary.endswith("结论仅适用于小样本。")
    assert not db.require("情报库", "human").get("摘要状态")
