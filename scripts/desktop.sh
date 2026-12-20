#!/usr/bin/env bash
# 桌面 Codex 使用：只读飞书的开工视图。
set -eo pipefail
set +x
cd "$(dirname "$0")/.."
if [[ $# -ne 0 ]] && { [[ $# -ne 2 || $1 != --offset ]] || [[ ! $2 =~ ^[0-9]+$ ]]; }; then
  echo '用法：bash scripts/desktop.sh [--offset 非负整数]' >&2
  exit 2
fi
if [[ -x .venv/bin/python ]]; then
  py=.venv/bin/python
else
  py=python3
fi
if ! command -v "$py" >/dev/null 2>&1 || ! "$py" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
  echo '需要 Python 3.12 或更新版本。请安装后在 Mac 双击 scripts/配置飞书钥匙串.command。' >&2
  exit 1
fi
if ! "$py" -c 'import yaml, PIL' >/dev/null 2>&1; then
  echo '缺少项目依赖。首次接入请在 Mac 双击 scripts/配置飞书钥匙串.command 或请 Codex 准备项目虚拟环境。' >&2
  exit 1
fi
exec "$py" scripts/desktop_credentials.py "$@"
