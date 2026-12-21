import json
import subprocess
import sys

import pytest
from PIL import Image
from hm import research


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(research, 'ROOT', tmp_path / 'research')
    return tmp_path


def data():
    return {'问题': '问题', '证据': [], '反证': '暂无反证', '待核': '尚无证据'}


def test_empty_and_idempotent(root):
    assert research.listing() == []
    assert not research.ROOT.exists()
    first = research.save(data())['研究编号']
    assert research.save(data())['研究编号'] == first
    assert research.load(first)['素材'] == []
    assert research.listing()[0]['问题'] == '问题'
    assert research.save({**data(), '问题': '新问题'})['研究编号'] != first


def test_assets_privacy_authorization_and_tamper(root):
    image = root / 'private.png'
    Image.new('RGB', (2, 2)).save(image)
    item = {'文件': str(image), '出处': 'https://example.com/source', '说明': '图', '授权': '已授权'}
    key = research.save({**data(), '素材': [item, {**item, '授权': '仅查证'}]})['研究编号']
    loaded = research.load(key)
    assert str(image) not in json.dumps(loaded, ensure_ascii=False)
    assert research.asset_path(key, 1).read_bytes() == image.read_bytes()
    with pytest.raises(ValueError):
        research.asset_path(key, 2)
    with pytest.raises(ValueError):
        research.asset_path(key, True)
    research.asset_path(key, 1).write_bytes(b'broken')
    with pytest.raises(ValueError):
        research.load(key)


def test_invalid_inputs_and_symlink(root):
    image = root / 'image.png'
    Image.new('RGB', (2, 2)).save(image)
    link = root / 'link.png'
    link.symlink_to(image)
    item = {'文件': str(link), '出处': 'https://example.com', '说明': '图', '授权': '未确认'}
    with pytest.raises(ValueError):
        research.save({**data(), '素材': [item]})
    with pytest.raises(ValueError):
        research.save({**data(), '待核': ''})
    with pytest.raises(ValueError):
        research.load('../../secret')
    assert not research.ROOT.exists()


def test_cli_confirmation(tmp_path):
    payload = json.dumps(data(), ensure_ascii=False)
    command = [sys.executable, '-m', 'hm.research', 'save']
    denied = subprocess.run(command, input=payload, text=True, capture_output=True)
    assert denied.returncode != 0
    saved = subprocess.run(command + ['--confirmed'], input=payload, text=True, capture_output=True, cwd=tmp_path, env={'PYTHONPATH': str(__import__('pathlib').Path(__file__).resolve().parents[1])})
    assert saved.returncode == 0, saved.stderr
    assert json.loads(saved.stdout)['研究编号'].startswith('R-')
