#!/usr/bin/env bash
# 在 Mac 的项目目录运行 bash scripts/start.sh
set -eo pipefail
set +x
cd "$(dirname "$0")/.."
command -v codex >/dev/null || { echo '请先安装 Codex CLI 并在本机登录。' >&2; exit 1; }
if [[ ! -x .venv/bin/python ]]; then
  for py in python3 python3.12 python3.13 python3.14; do
    if command -v "$py" >/dev/null && "$py" -c 'import sys; sys.exit(sys.version_info < (3,12))'; then
      "$py" -m venv .venv
      break
    fi
  done
fi
if [[ ! -x .venv/bin/python ]] || ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3,12))'; then
  echo '需要 Python 3.12 或更高版本的 .venv，请先检查本机 Python。' >&2
  exit 1
fi
source .venv/bin/activate
if [[ ! -e .venv/.hm-ready || requirements.txt -nt .venv/.hm-ready ]] || ! python -c 'import yaml, PIL' >/dev/null 2>&1; then
  python -m pip install -r requirements.txt
  touch .venv/.hm-ready
fi
if [[ -n ${FEISHU_APP_ID:-} && -n ${FEISHU_APP_SECRET:-} && -n ${FEISHU_APP_TOKEN:-} ]]; then
  export HM_MODE=feishu
  python -m hm check
else
  source scripts/local.sh
fi
mkdir -p runtime
exec codex '开工。只读飞书，给我今天最多五个候选和正在写的稿件概览，等我选。'
