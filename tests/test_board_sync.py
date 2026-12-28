from copy import deepcopy
from pathlib import Path
import json

import pytest

from hm import board_feed as feed, board_sync as sync, board_setup, layout, public_ranks
from hm.feishu import Feishu, FeishuError

STAMP = '2026-12-28T10:00:00+08:00'


def test_full_data_roundtrips_without_per_score_records():
    catalog = feed.catalog()
    items = sync.baseline()
    assert {b["id"] for b in catalog} == set(items)
    for b in catalog:
        data = items[b['id']]
        row = sync.render(b, data)
        assert len(row["排名与成绩"]) < 90000
        assert sync.decode(row) == (b["id"], data)


def test_never_overwrite_good_rows_on_failure_or_partial(monkeypatch):
    b = next(b for b in feed.catalog() if b["id"]=="arena-text")
    monkeypatch.setattr(feed, "catalog", lambda: [b])
    first = sync.baseline()[b["id"]]
    def short(_):
        return dict(first, rows=first["rows"][:2])
    previous = sync.refresh({}, STAMP, short)
    item = previous[b["id"]]
    assert item["rows"] == first["rows"] and item["fail"] == 1 and item["checked"] == first["checked"]
    assert not sync.due(b,item,STAMP)
    assert sync.due(b,item,"2026-12-28T12:00:00+08:00")
    assert not sync.due(b,dict(success=STAMP), "2026-12-28T13:00:00+08:00")
    assert sync.due(b,dict(success=STAMP,changes=[STAMP]*30), "2026-12-28T13:00:00+08:00")


def test_arena_truncated_rejected_and_native_ties_held():
    def get(url):
        return json.dumps(dict(partial=True, rows=[{}]))
    with pytest.raises(ValueError):
        feed._arena("arena-text",get)
    assert feed._sort([("甲","82"),("乙","88"),("丙","88")]) == [[1,"乙","88"],[1,"丙","88"],[3,"甲","82"]]
    with pytest.raises(ValueError):
        feed.check(dict(updated="", rows=[[1,"甲","3"],[3,"乙","2"]]))


def test_sync_again_does_not_create_duplicates(monkeypatch):
    class Api:
        db = {name:[] for name in sync.TABLES.values()}
        def read(self, name):
            return deepcopy(self.db[name])
        def write(self, name, rows):
            assert not any("_rid" in r for r in rows)
            self.db[name].extend(dict(r,_rid=str(i)) for i,r in enumerate(rows))
    api = Api()
    original = sync.refresh
    monkeypatch.setattr(sync, "refresh", lambda old, _: original(old,STAMP,lambda b:sync.baseline()[b['id']]))
    assert sync.sync(api)["写入"] == len(feed.catalog())
    assert sync.sync(api)["写入"] == 0


def test_name_cutover_keeps_ids_and_rejects_duplicates(monkeypatch):
    monkeypatch.delenv("HM_TABLE_IDS", raising=False)
    api = object.__new__(Feishu)
    api._tables_path = "/tables"
    rows = [dict(name=n,table_id=str(i)) for i,n in enumerate([*layout.LEGACY_NAMES,"01 情报中心"])]
    monkeypatch.setattr(api, "_pages", lambda _: rows)
    monkeypatch.setattr(api, "_call", lambda method,path,payload: rows[int(path.split("/")[-1])].update(payload))
    before = api.tables()
    assert board_setup.rename(api) == len(layout.LEGACY_NAMES)
    assert board_setup.rename(api) == 0 and api.tables() == before
    rows.append(dict(name="02 成稿库",table_id="other"))
    with pytest.raises(FeishuError):
        api.tables()


def test_full_table_no_private_fields_and_safe_text(tmp_path):
    data = sync.baseline()
    data["arena-text"]["rows"][-1][1] = "<script>bad()</script>"
    data["arena-text"]["extra"] = "私人草稿"
    p = tmp_path/"standings.json"
    p.write_text(json.dumps(data))
    html = public_ranks.rank_html("models",snapshot=p)
    assert "&lt;script&gt;bad()" in html and "<script>bad()" not in html and "私人草稿" not in html
    assert html.count("<tbody>") == sum(b["kind"]=="models" for b in feed.catalog())


class Reader:
    def __init__(self):
        self.calls = []
        self.db = {t: [] for t in sync.TABLES.values()}
        seed = sync.baseline()
        for b in feed.catalog():
            item = dict(seed[b["id"]], checked=STAMP, fail=1, error="私人错误", extra="内部备注")
            row = sync.render(b, item)
            row.update(_rid="私有编号", 我的想法="未公开草稿")
            self.db[sync.TABLES[b["kind"]]].append(row)

    def read(self, table):
        self.calls.append(table)
        return deepcopy(self.db[table])


def test_reader_only_uses_two_tables_and_projects_public_values(tmp_path, monkeypatch):
    api = Reader()
    path = tmp_path / "standings.json"
    monkeypatch.setattr(sync, "refresh", lambda *_: pytest.fail("网站不可重复访问原榜"))
    sync.publish(path, api=api)
    assert api.calls == ["02 模型榜", "03 产品榜"]
    raw = path.read_text()
    assert not any(token in raw for token in ("私有编号", "内部备注", "私人错误", "未公开草稿", "checksum"))
    public = json.loads(raw)
    seed = sync.baseline()
    assert public.keys() == seed.keys()
    for key, item in public.items():
        assert item == dict(seed[key], fail=1, error="原榜更新失败")
    for kind in sync.TABLES:
        html = public_ranks.rank_html(kind, snapshot=path)
        assert html.count("<tbody>") == len(api.db[sync.TABLES[kind]])


@pytest.mark.parametrize("case", ["permission", "partial", "duplicate", "edited", "url", "legacy", "swapped"])
def test_reader_keeps_previous_file_on_invalid_or_inaccessible_board(tmp_path, case):
    api = Reader()
    path = tmp_path / "standings.json"
    sync.publish(path, api=api)
    previous = path.read_bytes()
    models, products = api.db.values()
    row = models[0]
    if case == "permission":
        read = api.read
        def denied(table):
            if table == "03 产品榜":
                raise FeishuError("无权限")
            return read(table)
        api.read = denied
    elif case == "partial":
        products.pop()
    elif case == "duplicate":
        models.append(row)
    elif case == "edited":
        row["排名与成绩"] = row["排名与成绩"].replace(". ", ". 误贴草稿 ", 1)
    elif case == "url":
        row["原榜"]["link"] = "https://example.org"
    elif case == "legacy":
        meta = json.loads(row["调度"])
        del meta["checksum"]
        row["调度"] = json.dumps(meta)
    else:
        products.append(models.pop())
    with pytest.raises((ValueError, FeishuError)):
        sync.publish(path, api=api)
    assert path.read_bytes() == previous


def test_upgrade_legacy_without_republishing_accidental_text(monkeypatch):
    api = Reader()
    for rows in api.db.values():
        for r in rows:
            meta = json.loads(r["调度"])
            del meta["checksum"]
            r["调度"] = json.dumps(meta)
    row = api.db["02 模型榜"][0]
    row["排名与成绩"] = row["排名与成绩"].replace(". ", ". 误贴草稿 ", 1)
    key = json.loads(row["调度"])["id"]
    def fresh(old, stamp):
        assert key not in old
        return {**old, key: sync.baseline()[key]}
    def save(table, updates):
        for update in updates:
            next(r for r in api.db[table] if r["榜单"] == update["榜单"]).update(update)
    api.write = save
    monkeypatch.setattr(sync, "refresh", fresh)
    assert sync.sync(api)["写入"] == len(feed.catalog())
    assert sync.from_feishu(api)[key] == sync.baseline()[key]


def test_first_publish_writes_even_if_same_as_seed_then_skips_unchanged(tmp_path, monkeypatch):
    api = Reader()
    for rows in api.db.values():
        for row in rows:
            meta = json.loads(row["调度"])
            meta.pop("fail")
            meta.pop("error")
            row["调度"] = json.dumps(meta)
    path = tmp_path / "standings.json"
    assert sync.from_feishu(api) == sync.baseline()
    sync.publish(path, api=api)
    assert json.loads(path.read_text()) == sync.baseline()
    monkeypatch.setattr("hm.mobile.write_snapshot", lambda *_: pytest.fail("重复写入"))
    sync.publish(path, api=api)
