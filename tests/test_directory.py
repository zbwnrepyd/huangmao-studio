import pytest

from hm import directory


def test_verified_updates_only_and_no_overlap():
    models, products = (directory.boards(k) for k in directory.KINDS)
    assert models and products
    for rows in (models, products):
        dates = [r['updated'] for r in rows]
        assert dates == sorted(dates, reverse=True)
        assert all(r['evidence'] for r in rows if r['updated'])
    assert not ({m['id'] for m in models} & {p['id'] for p in products})


@pytest.mark.parametrize('bad', [
    {'我的想法': '私密'}, {'evidence': ''}, {'updated': '2099-12-31'},
    {'url': 'https://127.0.0.1/private'}, {'url': 'https://foo.feishu.cn/base/test'},
    {'url': 'https://example.com/?token=secret'}, {'name': '飞书记录'},
    {'id': 'search'}, {'featured': 1}, {'kind': 'unknown'},
    {'summary': ''}, {'summary': 'English only'}, {'ranking': '长' * 161},
])
def test_directory_rejects_invalid_or_private_data(bad):
    row = directory.boards('models')[0]
    with pytest.raises(ValueError):
        directory.validate([{**row, **bad}])


def test_duplicate_entry_rejected():
    row = directory.boards('models')[0]
    with pytest.raises(ValueError):
        directory.validate([row, {**row, 'id': 'another'}])


def test_no_interpretation_fields_required():
    row = directory.boards('models')[0]
    assert directory.validate([{k:v for k,v in row.items() if k not in directory.LEGACY}])


def test_verified_summary_can_have_unknown_date_but_never_unknown_source():
    row = directory.boards('models')[0]
    with pytest.raises(ValueError):
        directory.validate([{**row, 'updated': '', 'ranking': '第 1 名 甲'}])
    row = {**row, 'ranking': ''}
    assert directory.validate([{**row, 'updated': '', 'change': '', 'evidence': ''}])
    assert directory.validate([{**row, 'updated': ''}])
    for bad in ({'evidence': ''}, {'evidence': 'http://fake.test/'}):
        with pytest.raises(ValueError):
            directory.validate([{**row, **bad}])
