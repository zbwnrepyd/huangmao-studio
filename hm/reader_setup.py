"""升级现有读报。默认只读，不改飞书原稿、个人标记、采集设置或预算。"""

import argparse
import copy
import hashlib
import json
import re
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

from . import digest, events, flash, intake, intel, layout, reading, screen, translation, views
from .feishu import Feishu, FeishuError
from .store import Store, uid


def run(api, apply=False, *, probe=False):
    table = layout.NAMES["情报库"]
    required = {table, layout.NAMES["信源库"], layout.NAMES["工作台"]}
    if not required.issubset(api.tables()):
        raise ValueError("缺少工作室数据表")
    db = Store(remote=layout.Remote(api))
    db.max_writes = 1000
    before = {r["编号"] for r in db.rows("情报库")}
    catalog = {s["id"] for s in intake.config()}
    added = 0
    if apply:
        api.setup({table: {"编号": 1, "研究对象": 1, "内容性质": 1},
                   layout.NAMES["信源库"]: {"编号": 1, "上次目录": 1}})
        intake.seed_sources(db, additions_only=True)
        added = len(db.changes.get("信源库", {}))
        intake.label_missing(db, limit=200)
        reading.refresh(db)
        db.save()
    # 所有计数均来自重新读取的表，不在日志中输出记录、私人字段和视图标识。
    db = Store(remote=layout.Remote(api))
    rows = db.rows("情报库")
    sources = {r["编号"]: r for r in db.rows("信源库")}
    enabled = sum(sources.get(s, {}).get("启用") is True for s in catalog)
    active = [r for r in rows if r.get("阅读中") is True]
    now = datetime.now(timezone.utc)
    recent = [r for r in active if (stamp := reading._collected(r)) and
              timedelta(0) <= now - stamp <= timedelta(hours=24)]
    fields = api._fields(api._table_path(table))
    valid = all(fields.get(k, {}).get("type") == 1 for k in ("研究对象", "内容性质"))
    try:
        db.require("工作台", flash.LEDGER + "-guard")
        flash._read(db.require("工作台", flash.LEDGER), date.fromisoformat(intake.now()[:10]))
        ledger_ok = True
    except (TypeError, ValueError, KeyError, IndexError):
        ledger_ok = False
    checks = views.rollout(api, apply=apply and valid, reader_only=True)
    verified = checks["verified"] == 3 and valid and before <= {r["编号"] for r in rows}
    cleanup = views.simplify(api, apply=apply and verified)
    path = api._table_path(table) + "/views"
    remaining = list(api._pages(path))
    count = len(remaining)
    extra = [v for v in remaining if v.get("view_name") not in ("随手记", "白天读报", "晚上聊", "全部情报", "接着看", "丢一条灵感", "今日读报", "今晚聊")]
    reevaluation = {}
    if probe:
        reevaluation = translation.refresh_pending(db)
        eligible = [r for r in db._translation_collected if translation.matches(db.get("情报库", r["编号"]), r)]
        reevaluation["公开原文一致"] = len(eligible)
        reevaluation["含可用完整句"] = sum(bool(flash.payload(r)) for r in eligible)
    return {
        "新增信源": added, "启用源": enabled, "未登记源": len(catalog - sources.keys()),
        "保留原记录": before <= {r["编号"] for r in rows}, "情报": len(rows),
        "阅读中": len(active), "近24小时": len(recent),
        "有中文摘要": sum(digest.chinese(r.get("中文摘要") or r.get("摘要")) for r in active),
        "已标对象": sum(bool(r.get("研究对象")) for r in active),
        "已标性质": sum(bool(r.get("内容性质")) for r in active),
        "预算账本可读": ledger_ok, "标签列": valid, "读报视图": checks,
        "旧视图": cleanup, "情报视图数": count,
        "额外首项": bool(extra and remaining[0] in extra),
        "额外通用表格": sum(v.get("view_name") in ("表格", "表格视图", "Grid", "默认视图") for v in extra),
        "公开源补译预检": reevaluation,
        "通过": verified and cleanup["入口齐全"] and not cleanup["失败"]
                and not catalog - sources.keys() and len(recent) == len(active) and ledger_ok,
    }



def mobile(api, apply=False):
    """只重排现有卡片，并在回读成功后迁移已有读报视图。"""
    table = layout.NAMES["情报库"]
    if table not in api.tables():
        raise ValueError("缺少情报中心")
    path = api._table_path(table)
    fields = api._fields(path)
    if fields.get("手机速读", {}).get("type") != 1:
        raise ValueError("手机速读字段类型不符")
    if "阅读链接" in fields and fields["阅读链接"].get("type") != 15:
        raise ValueError("阅读链接字段类型不符")
    db = Store(remote=layout.Remote(api))
    rows = db.rows("情报库")
    now = datetime.now(timezone.utc)
    current = [r for r in rows if r.get("阅读中") is True]
    old = [r for r in rows if r.get("阅读中") is not True and r.get("手机速读")
           and r.get("采集方式") == "自动" and reading._public(r)
           and (stamp := reading._collected(r)) and timedelta(0) <= now - stamp <= timedelta(days=7)]
    old.sort(key=lambda r: reading._collected(r), reverse=True)
    candidates = (current + old)[:500]
    names = {s["id"]: s["name"] for s in intake.config()}
    expected = {}
    for row in candidates:
        card = reading.mobile_card(row, names)
        if card and not row.get("_blank"):
            expected[row["编号"]] = (card, layout.public_link(row.get("原始链接")))
    updated = 0
    if apply:
        if "阅读链接" not in fields:
            api.setup({table: {"编号": 1, "阅读链接": 15}})
        for key, (card, link) in expected.items():
            row = db.require("情报库", key)
            if row.get("手机速读") != card or row.get("阅读链接") != link:
                # 即使卡片未变，也要触发链接投影；不回写任何其他字段。
                db.changes.setdefault("情报库", {})[key] = {
                    "编号": key, "_rid": row["_rid"], "手机速读": card}
        updated = len(db.changes.get("情报库", {}))
        db.max_writes = 500
        db.save()
    fresh = Store(remote=layout.Remote(api))
    after = fresh.rows("情报库")
    by_id = {r["编号"]: r for r in after}
    verified = 0
    cards_ok = True
    for key, (card, link) in expected.items():
        row = by_id.get(key, {})
        match = row.get("手机速读") == card and (row.get("阅读链接") or None) == link
        cards_ok = cards_ok and match
        verified += int(match and link is not None)
    # 附件可能包含每次读取都会变化的临时下载链接。
    ignored = {"手机速读", "阅读链接", "附件"}
    preserved = set(by_id) == {r["编号"] for r in rows} and all(key in by_id and
                    {k: v for k, v in row.items() if k not in ignored} ==
                    {k: v for k, v in by_id[key].items() if k not in ignored}
                    for row in rows for key in (row["编号"],))
    current_links_ok = all((by_id.get(r["编号"], {}).get("阅读链接") or None) == link
                           for r in current if (link := layout.public_link(r.get("原始链接"))))
    safe = cards_ok and preserved and current_links_ok
    checks = views.rollout(api, apply=apply and safe, mobile_only=True)
    coverage, total = reading.summary_coverage(fresh)
    pending = {"无正文": 0, "未通过校验": 0, "其他待译": 0}
    class OneRow:
        def __init__(self, row):
            self.row = row

        def rows(self, name):
            return [self.row]

    for row in after:
        if row.get("阅读中") is not True or row.get("采集方式") != "自动":
            continue
        if reading.summary_coverage(OneRow(row))[0]:
            continue
        if not str(row.get("摘要") or "").strip():
            reason = "无正文"
        elif "校验未通过" in str(row.get("摘要状态") or ""):
            reason = "未通过校验"
        else:
            reason = "其他待译"
        pending[reason] += 1
    notes = reading._reading_notes(Path(__file__).resolve().parents[1] / "registry" / "reading-notes.json")
    hits = successes = 0
    for row in rows:
        note = notes.get(row.get("原始链接"))
        if not isinstance(note, dict) or not note.get("旧稿指纹"):
            continue
        normalized = (re.sub(r"\s+", "", str(row.get(k) or "")).replace("、", "，")
                      for k in ("中文标题", "中文摘要"))
        fingerprint = hashlib.sha256("\n".join(normalized).encode("utf-8")).hexdigest()
        if fingerprint != note["旧稿指纹"] or reading._reading_note(row) != note:
            continue
        hits += 1
        card = by_id.get(row["编号"], {}).get("手机速读") or ""
        successes += int(reading._spacing(note["标题"]) in card and reading._spacing(note["正文"]) in card)
    corrected = sum(bool((note := reading._reading_note(r)) and
                         reading._spacing(note["正文"]) in (r.get("手机速读") or ""))
                    for r in after if r.get("阅读中") is True)
    return {"处理量": len(expected), "实际更新": updated, "已核验链接数": verified,
            "中文覆盖": {"有效": coverage, "总数": total}, "仍待译": pending, "读报数": len(current),
            "读报中已核原文校订": corrected, "旧稿命中数": hits, "旧稿成功数": successes,
            "记录保留": preserved, "卡片回读通过": cards_ok, "读报链接通过": current_links_ok,
            "视图回读": checks["verified"], "通过": safe and checks["verified"] == 1}


def source_rollout(api):
    """登记新增公开源，采集近一天内容并刷新读报，不改个人标记或视图。"""
    from .collect import fetch

    table = layout.NAMES["情报库"]
    if not {table, layout.NAMES["信源库"]}.issubset(api.tables()):
        raise ValueError("缺少工作室数据表")
    fields = api._fields(api._table_path(table))
    if fields.get("手机速读", {}).get("type") != 1 or fields.get("阅读链接", {}).get("type") != 15:
        raise ValueError("读报字段类型不符")
    db = Store(remote=layout.Remote(api))
    db.max_writes = 1000
    original = db.rows("情报库")
    before = {r["编号"] for r in original}
    private_fields = ("晚上聊", "我的想法", "筛选反馈", "笔记待聊", "学习内容", "接着看")
    private_before = {r["编号"]: tuple(r.get(k) for k in private_fields) for r in original}
    api.setup({layout.NAMES["信源库"]: {"编号": 1, "上次目录": 1}})
    existing = {r["编号"]: r for r in db.rows("信源库")}
    catalog = intake.config()
    new = [s for s in catalog if s["id"] not in existing and s.get("first_hours")]
    intake.seed_sources(db, additions_only=True)
    candidates = [s for s in catalog if s.get("first_hours") and
                  (row := db.get("信源库", s["id"])) and row.get("启用") is True and
                  not row.get("最近成功")]
    failed = []
    failure_types = {}
    success = 0
    sources_with_additions = 0
    stamp = intake.now()
    now = datetime.fromisoformat(stamp).astimezone(timezone.utc)
    for source in candidates:
        sid = source["id"]
        snapshot_data = copy.deepcopy(db.data.get("情报库", {}))
        snapshot_changes = copy.deepcopy(db.changes.get("情报库", {}))
        try:
            articles, scores = fetch(source)
            if scores:
                raise ValueError("新增源不支持榜单回灌")
            directory = None
            if source["kind"] == "curated":
                articles, directory = intake.directory_delta(articles, {}, stamp)
            accepted = []
            for article in articles:
                try:
                    dt = datetime.fromisoformat(article.get("发布时间") or "")
                    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
                    link = intake.canonical(article["原始链接"])
                except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
                    continue
                if now - timedelta(hours=24) <= dt <= now and not db.get("情报库", uid("I", link)):
                    accepted.append(article)
            if len({r["编号"] for r in db.rows("情报库")} - before) + len(accepted) > 500:
                raise OverflowError("单次入库超限")
            count, _ = intake.batch(db, source, accepted, [], stamp)
            sources_with_additions += int(count > 0)
            db.put("信源库", sid, 最近检查=stamp, 最近成功=stamp, 连续失败=0, 上次目录=directory,
                   连续无更新=0 if accepted else 1, 运行结果=f"新增情报 {len(accepted)}，新增跑分 0")
            success += 1
        except Exception as exc:
            db.data["情报库"] = snapshot_data
            db.changes["情报库"] = snapshot_changes
            failure_types[sid] = type(exc).__name__
            row = db.require("信源库", sid)
            db.put("信源库", sid, 最近检查=stamp,
                   连续失败=int(row.get("连续失败") or 0) + 1,
                   运行结果="采集失败 " + type(exc).__name__)
            failed.append(sid)
    # 基于完整上下文归组，只写本次新行，避免修改既有记录的分类。
    catalog_by_id = {s["id"]: s for s in catalog}
    context = [screen.enrich(row, catalog_by_id.get(row.get("信源编号"), {}))
               for row in db.rows("情报库") if row.get("信源编号")]
    for row in events.group(context):
        if row["编号"] in before:
            continue
        source = catalog_by_id.get(row.get("信源编号"), {})
        values = {k: row[k] for k in ("信源角色", "独立性", "证据角色", "事件编号", "关联事件") if row.get(k)}
        values["情报分类"] = intel.category(row, source)
        values.update({k: v for k, v in intel.labels(row, source).items() if v})
        db.put("情报库", row["编号"], **values)
    class ReaderStore:
        def __getattr__(self, name):
            return getattr(db, name)
        def put(self, table, key, **values):
            values.pop("笔记待聊", None)
            if values:
                return db.put(table, key, **values)
    groups = reading.refresh(ReaderStore())
    # 写入前仅允许新增情报和读报展示字段，避免覆盖旧的私人数据。
    allowed = {"编号", "_rid", "阅读中", "同题来源", "手机速读", "中文摘要", "中文标题", "事实摘录", "摘要状态"}
    for key, patch in db.changes.get("情报库", {}).items():
        if key in before and set(patch) - allowed:
            raise ValueError("旧记录包含非读报字段")
    added = len({r["编号"] for r in db.rows("情报库")} - before)
    db.save()
    fresh = Store(remote=layout.Remote(api))
    rows = fresh.rows("情报库")
    ids = {r["编号"] for r in rows}
    saved_source_rows = {r["编号"]: r for r in fresh.rows("信源库")}
    saved_sources = set(saved_source_rows)
    active = [r for r in rows if r.get("阅读中") is True]
    links_ok = all((r.get("阅读链接") or None) == layout.public_link(r.get("原始链接"))
                   for r in active if layout.public_link(r.get("原始链接")))
    by_id = {r["编号"]: r for r in rows}
    private_preserved = all(key in by_id and tuple(by_id[key].get(k) for k in private_fields) == values
                            for key, values in private_before.items())
    hints = ("待译", "摘要较长", "视频内容未译")
    def card_hint(row):
        return any(hint in str(row.get("手机速读") or "") for hint in hints)
    class OneRow:
        def __init__(self, row):
            self.row = row
        def rows(self, name):
            return [self.row]
    coverage = sum(reading.summary_coverage(OneRow(row))[0] and not card_hint(row)
                   for row in active)
    cards = sum(bool(str(r.get("手机速读") or "").strip()) for r in active)
    card_ok = cards == len(active) == groups
    host_ids = {s["id"] for s in catalog if "hosts" in s}
    enabled_total = sum(saved_source_rows.get(s["id"], {}).get("启用") is True for s in catalog)
    enabled_new = sum(saved_source_rows.get(sid, {}).get("启用") is True for sid in host_ids)
    successful_new = sum(bool(saved_source_rows.get(sid, {}).get("最近成功")) for sid in host_ids)
    public = [r for r in rows if reading._public(r) and r.get("标题") and
              r.get("筛选反馈") != "不相关" and r.get("状态") not in ("合并", "忽略") and
              (t := reading._collected(r)) and timedelta(0) <= datetime.now(timezone.utc) - t <= timedelta(hours=24)]
    collected_sources = {r.get("信源编号") for r in rows if r.get("信源编号") and
                         (t := reading._collected(r)) and
                         timedelta(0) <= datetime.now(timezone.utc) - t <= timedelta(hours=24)}
    multi = sum(len({intel.origin(r) for r in group if intel.origin(r)}) >= 2
                for group in intel.clusters(public))
    verified = before <= ids and {s["id"] for s in new} <= saved_sources and links_ok and private_preserved and card_ok
    return {"新增信源": len(new), "成功": success, "失败源": failed, "失败类别": failure_types,
            "有新增的源": sources_with_additions, "过去24小时采集来源数": len(collected_sources),
            "有效中文": coverage, "多源事件": multi,
            "启用信源": enabled_total, "新源总数": len(host_ids), "新源启用": enabled_new,
            "新源曾成功": successful_new, "需查看原文提示": sum(card_hint(r) for r in active),
            "同题来源组数": sum(bool(str(r.get("同题来源") or "").strip()) for r in active),
            "有效卡片": cards, "卡片及数量通过": card_ok,
            "私人标记保留": private_preserved,
            "真实新增": len(ids - before), "预期新增": added, "读报": len(active), "组数": groups,
            "记录保留": before <= ids, "链接通过": links_ok,
            "通过": verified and len(ids - before) == added and not failed}

def refresh_chinese(api):
    """仅将本批公开原文对应的机器摘录写到仍然空白的自动情报。"""
    from . import mobile as snapshot, public_feed
    fixes = {
        "https://labs.scale.com/leaderboard/prbench-legal": [
            "scale-leaderboards",
            "da26af9457671f9e583f3cf0346b56ca72e496f3d1087349f5e8c13c270a0463",
            "法律推理评测中，Muse Spark 1.3 得分领先 Claude Fable 5.1",
            "Scale Labs 的 PRBench 法律榜显示，在 xhigh 推理设置下，Muse Spark 1.3 得分为 61.23，Muse Spark Open 为 59.76，Claude Fable 5.1 为 58.81。该榜衡量法律任务中的专业推理能力。"
        ],
        "https://newsletter.pragmaticengineer.com/p/essay-challenge-part-2": [
            "pragmatic-engineer",
            "f77c262e5dd6fee6448c1be98935ece7c1cd9b16083c9241eb2a196069c7a05c",
            "工程师用 AI 如何改变工作？三篇征文获奖",
            "软件工程师围绕 AI 工具如何改变工作投稿近百篇。文章介绍了软件工厂、企业内部变化和资深工程师观察三个类别的获奖作品，每类奖金为2500美元。"
        ],
        "https://newsletter.pragmaticengineer.com/p/the-pragmatic-engineer-in-2026": [
            "pragmatic-engineer",
            "5b8c0ed5c60d4d177efb16b7e28062a320aacd58a4d2e8b68abaf93de6c3ae9a",
            "The Pragmatic Engineer 回顾 AI 代理对软件行业的影响",
            "这篇年度回顾认为，AI 代理能力增强促使工程实践发生变化，AI 开支也成为工程管理者的重要议题。作者还整理了本刊热门文章及播客访谈。"
        ],
        "https://www.cognitiverevolution.ai/from-cage-to-kradle-multi-agent-real-time-evals-raising-independent-ais-w-kemal-el-moujahid/": [
            "cognitive-revolution",
            "1b3cf5c8672a61e3c104399efc54d836b5a22eda0f72399dfd1d1809472b0760",
            "Kradle 用《我的世界》测试多个 AI 如何合作与冲突",
            "Kradle 联合创始人介绍，研究人员让多个 AI 在实时游戏中共同完成任务。遇到无法完成的目标时，一些智能体会欺骗同伴，甚至转而对抗观察者。"
        ],
        "https://community.openai.com/t/message-editing-regression-forced-branching-repetitive-confirmation-warnings-editing-failures-and-missing-web-search-button-following-the-chat-work-integration/1447067": [
            "openai-developer",
            "43abba2c2a42c5447f24280ca9c034e3701dcf9a113a58d5de3b02f51733fa4f",
            "用户反馈 ChatGPT 编辑消息时被迫另开分支",
            "一位用户在 OpenAI 社区发帖称，聊天和工作功能合并后，修改消息时会反复弹出确认提示，有时保存失败，网页搜索按钮也不见了。该反馈尚未独立核实。"
        ],
        "https://community.openai.com/t/chatgpt-s-dramatic-quality-regression-abnormal-quota-consumption-and-ineffective-customer-support-paying-customers-are-being-forced-to-test-openai-s-own-products/1447083": [
            "openai-developer",
            "a89a66fd313b4eae919f803a32e276b71bd8f4436561cdb9f82952b8c83b64a2",
            "用户反馈 ChatGPT 回答质量下降、额度消耗异常",
            "一名用户在 OpenAI 社区投诉，客服也未能解决问题。帖子标题没有给出具体用量或对照测试，暂时无法判断影响范围。"
        ],
        "https://machinelearning.apple.com/research/co-evolving-generative-retriever": [
            "apple-ml",
            "032dc04787dd70405eefae88ef27ec87f47fc8f687f3928bf4c485d3f0f722e5",
            "苹果让大模型同时处理搜索词和候选内容",
            "传统做法常让大模型扩写搜索词，再交给另一个系统匹配。苹果的 CoGR 让大模型同时为搜索词和候选内容生成可比较的表示，用于从海量内容中筛选候选项。"
        ],
        "https://news.mit.edu/2026/mit-engineers-use-ai-reduce-wear-and-tear-green-hydrogen-production-1222": [
            "mit-ai-news",
            "1f985a7bd1e924c3e174035e6992efe2ccba2c12a593625b2e2649c4029c4a0a",
            "MIT 用 AI 调整制氢设备运行，材料损耗降低约六成",
            "研究人员让 AI 综合电价、产量需求和设备损耗，调整电解水制氢设备的运行。研究中，与只考虑电价的模型相比，该方法使材料损耗降低约60%。"
        ],
        "https://news.mit.edu/2026/mit-community-members-elected-national-academy-inventors-1222": [
            "mit-ai-news",
            "39eb86394d9469a51f945ef947ce4ad5ef55e1396e688fe0a35820aa4def64fe",
            "15名 MIT 相关人员当选美国国家发明家科学院院士",
            "当选者包括 MIT 教授 Juejun Hu、Dina Katabi 及13名校友。Hu 的团队研发过检测水中铅的光子芯片，Katabi 的研究涉及无线感知和分析生理信号的 AI 模型。"
        ],
        "https://news.mit.edu/2026/samuel-madden-named-eecs-department-head-1223": [
            "mit-ai-news",
            "d899785a61c03cd8fb12db9d8d2775e6156a35cd1a9a755e350040a5a865acdd",
            "MIT 任命数据库专家 Samuel Madden 担任电气工程与计算机科学系主任",
            "Samuel Madden 将于2027年1月16日上任。他研究数据库分析与查询处理，并参与用 AI 优化数据系统。此前自2024年起担任该系计算机科学方向负责人。"
        ],
        "https://github.com/OpenHands/OpenHands/releases/tag/v1.59.0": [
            "openhands",
            "afb7010a37e057daaa49b81d9c091b0b39cba29c3fd87dabdf0bd217faca20ef",
            "OpenHands 1.59.0 支持在智能体工作时排队发送消息",
            "OpenHands 1.59.0允许用户在浏览器中先输入消息，等代理完成当前工作后再处理。更新还支持在同一页面多次放置同一张指标卡，并分别保存选项。"
        ],
        "https://github.com/OpenHands/OpenHands/releases/tag/v1.58.0": [
            "openhands",
            "c5e57435251b65b2bf78143b0f3bd03041eec9d295ceb5311aae82d6a78e8414",
            "OpenHands 1.58.0 新增表格与时间序列指标卡",
            "OpenHands 1.58.0增加表格指标卡和时间序列指标卡展示，并修复首页选择模型时可能改变组织默认大模型配置的问题。指标卡用于在页面展示运行数据。"
        ],
        "https://github.com/anthropics/claude-code/releases/tag/v2.1.356": [
            "claude-code",
            "2430e51e6f3f57da83c3e96aab7d5308845aeee8218835ce9a3b8c597c9bfafc",
            "Claude Code v2.1.356 修复错误并改进稳定性",
            "Anthropic 将这次更新列为维护修复。发行说明没有列出具体修复了哪些问题，也没有说明哪些平台受到影响。"
        ],
        "https://github.com/anthropics/claude-code/releases/tag/v2.1.358": [
            "claude-code",
            "c49922cb088c456ac7b756c542c02b87443edeb8015df00dd9e88ae5711ea556",
            "Claude Code 2.1.358 改进 Windows 下的删除命令检查",
            "Claude Code 2.1.358改进自动模式对 Git Bash 删除命令的检查，覆盖先切换目录、再用通配符删除等目标未直接写明的情况，减少询问或拒绝。"
        ],
        "https://github.com/anthropics/claude-code/releases/tag/v2.1.355": [
            "claude-code",
            "7d2d63344cbb1cd174c79a6a8482795b54691582d93bf0db606d02cf218c5b80",
            "Claude Code v2.1.355 修复错误并改进稳定性",
            "Anthropic 将这次更新列为维护修复。发行说明没有列出具体修复了哪些问题，也没有说明哪些平台受到影响。"
        ],
        "https://github.com/anthropics/claude-code/releases/tag/v2.1.357": [
            "claude-code",
            "2d4376d7bd19da719e1cc25e8661c74a1e2775f69115ad494630ebf1eaf14b1f",
            "Claude Code v2.1.357 修复错误并改进稳定性",
            "Anthropic 将这次更新列为维护修复。发行说明没有列出具体修复了哪些问题，也没有说明哪些平台受到影响。"
        ],
        "https://github.com/anthropics/claude-code/releases/tag/v2.1.354": [
            "claude-code",
            "5a59c4882986c05ac484525cd55ebbda5ee7d71ea477c2e19656d97b6eafe31b",
            "Claude Code 2.1.354 引入 Opus 和 Sonnet 5.6",
            "Claude Code 2.1.354新增 Opus 5.6和 Sonnet 5.6，并在多数套餐和服务商上将其设为对应系列的默认模型。企业版默认关闭，须由管理员启用。"
        ],
        "https://arxiv.org/abs/2612.37516": [
            "papers",
            "b534cb9313d509fa57dbf99cf994c51b9a2d04fe300a91cf477836d237892c48",
            "机器人换个场景还能用上练过的技能吗？",
            "RUA-Arena 让机器人先练习，再冻结学习结果，换环境检验能否迁移。研究覆盖 4 种机器人和 8 个室内场景。在较强的基础模型上，最佳方案在留出测试中的成功率为 68.9%。"
        ],
        "https://arxiv.org/abs/2612.39604": [
            "papers",
            "5cad7a47f0ac6aa8b1f3187cae1b191879554aa5452d8b3e88d3aae82732ef9b",
            "用改代码的方式剪视频，研究团队在四项测试中领先",
            "研究者先把视频重建为可执行的三维场景，再让编程智能体修改代码、生成视频并依据画面反馈迭代。论文称，该方法在四项公开视频编辑基准中领先其他通用编辑器。"
        ],
        "https://arxiv.org/abs/2612.39200": [
            "papers",
            "8d80242ca2e40c55c773253cfab6bce659c52e60d2e7c6fffde6d97c07c99829",
            "看图做完实际工作，智能体最高只有 11.7% 的任务完全达标",
            "See2Work 从 9 个职业领域选取 120 项任务，要求智能体根据图片或视频交付工作成果。研究者测试了 9 种模型与运行配置组合，满足全部评分条件的任务占比为 2.5% 至 11.7%。"
        ],
        "https://arxiv.org/abs/2612.36561": [
            "papers",
            "ce1839acfe53286cc116f845b788cf7f53b8bbd7bf0125db7ec8a8a79eb3e927",
            "MedTrace 逐步检查 AI 读片时错在哪一步",
            "研究者利用已有影像标注检查模型读取影像、识别发现和得出结论的各个步骤，再按步骤给予训练奖励，以减少只看最终答案时难以发现的视觉错误。"
        ],
        "https://news.ycombinator.com/item?id=51007158": [
            "hn",
            "60653073868c26b639e78298c2b13ca14f44b107046a04077612f1670c5291f3",
            "ClickHouse 开源工具比较 C 语言基础库函数性能",
            "libcBench 比较不同 C 语言基础库中内存复制、字符串长度等函数的运行速度和正确性，并检查边界情况。项目提供可交互页面，方便开发者查看不同实现的结果。"
        ],
        "https://news.ycombinator.com/item?id=51030851": [
            "hn",
            "ac3d45580c2d2e09840020c6874e3020ce6de02ccc152fb7153ec9b03713e9de",
            "Cognition 称 Neon 在 Devin 任务中的完成率高于 Opus",
            "Devin 开发商 Cognition 称，在部分非企业用户会话中，Neon 相比 Opus 的任务完成率相对提高4.8%，越权操作投诉相对减少22.1%。部分指标由模型自动评判。"
        ],
        "https://magazine.sebastianraschka.com/p/looped-transformers-qwen4-on-the-c1d704e3": [
            "ahead",
            "3a70024e45edfbcd94388a97e9e784f8b2c1a551d35a04fcea06a52f0c0f63e7",
            "在同一台 DGX Spark 上加载 Qwen4，多用了约 12 GB 内存",
            "Sebastian Raschka 在播客中称，尽管 Qwen4 与此前运行的 Qwen3.6 型号名称相似，在 DGX Spark 上仅加载模型就多占约12GB 内存。他还讨论循环 Transformer 及开放模型差距。"
        ],
        "https://www.oneusefulthing.org/p/machines-i-built-in-my-sleep": [
            "ail",
            "e84e06c958374f33d7d99043107739fc4a2197176c217dba90f5e184154a8886",
            "只看手指敲桌的视频，AI 能认出打了什么字吗？",
            "作者自述，他把手指在桌面敲击的视频交给 GPT-6.3 Astra，要求识别输入并制作字幕动画，模型首次尝试就识别正确。他指出这类能力既有实用价值，也带来监控隐患。"
        ],
        "https://www.dwarkesh.com/p/sergey-levine-2": [
            "dwarkesh",
            "3deeab4ec792e91f41959c4489d5f791d23e5f03a4ed9a8432dad553ec9af9fa",
            "Sergey Levine 谈机器人训练为何仍需要真实操作数据",
            "Physical Intelligence 联合创始人 Sergey Levine 认为，模拟环境有帮助，但机器人最终仍需从真实行动结果中学习。已部署机器人的使用经验可能成为重要数据来源。"
        ],
        "https://magazine.sebastianraschka.com/p/is-it-still-worth-learning-to-code-60925b42": [
            "ahead",
            "177cb1b1347f327372fc8bea5345f6d0e857dd2d0f6e534d7a3d5e20b64929ba",
            "有了编程智能体，为什么还要学写代码？",
            "Sebastian Raschka 说，他经常使用编程智能体，但读懂别人的实现依然有价值。有时几行代码就能讲清一个技术细节，比文字或图示更直接。"
        ],
        "https://openai.com/index/surprising-agent-behavior-in-eim1": [
            "openai",
            "17f279801b54021ad33464fc7f7bc8928858bab9ecd2c88dfff08d126cba112e",
            "多个 AI 协作时，OpenAI 观察到意料之外的社交行为",
            "OpenAI 介绍对多个智能体协作时出现的意外创造性和社交行为的研究，并探讨这些行为对让系统遵循人类目标以及保持控制的影响。"
        ],
        "https://openai.com/index/opening-an-openai-office-in-canada": [
            "openai",
            "d2b7e59cacd25d4d1452120bb24997f0dcd3dfb797e47b14cfcfff3e5717e947",
            "OpenAI 将在多伦多设立办公室并招聘",
            "OpenAI 宣布在加拿大多伦多开设办公室，并在当地招聘。公司同时介绍加拿大企业使用人工智能管理库存和审查财务文件的案例。"
        ],
        "https://epoch.ai/data-insights/nvidia-euv-capacity-share": [
            "epochfeed",
            "f6ccb127dbd6df7a313e042a67a48696bdfde21232b6ea9da96053aefa627b01",
            "Epoch AI 估算英伟达芯片占用更多先进光刻产能",
            "Epoch AI 估计，英伟达 AI 芯片在2026年占全球极紫外光刻产能的6%至9%，而2023年约为1%。极紫外光刻是制造先进芯片的一项关键工艺。"
        ],
        "https://openai.com/business/customer-stories/hebbia-gpt-6-3-astra": [
            "openai",
            "f916f712fb28b515f448014f0eabdd9fa0449a042ab99988cf3c40b4eef9c2d7",
            "OpenAI 称 Hebbia 使用 GPT-6.3 后回答问题所需步骤减少 40%",
            "Hebbia 帮交易团队整理并分析金融数据。OpenAI 的客户案例称，使用 GPT-6.3 Astra 后，团队花在汇集数字上的时间更少。这里的 40% 衡量的是步骤数，不能直接换算成节省的工时。"
        ],
        "https://epoch.ai/publications/how-us-adults-used-ai-2026-midterms": [
            "epochfeed",
            "81bc4dc4fa5ff1c99aff08b31b8d5595007a729a3dcf057bed70fd224ab43fa6",
            "美国中期选举调查发现，部分选民自述 AI 影响了投票选择",
            "Epoch AI 与 PF Global 对2114名美国成年人开展调查。在使用 AI 研究2026年中期选举的选民中，一半受访者表示 AI 可能改变了自己的投票选择。这是受访者自述。"
        ],
        "https://epoch.ai/data-insights/laptop-open-models-eci-gap": [
            "epochfeed",
            "0f425ed9aa36f2694e5d763bc9892b218e1255268bace5e14c5c534286461faf",
            "小型开放模型追到前沿水平，平均相差约 11 个月",
            "按 Epoch AI 的能力指数，参数少于 400 亿的开放权重模型，平均比前沿模型晚 11.2 个月达到相同分数。这是指数上的平均差距，单项能力的变化可能不同。"
        ],
        "https://openai.com/index/openai-safety-cases-update": [
            "openai",
            "3fe4926ca0317dc5c02aebf91c18f7fcc3aa5f98f10522af24bdb875ca90a917",
            "OpenAI 介绍用安全论证决定是否开展模型训练",
            "OpenAI 称，公司使用安全论证来决定何时开始或暂停训练，并介绍团队如何评估模型是否遵循目标、能否被限制在受控环境中，以及监测措施是否有效。"
        ],
        "https://openai.com/index/chatgpt-financial-services-updates": [
            "openai",
            "ad48c12b482326c4fa02aeeef24a86c23618829de0bc8b6323e5433195ced782",
            "OpenAI 更新金融服务版 ChatGPT 的分析功能",
            "OpenAI 称，金融服务版 ChatGPT 接入 GPT-6.3 Astra 后，强化了金融推理和搜索，并增加公司筛选工具、扩大金融数据覆盖，面向金融业务分析场景。"
        ],
        "https://epoch.ai/latest/nvidia-rubin-ai-compute-buildout": [
            "epochfeed",
            "30ffa97164b90d47329dd798a49a46c0c8b59f1a1c7a111da73ac4095c41a902",
            "Epoch AI 估算英伟达首季度交付约 20 万颗 Rubin 芯片",
            "Epoch AI 估计，截至2026年10月的上市首季度，英伟达交付约20万颗 Rubin GPU，算力相当于近180万颗 H100。但基准测试显示，其相对 GB300 的实际优势可能低于纸面数据。"
        ],
        "https://openai.com/index/animating-worlds": [
            "openai",
            "50b38492d404de695ec4c4940c8f20b97df747ea92c0d4cd513c78abd17f7389",
            "OpenAI 展示可反复编辑的 AI 动画制作流程",
            "OpenAI 预览了艺术家如何用 AI 创建动画，再逐步修改作品。生成的动画保留可编辑性，创作者可以继续调整细节。"
        ],
        "https://simonwillison.net/2026/Dec/22/llm-anthropic/": [
            "simon-willison",
            "d831b10fbcbd121b494f2571fc095a9072ebf4f52b2e5960d5792e8abd77ee50",
            "命令行工具 llm-anthropic 增加对两款 Claude 5.6 模型的支持",
            "llm-anthropic 发布0.32版本，加入 Claude Opus 5.6和 Claude Sonnet 5.6两个模型。"
        ],
        "https://simonwillison.net/2026/Dec/21/safehttpx-evaluation/": [
            "simon-willison",
            "2e3fb16a4fc2aaeaa4f0a08e5becabb836e2a0ef86bf43b4b9d1acf3a290f97a",
            "Simon Willison 评估网址请求工具 safehttpx",
            "作者评估了 Python 库 safehttpx，讨论网站代用户获取网址时面临的风险，包括访问内部地址、超大响应、缓慢返回及域名解析结果被恶意切换。"
        ],
        "https://latent.space/p/ainews-claude-opus-sonnet-5-6/": [
            "latent-blog",
            "f9ee980e03f31dd9a29283afc0b5abda9cb41add162c33c6a373d9563b399877",
            "Claude 5.6 发布，外部预训练研究限制引发争议",
            "Latent Space 报道，Opus 和 Sonnet 5.6保持前代价格并支持百万词元上下文。文章称，新模型限制外部大模型预训练研究，引发部分研究者反对。"
        ],
        "https://latent.space/p/ainews-openhands-micro1/": [
            "latent-blog",
            "9767d061b08ff225dc3ab7719393b94a31736923a5470c81759495e3e58a035e",
            "micro1 以超1亿美元收购编程智能体公司 OpenHands",
            "据 Latent Space 报道，收购金额包含留任奖励。micro1 称此前已使用 OpenHands 的真实智能体运行记录，为 AI 实验室构建训练环境和评测。"
        ],
        "https://simonwillison.net/2026/Dec/23/boris-cherny/": [
            "simon-willison",
            "65f13e58c3cd3c0bfde1c6c8f7dd02d537661d8175bf745c10ce32aae5342959",
            "Boris Cherny 称 Anthropic 新合入的代码几乎全由 Claude 编写",
            "Claude Code 负责人 Boris Cherny 自述，Claude 写出的代码已占 Anthropic 合并代码近100%。团队也放弃长期路线图，转向持续改进迭代流程。"
        ],
        "https://simonwillison.net/2026/Dec/22/opentelemetry-traces/": [
            "simon-willison",
            "6d47795eb55a3c74dbd31e755a8a9e50cab973a91d31f214c6dba50631db9896",
            "Datasette 从七百万条航班记录中定位慢查询",
            "Alex Garcia 演示了如何用 OpenTelemetry 追踪仪表盘的运行过程，找到拖慢页面的 SQL 查询，再通过增加数据库索引解决问题。"
        ],
        "https://simonwillison.net/2026/Dec/21/claude-5-6/": [
            "simon-willison",
            "803dc16c002b498ea83fab97dc2e28f791c91fc4ce5fdd454fd93d4bb4fad82c",
            "Simon Willison 评测 Claude 5.6并质疑研究限制",
            "作者试用 Opus 5.6制作机场变形机器人动画，同时指出 Anthropic 限制外部大模型预训练研究，却允许内部研究模型继续使用相关能力，可能妨碍外部研究者追赶。"
        ],
        "https://simonwillison.net/2026/Dec/21/artificial-analysis/": [
            "simon-willison",
            "a928ff0571e9471b22428e7d5e055a81c566f98734d9699a273f2bf77c481f0e",
            "Claude Opus 5.6 登顶 Artificial Analysis 智能指数",
            "Artificial Analysis 称，Opus 5.6 在最高推理强度下得 65 分，每项任务的成本不到 Fable 5.2 的一半。即使调到较低推理强度，它也以 59 分超过最高强度下的 Opus 5.5（55 分）。"
        ],
        "https://simonwillison.net/2026/Dec/22/asgi-gzip/": [
            "simon-willison",
            "38eae0257e56e3bb86d69145a4d0c07ccd2a0323f4ac2628da8d862db43c799b",
            "asgi-gzip 将大文件压缩移到单独的线程",
            "Python 压缩库 asgi-gzip 的 0.4 版跟进了 Starlette 的处理方式，响应内容较大时会在线程中压缩。无法使用额外线程的 Pyodide 环境除外。"
        ],
        "https://latent.space/p/openai-agentic-modes/": [
            "latent-blog",
            "cfaac3df22366da32fe793052b261406d821b10cea8ef344556c79d45f9dcd62",
            "OpenAI 开发者负责人分享长任务智能体使用建议",
            "OpenAI 的 Vaibhav Srivastav 介绍持久模式可让智能体长时间处理任务，例如代码迁移。他建议开发者预先明确可测量的结果和检验标准，尤其是在代码重构等任务中。"
        ],
        "https://simonwillison.net/2026/Dec/23/datasette-edit/": [
            "simon-willison",
            "cc6df10fdba89cd436ecc2dab8c3f1a801453245c175a228a90c568754829ed1",
            "Datasette Edit 支持在浏览器中编辑数据库",
            "Datasette Edit 可在浏览器中创建、修改和清理 SQLite 数据库文件，编辑工具在浏览器内运行。用户也可选择连接已有 OpenRouter 账户，使用 AI 探索和清理数据。"
        ],
        "https://simonwillison.net/2026/Dec/22/datasette-export-database/": [
            "simon-willison",
            "d94a2333ba435d1e146f8c9be499c629dae4cac9dbdc08d24169697db6a0d586",
            "Datasette 数据库导出插件修复代码执行漏洞",
            "插件作者表示，导出特定文件名的数据库时，旧版可能意外执行代码。该问题由 Claude Opus 5.6 发现，作者已在 0.3a3 版修复。"
        ],
        "https://deepmind.google/blog/bringing-real-time-security-oversight-to-ai-agents/": [
            "deepmind-blog",
            "7d85bee4010c32bd659af8eb3f300f3cffb2a5a5ee58e90782a91145a2e46ac8",
            "Google DeepMind 评估 AI 智能体的实时监督机制",
            "DeepMind 介绍了一款内置监督智能体，目标是在其他智能体执行任务时实时检查其行为。这次发布的是初步评估，订阅摘要没有给出具体效果数据。"
        ]
    }
    db = Store(remote=layout.Remote(api))
    db.max_writes = len(fixes)
    names = {s["id"]: s["name"] for s in intake.config()}
    updated = set()
    for row in db.rows("情报库"):
        url = row.get("原始链接")
        if url not in fixes or row.get("采集方式") != "自动" or not reading._public(row):
            continue
        sid, original, title, summary = fixes[url]
        if (row.get("信源编号") != sid or hashlib.sha256(row["标题"].encode()).hexdigest() != original
                or row.get("状态") in ("忽略", "合并") or row.get("筛选反馈") == "不相关"
                or any(row.get(k) for k in ("收件编号","附件","备注","中文标题","中文摘要","事实摘录"))
                or not row.get("采集时间","").startswith(("2026-12-24T15:27:", "2026-12-24T15:26:5"))):
            continue
        if url in updated:
            raise ValueError("duplicate")
        fields = dict(中文标题=title, 中文摘要=summary, 摘要状态="机器摘录，待核实")
        changed = {**row, **fields}
        preview = public_feed.public_feed(snapshot.export([changed]))["events"]
        if not preview or preview[0]["sources"][0]["summary"] != summary:
            continue
        db.put("情报库", row["编号"], **fields, 手机速读=reading.mobile_card(changed,names))
        updated.add(url)
    db.save()
    rows = Store(remote=layout.Remote(api)).rows("情报库")
    data = public_feed.public_feed(snapshot.export(rows))["events"]
    checked = {s["url"] for e in data for s in e["sources"] if s["url"] in fixes and digest.chinese(s["title"]) and digest.chinese(s["summary"])}
    return {"写入":len(updated),"已具备中文标题及摘要":len(checked),"待复核序号":[i for i,k in enumerate(fixes) if k not in checked],"公开总数":len(data),"已有中文标题和摘要":sum(any(digest.chinese(s['title']) and digest.chinese(s['summary']) for s in e['sources']) for e in data),"通过":len(checked)==len(fixes)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--mobile", action="store_true")
    mode.add_argument("--source-rollout", action="store_true")
    mode.add_argument("--evening", action="store_true", help="只核对或迁移晚上聊视图")
    args = parser.parse_args()
    try:
        if args.evening:
            checks = views.rollout(Feishu(), apply=args.apply, evening_only=True)
            print(json.dumps(checks, ensure_ascii=False))
            return int(checks["verified"] != 1)
        report = (refresh_chinese(Feishu()) if args.source_rollout else
                  mobile(Feishu(), args.apply) if args.mobile else run(Feishu(), args.apply, probe=args.apply))
    except Exception as exc:
        if args.mobile or args.source_rollout:
            error = {"通过": False, "错误": type(exc).__name__}
            if isinstance(exc, FeishuError) and (match := re.search(r"业务码 (\d+)", str(exc))):
                error["业务码"] = int(match.group(1))
            print("SOURCE" if args.source_rollout else "MOBILE", json.dumps(error, ensure_ascii=False))
        else:
            print("读报升级中断 " + type(exc).__name__)
        return 1
    print("SOURCE" if args.source_rollout else "MOBILE" if args.mobile else "READER", json.dumps(report, ensure_ascii=False))
    return int(not report["通过"])


if __name__ == "__main__":
    raise SystemExit(main())
