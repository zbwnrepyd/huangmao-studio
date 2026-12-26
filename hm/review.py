"""使用发布记录和运营快照生成复盘。"""

import csv
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import mean

from . import intel

BEIJING = timezone(timedelta(hours=8))
PERIODS = {"24小时": timedelta(days=1), "7天": timedelta(days=7)}
METRICS = ("阅读", "点赞", "收藏", "涨粉", "分享", "评论")
CSV_REQUIRED = {"发布编号", "观察期"}
CSV_FIELDS = CSV_REQUIRED | {*METRICS, "备注"}
COMMERCIAL_TYPES = ("商单", "置换", "分佣", "社群")


def post_platform(post):
    platform = post.get("平台")
    return "公众号" if platform == "微信公众号" else platform


def _count(value, field):
    if value is None or str(value).strip() == "":
        return None
    try:
        number = Decimal(str(value).strip())
        if number.is_finite() and number == number.to_integral_value() and number >= 0:
            return int(number)
    except InvalidOperation:
        pass
    raise ValueError(f"{field}须为非负整数")


def parse_csv(path: Path, posts: list[dict]) -> list[dict]:
    """验证整张回填表，返回可按发布编号与观察期更新的快照。"""
    published = {post["编号"] for post in posts if post.get("状态") == "已发布"}
    snapshots = []
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        headers = reader.fieldnames or []
        if (
            not CSV_REQUIRED <= set(headers)
            or set(headers) - CSV_FIELDS
            or len(headers) != len(set(headers))
        ):
            raise ValueError("CSV 表头须含发布编号、观察期，可含运营指标与备注")
        for row in reader:
            try:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError("列数与表头不一致")
                post_id = row["发布编号"].strip()
                period = row["观察期"].strip()
                if post_id not in published:
                    raise ValueError(f"无对应的已发布记录：{post_id or '空白'}")
                if period not in PERIODS:
                    raise ValueError("观察期须为 24小时 或 7天")
                if (post_id, period) in seen:
                    raise ValueError(f"发布编号与观察期重复：{post_id} / {period}")
                metrics = {field: _count(row.get(field), field) for field in METRICS}
                snapshots.append(
                    {
                        "编号": f"{post_id}-{period}",
                        "发布编号": post_id,
                        "观察期": period,
                        **metrics,
                        "备注": row.get("备注", "").strip(),
                    }
                )
                seen.add((post_id, period))
            except ValueError as exc:
                raise ValueError(f"CSV 第 {reader.line_num} 行：{exc}") from exc
    return snapshots


def _beijing(value):
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, BEIJING)
        parsed = datetime.fromisoformat(str(value).strip())
        return (
            parsed.astimezone(BEIJING)
            if parsed.tzinfo
            else parsed.replace(tzinfo=BEIJING)
        )
    except (ValueError, OverflowError, OSError):
        return None


def _index(data, table):
    return {row["编号"]: row for row in data.get(table, []) if row.get("编号")}


def _cell(value):
    return (
        str(value or "未填写").replace("|", "｜").replace("\n", " ").replace("\r", " ")
    )


def _snapshots(rows):
    """合并相同观察期的互补字段，排除同一字段的冲突值。"""
    values = defaultdict(lambda: defaultdict(set))
    for row in rows:
        post_id, period = row.get("发布编号"), row.get("观察期")
        if not post_id or period not in PERIODS:
            continue
        fields = values[post_id, period]
        for field in METRICS:
            try:
                number = _count(row.get(field), field)
            except ValueError:
                continue
            if number is not None:
                fields[field].add(number)
    return {
        key: {
            field: next(iter(nums)) for field, nums in fields.items() if len(nums) == 1
        }
        for key, fields in values.items()
    }


def _platform_section(posts, snapshots, end):
    groups = defaultdict(list)
    for post, actual in posts:
        groups[post_platform(post), post.get("账号")].append((post, actual))
    lines = [
        "## 分平台与账号",
        "",
        "| 平台 | 账号 | 发布篇数 | 24小时有数据 | 7天有数据 | 7天互动率（有效篇数） |",
        "| --- | --- | ---: | ---: | ---: | --- |",
    ]
    for (platform, account), items in sorted(
        groups.items(), key=lambda pair: str(pair[0])
    ):
        coverage = {
            period: sum(
                bool(snapshots.get((post["编号"], period)))
                for post, actual in items
                if actual + duration <= end
            )
            for period, duration in PERIODS.items()
        }
        field = {"公众号": "分享", "小红书": "收藏"}.get(platform)
        rate = "—"
        if field:
            pairs = []
            for post, actual in items:
                fields = snapshots.get((post["编号"], "7天"), {})
                if (
                    actual + PERIODS["7天"] <= end
                    and fields.get("阅读", 0) > 0
                    and field in fields
                ):
                    pairs.append((fields[field], fields["阅读"]))
            if pairs:
                rate = f"{field}率 {sum(num for num, _ in pairs) / sum(den for _, den in pairs):.2%}（{len(pairs)}）"
            else:
                rate = f"{field}率待补"
        lines.append(
            f"| {_cell(platform)} | {_cell(account)} | {len(items)} | "
            f"{coverage['24小时']} | {coverage['7天']} | {rate} |"
        )
    if not groups:
        lines.extend(["", "暂无发布记录。"])
    return lines


def _topics_section(
    posts, snapshots, end, works, topics, intelligence, sources, window
):
    scores = defaultdict(list)
    column_counts = defaultdict(int)
    wechat = defaultdict(list)
    attributions = defaultdict(set)
    for post, actual in posts:
        work = works.get(post.get("作品编号"), {})
        topic = topics.get(work.get("选题编号") or post.get("选题编号"), {})
        column = _cell(work.get("栏目") or topic.get("栏目"))
        if post_platform(post) == "小红书":
            column_counts[column] += 1
        fields = snapshots.get((post["编号"], "7天"), {})
        if post_platform(post) == "公众号":
            samples = wechat[_cell(post.get("账号")), column]
            samples.append(fields if actual + PERIODS["7天"] <= end else {})
        if (
            post_platform(post) == "小红书"
            and actual + PERIODS["7天"] <= end
            and {"收藏", "涨粉"} <= fields.keys()
        ):
            scores[column].append(fields["收藏"] + fields["涨粉"])
        for intelligence_id in str(topic.get("情报编号") or "").split(","):
            source_id = intelligence.get(intelligence_id.strip(), {}).get("信源编号")
            if source_id in sources and work.get("编号"):
                attributions[source_id].add(work["编号"])

    lines = [
        "## 小红书栏目与选题反馈",
        "",
        "| 栏目 | 发布篇数 | 有效样本 | 单篇收藏与涨粉之和的均值 |",
        "| --- | ---: | ---: | ---: |",
    ]
    ranked = sorted(scores, key=lambda column: (-mean(scores[column]), column))
    for column in ranked + sorted(column_counts.keys() - scores.keys()):
        average = f"{mean(scores[column]):.2f}" if column in scores else "—"
        lines.append(
            f"| {column} | {column_counts[column]} | {len(scores[column])} | {average} |"
        )
    eligible = [
        column for column in ranked if len(scores[column]) >= 3 and column != "未填写"
    ]
    if window == "7天":
        lines.extend(["", "本周只试验标题和封面，保持选题规则。"])
    elif sum(map(len, scores.values())) < 15:
        lines.extend(["", "有效样本未满 15 篇，暂不调整选题规则。"])
    elif eligible:
        lines.extend(
            [
                "",
                f"下次选题可优先试做「{eligible[0]}」同栏目的一个新角度，再用同一观察期验证。",
            ]
        )
    else:
        lines.extend(
            [
                "",
                "当前没有达到 3 篇有效样本的已命名栏目。下次选题保持试验，先补齐成熟记录的收藏与涨粉。",
            ]
        )
    if not column_counts:
        lines = []
    if wechat:
        lines.extend([
            "", "## 公众号栏目反馈", "",
            "| 账号 | 栏目 | 发布篇数 | 满 7 天且数据齐全 | 分享率 | 涨粉合计 |",
            "| --- | --- | ---: | ---: | ---: | ---: |",
        ])
        for (account, column), entries in sorted(wechat.items()):
            valid = [row for row in entries if {"阅读", "分享", "涨粉"} <= row.keys()]
            reads = sum(row["阅读"] for row in valid)
            shares = sum(row["分享"] for row in valid)
            rate = f"{shares / reads:.2%}" if reads else "—"
            gains = sum(row["涨粉"] for row in valid) if valid else "—"
            lines.append(f"| {account} | {column} | {len(entries)} | {len(valid)} | {rate} | {gains} |")
    lines.extend(["", "## 信源追溯", ""])
    if attributions:
        lines.extend(["| 信源 | 对应作品数 |", "| --- | ---: |"])
        for source_id, work_ids in sorted(
            attributions.items(), key=lambda entry: (-len(entry[1]), str(entry[0]))
        ):
            lines.append(
                f"| {_cell(sources[source_id].get('名称') or source_id)} | {len(work_ids)} |"
            )
        lines.extend(
            ["", "同一信源在同一作品内计一次。作品可对应多个信源，信源列用于追溯。"]
        )
    else:
        lines.append("暂无能追溯到信源的作品。")
    return lines


def _source_value(data, start, end):
    """按采集时间统计；同题归并只是近似，运行状态只有最近一次。"""
    sources = _index(data, "信源库")
    rows = []
    for row in data.get("情报库", []):
        if not row.get("编号"):
            continue
        collected = _beijing(row.get("采集时间"))
        if collected and collected >= end:
            continue
        rows.append({**row, "标题": row.get("标题") or ""})
    recent = [r for r in rows if (t := _beijing(r.get("采集时间"))) and start <= t < end]
    counts = defaultdict(lambda: [0, 0, 0, 0])
    for row in recent:
        sid = row.get("信源编号") or "未标注信源"
        counts[sid][0] += 1
        if row.get("晚上聊") is True or str(row.get("我的想法") or "").strip():
            counts[sid][2] += 1
        if row.get("晚上聊") is True and row.get("筛选反馈") != "不相关":
            counts[sid][3] += 1
    recent_ids = {r["编号"] for r in recent}
    for group in intel.clusters(rows):
        origins = {intel.origin(r) for r in group}
        if len(origins) == 1 and "" not in origins and any(r["编号"] in recent_ids for r in group):
            origin = next(iter(origins))
            recent_sources = {r["信源编号"] for r in group if r["编号"] in recent_ids and r.get("信源编号")}
            sid = origin if origin in recent_sources else sorted(recent_sources)[0]
            counts[sid][1] += 1
    failures = []
    for sid, source in sources.items():
        checked = _beijing(source.get("最近检查"))
        if checked and start <= checked < end and "失败" in str(source.get("运行结果") or ""):
            failures.append(sid)
            counts[sid]  # 让没有新增情报的异常信源也进入列表
    lines = [
        "## 信源效果", "",
        f"北京时间 {start.date()} 至 {(end - timedelta(days=1)).date()}，按采集时间统计新增情报；标记为当前仍勾选晚上聊或填写了想法的条数。",
        "主动待聊只计勾选「晚上聊」的记录，排除「不相关」。按实际切换日区分新旧口径，队列缩短不代表关注度下降。",
        "独有事件按现有情报的同题分组估算，含观察期外及日期不明的已有记录；仅在组内只出现一个已知信源时计数，不代表绝对独家。同一信源的不同入口合并计一次，优先记在规范入口，否则记在有新增的入口；新增情报、标记及失败仍按实际采集入口统计。", "",
        "| 信源 | 新增情报 | 独有事件（近似） | 当前有标记或想法 | 主动待聊 | 最近一次检查失败 |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    ordered = sorted(counts, key=lambda sid: (-counts[sid][0], str(sid)))
    for sid in ordered[:10]:
        name = sources.get(sid, {}).get("名称") or sid
        added, unique, marked, active = counts[sid]
        lines.append(f"| {_cell(name)} | {added} | {unique} | {marked} | {active} | {'是' if sid in failures else '—'} |")
    if not ordered:
        lines.append("| 暂无记录 | 0 | 0 | 0 | 0 | — |")
    saved = Counter(r.get("信源编号") or "未标注信源" for r in recent if r.get("经典案例") is True)
    if saved:
        detail = "、".join(f"{_cell(sources.get(sid, {}).get('名称') or sid)} {n} 条"
                          for sid, n in saved.most_common())
        lines.append(f"\n本期新增情报中有 {sum(saved.values())} 条已标为经典案例（{detail}）。")
    if len(ordered) > 10:
        lines.append(f"\n仅列新增情报最多的 10 个信源，共 {len(ordered)} 个有新增或最近检查失败的信源。")
    lines.append(f"\n观察期内最近一次检查记录为失败的信源共 {len(failures)} 个；只保存最近结果，无法统计全部历史异常。采集时间缺失的情报不计新增。")
    return lines


def _money(value):
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _commercial(rows, start, end):
    groups = defaultdict(list)
    for row in rows:
        paid_at = _beijing(row.get("回款日期"))
        if paid_at and start <= paid_at < end and row.get("类型") in COMMERCIAL_TYPES:
            groups[row["类型"]].append(row)
    lines = [
        "## 商业回款",
        "",
        "按回款日期统计。实收和成本分别汇总已填金额，括号内为填写笔数。",
        "",
        "| 类型 | 笔数 | 实收（元） | 成本（元） |",
        "| --- | ---: | ---: | ---: |",
    ]
    for category in COMMERCIAL_TYPES:
        rows = groups[category]
        totals = []
        for field in ("实收", "成本"):
            amounts = [
                amount for row in rows if (amount := _money(row.get(field))) is not None
            ]
            totals.append(
                f"{sum(amounts, Decimal(0)):.2f}（{len(amounts)}）" if amounts else "—"
            )
        lines.append(f"| {category} | {len(rows)} | {totals[0]} | {totals[1]} |")
    return lines


def report(data: dict[str, list[dict]], day: str, window: str = "7天") -> str:
    """生成北京时间口径的周报或 30 日复盘，两种均包含近 30 天数据。"""
    if window not in {"7天", "30天"}:
        raise ValueError("复盘窗口须为 7天 或 30天")
    end = datetime.combine(
        date.fromisoformat(day) + timedelta(days=1), time.min, BEIJING
    )
    start = end - timedelta(days=30)
    works = _index(data, "作品库")
    posted = _index(data, "发布记录")
    recent = []
    invalid_time = 0
    for post in posted.values():
        if post.get("状态") != "已发布":
            continue
        actual = _beijing(post.get("实际时间"))
        if actual is None:
            invalid_time += 1
        elif start <= actual < end:
            recent.append((post, actual))

    title = "运营周报" if window == "7天" else "运营 30 日复盘"
    lines = [
        f"# {title}｜{day}",
        "",
        f"北京时间 {start.date()} 至 {day}，按实际发布时间统计，共 {len(recent)} 篇发布记录。",
    ]
    if window == "7天":
        week_start = end - timedelta(days=7)
        lines.append(
            f"近 7 天（{week_start.date()} 至 {day}）发布 {sum(actual >= week_start for _, actual in recent)} 篇。"
        )
    if invalid_time:
        lines.append(f"另有 {invalid_time} 条已发布记录缺失有效的实际发布时间。")
    lines.append("快照须满观察期才纳入。互动率采用同批有效记录的互动总数除以阅读总数。")
    snapshots = _snapshots(data.get("运营快照", []))
    # 勾选缺测后，即使曾填过部分数字，也不能把该期计作有效观察。
    for post, _ in recent:
        for period in PERIODS:
            if post.get(period + "缺测") is True:
                snapshots.pop((post["编号"], period), None)
    lines += ["", *_platform_section(recent, snapshots, end)]
    lines += [
        "",
        *_topics_section(
            recent,
            snapshots,
            end,
            works,
            _index(data, "选题库"),
            _index(data, "情报库"),
            _index(data, "信源库"),
            window,
        ),
    ]

    source_start = end - timedelta(days=7 if window == "7天" else 30)
    lines += ["", *_source_value(data, source_start, end)]

    reserved = {
        post.get("作品编号")
        for post in posted.values()
        if post.get("状态") in {"已发布", "待发布"}
    }
    backlog = sum(
        (work.get("状态") == "已核实" or (work.get("状态") == "已定稿" and work.get("审核指纹")))
        and work.get("常青") is True
        and key not in reserved
        for key, work in works.items()
    )
    lines += [
        "",
        "## 常青备用稿",
        "",
        f"尚未进入发布表的已核实常青作品共 {backlog} 套。",
    ]
    if backlog < 5:
        lines.append(f"库存预警：距 5 套目标还差 {5 - backlog} 套。")
    if "商单" in data:
        lines += ["", *_commercial(list(_index(data, "商单").values()), start, end)]
    return "\n".join(lines) + "\n"
