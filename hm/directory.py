"""公开榜单目录。只读经过编辑核对的登记文件，不根据源抓取时间推断更新。"""
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .site import validate_public_url

REGISTRY = Path(__file__).resolve().parents[1] / 'web' / 'directory.json'
KINDS = ('models', 'products')
REQUIRED = {'id', 'kind', 'name', 'category', 'publisher', 'summary', 'subjects',
            'method', 'meaning', 'takeaway', 'limits', 'url', 'added', 'checked'}
OPTIONAL = {'updated', 'change', 'evidence'}


def _link(url):
    validate_public_url(url)
    parts = urlsplit(url)
    if (parts.port not in (None, 443) or parts.query or
            re.search(r'(^|\.)(feishu\.cn|larksuite\.com)$', parts.hostname, re.I)):
        raise ValueError('请登记公开来源的永久链接')


def validate(items):
    if not isinstance(items, list):
        raise ValueError('目录应为数组')
    ids, urls = set(), set()
    for row in items:
        if (not isinstance(row, dict) or set(row) != REQUIRED | OPTIONAL | {'featured'}
                or type(row['featured']) is not bool or row['kind'] not in KINDS):
            raise ValueError('目录字段或榜单类型有误')
        for field in REQUIRED | OPTIONAL:
            value = row[field]
            if (not isinstance(value, str) or (field in REQUIRED and not value.strip())
                    or value.strip() != value or not value.isprintable()
                    or re.search(r'飞书|私密|我的想法|内部资料|保密|(?:rec|tbl|fld|vew)[A-Za-z0-9]{10,}', value)):
                raise ValueError(f'请核对公开榜单字段 {field}')
        if (len(row['takeaway']) > 80 or any(not re.search(r'[\u4e00-\u9fff]', row[k])
                for k in ('summary', 'meaning', 'takeaway', 'change') if row[k])
                or len({row['summary'], row['meaning'], row['takeaway']}) != 3):
            raise ValueError('简介、用途和结论须用不同的中文短句，更新摘要须为中文')
        key = row['id']
        link = row['url'].rstrip('/')
        if (not re.fullmatch(r'[a-z][a-z0-9-]{1,62}', key) or key in ids
                or key in {'search', 'sort', 'category'} or link in urls):
            raise ValueError(f'榜单标识或网址重复或无效 {key}')
        ids.add(key)
        urls.add(link)
        _link(row['url'])
        if bool(row['change']) != bool(row['evidence']) or (row['updated'] and not row['change']):
            raise ValueError(f'{key} 更新须有具体内容及公开依据')
        if row['evidence']:
            _link(row['evidence'])
        for field in ('added', 'checked', 'updated'):
            stamp = row[field]
            if stamp and (date.fromisoformat(stamp).isoformat() != stamp or stamp > row['checked']):
                raise ValueError(f'{key} 日期格式错误或晚于核对日')
    return items


def boards(kind):
    if kind not in KINDS:
        raise ValueError('未知榜单')
    items = validate(json.loads(REGISTRY.read_text('utf8')))
    # 日期不明统一排在最后。同日保持编辑原顺序，不引入名次。
    return sorted((item for item in items if item['kind'] == kind),
                  key=lambda row: row['updated'], reverse=True)


if __name__ == '__main__':
    for kind in KINDS:
        rows = boards(kind)
        print(kind, len(rows), '有更新依据', sum(bool(row['evidence']) for row in rows), '有明确日期', sum(bool(row['updated']) for row in rows))
