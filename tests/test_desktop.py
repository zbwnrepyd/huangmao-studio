import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("desktop_credentials", ROOT / "scripts/desktop_credentials.py")
desktop = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(desktop)
NAMES = desktop.NAMES


def test_complete_environment_takes_precedence(monkeypatch):
    monkeypatch.setattr(desktop.subprocess, "run", lambda *a, **k: pytest.fail("不应读取钥匙串"))
    assert desktop.credentials(dict(zip(NAMES, [" id ", "secret", "token"]))) == dict(zip(NAMES, ["id", "secret", "token"]))


def test_incomplete_environment_uses_only_keychain(monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    stored = dict(zip(NAMES, ["key-id", "key-secret", "key-token"]))
    def run(argv, **kwargs):
        assert argv == ["/usr/bin/security", "find-generic-password", "-s", desktop.SERVICE, "-a", desktop.ACCOUNT, "-w"]
        return subprocess.CompletedProcess(argv, 0, json.dumps(stored), "")
    monkeypatch.setattr(desktop.subprocess, "run", run)
    assert desktop.credentials({NAMES[0]: "partial-env"}) == stored


@pytest.mark.parametrize("output", ["invalid", "{}", '{"FEISHU_APP_SECRET": "s"}'])
def test_bad_keychain_fails_without_printing_contents(monkeypatch, capsys, output):
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setattr(desktop.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess([], 0, output, ""))
    with pytest.raises(SystemExit):
        desktop.credentials({})
    assert output not in capsys.readouterr().err


def test_keychain_denial_fails_without_printing_error(monkeypatch, capsys):
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    def denied(*a, **k):
        raise subprocess.CalledProcessError(1, [], stderr="secret")
    monkeypatch.setattr(desktop.subprocess, "run", denied)
    with pytest.raises(SystemExit):
        desktop.credentials({})
    assert "secret" not in capsys.readouterr().err


def test_main_only_runs_online_today(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["desktop_credentials.py", "--offset", "5"])
    monkeypatch.setattr(desktop, "credentials", lambda env: dict(zip(NAMES, ["a", "b", "c"])))
    calls = []
    monkeypatch.setattr(os, "execvpe", lambda *args: calls.append(args))
    desktop.main()
    assert calls[0][1][1:] == ["-m", "hm", "--online", "today", "--offset", "5"]
    assert [calls[0][2][n] for n in NAMES] == ["a", "b", "c"]


@pytest.mark.parametrize("args", [["today"], ["--offset", "-1"], ["--offset", "5", "--online"], ["--setup"]])
def test_shell_rejects_other_actions(args):
    result = subprocess.run(["bash", str(ROOT / "scripts/desktop.sh"), *args], capture_output=True, text=True)
    assert result.returncode == 2


def test_non_macos_does_not_fall_back(monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    with pytest.raises(SystemExit):
        desktop.credentials({NAMES[0]: "partial"})


def test_setup_cancelled_before_touching_keychain(monkeypatch, capsys):
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setattr(desktop.getpass, "getpass", lambda prompt: "")
    monkeypatch.setattr(desktop.ctypes, "CDLL", lambda *args: pytest.fail("不应修改钥匙串"))
    with pytest.raises(SystemExit):
        desktop.configure()
    assert "未修改" in capsys.readouterr().err


def test_setup_refuses_input_if_echo_cannot_be_disabled(monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    def no_hidden_input(prompt):
        import warnings
        warnings.warn("cannot disable echo", desktop.getpass.GetPassWarning)
    monkeypatch.setattr(desktop.getpass, "getpass", no_hidden_input)
    with pytest.raises(SystemExit):
        desktop.configure()
