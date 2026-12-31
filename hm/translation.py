"""本次公开采集载荷的翻译资格与旧条目核对。"""

import os
import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from . import digest, editor, intake, intel, news_policy
from .store import uid

# 明确列出输出站点；索引源和 GitHub 发布页还须限制路径。
HOSTS = {
    "aimo": "aimoprize.com", "superclue": "superclueai.com",
    "arena-blog": "arena.ai", "arxiv-evals": "arxiv.org", "vals-research": "vals.ai",
    "matraix-research": "matraix.ai", "anthropic": "anthropic.com", "aider-blog": "aider.chat",
    "aa-articles": "artificialanalysis.ai", "andon-publications": "andonlabs.com",
    "vals-benchmarks": "vals.ai", "epoch-reviews": "epoch.ai", "scale-leaderboards": "labs.scale.com",
    "latent-main": "latent.space", "latent-blog": "latent.space",
    "epochfeed": "epoch.ai", "openai": "openai.com", "arcp": "arcprize.org",
    "mlcommons": "mlcommons.org", "metr-blog": "metr.org",
    "deepmind-blog": "deepmind.google", "simon-willison": "simonwillison.net",
    "interconnects": "interconnects.ai", "ahead": "magazine.sebastianraschka.com",
    "dwarkesh": "dwarkesh.com", "import-ai": "jack-clark.net",
    "ail": "oneusefulthing.org", "tech-ai": "techcrunch.com",
    "openrouter-news": "openrouter.ai", "the-decoder": "the-decoder.com",
    "hn": "news.ycombinator.com", "papers": "arxiv.org",
    "deepseek": "huggingface.co", "qwen-hf": "huggingface.co",
    "osworld": "github.com", "inspect": "github.com",
    "opencompass": "github.com", "lm-eval": "github.com",
}
PATHS = {
    "aimo": "/updates/", "superclue": "/reports/",
    "arena-blog": "/blog/", "arxiv-evals": "/abs/", "matraix-research": "/research/",
    "anthropic": "/research/", "aider-blog": "/20",
    "aa-articles": "/articles/", "epoch-reviews": "/benchmarks/",
    "vals-benchmarks": "/benchmarks/", "scale-leaderboards": "/leaderboard/",
    "osworld": "/xlang-ai/OSWorld/releases/",
    "inspect": "/UKGovernmentBEIS/inspect_ai/releases/",
    "opencompass": "/open-compass/opencompass/releases/",
    "lm-eval": "/EleutherAI/lm-evaluation-harness/releases/",
    "deepseek": "/deepseek-ai/", "qwen-hf": "/Qwen/", "papers": "/abs/",
    "hn": "/item",
}
# 精确限定新配置的仓库和模型作者，避免索引或重定向放行任意外链。
_REPOS = {
    "livecodebench-code": ("LiveCodeBench/LiveCodeBench", "commit"),
    "matharena-code": ("eth-sri/matharena", "commit"),
    "terminal-bench-code": ("harbor-framework/terminal-bench", "commit"),
    "osworld-code": ("xlang-ai/OSWorld", "commit"),
    "osworld-v2-code": ("xlang-ai/OSWorld-V2", "commit"),
    "claude-code": ("anthropics/claude-code", "releases"),
    "codex-cli": ("openai/codex", "releases"),
    "gemini-cli": ("google-gemini/gemini-cli", "releases"),
    "aider": ("Aider-AI/aider", "releases"), "cline": ("cline/cline", "releases"),
    "roo-code": ("RooCodeInc/Roo-Code", "releases"),
    "openhands": ("OpenHands/OpenHands", "releases"), "goose": ("block/goose", "releases"),
    "continue": ("continuedev/continue", "releases"), "opencode": ("anomalyco/opencode", "releases"),
    "ollama": ("ollama/ollama", "releases"), "vllm": ("vllm-project/vllm", "releases"),
    "terminal-bench": ("harbor-framework/terminal-bench", "releases"),
    "deepresearch-bench": ("Ayanami0730/deep_research_bench", "commit"),
    "livebench": ("LiveBench/LiveBench", "commit"),
    "swe-bench-code": ("SWE-bench/SWE-bench", "commit"),
}
_AUTHORS = {
    "zai-hf": "zai-org", "moonshot-hf": "moonshotai", "minimax-hf": "MiniMaxAI",
    "baidu-hf": "baidu", "internlm-hf": "internlm", "stepfun-hf": "stepfun-ai",
    "bytedance-seed-hf": "ByteDance-Seed", "tencent-hf": "tencent",
    "xiaomimimo-hf": "XiaomiMiMo", "openbmb-hf": "openbmb",
}
for _sid, (_repo, _kind) in _REPOS.items():
    HOSTS[_sid] = "github.com"
    PATHS[_sid] = f"/{_repo}/{_kind}/"
for _sid, _author in _AUTHORS.items():
    HOSTS[_sid] = "huggingface.co"
    PATHS[_sid] = f"/{_author}/"

BLOCKED = ("经典案例", "收件编号", "附件", "我的想法", "晚上聊", "备注", "跑分编号",
           "笔记待聊", "已聊指纹", "筛选反馈")
TRANSLATED = ("摘要状态", "中文标题", "中文摘要", "事实摘录")
FIELDS = ("标题", "摘要", "原始链接", "信源编号", "采集方式")


def _time(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return (result.replace(tzinfo=intake.CN) if result.tzinfo is None else result.astimezone(intake.CN))
    except (TypeError, ValueError, AttributeError, OverflowError):
        return None


def idle(stamp):
    t = _time(stamp)
    return bool(t and (t.weekday() >= 5 or not (9 <= t.hour < 12 or 14 <= t.hour < 18)))


def _configured_hosts(sid, catalog=None):
    # 仅信任仓库内 RSS 配置，且不允许从社区、视频或代码托管站扩权。
    if catalog is None:
        catalog = {s["id"]: s for s in intake.config()}
    for source in (catalog.get(sid, {}),):
        if source.get("id") != sid or source.get("kind") != "rss":
            continue
        if source.get("video") or source.get("feedback_only"):
            return ()
        hosts = source.get("hosts")
        if not isinstance(hosts, list):
            return ()
        blocked = ("github.com", "youtube.com", "youtu.be", "bilibili.com",
                   "reddit.com", "news.ycombinator.com", "discord.com")
        if any(word in str(source.get(k, "")).lower() for k in ("role", "category", "name")
               for word in ("社区", "讨论", "视频", "community", "forum", "video")):
            return ()
        return tuple(h for h in hosts if isinstance(h, str) and h == h.lower()
                     and h and all(c.isascii() and (c.isalnum() or c in ".-") for c in h)
                     and not any(h == b or h.endswith("." + b) for b in blocked))
    return ()


def _trusted(row, catalog=None):
    sid = row.get("信源编号")
    if catalog is None:
        catalog = {s["id"]: s for s in intake.config()}
    if catalog.get(sid, {}).get("video"):
        return False
    domain = HOSTS.get(sid)
    domains = (domain, "www." + domain) if domain else _configured_hosts(sid, catalog)
    try:
        u = urlsplit(row.get("原始链接", ""))
        return bool(domains and u.scheme == "https" and not u.username and not u.password
                    and u.hostname in domains and u.port in (None, 443)
                    and (sid != "vals-research" or u.path.startswith(("/research/", "/news/", "/policy/")))
                    and (sid not in PATHS or u.path.startswith(PATHS[sid])))
    except (TypeError, ValueError):
        return False


def recovery_run():
    return (os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_EVENT_NAME") == "push"
            and os.getenv("GITHUB_REF") == "refs/heads/main"
            and os.getenv("GITHUB_REPOSITORY") == "zbwnrepyd/huangmao-studio"
            and os.getenv("HM_READER_RECOVERY") == "true" and os.getenv("ACTION") == "cycle")


def retryable(status):
    """仅重新核对程序自己标记的可恢复错误，不能只看中文列是否空白。"""
    return isinstance(status, str) and bool(re.fullmatch(
        r"(?:中文或证据校验未通过|请求异常|请求超时|响应格式异常|HTTP (?:408|429|5[0-9]{2}))，原文已保留", status))


def matches(current, row, catalog=None):
    """重新检查当前账本状态；只用新抓的 row 构造外发数据。"""
    if (not current or news_policy.decide(row)["decision"] != "ready"
            or any(current.get(k) != row.get(k) for k in FIELDS)):
        return False
    if (current.get("采集方式") != "自动" or any(current.get(k) for k in BLOCKED)
            or any(current.get(k) for k in TRANSLATED if k != "摘要状态")
            or current.get("状态") in ("合并", "忽略")
            or (not retryable(current.get("摘要状态")) and current.get("摘要状态") not in
                (None, "", "待补中文摘要", "详情已采集", digest.caution(row.get("摘要") or "")))):
        return False
    return bool(_trusted(row, catalog) and editor._public_items([current]))


def capture(db, source, articles, before, *, only_old=False):
    """只捕获本次 fetch 原始数据，白名单字段外的数据均丢弃。"""
    if source.get("video") or (source.get("id") not in HOSTS and not _configured_hosts(source.get("id"))):
        return
    for article in articles:
        try:
            key = intake.article_id(article)
            if only_old and key not in before:
                continue
            if news_policy.decide(article, source)["decision"] != "ready" or any(article.get(k) for k in BLOCKED):
                continue
            row = {k: article.get(k, "") for k in ("标题", "摘要", "原始链接", "发布时间")}
            if not all(isinstance(row[k], str) for k in row):
                continue
            row.update(编号=key, 信源编号=source["id"], 采集方式="自动")
            row["_old"] = key in before
            if only_old and not matches(db.get("情报库", key), row):
                continue
            db._translation_collected.append(row)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue


def pending_count(db):
    """七天内仍缺合格中文的公开事件数量，含本轮未轮到重取的来源。"""
    from . import reading
    now = _time(intake.now())
    eligible = []
    for r in db.rows("情报库"):
        stamp = _time(r.get("发布时间") or r.get("采集时间"))
        if (r.get("采集方式") == "自动" and stamp and now
                and timedelta(0) <= now - stamp <= timedelta(days=7)
                and r.get("状态") not in ("合并", "忽略") and r.get("筛选反馈") != "不相关"
                and reading._public(r) and reading.comparison_ready(r, preview=True)):
            eligible.append(r)
    return sum(not any(reading.comparison_ready(r) for r in group)
               for group in intel.clusters(eligible))


def refresh_pending(db, featured=None, *, all_sources=False):
    """从固定信源重取七天内未译材料，不读取用户给的地址。"""
    from .collect import fetch, enrich_reports
    from . import reading
    catalog = {s["id"]: s for s in intake.config()}
    seen = {r["编号"] for r in getattr(db, "_translation_collected", ())
            if matches(db.get("情报库", r["编号"]), r, catalog)}
    pending = {}
    now = _time(intake.now())
    for r in db.rows("情报库"):
        sid = r.get("信源编号")
        stamp = _time(r.get("发布时间") or r.get("采集时间"))
        if (r["编号"] in seen or sid not in catalog or intake.board_only(catalog[sid])
                or not stamp or not now or not timedelta(0) <= now - stamp <= timedelta(days=7)
                or reading._reading_note(r)
                or not matches(r, r, catalog)
                or (db.get("信源库", sid) or {}).get("启用") is not True):
            continue
        pending.setdefault(sid, set()).add(r["编号"])
    if not hasattr(db, "_translation_collected"):
        db._translation_collected = []
    from . import curated
    budget = getattr(db, "_detail_budget", [12])
    failed = 0
    ordered = sorted(pending, key=lambda sid: (-len(pending[sid]), sid))
    if ordered and now:
        start = (int(now.timestamp()) // 7200 * 3) % len(ordered)
        ordered = ordered[start:] + ordered[:start]
    selected = ordered if all_sources else ordered[:3]
    for sid in selected:
        try:
            news, _ = fetch(catalog[sid])
            news = [r for r in news if intake.article_id(r) in pending[sid]]
            curated.enrich_new(catalog[sid], [], news, db, budget, recheck_only=True)
            enrich_reports(catalog[sid], [r for r in news
                                         if (db.get("情报库", intake.article_id(r)) or {}).get("摘要") != r.get("摘要")])
            # 抓到的其他记录不能误认为本轮新增。
            capture(db, catalog[sid], news, pending[sid], only_old=True)
        except Exception:
            failed += 1
    return {"源数": len(selected), "待核对": sum(map(len, pending.values())), "取数失败": failed}


def candidates(db, featured=()):
    """当日优先，同日按评测价值排序；积压重取后在七天内补译。"""
    from . import reading
    now = _time(intake.now())
    if not now:
        return []
    result = []
    window = timedelta(days=7)
    catalog = {s["id"]: s for s in intake.config()}
    for row in getattr(db, "_translation_collected", ()):
        current = db.get("情报库", row["编号"])
        if not matches(current, row, catalog) or reading._reading_note(current):
            continue
        if digest.original_brief(current) and reading._public(current):
            continue
        stamp = _time(row.get("发布时间") or current.get("采集时间"))
        if not stamp or not timedelta(0) <= now - stamp <= window:
            continue
        # 原始载荷中有链接或隐私标记时，交由 payload 的同等保护规则排除。
        if editor.PRIVATE.search(row["标题"] + " " + row["摘要"]):
            continue
        result.append(row)
    def order(row):
        current = db.get("情报库", row["编号"]) or {}
        stamp = (_time(row.get("发布时间")) or _time(current.get("采集时间"))
                 or datetime.min.replace(tzinfo=intake.CN))
        tier = news_policy.decide(row).get("tier")
        return (not row.get("_old"), stamp.date() == now.date(),
                {"P0": 3, "P1": 2, "P2": 1}.get(tier, 0), stamp)

    result.sort(key=order, reverse=True)
    # 先按完整账本聚类，再选最近采集的代表；避免旧版本随后重复翻译。
    public = [r for r in db.rows("情报库") if r.get("标题") and reading._public(r)
              and r.get("状态") not in ("合并", "忽略") and r.get("筛选反馈") != "不相关"]
    representatives = {intel.representative(group)["编号"]
                       for group in intel.clusters(public)}
    selected = {}
    for row in result:
        if row["编号"] in representatives:
            selected.setdefault(row["编号"], row)
    return list(selected.values())


def _cached_fields(fields, article):
    from . import flash

    try:
        return flash.validate({"标题": fields["中文标题"], "摘要": fields["中文摘要"],
                               "摘录": fields["事实摘录"].splitlines(),
                               "推荐理由": fields.get("推荐理由", "")}, article)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def cache_get(db, article):
    """仅复用纯自动公开行或本轮结果，并以本次公开输入重新验证。"""
    from . import flash

    marker = uid("TC", article)
    cached = getattr(db, "_translation_cache", {}).get(marker)
    if cached:
        return _cached_fields(cached, article)
    catalog = {s["id"]: s for s in intake.config()}
    for row in db.rows("情报库"):
        # 只有题名相同的结果可能命中。版本发布的请求会在原始版本号前加产品名。
        title = row.get("标题") or ""
        if not title or (title != article["标题"] and not article["标题"].endswith(" " + title)):
            continue
        if (row.get("采集方式") != "自动" or any(row.get(k) for k in BLOCKED)
                or row.get("摘要状态") != "机器摘录，待核实"
                or not _trusted(row, catalog) or not editor._public_items([row])
                or any(editor.PRIVATE.search(str(row.get(k) or ""))
                       for k in ("中文标题", "中文摘要", "事实摘录"))):
            continue
        try:
            prepared = flash.payload(row)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if prepared and prepared[1] == article:
            checked = _cached_fields(row, article)
            if checked:
                return checked
    return None


def cache_put(db, article, fields):
    """只在进程内缓存经当前公开输入验证的结果。"""
    checked = _cached_fields(fields, article)
    if checked:
        if not hasattr(db, "_translation_cache"):
            db._translation_cache = {}
        db._translation_cache[uid("TC", article)] = checked

