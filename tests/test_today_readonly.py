"""Exercise the online CLI through Feishu's HTTP request boundary, offline."""

import io
import json
import runpy
import sys
from urllib.error import URLError
from urllib.parse import urlsplit

import pytest

from hm import layout
from hm.store import uid


class FakeFeishuHTTP:
    def __init__(self, intel=(), topics=(), fail_path=None):
        self.requests = []
        self.fail_path = fail_path
        self.rows = {
            "intel": list(intel),
            "topics": list(topics),
            "sources": [{"编号": "source", "名称": "测试来源"}],
        }
        self.tables = {
            layout.NAMES["情报库"]: "intel",
            layout.NAMES["选题库"]: "topics",
            layout.NAMES["信源库"]: "sources",
        }

    def __call__(self, request, timeout):
        path = urlsplit(request.full_url).path
        method = request.get_method()
        self.requests.append((method, path))
        assert timeout == 30
        auth = "/open-apis/auth/v3/tenant_access_token/internal"
        base = "/open-apis/bitable/v1/apps/fake-base/tables"
        if path == self.fail_path:
            raise URLError("simulated connection failure")
        if method == "POST" and path == auth:
            response = {"code": 0, "tenant_access_token": "fake-token", "expire": 7200}
        else:
            # Fail immediately on any business write or unanticipated HTTP operation.
            assert method == "GET", (method, path)
            assert request.get_header("Authorization") == "Bearer fake-token"
            if path == base:
                items = [{"name": name, "table_id": key} for name, key in self.tables.items()]
            else:
                prefix = base + "/"
                assert path.startswith(prefix), path
                table, resource = path[len(prefix):].split("/")
                assert table in self.rows
                if resource == "fields":
                    logical = {"intel": "情报库", "topics": "选题库", "sources": "信源库"}[table]
                    items = [{"field_name": name, "type": kind} for name, kind in layout.FIELDS[logical].items()]
                else:
                    assert resource == "records", path
                    items = [{"record_id": f"rec-{table}-{i}", "fields": row} for i, row in enumerate(self.rows[table])]
            response = {"code": 0, "data": {"items": items, "has_more": False}}
        return io.BytesIO(json.dumps(response, ensure_ascii=False).encode())


@pytest.fixture
def run_today(monkeypatch, capsys):
    # Isolate configuration: these are dummy values, never real credentials.
    monkeypatch.setattr("os.environ", {
        "FEISHU_APP_ID": "fake-app", "FEISHU_APP_SECRET": "fake-secret",
        "FEISHU_APP_TOKEN": "fake-base",
    })
    monkeypatch.delitem(sys.modules, "hm.__main__", raising=False)
    monkeypatch.setattr(sys, "argv", ["hm", "--online", "today"])

    def run(fake):
        monkeypatch.setattr("hm.feishu.urlopen", fake)
        try:
            runpy.run_module("hm", run_name="__main__")
        except SystemExit as exc:
            code = exc.code
        else:
            code = 0
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def assert_read_only(fake):
    auth = "/open-apis/auth/v3/tenant_access_token/internal"
    assert fake.requests
    assert fake.requests[0] == ("POST", auth)
    assert all(method == "GET" for method, _ in fake.requests[1:])


def test_online_today_keeps_note_without_checkbox_separate(run_today):
    fake = FakeFeishuHTTP(intel=[{
        "编号": "i-1", "标题": "测试文章", "采集方式": "自动", "信源编号": "source",
        "晚上聊": False, "我的想法": "测试条件公平吗？", "采集时间": "2026-01-01T00:00:00",
    }], topics=[{"编号": "t-1", "记录类型": "选题", "状态": "待处理", "题目": "关联题目", "情报编号": "i-1"}])
    code, out, err = run_today(fake)
    assert code == 0 and not err
    result = json.loads(out)
    assert result["数据来源"] == "飞书"
    assert result["标记总数"] == 0
    assert result["晚上聊"] == []
    assert result["旧笔记回看"][0]["我的想法"] == "测试条件公平吗？"
    assert result["候选"][0]["编号"] == "t-1"
    assert_read_only(fake)


def test_online_today_without_flags_reports_diagnostics(run_today):
    fake = FakeFeishuHTTP(intel=[{
        "编号": "i-1", "标题": "已聊过", "采集方式": "自动", "阅读中": True,
        "采集时间": "2026-01-01T00:00:00", "我的想法": "想法", "已聊指纹": uid("N", "想法"),
    }])
    code, out, err = run_today(fake)
    assert code == 0 and not err
    result = json.loads(out)
    assert result["晚上聊"] == [] and result["标记总数"] == 0
    assert result["数据诊断"]["白天读报数"] == 1
    assert_read_only(fake)


@pytest.mark.parametrize("fail_path", [
    "/open-apis/auth/v3/tenant_access_token/internal",
    "/open-apis/bitable/v1/apps/fake-base/tables/intel/records",
])
def test_online_today_connection_failure_never_writes(run_today, fail_path):
    fake = FakeFeishuHTTP(fail_path=fail_path)
    code, out, err = run_today(fake)
    assert code == 1 and not out
    assert "运行未完成" in err and "请求或响应异常" in err
    assert_read_only(fake)


def test_online_recent_manual_is_bounded_private_filtered_and_read_only(run_today):
    from datetime import datetime, timezone
    recent = datetime.now(timezone.utc).isoformat()
    fake = FakeFeishuHTTP(intel=[
        {"备注": "待讨论链接", "原始链接": "https://example.org/a"},
        {"附件": [{"file_token": "example"}]},
        {"编号": "done", "采集方式": "人工", "备注": "已整理", "采集时间": recent},
        {"编号": "old", "采集方式": "人工", "备注": "旧投稿", "采集时间": "2020-01-01"},
        {"备注": "保密：不应显示"},
        {"编号": "irrelevant", "我的想法": "不需要", "筛选反馈": "不相关"},
    ])
    code, out, err = run_today(fake)
    assert code == 0 and not err
    result = json.loads(out)
    assert len(result["近期随手记"]) == 3
    assert any(x["有附件"] for x in result["近期随手记"])
    assert any(x["备注"] == "已整理" for x in result["近期随手记"])
    assert "不应显示" not in out and "旧投稿" not in out
    assert not result["晚上聊"]
    assert_read_only(fake)


def test_desktop_resume_compares_mobile_note_without_writes(run_today, monkeypatch, tmp_path):
    from hm import session
    monkeypatch.setattr(session, "ROOT", tmp_path / "local")
    monkeypatch.setattr(sys, "argv", ["hm", "--online", "today", "--with-columns"])
    saved = session.change("start", {
        "情报编号": "i-1", "作者原问": "谁会换工具？", "品牌": "AI Startups",
        "栏目": "AI初创图鉴", "形式": "公众号长文",
        "飞书想法快照": {"情报编号": "i-1", "我的想法": "旧假设"},
    })
    before = session.resume(saved["本地编号"])
    fake = FakeFeishuHTTP(intel=[{
        "编号": "i-1", "标题": "测试文章", "采集方式": "自动", "信源编号": "source",
        "晚上聊": True, "我的想法": "有替代方案吗？", "采集时间": "2026-01-01T00:00:00",
    }])
    code, out, err = run_today(fake)
    assert code == 0 and not err
    merged = json.loads(out)["本地接续"]
    assert merged["想法核对"]["原想法"] == "旧假设"
    assert merged["想法核对"]["当前想法"] == "有替代方案吗？"
    assert merged["当前进度"]["当前选题"] == "谁会换工具？"
    assert session.resume(saved["本地编号"]) == before
    assert_read_only(fake)
