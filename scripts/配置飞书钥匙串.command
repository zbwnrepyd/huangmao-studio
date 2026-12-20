#!/usr/bin/env bash
# Finder 双击执行。先准备项目环境，完成后再由本人输入飞书凭据。
set -eo pipefail
set +x
umask 077
cd "$(dirname "$0")/.."
if [[ "$(uname -s)" != Darwin ]]; then
  echo '请在 Mac 上打开本文件。' >&2
  exit 1
fi
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if [[ ! -x .venv/bin/python ]]; then
  for py in python3 python3.14 python3.13 python3.12; do
    if command -v "$py" >/dev/null && "$py" -c 'import sys; sys.exit(sys.version_info < (3,12))'; then
      "$py" -m venv .venv
      break
    fi
  done
fi
if [[ ! -x .venv/bin/python ]] || ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3,12))'; then
  echo '需要 Python 3.12 及以上。请先安装或让 Codex 检查项目的 .venv。' >&2
  exit 1
fi
if ! .venv/bin/python -c 'import yaml, PIL' 2>/dev/null || [[ requirements.txt -nt .venv/.hm-ready ]]; then
  .venv/bin/python -m pip install -r requirements.txt
  touch .venv/.hm-ready
fi
exec .venv/bin/python scripts/desktop_credentials.py --setup
