"""公开 RSS 聚合验收；仅输出计数及公开标题、时间、去参数链接。"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit

from . import events, intel, screen
from .collect import fetch
from .intake import canonical, config
from .store import uid

# 仅选公开媒体、机构研究、博客和播客，不包括社区、视频及仓库更新。
SOURCES = set('''metr-blog deepmind-blog simon-willison latent-main latent-blog epochfeed arcp mlcommons openai interconnects ahead dwarkesh import-ai ail tech-ai the-decoder qbitai infoq-cn tmtpost sspai mit-tech-review-ai verge-ai ars-ai wired-ai marktechpost eugene-yan bens-bites last-week-ai lilian-weng bair cmu-ml mit-ai-news google-research google-ai-blog huggingface-blog allenai far-ai apple-ml practical-ai eye-on-ai twiml-podcast sv101 late-talk kexue leiphone-ai cognitive-revolution acquired transformer-news normal-tech'''.split())


def public_url(value):
    try:
        u = urlsplit(value)
        if u.scheme not in ('http', 'https') or not u.hostname or u.username or u.password:
            return ''
        if u.hostname.lower() in {'github.com', 'youtube.com', 'www.youtube.com', 'youtu.be'}:
            return ''
        return urlunsplit((u.scheme, u.netloc, u.path, '', ''))
    except (TypeError, ValueError):
        return ''


def stamp(row):
    try:
        value = datetime.fromisoformat(row.get('发布时间') or '')
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def show(row):
    return {'sid': row['信源编号'], 'url': public_url(row['原始链接']),
            'time': row.get('发布时间', ''), 'title': row.get('标题', '')[:80]}


def get(source):
    try:
        rows, _ = fetch({**source, 'read_articles': False})
        return rows
    except Exception:
        return []


def main():
    sources = [s for s in config() if s.get('id') in SOURCES and s.get('enabled') is True
               and s.get('kind') == 'rss' and not s.get('video')]
    now = datetime.now(timezone.utc)
    unique = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        for source, articles in zip(sources, pool.map(get, sources)):
            for article in articles:
                when = stamp(article)
                if not when or not now - timedelta(days=30) <= when <= now or not public_url(article.get('原始链接', '')):
                    continue
                try:
                    key = canonical(article['原始链接'])
                except (TypeError, ValueError, KeyError, AttributeError):
                    continue
                if key in unique:
                    continue
                row = screen.enrich(article, source)
                row.update({'编号': uid('I', key), '信源编号': source['id'], '采集方式': '自动', '状态': '待处理'})
                unique[key] = row
    rows = list(unique.values())
    grouped = events.group(rows)
    clusters = intel.clusters(grouped)
    multi = [g for g in clusters if len({intel.origin(r) for r in g}) >= 2]
    print(json.dumps({'rows': len(rows), 'multi_source_groups': len(multi)}, ensure_ascii=False))
    for group in multi[:10]:
        print('GROUP ' + json.dumps([show(r) for r in group], ensure_ascii=False))
    if len(multi) < 5:
        # 仅将同一标题中明确出现的具体版本或专名作为线索，并要求跨语种、跨来源、三日内。
        pattern = re.compile(r'(?i)\b(?:GPT[- ]?\d+(?:[.\-]\d+)*(?:[- ](?:mini|nano|pro|turbo))?|Claude[- ]?(?:Opus|Sonnet|Haiku)?[- ]?\d+(?:[.\-]\d+)*|Gemini[- ]?\d+(?:[.\-]\d+)*(?:[- ](?:Pro|Flash))?|Llama[- ]?\d+(?:[.\-]\d+)*|DeepSeek[- ]?[VR]\d+(?:[.\-]\d+)*|Qwen[- ]?\d+(?:[.\-]\d+)*|Grok[- ]?\d+(?:[.\-]\d+)*|SWE[- ]bench|ARC[- ]AGI(?:[- ]\d+)?|OpenAI|Anthropic|DeepMind|Nvidia)\b')
        cluster_of = {r['编号']: i for i, g in enumerate(clusters) for r in g}
        candidates = []
        for i, a in enumerate(grouped):
            a_cn = bool(re.search(r'[\u3400-\u9fff]', a.get('标题', '')))
            a_keys = {re.sub(r'[\s-]+', '', m.group().casefold()) for m in pattern.finditer(a.get('标题', ''))}
            if not a_keys:
                continue
            for b in grouped[i + 1:]:
                if a['信源编号'] == b['信源编号'] or cluster_of[a['编号']] == cluster_of[b['编号']]:
                    continue
                if a_cn == bool(re.search(r'[\u3400-\u9fff]', b.get('标题', ''))) or abs((stamp(a) - stamp(b)).total_seconds()) > 3 * 86400:
                    continue
                b_keys = {re.sub(r'[\s-]+', '', m.group().casefold()) for m in pattern.finditer(b.get('标题', ''))}
                common = a_keys & b_keys
                if common:
                    candidates.append((abs((stamp(a) - stamp(b)).total_seconds()), show(a), show(b)))
        for _, a, b in sorted(candidates, key=lambda x: x[0])[:5]:
            print('POTENTIAL ' + json.dumps([a, b], ensure_ascii=False))


if __name__ == '__main__':
    main()
