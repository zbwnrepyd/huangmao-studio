"""把新闻中的公开论文送进现有榜单任务；进度随 01 原记录保存。"""
from datetime import timedelta
from hashlib import sha256
import json
import re
from time import monotonic

from . import board_discovery, mobile, reading

FIELD = "入榜记录"
REASON = "推荐理由"
ID = re.compile(r"[a-z][a-z0-9-]{1,62}")
LINK = re.compile(r"https://(?:arxiv\.org/(?:abs|html)/\d{4}\.\d{4,5}(?:v\d+)?(?:#[A-Za-z0-9.]+)?|hieugiaosu\.github\.io/AAC-Bench/?)")
NEW = re.compile(r"(?i)(?:introduc\w*|propos\w*|present\w*|releas\w*|launch\w*|推出|发布|提出).{0,80}(?:bench\w*|eval\w*|评测|榜单)")


def read_note(row):
    try:
        data = json.loads(row.get(FIELD) or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _source(row):
    if (row.get("采集方式") != "自动" or row.get("收件编号") or not row.get("编号")
            or row.get("状态") in ("合并", "忽略") or row.get("筛选反馈") == "不相关"):
        return None
    refs = row.get("引用链接")
    if isinstance(refs, str):
        refs = refs.split()
    refs = [v for v in (refs if isinstance(refs, list) else []) if isinstance(v, str) and LINK.fullmatch(v)]
    url = row.get("原始链接") or ""
    if not isinstance(url, str) or not (LINK.fullmatch(url) or refs):
        return None
    raw = " ".join(str(row.get(k) or "") for k in ("标题", "摘要", "中文摘要"))
    if not (row.get("新榜线索") or reading.news_decision(row).get("code") in ("B01", "B02")
            or NEW.search(raw) or re.search(r"(?i)\b[\w-]+(?:bench|eval)\b", str(row.get("标题") or ""))):
        return None
    if not mobile.export([row])["events"]:
        return None
    # 发现器只收到许可的公开链接。正文、用户标记、来源以外的 URL 都不出表。
    return {"原始链接":url if LINK.fullmatch(url) else "", "引用链接":refs,
            "信源编号":row["信源编号"]}


def offer(rows, enabled, stamp, *, seconds=75):
    """优先看有新材料的线索。只对到期项重新查证，超时项目留给下一轮。"""
    now = reading._time(stamp)
    tasks = []
    # 解析器支持新表头时，只将旧的缺项重新排队，不动已核实榜单。
    parser = 3
    for row in rows:
        if row.get("信源编号") not in enabled:
            continue
        source = _source(row)
        if not source:
            continue
        version = json.dumps([source, row.get("标题"), row.get("摘要")], sort_keys=True, ensure_ascii=False)
        fingerprint = sha256(version.encode()).hexdigest()[:20]
        old = read_note(row)
        same = old.get("fingerprint") == fingerprint
        retry = reading._time(old.get("next")) if same and old.get("parser") == parser else None
        if same and (old.get("verified") or retry and retry > now):
            continue
        tasks.append((row["编号"], source, fingerprint, retry, not bool(row.get("新榜线索")), str(row.get("采集时间") or "")))
    # 同链接的转载共享一次回源。未处理过的在到期重查之前。
    tasks.sort(key=lambda t: t[5], reverse=True)
    tasks.sort(key=lambda t: (bool(t[3]), t[3] or now, t[4]))
    deadline, found, progress, cache = monotonic() + seconds, {}, {}, {}
    for key, source, fingerprint, *_ in tasks:
        if monotonic() >= deadline:
            break
        url = source["原始链接"] or source["引用链接"][0]
        # 一条报道可引出多篇论文。只请求白名单原始链接，转载复用已读结果。
        candidates = []
        for link in dict.fromkeys([url, *source["引用链接"]]):
            if link not in cache:
                if monotonic() >= deadline:
                    break
                try:
                    cache[link] = board_discovery.discover_source(
                        {"原始链接":link, "信源编号":source["信源编号"]})
                except (ValueError, OSError, IndexError, KeyError, UnicodeError):
                    cache[link] = []
            candidates.extend(b for b in cache[link] if board_discovery.trusted(b))
        for candidate in candidates:
            found.setdefault(candidate["id"], candidate)
        progress[key] = {"parser":parser, "fingerprint":fingerprint, "source":url, "attempted":[b["id"] for b in candidates]}
    return list(found.values()), progress, len(tasks)-len(progress)


def status(row, ids, attempt, states, stamp):
    """每个候选只在核验通过时结束追查。既有失败榜由自己的调度重试。"""
    record = read_note(row)
    if attempt is not None:
        record = dict(attempt)
        candidates = record.pop("attempted")
        if candidates and all(k in states for k in candidates):
            record["verified"] = candidates
        else:
            record["missing"] = "成绩表未通过核验" if candidates else "待查同条件成绩表"
            record["next"] = (reading._time(stamp) + timedelta(hours=6 if candidates else 24)).isoformat()
    if ids:
        record["ids"] = sorted(set(ids))
    else:
        record.pop("ids", None)
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True) if record else ""
