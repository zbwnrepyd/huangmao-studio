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
