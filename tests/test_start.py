import os
import subprocess
from pathlib import Path


def test_evening_export_without_codex(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts" / "start.sh"
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/start.sh").write_text(script.read_text())
    venv = tmp_path / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / ".hm-ready").touch()
    (venv / "bin/activate").write_text('export PATH="$PWD/.venv/bin:$PATH"')
    py = venv / "bin/python"
    py.write_text("""#!/bin/sh
if [ "$3" = "today" ]; then
    echo '{"晚上聊":[]}'
    exit "${FAIL:-0}"
fi
exit 0
""")
    py.chmod(0o700)

    def run(rc):
        return subprocess.run(
            ["bash", "scripts/start.sh", "--brief"],
            cwd=tmp_path,
            env=dict(
                PATH=os.environ["PATH"],
                FEISHU_APP_ID="fake",
                FEISHU_APP_SECRET="fake",
                FEISHU_APP_TOKEN="fake",
                FAIL=str(rc),
            ),
            capture_output=True,
            text=True,
        )

    result = run(0)
    assert result.returncode == 0 and "fake" not in result.stdout
    target = tmp_path / "runtime/今晚开工.json"
    assert target.read_text().strip() == '{"晚上聊":[]}'
    assert not (target.stat().st_mode & 0o077)
    target.write_text("旧快照")
    assert run(1).returncode != 0
    assert target.read_text() == "旧快照"
    assert list(target.parent.iterdir()) == [target]
