"""从官方目录核验新榜。只写双榜和自动新闻的关联列，不发起翻译。"""
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import board_discovery as discovery, board_evidence, board_feed, board_sync as syncer
from . import intake, layout, views, reading, reasons, research_queue as queue
from .board_profiles import display_board, enrich, profile, references, with_references

NEWS = layout.NAMES["情报库"]
SOURCES = layout.NAMES["信源库"]
NEWS_FIELDS = {"关联榜单":1, "各方回应":1, "选型参考":1, "新榜线索":7, queue.REASON:1, queue.FIELD:1}
DETAILS = {"分类":1, "机构简介":1, "评测方法":1, "选型参考":1, "适用局限":1,
           "采用与争议":1, "相关新闻":1, "收录状态":1, "停用":7, syncer.AUTO:1, syncer.RESEARCH:1}


def _inspect(candidate, old, stamp):
    """先在内存中完成一整榜校验。失败的首次发现不建行，已收录的沿用旧版。"""
    try:
        board, data = discovery.fetch_board(candidate)
        board = enrich(board)
        key = candidate["id"]
        board["added"] = old["board"]["added"] if old else stamp[:10]
        syncer.validate_board(key, board, stamp)
        if old and (old["board"]["kind"] != board["kind"]
                    or old["board"]["name"] != board["name"]):
            raise ValueError("原榜名称、版本或比较对象改变")
        state = dict(syncer.refreshed(old, stamp, data), board=board)
        if len({r[1].casefold().strip() for r in state["rows"]}) < 2:
            raise ValueError("参评对象不足")
        trial = syncer.render(board, state)
        if len(trial["排名与成绩"]) > 90000 or syncer.decode(trial) != (key, state):
            raise ValueError("排名无法完整保存")
        return state
    except Exception as exc:
        if old:
            return dict(old, attempt=stamp, fail=old.get("fail", 0)+1, error=type(exc).__name__)
        return None


def _delta(row, desired):
    def equal(k, value):
        if k == "原榜":
            return (row.get(k) or {}).get("link") == value["link"]
        return row.get(k, False if value is False else "") == value
    return {k:v for k,v in desired.items() if not equal(k,v)}


def _index(api):
    existing, states, reserved = {}, {}, set()
    for kind, table in syncer.TABLES.items():
        for row in api.read(table):
            reserved.update(_identities(row.get("榜单", ""), (row.get("原榜") or {}).get("link", "")))
            if row.get("调度"):
                key = json.loads(row["调度"])["id"]
            elif row.get(syncer.auto_field(row)):
                key, states_item = syncer.decode_auto(row, kind)
                states[key] = states_item
            else:
                continue  # 手填榜单只参与去重
            if key in existing:
                raise ValueError("榜单重复")
            existing[key] = row
    return existing, states, reserved


def _identities(name, url):
    return {s for s in ("".join(name.casefold().split()), url.rstrip("/")) if s}


def _discover(enabled, checked, rows, existing, states, reserved, stamp, extra=()):
    jobs = {k:s["board"] for k,s in states.items()
            if s["board"].get("origin_id", s["board"]["source_id"]) in enabled and not existing[k].get("停用")
            and syncer.due(s["board"], s, stamp)}
    # 只向解析器交付自动采集的公开链接，不传正文、笔记或人工投稿。
    links = ({k:r.get(k) for k in ("原始链接", "引用链接", "信源编号")} for r in rows
             if not r.get("收件编号") and r.get("信源编号") in enabled)
    active = enabled if checked is None else enabled.intersection(checked)
    offered = discovery.candidates(active, links) if active.intersection(discovery.SOURCES) else []
    for b in [*extra, *offered]:
        keys = _identities(b["name"], b["url"])
        if not discovery.trusted(b) or b["id"] in existing or b["id"] in jobs or reserved & keys:
            continue
        jobs[b["id"]] = b
        reserved.update(keys)
    additions, unresolved = 0, []
    def one(pair):
        k,b = pair
        return k, _inspect(b, states.get(k, {}), stamp)
    with ThreadPoolExecutor(max_workers=3) as pool:
        for k, state in pool.map(one, jobs.items()):
            if state is None:
                unresolved.append(jobs[k]["url"])
                continue
            additions += k not in states
            states[k] = state
    return {"新收录":additions, "核对自动榜":len(jobs), "暂未核实":len(unresolved)}, unresolved


def _verify(api, writes, news, previous):
    actual, states, _ = _index(api)
    for key, changes in writes.items():
        if _delta(actual[key], changes):
            raise ValueError("榜单资料回读不一致")
    reread = {r["_rid"]:r for r in api.read(NEWS) if r.get("采集方式") == "自动" and not r.get("收件编号")}
    for r in previous:
        if r["_rid"] not in reread:
            raise ValueError("旧情报缺失")
    for change in news:
        if _delta(reread[change["_rid"]], change):
            raise ValueError("情报关联回读不一致")
    public = syncer.from_feishu(api)
    kinds = Counter(b["kind"] for b in board_feed.catalog())
    kinds.update(v["board"]["kind"] for v in states.values())
    return {"原榜数":sum(bool(r.get("调度")) for r in actual.values()), "自动榜":len(states),
            "有效榜":sum(not s.get("disabled") for s in public.values()),
            "名次":sum(len(s["rows"]) for s in public.values() if not s.get("disabled")),
            "已核对资料":sum(all(r.get(k) for k in profile({})) for r in actual.values()),
            "自动收录分布":dict(Counter(s["board"]["kind"] for s in states.values())),
            "榜数":dict(kinds),
            "有据可查":sum(bool(r.get("采用与争议")) for r in actual.values()),
            "已核实出处":len({r["url"] for key,items in references().items()
                              for r in items if key in actual and r["url"] in actual[key].get("采用与争议","")}),
            "停更提示":sum(r.get("收录状态") == "原页已停更" for r in actual.values()),
            "有相关新闻":sum(bool(r.get("相关新闻")) for r in actual.values()),
            "各方回应":sum(bool(r.get("各方回应")) for r in reread.values()),
            "分类数":len({r.get("分类") for r in actual.values() if r.get("分类")}),
            "关联新闻":sum(bool(r.get("关联榜单")) for r in reread.values()),
            "事实句":sum(bool(r.get(queue.REASON)) for r in reread.values()),
            "论文与项目榜":sum(s["board"]["source_id"] == "public-research" for s in states.values()),
            "已关联论文榜":{k:len(v["rows"]) for k,v in public.items()
                          if v.get("board",{}).get("source_id") == "public-research" and
                          any(k in queue.read_note(r).get("ids", []) for r in reread.values())},
            "AAC模型数":len(states.get("auto-aac-bench",{}).get("rows",[])),
            "新榜线索":sum(bool(r.get("新榜线索")) for r in reread.values()),
            "保留情报":len(previous)}


def sync(api, *, checked=None, verify=False):
    enabled = {r["编号"] for r in api.read(SOURCES) if r.get("启用") is True and r.get("编号")}
    rows = [r for r in layout.Remote(api).read("情报库") if r.get("采集方式") == "自动"
            and r.get("编号") and not r.get("收件编号")]
    existing, states, reserved = _index(api)
    stamp = intake.now()
    candidates, progress, deferred = queue.offer(rows, enabled, stamp)
    summary, pending = _discover(enabled, checked, rows, existing, states, reserved, stamp, candidates)
    summary.update(查证线索=len(progress), 下轮续查=deferred)
    associations = {}
    boards = [*board_feed.catalog(), *(v["board"] for v in states.values())]
    by_board, by_news = board_evidence.build(
        [b for b in boards if not existing.get(b["id"], {}).get("停用")], rows, associations=associations)
    changes = {t:[] for t in syncer.TABLES.values()}
    desired = {}
    for board in boards:
        k = board["id"]
        row = existing.get(k, {})
        if not row and k not in states:
            raise ValueError("固定榜单缺失")
        if row.get("停用"):
            target = {"收录状态":"已停用"}
        else:
            target = {**profile(board), **by_board[k]}
            target["采用与争议"] = with_references(k, target["采用与争议"])
            if k in states:
                state = states[k]
                data = syncer.render(display_board(board), state)
                field = syncer.RESEARCH if board["source_id"] == "public-research" else syncer.AUTO
                data[field] = data.pop("调度")
                target.update(data)
                status = "论文快照" if board.get("rank_basis", "").startswith("论文快照") else "自动收录"
                if board.get("origin_id", board["source_id"]) not in enabled:
                    status = "信源已停用"
            else:
                state = json.loads(row["调度"])
                retired = any(r["label"] == "原页停更" and r["date"] == row.get("更新时间")
                              for r in references().get(k, ()))
                status = "原页已停更" if retired else "已收录"
            target["收录状态"] = "沿用上次" if state.get("fail") else status
        desired[k] = target
        delta = _delta(row, target)
        if delta:
            if row:
                delta["_rid"] = row["_rid"]
            changes[syncer.TABLES[board["kind"]]].append(delta)
    for table, updates in changes.items():
        if updates:
            api.write(table, updates)
    # 新榜回读通过再关联。写入有部分成功时下一轮按 id 重读，避免重复建榜。
    if summary["新收录"]:
        saved, _, _ = _index(api)
        for key in states.keys() - existing.keys():
            if key not in saved or _delta(saved[key], desired[key]):
                raise ValueError("新榜回读未通过")
    news = []
    names = {s["id"]:s["name"] for s in intake.config()}
    blank = {k:False if t == 7 else "" for k,t in NEWS_FIELDS.items()}
    for row in rows:
        key = row["编号"]
        target = dict(by_news.get(key, blank))
        if key in associations:
            target[queue.REASON] = reasons.for_row(row)
        elif not row.get("推荐理由"):
            target.pop(queue.REASON, None)
        target[queue.FIELD] = queue.status(row, associations.get(key, []), progress.get(key), states, stamp)
        note = queue.read_note(target)
        if note.get("missing") and not associations.get(key) and row.get("状态") not in ("合并", "忽略") and row.get("筛选反馈") != "不相关":
            target["新榜线索"] = True
        if note.get("verified") and not note.get("missing"):
            target["新榜线索"] = False
        # 按来源和旧稿精确核对，保留手工编辑、附件、笔记、收录时间与原文。
        fix = reasons.aac_correction(row) if key in associations else {}
        if fix:
            target.update(fix)
            target["摘要状态"] = "本地编译，待核实"
            if row.get("摘要"):
                target.update(原文摘要=row["摘要"], 摘要=fix["中文摘要"])
        if (fix or row.get("阅读中") and target.get(queue.REASON) and
                reading._spacing(target[queue.REASON]) not in str(row.get("手机速读") or "")):
            card = reading.mobile_card({**row, **fix, queue.REASON:target.get(queue.REASON, "")}, names)
            if card:
                target["手机速读"] = card
        elif (row.get("推荐理由") and row.get("手机速读")
              and target.get(queue.REASON) != row["推荐理由"]):
            target["手机速读"] = reading.replace_reason(
                row["手机速读"], row["推荐理由"], target.get(queue.REASON, ""))
        delta = _delta(row, target)
        if fix:
            # 逻辑行中“摘要”指原文；飞书的同名物理列保存中文。
            delta["原文摘要"] = row.get("摘要", "")

        if delta:
            news.append(dict(delta, _rid=row["_rid"]))
    if news:
        api.write(NEWS, news)
    summary.update(榜单写入=sum(map(len, changes.values())), 新闻写入=len(news),
                   沿用旧榜=sum(bool(s.get("fail")) for s in states.values()))
    if verify or summary["新收录"]:
        summary.update(_verify(api, desired, news, rows))
    if pending:
        # 仅输出可信官方路径，保留接入线索；不公开飞书记录内容。
        print("待核验原榜", " ".join(pending), flush=True)
    return summary


def _views(api):
    # 保留已有隐藏列与筛选，不覆盖主编自建视图。
    for table in syncer.TABLES.values():
        path = api._table_path(table)
        fields = api._fields(path)
        grid = next(v for v in api._pages(path+"/views") if v["view_type"]=="grid")
        url = path+"/views/"+grid["view_id"]
        def hidden():
            return set((api._call("GET",url)["view"].get("property") or {}).get("hidden_fields") or [])
        old = hidden()
        target = old | {fields[k]["field_id"] for k in ("调度",syncer.AUTO,syncer.RESEARCH)}
        if target != old:
            api._call("PATCH", url, {"property":{"hidden_fields":sorted(target)}})
            if not target <= hidden():
                raise ValueError("调度列未隐藏")
    # 仅在系统读报视图调整机器字段，不碰用户视图、筛选器或其他隐藏设置。
    path = api._table_path(NEWS)
    fields = api._fields(path)
    for view in api._pages(path + "/views"):
        if view.get("view_type") != "grid" or view["view_name"] not in ("今日读报", "今晚聊", "全部情报", "新榜线索"):
            continue
        url = path + "/views/" + view["view_id"]
        prop = api._call("GET",url)["view"].get("property") or {}
        old = set(prop.get("hidden_fields") or [])
        hide = old | {fields[k]["field_id"] for k in (queue.FIELD, "选型参考") if k in fields}
        hide.discard(fields[queue.REASON]["field_id"])
        if hide != old:
            api._call("PATCH", url, {"property":{"hidden_fields":sorted(hide)}})
    show = "手机速读 标题 中文标题 中文摘要 阅读链接 评测类型 推荐理由 关联榜单 各方回应 晚上聊 我的想法".split()
    hide = " ".join(k for k in layout.FIELDS["情报库"] if k not in show and k != "编号")
    specs = {"情报库":{"新榜线索":("新榜线索",7,True,hide)}}
    checks = views.setup(api, compact=True, specs_override=specs)
    if checks["verified"] != 1:
        raise ValueError("新榜线索视图设置未通过")
    return checks["verified"]


def rollout(api):
    if not {*syncer.TABLES.values(), NEWS, SOURCES} <= api.tables().keys():
        raise ValueError("缺少既有榜单或情报表")
    api.setup({t:{**syncer.FIELDS, **DETAILS} for t in syncer.TABLES.values()}, primary="榜单")
    api.setup({NEWS:{"编号":1, **NEWS_FIELDS}})
    print("LIBRARY 既有榜单", json.dumps(syncer.sync(api),ensure_ascii=False), flush=True)
    summary = sync(api, verify=True)
    print("LIBRARY 回读", json.dumps(summary,ensure_ascii=False), flush=True)
    return {**summary, "线索视图":_views(api), "通过":True}
