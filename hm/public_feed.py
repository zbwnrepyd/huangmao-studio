"""Convert a private mobile snapshot into a narrowly scoped public feed."""

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlsplit

from . import intake, intel, mobile, reading, site

_INTERNAL = re.compile(r'(?-i:(?:rec|tbl|vew|fld)(?=[A-Za-z0-9]*[A-Z0-9])[A-Za-z0-9]{5,})|飞书|larksuite|feishu|内部资料|私人|私密|保密|confidential', re.I)
_CHINESE = re.compile(r'[\u4e00-\u9fff]')
_SUMMARIZED = ('已整理的来源摘要', '机器摘录，待核实', '榜单字段整理，待核实', '本地编译，待核实')


def _text(value, limit):
    if not isinstance(value, str):
        return ''
    value = mobile.clean(value, limit)
    return '' if _INTERNAL.search(value) or any(ord(c) < 32 for c in value) else value


def _catalog():
    result = {}
    for item in intake.config():
        name = item.get('name')
        if not isinstance(name, str):
            continue
        hosts = set(item.get('hosts') or [])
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
        # Public article URLs do not need query parameters or fragments; dropping
        # them also prevents leaking credentials or tracking identifiers.
        if (parts.scheme != 'https' or host not in hosts or parts.username or parts.password
                or parts.port not in (None, 443) or not host or 'feishu' in host or 'larksuite' in host or _INTERNAL.search(unquote(parts.path))
                or re.search(r'(?:^|/)(?:token|secret|password|auth|signature|credential|session|api[_-]?key)(?:/|=|$)', unquote(parts.path), re.I)):
            return ''
        return 'https://' + host + parts.path
    except ValueError:
        return ''


def public_feed(snapshot, now=None):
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
    notes = reading._reading_notes(intake.ROOT / 'registry' / 'reading-notes.json')
    catalog = _catalog()
    categories = {item.get('category') for item in intake.config() if isinstance(item.get('category'), str)} | set(intel.KINDS) | {'其他'}
    for event in snapshot['events']:
        if not isinstance(event, dict) or not isinstance(event.get('sources'), list):
            continue
        sources = []
        for source in event['sources']:
            if not isinstance(source, dict):
                continue
            collected = reading._time(source.get('collected'))
            if not collected or not timedelta(0) <= now - collected <= timedelta(hours=24):
                continue
            name = source.get('source')
            if not isinstance(name, str) or name not in catalog:
                continue
            url = _url(source.get('url'), catalog[name])
            title = _text(source.get('title'), 220)
            if not url or not title:
                continue
            summary = _text(source.get('summary'), 900)
            original = source.get('original')
            status = source.get('status')
            if (not _CHINESE.search(summary) or (isinstance(original, str) and original.strip() and summary == original.strip())
                    or status not in _SUMMARIZED):
                summary = ''
            # 同一来源已有公开校订时，用它补充缺失的中文摘要。
            note = notes.get(url)
            if (not summary and isinstance(note, dict) and note.get('原文出处') == url
                    and url == source.get('url')):
                title = _text(note.get('标题'), 220) or title
                summary = _text(note.get('正文'), 900)
            published = _text(source.get('published'), 80)
            if not reading._time(published):
                published = '发布时间未披露'
            sources.append({'title': title, 'summary': summary, 'source': name,
                            'published': published, 'collected': collected.isoformat(), 'url': url})
        if sources:
            category = event.get('category')
            if not isinstance(category, str) or category not in categories:
                category = '其他'
            result['events'].append({'title': sources[0]['title'], 'category': category,
                                     'collected': sources[0]['collected'], 'sources': sources})
    return result
