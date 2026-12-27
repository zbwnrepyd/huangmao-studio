import json
import os
from pathlib import Path
import shutil
import subprocess

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/更新并检查.command'


def setup(tmp_path, payload):
    (tmp_path / 'scripts').mkdir(parents=True)
    (tmp_path / '.venv/bin').mkdir(parents=True)
    shutil.copy(SCRIPT, tmp_path / 'scripts/更新并检查.command')
    (tmp_path / 'requirements.txt').write_text('')
    (tmp_path / '.venv/.hm-ready').touch()
    python = tmp_path / '.venv/bin/python'
    python.write_text('#!/bin/sh\ncase "$1" in -c) case "$2" in *json,sys*) exec "' + shutil.which('python3') + '" "$@";; *) exit 0;; esac;; esac\nexit 1\n')
    python.chmod(0o755)
    (tmp_path / 'scripts/desktop.sh').write_text('#!/bin/sh\nprintf %s ' + "'" + json.dumps(payload, ensure_ascii=False) + "'\n")
    return tmp_path


def run(root, *args):
    return subprocess.run(['bash', str(root / 'scripts/更新并检查.command'), *args], cwd=root, capture_output=True, text=True)


def test_check_only_accepts_zip_without_leaking_content(tmp_path):
    root = setup(tmp_path, {'数据来源': '飞书', '本地接续': {'类型': '续稿', '正文': 'private-marker'}})
    result = run(root, '--check-only')
    assert result.returncode == 0
    assert '检查通过' in result.stdout
    assert 'private-marker' not in result.stdout + result.stderr


def test_bad_source_and_handoff_are_rejected(tmp_path):
    root = setup(tmp_path, {'数据来源': '本地', '本地接续': {'类型': '待核对', '提示': 'secret-marker'}})
    result = run(root, '--check-only')
    assert result.returncode != 0
    assert 'secret-marker' not in result.stdout + result.stderr


def test_zip_update_is_refused(tmp_path):
    root = setup(tmp_path, {})
    result = run(root)
    assert result.returncode != 0
    assert '解压目录' in result.stderr


def test_git_wrong_origin_is_refused(tmp_path):
    root = setup(tmp_path, {})
    subprocess.run(['git', 'init', '-b', 'main', str(root)], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(root), 'remote', 'add', 'origin', 'https://example.com/other'], check=True)
    result = run(root)
    assert result.returncode != 0
    assert 'origin' in result.stderr


def test_fast_forward_preserves_runtime_and_stops_on_local_edits(tmp_path):
    # 使用本地仓库替代网络传输，仅模拟 origin 的显示名称。
    root = setup(tmp_path / "work", {"数据来源": "飞书", "本地接续": {"类型": "暂无推荐"}})
    def git(*args, cwd=root):
        return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)
    git("init", "-b", "main")
    (root / ".gitignore").write_text(".venv/\nruntime/\n")
    git("add", ".")
    git("-c", "user.email=test@example.org", "-c", "user.name=Test", "commit", "-m", "base")
    upstream = tmp_path / "upstream"
    git("clone", str(root), str(upstream))
    (upstream / "new-file").write_text("new")
    git("add", ".", cwd=upstream)
    git("-c", "user.email=test@example.org", "-c", "user.name=Test", "commit", "-m", "next", cwd=upstream)
    git("remote", "add", "origin", "https://github.com/zbwnrepyd/huangmao-studio.git")
    (root / "runtime").mkdir()
    draft = root / "runtime/draft"
    draft.write_text("original")
    shim = tmp_path / "git-env"
    shim.write_text('git() { if [[ " $* " == *" fetch "* ]]; then command git fetch --no-tags "$MOCK_ORIGIN" refs/heads/main; else command git "$@"; fi; }\n')
    def update():
        script = root / "scripts/更新并检查.command"
        return subprocess.run(["bash", str(script)], cwd=root, text=True, capture_output=True,
                              env={**os.environ, "BASH_ENV": str(shim), "MOCK_ORIGIN": str(upstream),
                                   "GIT_ALLOW_PROTOCOL": "file"})
    (root / "local").touch()
    assert update().returncode != 0
    (root / "local").unlink()
    assert update().returncode == 0
    assert (root / "new-file").read_text() == "new"
    assert draft.read_text() == "original"
