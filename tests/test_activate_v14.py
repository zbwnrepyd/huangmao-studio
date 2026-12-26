import json
from copy import deepcopy

import pytest

from hm import activate_v14 as migration, columns, layout, rollout, views
from tests.test_layout import migrated
from tests.test_rollout import RolloutAPI


def test_explicit_activation_only(monkeypatch, tmp_path):
    path = tmp_path / "event.json"
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    path.write_text(json.dumps({"head_commit": {"message": "[studio-setup] routine"}}))
    assert not rollout.v14_push()
    path.write_text(json.dumps({"head_commit": {"message": "[studio-setup] [activate-v14] approved"}}))
    assert rollout.v14_push()
    monkeypatch.setenv("GITHUB_REF", "refs/heads/other")
    assert not rollout.v14_push()
