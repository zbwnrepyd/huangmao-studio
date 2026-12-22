#!/usr/bin/env bash
# 在 Mac 的项目目录运行 bash scripts/start.sh
set -eo pipefail
set +x
cd "$(dirname "$0")/.."
case "${1:-}" in
  --brief|--studio) ;;
  "") command -v codex >/dev/null || { echo '请先安装 Codex CLI 并在本机登录。其他助手可用 bash scripts/start.sh --brief。' >&2; exit 1; } ;;
  *) echo '用法 bash scripts/start.sh [--brief|--studio]' >&2; exit 2 ;;
esac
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
if [[ ${1:-} == --studio ]]; then
  exec python -m hm.studio --tonight --port 0 --open
fi
if [[ -n ${FEISHU_APP_ID:-} && -n ${FEISHU_APP_SECRET:-} && -n ${FEISHU_APP_TOKEN:-} ]]; then
  export HM_MODE=feishu
  python -m hm check
else
  source scripts/local.sh
fi
mkdir -p runtime
if [[ ${1:-} == --brief ]]; then
  umask 077
  tmp="$(mktemp runtime/brief.XXXXXXXX)"
  trap 'rm -f "$tmp"' EXIT
  python -m hm today --with-columns > "$tmp"
  mv -f "$tmp" runtime/今晚开工.json
  echo '已更新 runtime/今晚开工.json。请在电脑助手里先读 AGENTS.md 和这份简报。'
  exit 0
fi
exec codex '开工。先恢复未完稿，多篇先给短标题和进度。没有在写稿时只从有效的「晚上聊」推荐一条，普通笔记按需回看。按 AGENTS.md 打开只读主编台，不写表。'
