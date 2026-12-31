"""运行 python -m hm --help 查看命令。"""

import argparse
import json
import os
import sys
from pathlib import Path

from . import intake as ingest
from . import work, desk, columns, cloud, views, flash, reading, layout
from .feishu import Feishu
from .store import SCHEMA, Store


def cli():
    p = argparse.ArgumentParser(description="黄毛 Benchmark × AI Startups 编辑部")
    p.add_argument(
        "--online", action="store_true", help="显式使用飞书，也可设置 HM_MODE=feishu"
    )
    cmds = p.add_subparsers(dest="cmd", required=True)
    for cmd in (
        "init",
        "columns",
        "workspace",
        "catalog",
        "reminders",
        "status",
        "column-diff",
        "views",
        "upgrade",
        "samples",
        "form",
        "check",
        "check-write",
        "demo",
        "manual",
        "board",
        "cycle",
        "schema",
    ):
        cmds.add_parser(cmd)
    c = cmds.add_parser("cases", help="只读查找勾选为经典案例的情报")
    c.add_argument("keyword", nargs="?", default="")
    c = cmds.add_parser("today")
    c.add_argument("--with-columns", action="store_true", help="附上开工时的栏目启用版本")
    c.add_argument("--offset", type=int, default=0, help="从第几条标记开始，默认 0")
    c = cmds.add_parser("digests")
    c.add_argument("--file", type=Path)
    c.add_argument("--limit", type=int, choices=range(1, 21), default=10)
    c = cmds.add_parser("cards")
    c.add_argument("--from-rank", choices=["model", "product", "coding"], required=True)
    c.add_argument("--top", type=int, default=5)
    c.add_argument("--group", type=int, default=0)
    c = cmds.add_parser("confirm-topic", help="作者明确确认一个情报角度后建立或复用选题")
    c.add_argument("id", help="情报编号")
    c.add_argument("--angle", required=True, help="作者选定的一个角度或问题")
    c.add_argument("--topic", help="有多个关联选题时明确指定")
    c = cmds.add_parser("plan")
    c.add_argument("id")
    c.add_argument("--mode", choices=desk.BUDGETS, required=True)
    c.add_argument("--platform", choices=["小红书", "公众号"], required=True)
    c.add_argument("--column", required=True)
    c.add_argument("--account", choices=["xhs", "wx"])
    c = cmds.add_parser("proof")
    c.add_argument("id")
    c.add_argument("--platform", choices=["小红书", "公众号"], required=True)
    c.add_argument("--file", type=Path, required=True)
    c = cmds.add_parser("decide")
    c.add_argument("id")
    c.add_argument("--file", type=Path, required=True)
    c = cmds.add_parser("derive")
    c.add_argument("id")
    c.add_argument("--title", required=True)
    c = cmds.add_parser("cloud")
    c.add_argument("id")
    c.add_argument("--url")
    c = cmds.add_parser("collect")
    c.add_argument("--only")
    c.add_argument("--force", action="store_true")
    c = cmds.add_parser("sync-sources", help="一次性按目录切换信源开关")
    c.add_argument("--enable-only", action="store_true", help="只开启默认订阅，保留手选的其他源")
    c.add_argument("--dry-run", action="store_true", help="只预览，不写入")
    c = cmds.add_parser("inbox")
    for k in ("url", "note", "benchmark"):
        c.add_argument("--" + k, default="")
    for k in ("draft", "brief", "propose"):
        c = cmds.add_parser(k)
        if k != "propose":
            c.add_argument("topic" if k == "draft" else "--topic")
            c.add_argument("--platform", choices=["小红书", "公众号"], default="小红书")
        if k != "brief":
            c.add_argument("--file", type=Path)
    for k in (
        "discussed",
        "select",
        "approve",
        "schedule",
        "published",
        "doc",
        "export",
        "preview",
    ):
        c = cmds.add_parser(k)
        c.add_argument("id")
        if k == "approve":
            c.add_argument(
                "--verified",
                action="store_true",
                required=True,
                help="人工已核过数字、原文、五问、商业和生成内容标识",
            )
        if k == "schedule":
            c.add_argument("account")
            c.add_argument("at", nargs="?")
        if k == "published":
            c.add_argument("url")
            c.add_argument("--at")
    c = cmds.add_parser("review")
    c.add_argument("--csv", type=Path)
    c.add_argument("--day", default=ingest.now()[:10])
    c.add_argument("--window", choices=["7天", "30天"], default="7天")
    c = cmds.add_parser("list")
    c.add_argument("table", choices=list(SCHEMA))
    return p.parse_args()


def dump(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main():
    a = cli()
    if not (a.online and a.cmd in ("review", "cycle") and os.getenv("GITHUB_ACTIONS") == "true"):
        return execute(a)
    from .workspace import receipt
    flow = "month" if getattr(a, "window", "") == "30天" else a.cmd
    api = Feishu()
    if (flow == "cycle" and os.getenv("GITHUB_EVENT_NAME") == "schedule"
            and os.getenv("HM_GAP_CHECK") == "true"):
        from .reader_health import gap_due
        if not gap_due(api):
            print("四小时内有信源成功，跳过补查")
            return
        print("四小时内无成功采集，补查到期信源")
    receipt(api, flow, "start")
    try:
        output = execute(a)
    except Exception:
        receipt(api, flow, "failure", "请查看本次运行日志")
        raise
    receipt(api, flow, "success", output or "已生成复盘报告")


def execute(a):
    cmd = a.cmd
    if cmd == "cards":
        from . import cards, site

        kind = "product" if a.from_rank == "coding" else a.from_rank
        data = site.build_public(json.loads(site.SNAPSHOT.read_text("utf8")))
        dest = cards.ranking(data, kind, a.top, a.group, Path("runtime/ranks") / data["asOf"])
        print("已生成待审榜单卡与核稿清单", dest)
        return
    if cmd == "demo":
        from .demo import run

        run()
        return
    if cmd == "catalog":
        from .workspace import catalog, manifest
        dump(list(catalog(manifest())))
        return
    if cmd == "schema":
        dump(layout.PHYSICAL)
        return
    online = a.online or os.getenv("HM_MODE") == "feishu"
    if cmd in ("check", "check-write", "form", "doc", "cloud", "views", "workspace", "reminders", "column-diff", "status") and not online:
        raise ValueError("飞书命令需要 --online 或 HM_MODE=feishu")
    api = Feishu() if online else None
    root = Path("runtime") / ("feishu" if online else "local")
    db = Store(remote=layout.Remote(api)) if online else Store(root / "data.json")
    day = ingest.now()[:10]
    failed = []
    coverage = None
    if cmd == "cases":
        dump(reading.saved_cases(db, a.keyword))
        return
    if cmd == "status":
        from .workspace import summary
        dump(summary(api, work.local(ingest.now())))
        return
    if cmd == "workspace":
        from . import workspace
        result = workspace.setup(api)
        dump(result)
        if result["failed"] or result["conflicts"]:
            raise RuntimeError("视图缺失或自定义设置有差异，已保留原设置")
        return
    if cmd == "reminders":
        from .operations import refresh
        dump(refresh(api, work.local(ingest.now())))
        return
    if cmd == "column-diff":
        if layout.NAMES["知识库"] not in api.tables():
            print("无旧栏目表")
            return
        changes = columns.migration_diff(db)
        print("旧开关与本地目录有差异", sum(bool(r["旧开关"]) != r["本地启用"] for r in changes))
        return
    if cmd == "digests":
        from . import digest

        if not a.file:
            dump(digest.pending(db)[:a.limit])
            return
        n = digest.apply(db, json.loads(a.file.read_text("utf-8-sig")))
        reading.refresh(db, comparisons_only=online)
        db.max_writes = int(os.getenv("HM_MAX_WRITES", "1000"))
        db.save()
        print("已写入中文摘要", n)
        return
    if cmd == "check":
        print("已通过应用凭证读取数据表，数量", len(api.tables()))
        return
    if cmd == "check-write":
        layout.check_write_table(api)
        stamp = ingest.now()
        db.put("工作台", "connection", 日期=day, 今日安排="连接自检 " + stamp)
        db.save()
        if db.require("工作台", "connection")["今日安排"] != "连接自检 " + stamp:
            raise RuntimeError("写入后未能回读")
        print("应用已写入并回读工作台连接记录")
        return
    if cmd == "samples":
        days = {}
        for r in db.rows("情报库"):
            if not r.get("采集时间"):
                continue
            day = days.setdefault(
                r["采集时间"][:10], dict(items=[], relevant=[], irrelevant=[])
            )
            day["items"].append(
                {
                    k: v
                    for k, v in r.items()
                    if k
                    in (
                        "编号",
                        "标题",
                        "摘要",
                        "评测",
                        "类型",
                        "原始链接",
                        "事件编号",
                        "收件编号",
                        "信源角色",
                        "采集时间",
                        "发布时间",
                        "备注",
                        "跑分编号",
                    )
                }
            )
            label = {"值得写": "relevant", "不相关": "irrelevant"}.get(
                r.get("筛选反馈")
            )
            if label:
                day[label].append(r["编号"])
        dump(list(days.values()))
        return
    if cmd == "today":
        snapshot = desk.today(db, a.offset, with_columns=a.with_columns)
        if online and a.with_columns and not a.offset:
            # 桌面首次开工复用这一批标记。只在本机合并，不回传私人想法。
            from . import handoff
            try:
                snapshot["本地接续"] = handoff.handoff(snapshot, handoff.local_states())
            except (ValueError, OSError):
                snapshot["本地接续"] = {"类型": "待核对", "提示": "本地进度或标记异常，请先核对"}
        dump(snapshot)
        return
    if cmd == "columns":
        dump({p: columns.active(db, p) for p in ("小红书", "公众号")})
        return
    if cmd == "plan":
        dump(desk.plan(db, a.id, a.mode, a.platform, a.column, a.account))
        return
    if cmd == "views":
        result = views.setup(api, compact=True, specs_override=views.daily_specs())
        dump(result)
        if result["failed"]:
            raise RuntimeError("部分视图创建或验证失败")
        return
    if cmd == "cloud":
        w = db.require("作品库", a.id)
        url = a.url or work.document_url(w, db.require("选题库", w["选题编号"]))
        snap = cloud.read(api, url)
        print("云端版本", snap["版本"], "本地副本", cloud.save(root, a.id, snap))
        return
    if cmd == "proof":
        print(
            work.proof(
                db, a.id, a.platform, json.loads(a.file.read_text("utf-8-sig")), root
            )
        )
        return
    if cmd == "confirm-topic":
        print(work.confirm_topic(db, a.id, a.angle, a.topic))
    elif cmd == "decide":
        print(desk.decide(db, a.id, json.loads(a.file.read_text("utf-8-sig"))))
    elif cmd == "derive":
        print(desk.derive(db, a.id, a.title))
    elif cmd == "upgrade":
        if api:
            layout.migrate(api)
        for s in ingest.config():
            if db.get("信源库", s["id"]):
                db.put("信源库", s["id"], 信源角色=s["role"], 独立性=s["independence"])
        if db.get("信源库", "manual"):
            db.put("信源库", "manual", 信源角色="人工线索", 独立性="待核实")
        ingest.annotate(db)
        desk.upgrade(db)
        reading.refresh(db, comparisons_only=online)
        flash.provision(db)
        print("升级已有表，情报行数", len(db.rows("情报库")))
    elif cmd == "init":
        if api:
            tables = api.tables()
            if "情报库" in tables and layout.NAMES["情报库"] not in tables:
                raise ValueError("发现可能的旧情报库，请核对后使用 upgrade")
            if "02 创作中心" in tables:
                raise ValueError("请先迁移旧创作中心")
            api.setup(layout.PHYSICAL)
        ingest.seed(db)
        flash.provision(db)
        print(
            "已初始化",
            "飞书" if online else "本地",
            len(layout.PHYSICAL) if online else len(SCHEMA),
            "张表的结构",
        )
    elif cmd == "sync-sources":
        if api and not a.dry_run:
            if layout.NAMES["信源库"] not in api.tables():
                raise ValueError("信源库不存在，请先初始化")
            api.setup({layout.NAMES["信源库"]: {"编号": 1, "上次目录": 1, "信源简介": 1}})
        summary = ingest.sync_sources(db, preview=a.dry_run, enable_only=a.enable_only)
        if a.dry_run:
            print("预览信源切换")
            dump(summary)
            return
        db.save()
        print("已按目录切换信源")
        dump(summary)
        return
    elif cmd == "form":
        print("表单已就绪", api.form(layout.NAMES["情报库"], "丢一条灵感"))
        return
    elif cmd == "inbox":
        if not (a.note or a.url):
            raise ValueError("至少提供 --url 或 --note")
        if a.url:
            ingest.canonical(a.url)
        print(ingest.submit(db, a.url, a.note, a.benchmark))
    elif cmd == "manual":
        print("处理人工记录", ingest.manual(db))
    elif cmd in ("cycle", "collect"):
        if cmd == "cycle" and online:
            sources_before = {r["编号"] for r in db.rows("信源库")}
            ingest.seed_sources(db, additions_only=True)
            added_sources = [s["id"] for s in ingest.config() if s["id"] not in sources_before
                             and db.get("信源库", s["id"])]
            print("本轮登记来源", len(added_sources), ",".join(added_sources))
            hn = db.get("信源库", "hn")
            if hn and "numericFilters=points%3E20" in str(hn.get("地址") or ""):
                source = next(s for s in ingest.config() if s["id"] == "hn")
                db.put("信源库", "hn", 地址=source["url"], 主要价值=source["purpose"], 信源简介=source["intro"])
        prior = {r["编号"] for r in db.rows("情报库")} if cmd == "cycle" else set()
        before = len(prior)
        # 手动点 cycle 即刻检查已启用的新闻源。定时触发仍按各自的检查间隔执行。
        manual_cycle = (cmd == "cycle" and online and os.getenv("GITHUB_ACTIONS") == "true"
                        and os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch"
                        and os.getenv("ACTION") == "cycle")
        from . import translation
        release_cycle = cmd == "cycle" and online and translation.recovery_run()
        full_cycle = manual_cycle or release_cycle
        failed = ingest.collect(
            db, full_cycle or getattr(a, "force", False), getattr(a, "only", None)
        )
        fresh = []
        if cmd == "cycle" and online:
            featured = reading.refresh(db, preview=True, comparisons_only=True)
            if os.getenv("HM_DEEPSEEK_API_KEY"):
                print("七天原文重取", translation.refresh_pending(db, featured, all_sources=full_cycle))
            fresh = flash.candidates(db, featured)
        if cmd == "cycle":
            # 先保存线索，翻译失败时仍可在全部情报查看原文。
            shown = reading.refresh(db, comparisons_only=online)
            added = len(db.rows("情报库")) - before
            coverage = reading.summary_coverage(db)
        db.save()
        if cmd == "cycle" and (fresh or (full_cycle and os.getenv("HM_DEEPSEEK_API_KEY"))):
            snapshots = {r["编号"]: dict(db.get("情报库", r["编号"]) or {}) for r in fresh if r.get("_old")}
            flash.run(db, fresh)
            print("补齐旧稿速读", reading.refresh_translated_cards(db, snapshots))
            shown = reading.refresh(db, comparisons_only=online)
            coverage = reading.summary_coverage(db)
        if cmd == "cycle":
            print("手机阅读条数", shown)
        if cmd == "cycle" and online:
            from collections import Counter
            catalog = {s["id"]: s for s in ingest.config()}
            current = [r for r in db.rows("情报库") if r.get("阅读中") and r.get("采集方式") == "自动"]
            print("今日自动读报", len(current), dict(Counter(
                reading.news_decision(r, catalog.get(r.get("信源编号")))["scope"] for r in current)))
            pending = translation.pending_count(db)
            print("今日候选事件", len(featured), "七天待补中文事件", pending)
            new = [r for r in db.rows("情报库") if r["编号"] not in prior and r.get("采集方式") == "自动"]
            ready = sum(reading.comparison_ready(r, catalog=catalog) for r in new)
            print("新增自动新闻", len(new), "其中中文快讯", ready,
                  "新跑分新闻", sum(bool(r.get("跑分编号")) for r in new))
            print("在读待补原因", reading.coverage_report(db)["待补原因"])
    elif cmd == "brief":
        dump(work.brief(db, a.topic, a.platform))
        return
    elif cmd in ("propose", "draft"):
        data = json.loads(a.file.read_text("utf-8-sig")) if a.file else None
        if cmd == "draft":
            print(work.draft(db, a.topic, a.platform, data))
        else:
            dump(work.propose(db, data))
    elif cmd == "discussed":
        reading.done(db, a.id)
    elif cmd == "select":
        if db.require("选题库", a.id)["状态"] != "待处理":
            raise ValueError("需要待处理选题")
        db.put("选题库", a.id, 状态="已选", 下一步="核对来源，讨论观点、素材与结构")
    elif cmd == "approve":
        print(work.approve(db, a.id))
    elif cmd in ("export", "preview"):
        print(work.export(db, a.id, root, preview=cmd == "preview"))
        return
    elif cmd == "doc":
        w = db.require("作品库", a.id)
        t = db.require("选题库", w["选题编号"])
        if work.document_url(w, t):
            print("已有文档，请在成稿库查看")
            return
        url = api.doc(w["标题"], cloud.document_body(w))
        db.put("作品库", a.id, 文档链接=url)
        if t.get("当前稿件") == a.id:
            db.put("选题库", t["编号"], 云稿链接=url)
    elif cmd == "schedule":
        print(work.schedule(db, a.id, a.account, a.at))
    elif cmd == "published":
        work.published(db, a.id, a.url, a.at)
    elif cmd == "review":
        result = work.recap(db, a.day, a.window, a.csv)
        root.mkdir(parents=True, exist_ok=True)
        (root / f"{a.day}-{a.window}.md").write_text(result, encoding="utf8")
        print(result)
    elif cmd == "list":
        dump(
            [
                {k: v for k, v in r.items() if not k.startswith("_") and k != "附件"}
                for r in db.rows(a.table)
            ]
        )
        return
    elif cmd == "board":
        print(work.board(db, day))
    if cmd in ("manual", "inbox"):
        ingest.annotate(db)
    db.save()
    if cmd == "cycle" and online and os.getenv("GITHUB_ACTIONS") == "true":
        from . import board_sync
        from . import reader_health
        audit = db
        if full_cycle and db.remote:
            audit = Store(remote=layout.Remote(api))
            registered = {r["编号"] for r in audit.rows("信源库") if r.get("启用") is True}
            visible = [r for r in audit.rows("情报库") if r.get("采集方式") == "自动" and r.get("阅读中")]
            print("飞书回读 90 已启用", len(registered), "01 自动读报", len(visible),
                  "合格中文", sum(reading.comparison_ready(r) for r in visible))
            print("新增源回读", ",".join(s for s in added_sources if s in registered))
        reader_health.report(audit, db, fresh)
        try:
            if set(board_sync.TABLES.values()) <= api.tables().keys():
                print("双榜", json.dumps(board_sync.sync(api), ensure_ascii=False))
                from . import board_library
                summary = board_library.sync(api, checked=getattr(db, "_checked_sources", set()))
                print("榜单库", json.dumps(summary, ensure_ascii=False))
        except Exception as exc:
            print("::warning::双榜刷新未完成，新闻已保存", type(exc).__name__)
    if coverage is not None:
        print(f"中文摘要覆盖 {coverage[0]}/{coverage[1]}")
    if failed:
        if cmd != "cycle" or not getattr(db, "_checked_sources", None):
            raise RuntimeError("其余结果已保留，失败信源 " + ",".join(failed))
        print("::warning::部分信源失败，其余结果已保存", ",".join(failed))
    if coverage is not None:
        return (f"情报净增 {added}，中文摘要 {coverage[0]}/{coverage[1]}"
                + (f"，{len(failed)} 个来源待重试" if failed else ""))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, KeyError) as e:
        print("运行未完成", str(e), file=sys.stderr)
        sys.exit(1)

