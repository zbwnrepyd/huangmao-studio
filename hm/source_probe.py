"""只输出公开信源抓取统计，不输出正文或完整链接。"""
import argparse
import ipaddress
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

from .collect import fetch
from .intake import config

ROOT = Path(__file__).resolve().parents[1]


def candidates():
    path = ROOT / 'probe-candidates.json'
    if path.exists():
        items = json.loads(path.read_text('utf8'))
        if not isinstance(items, list):
            raise ValueError('候选必须是数组')
        return items
    try:
        old = json.loads(subprocess.check_output(
            ['git', 'show', 'origin/main:sources.json'], cwd=ROOT, stderr=subprocess.DEVNULL))
    except (subprocess.CalledProcessError, OSError):
        raise ValueError('无法读取主分支信源') from None
    old_ids = {x['id'] for x in old}
    # 对照新入口，并逐次验证精选默认名单。试读不连接飞书或外部模型。
    return [x for x in config() if x.get('enabled') or
            (x['id'] not in old_ids and ('hosts' in x or x.get('kind') == 'curated'))]


def hostname(link):
    try:
        url = urlsplit(link)
        host = url.hostname or ''
        if url.scheme not in ('http', 'https') or url.username or url.password or not host.isascii():
            return None
        _ = url.port
        if len(host) > 253 or '.' not in host or not all(
            re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
            for label in host.split('.')):
            return None
        try:
            ipaddress.ip_address(host)
            return None
        except ValueError:
            return host
    except (ValueError, TypeError):
        return None


def probe(src):
    result = {'id': src.get('id', ''), 'count': 0, 'newest': '', 'daily': 0, 'hosts': [], 'error': None}
    try:
        news, _ = fetch({**src, 'read_articles': False})
        result['count'] = len(news)
        now = datetime.now(timezone.utc)
        stamps = []
        for row in news:
            host = hostname(row.get('原始链接', ''))
            if host and host not in result['hosts'] and len(result['hosts']) < 3:
                result['hosts'].append(host)
            try:
                stamp = datetime.fromisoformat(row.get('发布时间') or '')
                stamp = stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)
                stamps.append(stamp)
                result['daily'] += int(now - timedelta(hours=24) <= stamp <= now)
            except (ValueError, TypeError, OverflowError):
                pass
        result['newest'] = max(stamps).date().isoformat() if stamps else ''
    except Exception as exc:
        result['error'] = type(exc).__name__
    return result


TRIAL_URLS = {
    "matharena": "https://matharena.ai/competitions",
    "aimo": "https://www.aimoprize.com/updates/",
    "anthropic": "https://www.anthropic.com/research",
}


def trial_parse(name, payload):
    """Count directory entries only; dates come from their own identifiers or metadata."""
    from .collect import _date_time, _index_news
    from .curated import _Links
    if name in {"papers", "hn"}:
        source = next(x for x in config() if x["id"] == name)
        rows = _index_news(payload, source)
        dates = [x["发布时间"][:10] for x in rows if x.get("发布时间")]
        return len(rows), max(dates, default="")
    parser = _Links()
    parser.feed(payload.decode("utf8", errors="replace"))
    seen, dates = set(), []
    for entry in parser.links:
        target = urlsplit(urljoin(TRIAL_URLS[name], entry["href"]))
        if target.scheme != "https" or target.hostname != urlsplit(TRIAL_URLS[name]).hostname or target.username or target.password:
            continue
        if name == "matharena":
            query = parse_qs(target.query)
            values = query.get("comp", [])
            if target.path != "/" or len(values) != 1 or not re.fullmatch(r"[a-zA-Z0-9_-]+", values[0]):
                continue
            key = values[0]
        elif name == "aimo":
            match = re.fullmatch(r"/updates/(\d{4}-\d{2}-\d{2})-[a-z0-9-]+(?:\.md)?/?", target.path)
            if not match:
                continue
            key = target.path.removesuffix(".md").rstrip("/")
            date = _date_time(match.group(1))
            if date:
                dates.append(date[:10])
        else:
            if not re.fullmatch(r"/research/(?!team/)[a-z0-9-]+/?", target.path) or not "".join(entry["text"]).strip():
                continue
            key = target.path.rstrip("/")
            date = _date_time(entry.get("datetime", ""))
            if date:
                dates.append(date[:10])
        seen.add(key)
    return len(seen), max(dates, default="")


def trial_probe(name):
    from .collect import _download
    try:
        url = TRIAL_URLS.get(name) or next(x["url"] for x in config() if x["id"] == name)
        count, newest = trial_parse(name, _download(url))
        return {"id": name, "count": count, "newest": newest, "status": "成功" if count else "无有效条目"}
    except Exception as exc:
        return {"id": name, "count": 0, "newest": "", "status": "失败: " + type(exc).__name__}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--trial", action="store_true", help="只读试读五个候选信源")
    args = parser.parse_args()
    if args.trial:
        with ThreadPoolExecutor(max_workers=5) as pool:
            for result in pool.map(trial_probe, ("matharena", "aimo", "anthropic", "papers", "hn")):
                print("TRIAL " + json.dumps(result, ensure_ascii=False), flush=True)
        return
    with ThreadPoolExecutor(max_workers=8) as pool:
        for result in pool.map(probe, candidates()):
            print('PROBE ' + json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
