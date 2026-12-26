from copy import deepcopy
from datetime import datetime, timedelta

import pytest
import yaml

from hm import layout, operations, workspace
from hm.review import BEIJING
from tests.test_views import FakeFeishu

NOW = datetime(2026, 12, 23, 8, 23, tzinfo=BEIJING)


class API(FakeFeishu):
    def __init__(self):
        super().__init__()
        self.schema = deepcopy(layout.PHYSICAL)
        self.data = {table: {} for table in self.schema}
        self.data["私人项目"] = {"x": {"内容": "留给其他项目"}}
        self.forms = set()
        self.writes = []

    def tables(self):
        return {t: t for t in self.data}

    def setup(self, schema, primary="编号"):
        for table, fields in schema.items():
            assert fields[primary] == 1
            self.data.setdefault(table, {})
            self.schema.setdefault(table, {}).update(fields)

    def _fields(self, path):
        return {
            name: {
                "field_id": name,
                "type": kind,
                "is_primary": name == ("名称" if path[1:] == workspace.TABLE else "编号"),
            }
            for name, kind in self.schema[path[1:]].items()
        }

    def form(self, table, name):
        self.forms.add((table, name))

    def read(self, table):
        assert table != "私人项目"
        return deepcopy(list(self.data[table].values()))

    def write(self, table, patches):
        assert table != "私人项目"
        self.writes.append((table, patches))
        for patch in patches:
            rid = patch.get("_rid") or str(len(self.data[table]) + 1)
            self.data[table].setdefault(rid, {"_rid": rid}).update(patch)


def test_no_shell_or_implicit_access():
    spec = workspace.manifest()
    rows = list(workspace.catalog(spec))
    assert len([r for r in rows if r["类型"] == "Agent"]) == 1
    assert all("爆文" not in str(r) for r in rows)
    assert len(rows) == len({r["稳定标识"] for r in rows})
    assert all((workspace.ROOT / f["guide"]).is_file() for f in spec["flows"].values())
    with pytest.raises(ValueError, match="未启用"):
        workspace.manifest(workspace.ROOT / "examples/agent.disabled.yaml")
    assert "viral" not in (workspace.ROOT / ".github/workflows/studio.yml").read_text()
    assert not any("爆文" in n for n in layout.PHYSICAL)


def test_setup_repeat_and_foreign_project():
    api = API()
    report = workspace.setup(api)
    assert report["verified"] == 23 and not report["failed"]
    assert api.forms == {("01 情报中心", "丢一条灵感")}
    assert {v["view_name"] for v in api.saved.values()} == {
        "今日读报",
        "今晚聊",
        "全部情报", "今日待处理", "选题素材", "选题会",
        "AI选型指导", "AI初创图鉴", "Benchmark前沿", "黄毛小剧场",
        "栏目管理", "信源管理", "预算用量", "查跑分", "待发布", "复盘报告", "24小时回填", "7天回填",
        "待填数据",
        "已发复盘",
        "Agent",
        "数据表",
        "工作流",
    }
    foreign = {"所属Agent": "next", "稳定标识": "next", "名称": "保留", "类型": "Agent"}
    table = api.data[workspace.TABLE]
    table["other"] = foreign
    table["1"]["人工备注"] = "保留"
    before = deepcopy(api.data)
    api.writes.clear()
    assert workspace.setup(api)["created"] == 0
    assert api.data == before and not api.writes
    assert not any("爆文" in name for name in api.tables())
    table["copy"] = table["1"].copy()
    with pytest.raises(ValueError, match="重复"):
        workspace.sync(api, NOW)


def test_unowned_same_name_table_is_not_adopted():
    api = API()
    api.schema[workspace.TABLE] = {"名称": 1}
    api.data[workspace.TABLE] = {}
    with pytest.raises(ValueError, match="同名"):
        workspace.setup(api)
    assert not api.writes and not api.forms


def test_reports_late_receipt_and_rollover():
    api = API()
    api.data[workspace.TABLE] = {}
    key = "huangmao-studio"

    def report(phase, run, seconds):
        workspace.sync(
            api,
            NOW + timedelta(seconds=seconds),
            {"flow": "cycle", "run": run, "phase": phase, "output": "中文摘要 1/2"},
        )
        return workspace._existing(api, key)

    first = report("start", "32.1", 0)
    assert first[key]["状态"] == "执行中"
    flow = key + "/flow/cycle"
    assert workspace.health(first[flow], NOW + timedelta(minutes=21)) == "超时待查"
    assert report("success", "32.1", 30)[flow]["产出"] == "中文摘要 1/2"
    report("start", "32.2", 55)
    assert report("failure", "32.1", 56)[flow]["状态"] == "执行中"
    row = report("failure", "32.2", 60)[flow]
    assert row["状态"] == "失败" and row["最近成功"] == workspace.stamp(NOW + timedelta(seconds=30))
    assert workspace.next_run("cycle", NOW) == NOW + timedelta(hours=2)
    assert workspace.next_run("month", NOW) == datetime(2027, 1, 1, 20, 43, tzinfo=BEIJING)
    assert workspace.next_run("review", NOW).weekday() == 6
    assert workspace.health(row, NOW + timedelta(hours=3)) == "未按时收到结果"


def test_reminders_per_account_zeros_partial_missed_and_waiting():
    api = API()
    topics, posts = layout.NAMES["选题库"], layout.NAMES["发布记录"]
    api.write(topics, [{"编号": "t", "状态": "已发布"}, {"编号": "draft", "记录类型": "稿件"}])
    p = {"选题编号": "t", "状态": "已发布", "实际时间": (NOW - timedelta(days=1)).isoformat()}
    api.write(
        posts,
        [
            {**p, "编号": "a", "平台": "小红书", "24小时阅读": 0, "24小时涨粉": 0},
            {**p, "编号": "b", "平台": "公众号", "实际时间": NOW.isoformat()},
            {**p, "编号": "c", "状态": "待发布"},
            {"记录类型": "复盘", "编号": "d"},
        ],
    )
    operations.refresh(api, NOW)
    a, b, c, d = api.data[posts].values()
    assert a["回填提示"] == "24小时缺收藏"
    assert not any(x.get("待填数据") for x in (b, c, d))
    assert all("写作阶段" not in row and "发布进度" not in row for row in api.data[topics].values())
    assert not {"写作阶段", "发布进度"}.intersection(api.schema[topics])
    a["24小时收藏"] = 0
    operations.refresh(api, NOW)
    assert not a["待填数据"]
    operations.refresh(api, NOW + timedelta(days=7))
    assert a["回填提示"].startswith("7天缺")
    assert all(x in b["回填提示"] for x in ("24小时", "7天", "分享"))
    b["24小时缺测"] = True
    b.update({"7天阅读": 100, "7天分享": 0, "7天涨粉": 1})
    operations.refresh(api, NOW + timedelta(days=7))
    assert not b["待填数据"] and "24小时阅读" not in b


def test_receipt_cannot_interrupt_collection(monkeypatch, capsys):
    class Broken:
        def tables(self):
            raise RuntimeError("private")

    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    workspace.receipt(Broken(), "cycle", "start")
    message = capsys.readouterr().out
    assert "未更新" in message and "private" not in message


def test_two_active_flows_one_agent_counted_once():
    api = API()
    api.data[workspace.TABLE] = {}
    for flow in ("cycle", "month"):
        workspace.sync(api, NOW, {"flow": flow, "run": "10.1", "phase": "start"})
    assert workspace.summary(api, NOW)["有执行中回执的Agent"] == 1
    assert workspace.summary(api, NOW + timedelta(minutes=21))["有执行中回执的Agent"] == 0


def test_local_rules_do_not_require_credentials(monkeypatch):
    from hm import register

    monkeypatch.setattr(register, "Feishu", lambda: pytest.fail("不应接入飞书"))
    assert "黄毛小剧场" in register.main(["columns"])["黄毛 Benchmark"]
    assert (
        register.main(
            ["rules", "--brand", "黄毛 Benchmark", "--platform", "公众号", "--column", "Benchmark前沿"]
        )["协作方式"]
        == "判断型"
    )


def test_longer_summary_needs_source_and_keeps_number_check():
    from hm import flash

    quote = "Research group evaluated 100 forms with 3 attempts allowed. " * 5
    article = {"标题": "Study", "片段": quote}
    body = "团队评测了100张表单，允许3次尝试。" + "正文中需保留完整的测试条件。" * 8
    assert 120 <= len(body) <= 220
    result = dict(标题="研究组公布表单评测", 摘要=body, 摘录=[1])
    assert flash.validate(result, article)["中文摘要"] == body
    with pytest.raises(ValueError):
        flash.validate({**result, "摘要": body.replace("100", "130")}, article)
    with pytest.raises(ValueError):
        flash.validate({**result, "摘要": "测" * 220 + "。"}, article)


def test_private_binding_survives_rename_without_following_an_impostor(monkeypatch):
    from hm.feishu import Feishu, FeishuError

    api = Feishu.__new__(Feishu)
    api._tables_path = "/tables"
    rows = [{"name": "改名后的收件箱", "table_id": "tblExample"}]
    api._pages = lambda _: iter(rows)
    monkeypatch.setenv("HM_TABLE_IDS", '{"intel":"tblExample"}')
    assert api.tables() == {layout.NAMES["情报库"]: "tblExample"}
    rows.append({"name": layout.NAMES["情报库"], "table_id": "tblAnother"})
    with pytest.raises(FeishuError, match="冲突"):
        api.tables()


def test_legacy_board_fields_stay_hidden_without_recreating_them():
    from hm import views
    api = API()
    table = layout.NAMES["选题库"]
    api.schema[table].update(写作阶段=1, 发布进度=1)
    fields = api._fields("/" + table)
    for name, spec in views.daily_specs()["选题库"].items():
        props = views.desired_properties("选题库", name, fields, spec)
        assert {"写作阶段", "发布进度"} <= set(props["hidden_fields"])
    api.write(table, [{"编号":"t", "状态":"选题会", "发布进度":"手动记录"}])
    before = deepcopy(api.data[table])
    assert operations.refresh(api, NOW) == {"回填更新": 0}
    assert api.data[table] == before
