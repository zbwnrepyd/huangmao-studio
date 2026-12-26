import pytest
from hm import rollout


def test_migration_is_explicit_and_cannot_run_on_push(monkeypatch):
    monkeypatch.setattr(rollout, "Feishu", lambda: pytest.fail("不应连接飞书"))
    for event, args in [("push", ["--apply"]), ("workflow_dispatch", [])]:
        monkeypatch.setenv("GITHUB_EVENT_NAME", event)
        monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
        monkeypatch.setattr("sys.argv", ["hm.rollout", "--migrate-v17", *args])
        with pytest.raises(SystemExit):
            rollout.main()
