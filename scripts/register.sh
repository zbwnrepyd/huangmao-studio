#!/usr/bin/env bash
# 桌面登记接口；栏目和规则只读本地，登记访问线上飞书。
set -eo pipefail
set +x
cd "$(dirname "$0")/.."
if [[ -x .venv/bin/python ]]; then py=.venv/bin/python; else py=python3; fi
if ! command -v "$py" >/dev/null 2>&1 || ! "$py" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
  echo '需要 Python 3.12 或更新版本。' >&2
  exit 1
fi
exec "$py" -m hm.register "$@"
