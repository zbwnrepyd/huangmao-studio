"""Convert a private mobile snapshot into a narrowly scoped public feed."""

import re
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit

from . import digest, intake, intel, mobile, reader, reading, site, news_policy

_INTERNAL = re.compile(r'(?-i:(?:rec|tbl|vew|fld)(?=[A-Za-z0-9]*[A-Z0-9])[A-Za-z0-9]{5,})|飞书|larksuite|feishu|内部资料|私人|私密|保密|confidential', re.I)
_CHINESE = re.compile(r'[\u4e00-\u9fff]')
_SUMMARIZED = ('已整理的来源摘要', '机器摘录，待核实', '榜单字段整理，待核实', '本地编译，待核实')
_META = {'scope', 'label', 'basis'}


def valid_reason(sentence, source):
    from . import reasons
    if not isinstance(sentence, str) or not sentence or _text(sentence, 105) != sentence:
        return False
    summary = source.get("summary", "")
    # 旧快照曾单独计算两个分差。只有原来那一条可以使用正文以外的旧首句。
    if (source.get("url") == reasons.AAC_URL
            and sentence == "同一段用户语音，场景用文字描述时 Gemini 领先 2.9 分，换成合成环境声后 MiMo 领先 9.8 分。"):
        note = reading._reading_notes(intake.ROOT / "registry" / "reading-notes.json").get(reasons.AAC_URL, {})
        return reading.previous_copy(note, source.get("title"), summary)
    return reasons._valid(sentence, summary, summary, source.get("title", ""))


def valid_ids(ids):
    from .research_queue import ID
    return isinstance(ids, list) and 0 < len(ids) <= 40 and all(
        isinstance(k, str) and ID.fullmatch(k) and not _INTERNAL.search(k) for k in ids)


def valid_metadata(source):
    """不把私有快照中未知、残缺或未经允许的值透传给公开站。"""
    if not _META.issubset(source):
        return False
    scope, label, basis = (source[k] for k in ('scope', 'label', 'basis'))
    labels = set(news_policy.LABELS.values())
    return (scope in ('compare', 'benchmark', 'both') and basis in news_policy.BASES
            and ((scope == 'compare' and label == '')
                 or (scope in ('benchmark', 'both') and label in labels)))


def _text(value, limit, *, public_gathering=False):
    if not isinstance(value, str):
        return ''
    value = mobile.clean(value, limit)
    checked = value
    if public_gathering:
        # 仅豁免明确公开报道的事件措辞，不豁免任何私人资料或身份信息。
        checked = re.sub(r"私人聚会(?=上|中|时|期间)", "聚会", checked)
        if re.search(r"名单|住址|电话|邮箱|联系方式|身份信息|个人信息|隐私|资料", checked):
            return ''
    return '' if _INTERNAL.search(checked) or any(ord(c) < 32 for c in value) else value


# 部分源通过 API 或订阅服务发现内容，正文与采集接口分属不同域名。
_DESTINATIONS = {
    "arxiv-evals": "arxiv.org",
    "arena-image": "arena.ai", "papers": "arxiv.org", "hn": "news.ycombinator.com",
    "codex-cli": "github.com", "issues-anthropics-claude-code": "github.com",
    "issues-cline-cline": "github.com", "latent-main": "latent.space",
    "latent-blog": "latent.space",
}


def _catalog(config=None):
    result = {}
    for item in (config if config is not None else intake.config()):
        name = item.get('name')
        if not isinstance(name, str):
            continue
        hosts = set(item.get('hosts') or [])
        if item['id'] in _DESTINATIONS:
            hosts.add(_DESTINATIONS[item['id']])
        if item['id'] == 'latent-main':
            hosts.update(('www.latent.space', 'www.youtube.com'))
        try:
            hosts.add(urlsplit(item.get('url', '')).hostname or '')
        except ValueError:
            pass
        result.setdefault(name, set()).update(h.lower() for h in hosts if isinstance(h, str))
    return result


def _url(value, hosts):
    if not isinstance(value, str) or len(value) > 2048 or any(ord(c) < 33 or c in '\\<>"' for c in value):
        return ''
    try:
        site.validate_public_url(value)
        parts = urlsplit(value)
        host = (parts.hostname or '').lower()
        if (parts.scheme != 'https' or host not in hosts or parts.username or parts.password
                or parts.port not in (None, 443) or not host or 'feishu' in host or 'larksuite' in host or _INTERNAL.search(unquote(parts.path))
                or re.search(r'(?:^|/)(?:token|secret|password|auth|signature|credential|session|api[_-]?key)(?:/|=|$)', unquote(parts.path), re.I)):
            return ''
        query = reader.public_query(parts)
        if (host, parts.path) in {('news.ycombinator.com', '/item'), ('www.youtube.com', '/watch'),
                                  ('matharena.ai', '/')} and not query:
            return ''
        return 'https://' + host + parts.path + ('?' + query if query else '')
    except ValueError:
        return ''


def public_feed(snapshot, now=None, *, _context=None, _rejections=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    result = {'generated': now.isoformat(), 'events': []}
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('events'), list):
        return result
    generated = reading._time(snapshot.get('generated'))
    if generated:
        result['generated'] = generated.isoformat()
    if _context is None:
        config = intake.config()
        notes = reading._reading_notes(intake.ROOT / 'registry' / 'reading-notes.json')
        catalog = _catalog(config)
    else:
        config, notes, catalog = _context
    categories = {item.get('category') for item in config if isinstance(item.get('category'), str)} | set(intel.KINDS) | {'其他'}
    for event in snapshot['events']:
        if not isinstance(event, dict) or not isinstance(event.get('sources'), list):
            continue
        sources = []
        for source in event['sources']:
            if not isinstance(source, dict):
                continue
            collected = reading._time(source.get('collected'))
            if not collected or collected > now:
                if _rejections is not None: _rejections.append("public_time")
                continue
            name = source.get('source')
            if not isinstance(name, str) or name not in catalog:
                if _rejections is not None: _rejections.append("public_source")
                continue
            url = _url(source.get('url'), catalog[name])
            title = _text(source.get('title'), 220)
            if not url or not title:
                if _rejections is not None: _rejections.append("public_url_or_title")
                continue
            original = source.get('original')
            status = source.get('status')
            gathering = (status in _SUMMARIZED and isinstance(original, str)
                         and bool(re.search(r'\bprivate gathering\b', original, re.I)))
            summary = _text(source.get('summary'), 900, public_gathering=gathering)
            if (not _CHINESE.search(summary) or status not in _SUMMARIZED
                    or (isinstance(original, str) and summary == original.strip() and len(summary) > 180)):
                summary = ''
            # 同一来源已有公开校订时，用它补充缺失的中文摘要。
            note = notes.get(url)
            if (status != '人工整理' and not digest.ready(title, summary) and isinstance(note, dict) and note.get('原文出处') == url
                    and not note.get('原文指纹')
                    and url == source.get('url') and any(item.get('id') == note.get('信源编号') and item.get('name') == name for item in config)):
                title = _text(note.get('标题'), 220) or title
                summary = _text(note.get('正文'), 900)
            if not digest.ready(title, summary):
                if _rejections is not None: _rejections.append("public_summary")
                continue
            published = _text(source.get('published'), 80)
            if not reading._time(published):
                published = '发布时间未披露'
            public = {'title': title, 'summary': summary, 'source': name,
                      'published': published, 'collected': collected.isoformat(), 'url': url}
            if _META.intersection(source):
                if not valid_metadata(source):
                    if _rejections is not None: _rejections.append("public_metadata")
                    continue
                public.update({k: source[k] for k in _META})
                if valid_reason(source.get('reason'), public):
                    public['reason'] = source['reason']
                if valid_ids(source.get('board_ids')):
                    public['board_ids'] = list(dict.fromkeys(source['board_ids']))
            sources.append(public)
        if sources:
            category = event.get('category')
            if not isinstance(category, str) or category not in categories:
                category = '其他'
            result['events'].append({'title': sources[0]['title'], 'category': category,
                                     'collected': sources[0]['collected'], 'sources': sources})
    return result



def audit_ready_rows(rows, now=None):
    """审计已通过 comparison_ready 的记录；结果仅供调用方汇总，勿记录键。"""
    config = intake.config()
    catalog = {item['id']: item for item in config}
    notes = reading._reading_notes(intake.ROOT / 'registry' / 'reading-notes.json')
    context = (config, notes, _catalog(config))
    result = {}
    for row in rows:
        snapshot = mobile.export([row], now, catalog=catalog)
        if not snapshot['events']:
            reason = 'mobile_filtered'
        else:
            rejections = []
            published = public_feed(snapshot, now, _context=context, _rejections=rejections)
            reason = 'public' if published['events'] else (rejections[0] if rejections else 'public_filtered')
        result[row['编号']] = reason
    return result
