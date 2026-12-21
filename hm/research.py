"""本地私有研究档案；显式确认后保存。"""
import argparse
import hashlib
import io
import json
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from PIL import Image
from .store import uid

ROOT = Path('runtime') / 'research'


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _url(value):
    if not _text(value):
        return False
    try:
        u = urlsplit(value)
        return u.scheme == 'https' and bool(u.hostname) and not u.username and not u.password and not any(c.isspace() for c in value)
    except ValueError:
        return False


def _safe(path):
    path = Path(path)
    if '..' in path.parts:
        raise ValueError('路径不能包含上级目录')
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError('路径不能包含符号链接')
    return path


def _folder(key):
    if not isinstance(key, str) or not re.fullmatch(r'R-[0-9a-f]{20}', key):
        raise ValueError('研究编号无效')
    return _safe(ROOT / key)


def _image(raw):
    try:
        with Image.open(io.BytesIO(raw)) as im:
            fmt = im.format
            if fmt not in ('PNG', 'JPEG'):
                raise ValueError('仅支持 PNG 和 JPEG 图片')
            im.verify()
        with Image.open(io.BytesIO(raw)) as im:
            im.load()
        return 'png' if fmt == 'PNG' else 'jpg'
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError('图片无效') from exc


def _validate(data, stored=False):
    required = {'问题', '证据', '反证', '待核', '素材'}
    if not isinstance(data, dict) or not required <= data.keys() or data.keys() - required - {'情报编号', '选题编号'}:
        raise ValueError('研究字段不完整或含未知字段')
    if not all(_text(data[k]) for k in ('问题', '反证', '待核')):
        raise ValueError('问题、反证和待核须为非空文本')
    if any(not _text(data[k]) for k in ('情报编号', '选题编号') if k in data):
        raise ValueError('关联编号须为非空文本')
    if not isinstance(data['证据'], list) or not isinstance(data['素材'], list):
        raise ValueError('证据和素材须为列表')
    if not data['证据'] and data['待核'].strip() in ('无', '暂无', '没有', '无待核', '暂无待核', '不适用', '无。', '暂无。'):
        raise ValueError('证据为空时须说明具体待核内容')
    for e in data['证据']:
        if not isinstance(e, dict) or set(e) != {'事实', '出处', '位置', '局限'} or not all(_text(e[k]) for k in ('事实', '位置', '局限')) or not _url(e['出处']):
            raise ValueError('证据格式无效')
    for a in data['素材']:
        fields = {'文件', '出处', '说明', '授权'} | ({'摘要'} if stored else set())
        if not isinstance(a, dict) or set(a) != fields or not _text(a['文件']) or not _url(a['出处']) or not _text(a['说明']) or a['授权'] not in ('已授权', '仅查证', '未确认'):
            raise ValueError('素材格式无效')
        if stored and (not re.fullmatch(r'asset-[1-9][0-9]*\.(png|jpg)', a['文件']) or not isinstance(a['摘要'], str) or not re.fullmatch(r'[0-9a-f]{64}', a['摘要'])):
            raise ValueError('素材记录无效')


def save(data):
    if not isinstance(data, dict):
        raise ValueError('请输入研究对象')
    data = dict(data)
    data.setdefault('素材', [])
    _validate(data)
    assets, files = [], []
    for index, item in enumerate(data['素材'], 1):
        name = item['文件']
        if '://' in name:
            raise ValueError('素材文件须为本地图片')
        path = _safe(name)
        if not path.is_file():
            raise ValueError('素材文件不存在')
        raw = path.read_bytes()
        ext = _image(raw)
        files.append(raw)
        assets.append({**item, '文件': f'asset-{index}.{ext}', '摘要': hashlib.sha256(raw).hexdigest()})
    data['素材'] = assets
    key = uid('R', data)
    folder = _folder(key)
    _safe(ROOT)
    if folder.exists():
        load(key)
        return {'研究编号': key}
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=ROOT, prefix='.research-') as tmp:
        stage = Path(tmp) / key
        stage.mkdir(mode=0o700)
        for item, raw in zip(assets, files):
            (stage / item['文件']).write_bytes(raw)
            (stage / item['文件']).chmod(0o600)
        (stage / 'research.json').write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2), encoding='utf8')
        (stage / 'research.json').chmod(0o600)
        try:
            stage.rename(folder)
        except OSError:
            if not folder.exists():
                raise
            load(key)
    return {'研究编号': key}


def load(key):
    folder = _folder(key)
    try:
        path = _safe(folder / 'research.json')
        data = json.loads(path.read_text(encoding='utf8'))
        _validate(data, stored=True)
        if uid('R', data) != key:
            raise ValueError('研究内容已变更')
        for i, item in enumerate(data['素材'], 1):
            if not item['文件'].startswith(f'asset-{i}.'):
                raise ValueError('素材编号异常')
            raw = _safe(folder / item['文件']).read_bytes()
            if hashlib.sha256(raw).hexdigest() != item['摘要'] or not item['文件'].endswith('.' + _image(raw)):
                raise ValueError('素材已变更')
        return {'研究编号': key, **data}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ValueError('研究档案缺失或已损坏') from exc


def listing():
    _safe(ROOT)
    if not ROOT.exists():
        return []
    result = []
    for folder in sorted(ROOT.iterdir()):
        if not re.fullmatch(r'R-[0-9a-f]{20}', folder.name):
            continue
        try:
            path = _safe(folder / 'research.json')
            data = json.loads(path.read_text(encoding='utf8'))
            _validate(data, stored=True)
            if uid('R', data) != folder.name:
                raise ValueError('研究内容已变更')
            result.append({k: v for k, v in {'研究编号': folder.name, **data}.items()
                           if k in ('研究编号', '问题', '情报编号', '选题编号')})
        except (OSError, ValueError, TypeError, KeyError):
            result.append({'研究编号': folder.name, '状态': '无法读取，请核对档案'})
    return result


def asset_path(key, index):
    data = load(key)
    if type(index) is not int or not 1 <= index <= len(data['素材']):
        raise ValueError('素材序号无效')
    asset = data['素材'][index - 1]
    if asset['授权'] != '已授权':
        raise ValueError('素材未确认授权，不能用于发布')
    return _safe(_folder(key) / asset['文件']).absolute()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('save').add_argument('--confirmed', action='store_true', required=True)
    actions.add_parser('list')
    actions.add_parser('show').add_argument('key')
    args = parser.parse_args()
    if args.action == 'save':
        os.umask(0o077)
        return save(json.load(sys.stdin))
    if args.action == 'list':
        return listing()
    return load(args.key)


if __name__ == '__main__':
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (ValueError, OSError) as exc:
        sys.exit(f'本地操作未完成：{exc}')
