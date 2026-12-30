"""模拟真实表结构，覆盖旧版读报程序仍在运行时的切换。"""
from copy import deepcopy
import json

import pytest

from hm import board_discovery as disc, board_feed, board_library as lib
from hm import board_sync as sync, intake, public_ranks, reader_setup
from tests.test_board_evidence import row
from tests.test_rollout import RolloutAPI

STAMP = "2026-12-29T12:00:00+08:00"
MODEL, PRODUCT = sync.TABLES.values()


class Workspace(RolloutAPI):
    def __init__(self):
        super().__init__()
        self.data = {MODEL:[], PRODUCT:[], lib.SOURCES:[{"编号":disc.SOURCE, "启用":True}],
                     lib.NEWS:[row(_rid="rec1", 我的想法="我的问题", 晚上聊=True),
                               row("manual", _rid="rec2", 采集方式="人工", 关联榜单="手填")]}
        self.writes = []
        for name in (MODEL, PRODUCT):
            self.saved[f"/{name}/views/main"] = dict(view_id="main",view_name="主视图",
                                                     view_type="grid", property={"hidden_fields":["保留"]})
        base = sync.baseline()
        for b in board_feed.catalog():
            r = sync.render(b, base[b["id"]])
            self.data[sync.TABLES[b["kind"]]].append(dict(r,_rid=b["id"]))

    def tables(self):
        return self.data

    def setup(self, fields, primary="编号"):
        assert set(fields) <= {lib.NEWS, MODEL, PRODUCT}
        assert all(d[primary] == 1 for d in fields.values())

    def _fields(self, path):
        if path[1:] in (MODEL, PRODUCT):
            return {k:{"field_id":k, "type":v} for k,v in {**lib.DETAILS, **sync.FIELDS}.items()}
        return super()._fields(path)

    def read(self, name):
        return deepcopy(self.data[name])

    def write(self, name, rows):
        assert name in (lib.NEWS, MODEL, PRODUCT)
        for change in rows:
            self.writes.append(deepcopy(change))
            assert "停用" not in change
            if name == lib.NEWS:
                assert set(change) <= {"_rid", *lib.NEWS_FIELDS}
            if "_rid" in change:
                r = next(r for r in self.data[name] if r["_rid"]==change["_rid"])
                r.update(change)
            else:
                self.data[name].append(dict(change, _rid=name+str(len(self.data[name]))))


@pytest.fixture
def bench(monkeypatch):
    api = Workspace()
    b = disc._candidate(disc.BASE+"/sample-bench", "SampleBench")
    product = disc._candidate(disc.BASE+"/harness-benchmark", "Harness Benchmark")
    def fake(candidate):
        profile = dict(candidate, method="测量同一任务的成功率。", meaning="用于比较。", limits="限本配置。")
        return profile, {"rows":[[i, f"模型{i}", f"{99-i}%"] for i in range(1,6)],"updated":"2026-12-26"}
    monkeypatch.setattr(intake, "now", lambda:STAMP)
    monkeypatch.setattr(sync, "due", lambda *args: False)
    monkeypatch.setattr(disc, "candidates", lambda *args:[b,product,b])
    monkeypatch.setattr(disc, "fetch_board", fake)
    return api, b, product


def test_install_idempotent_and_legacy_reader_compatible(bench, tmp_path):
    api, b, product = bench
    stats = lib.rollout(api)
    assert stats["新收录"] == 2 and stats["原榜数"] == 32 and stats["已核对资料"] == 34
    assert stats["线索视图"] == 1 and stats["关联新闻"] == 1  # 不统计手填行
    assert sum(bool(r.get("调度")) for t in (MODEL, PRODUCT) for r in api.read(t)) == 32
    for table in (MODEL, PRODUCT):
        assert sync.AUTO in api.data[table][-1] and "调度" not in api.data[table][-1]
        assert set(api.saved[f"/{table}/views/main"]["property"]["hidden_fields"]) == {sync.AUTO,sync.RESEARCH,"调度","保留"}
    lead = next(v for v in api.saved.values() if v["view_name"] == "新榜线索")
    assert lead["property"]["filter_info"]["conditions"][0]["value"] == "[true]"
    automatic, manual = api.data[lib.NEWS]
    assert automatic["关联榜单"] == "OSWorld 2.0" and automatic["我的想法"] == "我的问题" and automatic["晚上聊"]
    assert manual["关联榜单"] == "手填"
    assert next(r for r in api.data[PRODUCT] if r["榜单"]=="OSWorld 2.0")["相关新闻"]
    api.writes.clear()
    again = lib.rollout(api)
    assert not api.writes and not again["新收录"] and not again["核对自动榜"]
    api.data[MODEL][-1].update(备注="不公开", 采用与争议="私人内容")
    pub = sync.from_feishu(api)
    assert {b["id"], product["id"]} <= pub.keys()
    raw = json.dumps(pub, ensure_ascii=False)
    assert all(k not in raw for k in ("_rid","不公开","私人内容","手填","我的问题","checksum"))
    p = tmp_path / "standings.json"
    p.write_text(raw)
    html = public_ranks.rank_html("models", snapshot=p)
    assert b["name"] in html and product["name"] not in html
    assert "测量同一任务" in html and "机构简介" in html and "适用局限" in html
    assert product["name"] in public_ranks.rank_html("products", snapshot=p)


def test_stop_survives_rediscovery_and_can_be_undone(bench, monkeypatch):
    api, b, _ = bench
    lib.rollout(api)
    model = api.data[MODEL][-1]
    model["停用"] = True
    first = api.data[MODEL][0]
    first["停用"] = True
    api.data[PRODUCT][-1]["停用"] = True
    monkeypatch.setattr(sync, "due", lambda *a:True)
    monkeypatch.setattr(disc, "fetch_board", lambda *_:pytest.fail("已停用仍访问"))
    lib.sync(api)
    assert model["停用"] and model["收录状态"] == "已停用"
    assert b["id"] not in sync.from_feishu(api)
    assert sync.from_feishu(api)[first["_rid"]]["disabled"]
    model["停用"] = False
    monkeypatch.setattr(sync, "due", lambda *a:False)
    assert not lib.sync(api)["新收录"] and model["收录状态"] == "自动收录"
    assert b["id"] in sync.from_feishu(api)


def test_frozen_board_never_fetched_by_static_refresh(monkeypatch):
    b = board_feed.catalog()[0]
    monkeypatch.setattr(board_feed, "catalog", lambda:[b])
    data = sync.refresh({}, STAMP, lambda _:pytest.fail("已停用仍抓取"),disabled={b["id"]})
    assert data[b["id"]] == sync.baseline()[b["id"]]


def test_failed_or_truncated_refresh_keeps_ranks_and_no_ghost_boards(bench, monkeypatch):
    api,b,_ = bench
    fetch = disc.fetch_board
    monkeypatch.setattr(disc, "fetch_board", lambda _b: (_ for _ in ()).throw(ValueError()))
    result = lib.sync(api)
    assert result["暂未核实"] == 2 and not result["新收录"]
    monkeypatch.setattr(disc, "fetch_board", fetch)
    assert lib.sync(api)["新收录"] == 2
    previous = api.data[MODEL][-1].copy()
    def partial(candidate):
        board, data = fetch(candidate)
        data["rows"] = data["rows"][:2]
        return board, data
    monkeypatch.setattr(disc, "fetch_board", partial)
    monkeypatch.setattr(sync, "due", lambda *_: True)
    summary = lib.sync(api, checked=set(), verify=True)
    assert not summary["新收录"] and summary["沿用旧榜"] == 2
    now = api.data[MODEL][-1]
    assert now["排名与成绩"] == previous["排名与成绩"] and now["收录状态"] == "沿用上次"
    assert sync.from_feishu(api)[b["id"]]["fail"] == 1


def test_deactivated_source_schedule_and_manual_rows(bench, monkeypatch):
    api, b, _ = bench
    api.data[MODEL].append({"榜单":"手填", "原榜":{"link":b["url"]+"/"}, "_rid":"local"})
    assert not lib.sync(api, checked={"unrelated"})["新收录"]
    assert lib.sync(api)["新收录"] == 1
    api.data[lib.SOURCES][0]["启用"] = False
    monkeypatch.setattr(sync, "due", lambda *_:True)
    monkeypatch.setattr(disc, "fetch_board", lambda *_:pytest.fail("信源停用仍抓取"))
    assert not lib.sync(api)["核对自动榜"]
    assert api.data[PRODUCT][-1]["收录状态"] == "信源已停用"
    assert api.data[MODEL][-1]["榜单"] == "手填"


@pytest.mark.parametrize("field", ["board","排名与成绩","原榜"])
def test_public_snapshot_rejects_edited_auto_data(bench, field):
    api,_,_ = bench
    lib.sync(api)
    target = api.data[MODEL][-1]
    if field == "board":
        state = json.loads(target[sync.AUTO])
        state["board"]["meaning"] = "误填的想法"
        target[sync.AUTO] = json.dumps(state)
    elif field == "原榜":
        target[field] = {"link":"https://example.com/"}
    else:
        target[field] = target[field].replace("模型","误填")
    with pytest.raises(ValueError):
        sync.from_feishu(api)


def test_push_marker_scoped_to_library(monkeypatch,tmp_path):
    event = tmp_path / "push.json"
    event.write_text(json.dumps({"head_commit":{"message":"[reader-setup] [board-library] 更新"}}))
    monkeypatch.setenv("GITHUB_EVENT_NAME","push")
    monkeypatch.setenv("GITHUB_EVENT_PATH",str(event))
    monkeypatch.setattr("sys.argv",["hm.reader_setup","--apply"])
    monkeypatch.setattr(reader_setup, "Feishu", Workspace)
    called = []
    monkeypatch.setattr(lib, "rollout", lambda api: called.append("library") or {"通过":True})
    assert reader_setup.main() == 0 and called == ["library"]


def test_first_group_switch_and_version_change_do_not_replace_old_result(bench,monkeypatch):
    api,b,product = bench
    lib.sync(api)
    before = api.data[PRODUCT][-1].copy()
    fetch = disc.fetch_board
    def different(candidate):
        board, data = fetch(candidate)
        board["name"] += " · 另一组"
        return board, data
    monkeypatch.setattr(disc,"fetch_board",different)
    monkeypatch.setattr(sync,"due",lambda *_:True)
    lib.sync(api)
    product = api.data[PRODUCT][-1]
    assert product["收录状态"] == "沿用上次"
    assert product["榜单"] == before["榜单"] and product["排名与成绩"] == before["排名与成绩"]
