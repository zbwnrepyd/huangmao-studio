from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from pathlib import Path

import yaml

from hm import __main__, reader_health, workspace

NOW = datetime(2026, 12, 31, 1, 23, tzinfo=timezone.utc)


def test_watch_respects_only_enabled_news():
    api = Mock()
    def check(sid="the-decoder", enabled=True, hours=2):
        api.read.return_value = [{"编号":sid, "启用":enabled,
                                  "最近检查":NOW.isoformat(),
                                  "最近成功":(NOW - timedelta(hours=hours)).isoformat()}]
        return reader_health.gap_due(api, now=NOW)
    assert not check(hours=3.99)
    assert check(hours=4) and check(hours=-2)
    assert check(enabled=False) and check(sid="swe-verified") and check(sid="manual")


def test_gap_check_does_not_write_receipt_on_skip(monkeypatch):
    monkeypatch.setattr(__main__, "cli", lambda: SimpleNamespace(online=True, cmd="cycle"))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("HM_GAP_CHECK", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.setattr(__main__, "Feishu", Mock())
    receipt, run = Mock(), Mock()
    monkeypatch.setattr(workspace, "receipt", receipt)
    monkeypatch.setattr(__main__, "execute", run)
    monkeypatch.setattr(reader_health, "gap_due", lambda api: False)
    __main__.main()
    receipt.assert_not_called()
    run.assert_not_called()
    monkeypatch.setattr(reader_health, "gap_due", lambda api: True)
    __main__.main()
    run.assert_called_once()
    assert receipt.call_count == 2


def test_extra_check_preserves_writer_serialization_and_budget_switches():
    f = Path(__file__).resolve().parents[1] / ".github/workflows/studio.yml"
    wf = yaml.load(f.read_text(), Loader=yaml.BaseLoader)
    crons = {v["cron"] for v in wf["on"]["schedule"]}
    assert {"23 */2 * * *", "47 * * * *", "43 11 * * 0", "43 12 1 * *"} <= crons
    assert wf["concurrency"] == {"group":"hm-feishu-writer", "cancel-in-progress":"false"}
    job = wf["jobs"]["studio"]
    assert "HM_ENABLED" in job["if"]
    env = job["steps"][-1]["env"]
    assert "47 * * * *" in env["HM_GAP_CHECK"]
    assert "HM_FLASH_PAUSED" in env["HM_DEEPSEEK_API_KEY"]
    assert "refs/heads/main" in env["HM_DEEPSEEK_API_KEY"]


def test_recovery_is_main_and_one_release_only(monkeypatch):
    from hm import translation
    env = dict(GITHUB_ACTIONS="true", GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/main",
               GITHUB_REPOSITORY="zbwnrepyd/huangmao-studio", ACTION="cycle", HM_READER_RECOVERY="true")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert translation.recovery_run()
    for k in env:
        monkeypatch.delenv(k)
        assert not translation.recovery_run()
        monkeypatch.setenv(k, env[k])
    wf = yaml.load(Path(".github/workflows/studio.yml").read_text(), Loader=yaml.BaseLoader)
    assert wf["on"]["push"]["branches"] == ["main"]
    assert "github.event.before ==" in wf["jobs"]["studio"]["if"]
    assert "startsWith(github.event.head_commit.message" in wf["jobs"]["studio"]["if"]


def test_report_keeps_raw_text_and_record_ids_out_of_logs(capsys):
    from hm.store import Store
    from tests.test_reader_alignment import row
    db = Store()
    for key, extra in (("hidden1", {}), ("hidden2", {"附件": "secret-file"}),
                       ("hidden3", {"采集方式": "人工"}), ("hidden4", {"采集时间": "2025-11-23"})):
        db.data.setdefault("情报库", {})[key] = row(编号=key, 采集时间=NOW.isoformat(),
                                                我的想法="private-draft") | extra
    totals, reasons = reader_health.report(db, db, [], now=NOW)
    assert totals == {"入库": 2, "符合": 2, "中文": 2, "可公开": 1}
    assert reasons == {"mobile_filtered": 1}
    log = capsys.readouterr().out
    assert "2026-12-31" in log and "七日信源 metr-blog" in log
    assert all(token not in log for token in ("hidden", "secret-file", "private-draft", "Claude", "https"))


def test_one_failure_does_not_hide_cycle_success(monkeypatch, capsys):
    import pytest
    from hm import intake
    from hm.store import Store
    db = Store()
    monkeypatch.setattr(__main__, "Store", lambda **kwargs: db)
    monkeypatch.setattr(__main__, "Feishu", lambda: object())
    monkeypatch.setattr(intake, "collect", lambda *_: ["openai"])
    monkeypatch.delenv("HM_DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    db._checked_sources = {"metr-blog"}
    assert "待重试" in __main__.execute(SimpleNamespace(cmd="cycle", online=True))
    assert "::warning::" in capsys.readouterr().out
    db._checked_sources.clear()
    with pytest.raises(RuntimeError, match="失败信源 openai"):
        __main__.execute(SimpleNamespace(cmd="cycle", online=True))
