from copy import deepcopy
from urllib.parse import unquote

import pytest
from hm import layout
from tests import rehearse
from tests.test_workspace import API

NAMES = {k: '98 演练 · ' + k for k in ('选题库', '选题素材', '作品库')}


class Staging(API):
    def __init__(self):
        super().__init__()
        for k, table in NAMES.items():
            self.schema[table] = deepcopy(layout.FIELDS[k])
            self.data[table] = {}
        self.uploads = []
        self.deleted = []

    def upload_illustration(self, content):
        assert content.startswith(b'\x89PNG')
        self.uploads.append(content)
        return 'fixture-token'

    def _call(self, method, path, body=None):
        for table in NAMES.values():
            base = '/' + table + '/records'
            if method == 'POST' and path == base:
                self.write(table, [body['fields']])
                return {}
            if method == 'DELETE' and path.startswith(base + '/'):
                rid = unquote(path[len(base) + 1:])
                self.deleted.append((table, rid))
                del self.data[table][rid]
                return {}
        return super()._call(method, path, body)


def test_full_run_and_cleanup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    api = Staging()
    before = deepcopy({k:v for k,v in api.data.items() if k not in NAMES.values()})
    assert rehearse.run(api, NAMES)['状态'] == '通过'
    assert len(api.uploads) == 1 and len(api.deleted) == 6
    assert all(not api.data[t] for t in NAMES.values())
    assert {k:v for k,v in api.data.items() if k not in NAMES.values()} == before
    assert all(table in NAMES.values() for table, _ in api.writes)


def test_nonempty_or_production_rejected_without_deleting(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    api = Staging()
    api.data[NAMES['选题库']]['user'] = {'_rid':'user', '编号':'私有'}
    with pytest.raises(ValueError, match='未完成'):
        rehearse.run(api, NAMES)
    assert not api.deleted and api.data[NAMES['选题库']]['user']['编号'] == '私有'
    with pytest.raises(ValueError):
        rehearse.run(api, NAMES | {'作品库': layout.NAMES['作品库']})
    assert not api.deleted


def test_changed_row_is_not_deleted(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    api = Staging()
    original = api.upload_illustration
    def change(content):
        token = original(content)
        row = next(iter(api.data[NAMES['选题库']].values()))
        row['人工备注'] = '保留'
        return token
    api.upload_illustration = change
    with pytest.raises(ValueError, match='未完成'):
        rehearse.run(api, NAMES)
    assert not api.deleted
    assert next(iter(api.data[NAMES['选题库']].values()))['人工备注'] == '保留'


def test_recover_only_exact_interrupted_sample(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    api = Staging()
    isolated = rehearse._Isolated(api, NAMES)
    db = rehearse.Store(remote=layout.Remote(isolated))
    rehearse._sample(db, 'rehearsal-' + 'e'*24)
    row = api.data[NAMES['选题素材']]['4']
    row['H'] = '3.0'
    row['人工备注'] = '另有内容'
    with pytest.raises(ValueError, match='不匹配'):
        rehearse.recover(api, NAMES)
    assert not api.deleted
    del row['人工备注']
    rehearse.recover(api, NAMES)
    assert len(api.deleted) == 5 and not any(api.read(name) for name in NAMES.values())


def test_failed_upload_does_not_leave_records(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    api = Staging()
    def denied(data):
        raise rehearse.MediaUploadError("denied")
    api.upload_illustration = denied
    with pytest.raises(rehearse.MediaUploadError):
        rehearse.run(api, NAMES)
    assert not any(api.read(t) for t in NAMES.values())
