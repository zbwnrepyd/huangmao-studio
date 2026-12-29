import pytest

from hm import flash
from hm.store import Store


class Remote:
    def __init__(self):
        self.rows = {"情报库": {"one": {"编号": "one", "_rid": "r1", "标题": "原文"}},
                     "工作台": {flash.LEDGER: {"编号": flash.LEDGER, "_rid": "ledger"}}}
        self.full = []
        self.single = []

    def read(self, name):
        self.full.append(name)
        return [row.copy() for row in self.rows[name].values()]

    def read_one(self, name, rid):
        self.single.append((name, rid))
        return next(row.copy() for row in self.rows[name].values() if row["_rid"] == rid)

    def write(self, name, rows):
        for row in rows:
            self.rows[name][row["编号"]].update(row)


def test_single_record_refresh_observes_manual_change_and_rejects_identity_change():
    remote = Remote()
    db = Store(remote=remote)
    assert db.require("情报库", "one")["标题"] == "原文"
    remote.rows["情报库"]["one"]["我的想法"] = "人工记录"
    assert flash._fresh(db, "情报库", "one")["我的想法"] == "人工记录"
    assert remote.full == ["情报库"]
    remote.rows["情报库"]["one"]["编号"] = "other"
    with pytest.raises(ValueError, match="编号不符"):
        flash._fresh(db, "情报库", "one")


def test_ledger_commits_recheck_single_record_without_reloading_table():
    remote = Remote()
    db = Store(remote=remote)
    state = dict(version=2, day="2026-12-18", daily=0, monthly=0, keys=[], halt=False)
    flash._commit(db, state)
    state["daily"] = state["monthly"] = 1
    flash._commit(db, state)
    assert remote.full == ["工作台"]
    assert remote.single == [("工作台", "ledger"), ("工作台", "ledger")]
    assert remote.rows["工作台"][flash.LEDGER]["预算账本"] == flash._pack(state)
