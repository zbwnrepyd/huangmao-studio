"""本次公开采集载荷的翻译资格与旧条目核对。"""

from datetime import datetime, timedelta
from urllib.parse import urlsplit

from . import digest, editor, intake
from .store import uid

# 明确列出输出站点；索引源和 GitHub 发布页还须限制路径。
HOSTS = {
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
    "osworld": "/xlang-ai/OSWorld/releases/",
    "inspect": "/UKGovernmentBEIS/inspect_ai/releases/",
    "opencompass": "/open-compass/opencompass/releases/",
    "lm-eval": "/EleutherAI/lm-evaluation-harness/releases/",
    "deepseek": "/deepseek-ai/", "qwen-hf": "/Qwen/", "papers": "/abs/",
    "hn": "/item",
}
# 精确限定新配置的仓库和模型作者，避免索引或重定向放行任意外链。
_REPOS = {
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

BLOCKED = ("收件编号", "附件", "我的想法", "晚上聊", "备注", "跑分编号",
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


def _trusted(row):
    sid = row.get("信源编号")
    domain = HOSTS.get(sid)
    try:
        u = urlsplit(row.get("原始链接", ""))
        return bool(domain and u.scheme == "https" and not u.username and not u.password
                    and u.hostname in (domain, "www." + domain)
                    and (sid not in PATHS or u.path.startswith(PATHS[sid])))
    except (TypeError, ValueError):
        return False


def matches(current, row):
    """重新检查当前账本状态；只用新抓的 row 构造外发数据。"""
    if not current or any(current.get(k) != row.get(k) for k in FIELDS):
        return False
    if (current.get("采集方式") != "自动" or any(current.get(k) for k in BLOCKED)
            or any(current.get(k) for k in TRANSLATED if k != "摘要状态")
            or current.get("摘要状态") not in (None, "", "待补中文摘要", digest.caution(row.get("摘要") or ""))):
        return False
    return bool(_trusted(row) and editor._public_items([current]))


def capture(db, source, articles, before, *, only_old=False):
    """只捕获本次 fetch 原始数据，白名单字段外的数据均丢弃。"""
    if source.get("id") not in HOSTS:
        return
    for article in articles:
        try:
            link = intake.canonical(article["原始链接"])
            key = uid("I", link)
            if any(article.get(k) for k in BLOCKED):
                continue
            row = {k: article.get(k, "") for k in ("标题", "摘要", "原始链接", "发布时间")}
            if not all(isinstance(row[k], str) for k in row):
                continue
            row.update(编号=key, 信源编号=source["id"], 采集方式="自动")
            row["_old"] = key in before
            if not only_old or row["_old"]:
                db._translation_collected.append(row)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue


def refresh_pending(db):
    """只从固定源重取本轮未检查过的读报材料，最多三个源，不读取用户给的地址。"""
    from .collect import fetch
    seen = {r["信源编号"] for r in getattr(db, "_translation_collected", ())}
    catalog = {s["id"]: s for s in intake.config()}
    pending = {}
    for r in db.rows("情报库"):
        sid = r.get("信源编号")
        if (sid in seen or sid not in catalog or not r.get("阅读中")
                or not matches(r, r) or len((r.get("摘要") or "").strip()) < 32
                or (db.get("信源库", sid) or {}).get("启用") is not True):
            continue
        pending.setdefault(sid, set()).add(r["编号"])
    if not hasattr(db, "_translation_collected"):
        db._translation_collected = []
    failed = 0
    for sid in sorted(pending, key=lambda sid: -len(pending[sid]))[:3]:
        try:
            news, _ = fetch(catalog[sid])
            # 抓到的其他记录不能误认为本轮新增。
            capture(db, catalog[sid], news, pending[sid], only_old=True)
        except Exception:
            failed += 1
    return {"源数": min(3, len(pending)), "待核对": sum(map(len, pending.values())), "取数失败": failed}


def candidates(db, featured=()):
    """优先本次新增；空闲时再处理七天内且与公开新抓内容完全一致的旧行。"""
    from . import reading
    now = _time(intake.now())
    if not now:
        return []
    result = []
    for row in getattr(db, "_translation_collected", ()):
        current = db.get("情报库", row["编号"])
        if not matches(current, row):
            continue
        if reading._reading_note(current) and reading._public(current):
            continue
        if row["_old"]:
            stamp = _time(current.get("采集时间") or current.get("发布时间"))
            if not idle(intake.now()) or not stamp or not timedelta(0) <= now - stamp <= timedelta(days=7):
                continue
        if len(row["摘要"].strip()) < 32:
            continue
        # 原始载荷中有链接或隐私标记时，交由 payload 的同等保护规则排除。
        if editor.PRIVATE.search(row["标题"] + " " + row["摘要"]):
            continue
        result.append(row)
    result.sort(key=lambda r: (not r["_old"], r["编号"] in featured,
                               _time(r.get("发布时间")) or datetime.min.replace(tzinfo=intake.CN)), reverse=True)
    return result


def _cached_fields(fields, article):
    from . import flash

    try:
        return flash.validate({"标题": fields["中文标题"], "摘要": fields["中文摘要"],
                               "摘录": fields["事实摘录"].splitlines()}, article)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def cache_get(db, article):
    """仅复用纯自动公开行或本轮结果，并以本次公开输入重新验证。"""
    from . import flash

    marker = uid("TC", article)
    cached = getattr(db, "_translation_cache", {}).get(marker)
    if cached:
        return _cached_fields(cached, article)
    for row in db.rows("情报库"):
        if (row.get("采集方式") != "自动" or any(row.get(k) for k in BLOCKED)
                or row.get("摘要状态") != "机器摘录，待核实"
                or not _trusted(row) or not editor._public_items([row])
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
