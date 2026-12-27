#!/usr/bin/env bash
# Finder 双击或 bash scripts/更新并检查.command [--check-only]
set -eo pipefail
set +x
umask 077
cd "$(dirname "$0")/.."
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
case "${1:-}" in
  '') mode=update ;;
  --check-only) mode=check ;;
  *) echo '用法：bash scripts/更新并检查.command [--check-only]' >&2; exit 2 ;;
esac
if [[ $# -gt 1 ]]; then echo '用法：bash scripts/更新并检查.command [--check-only]' >&2; exit 2; fi
if [[ $mode == update ]]; then
  if ! git rev-parse --show-toplevel >/dev/null 2>&1; then
    echo '这是解压目录，不能自动更新代码。可运行本文件并加 --check-only 检查；更新请获取新版完整项目，保留原来的 runtime。' >&2; exit 1
  fi
  root=$(git rev-parse --show-toplevel 2>/dev/null) || exit 1
  if [[ "$(pwd -P)" != "$root" ]]; then echo '请在完整项目根目录运行，不能更新嵌套目录。' >&2; exit 1; fi
  if [[ $(git symbolic-ref --quiet --short HEAD 2>/dev/null || true) != main ]]; then echo '当前不是 main 分支，请先自行处理分支后重试；可用 --check-only 只检查。' >&2; exit 1; fi
  origin=$(git remote get-url origin 2>/dev/null || true)
  case "$origin" in
    https://github.com/zbwnrepyd/huangmao-studio|https://github.com/zbwnrepyd/huangmao-studio.git|git@github.com:zbwnrepyd/huangmao-studio|git@github.com:zbwnrepyd/huangmao-studio.git|ssh://git@github.com/zbwnrepyd/huangmao-studio|ssh://git@github.com/zbwnrepyd/huangmao-studio.git) ;;
    *) echo 'origin 不是指定的 GitHub 仓库，请自行核对远程地址；可用 --check-only 只检查。' >&2; exit 1 ;;
  esac
  changes=$(git status --porcelain --untracked-files=all 2>/dev/null) || { echo '无法检查本地改动，已停止。' >&2; exit 1; }
  if [[ -n "$changes" ]]; then echo '工作区有未提交或未跟踪的改动，请自行保存和处理后重试；不会覆盖本地文件。' >&2; exit 1; fi
  if ! GIT_TERMINAL_PROMPT=0 git -c credential.interactive=never fetch --no-tags origin refs/heads/main >/dev/null 2>&1; then echo '获取更新失败，请检查网络与 GitHub 访问权限后重试。' >&2; exit 1; fi
  if ! git merge-base --is-ancestor HEAD FETCH_HEAD 2>/dev/null; then echo '本地包含远程没有的提交或历史已分叉，请自行处理；没有更新代码。' >&2; exit 1; fi
  changes=$(git status --porcelain --untracked-files=all 2>/dev/null) || { echo '无法检查本地改动，已停止。' >&2; exit 1; }
  if [[ -n "$changes" ]]; then echo '工作区在检查期间发生变化，请处理后重试。' >&2; exit 1; fi
  if ! git merge --ff-only --no-overwrite-ignore FETCH_HEAD >/dev/null 2>&1; then echo '无法安全快进更新，请检查本地文件及仓库状态。' >&2; exit 1; fi
  echo '代码已检查并快进至远程 main。'
fi
if [[ ! -x .venv/bin/python ]]; then
  for py in python3 python3.14 python3.13 python3.12; do
    if command -v "$py" >/dev/null 2>&1 && "$py" -c 'import sys; sys.exit(sys.version_info < (3, 12))' >/dev/null 2>&1; then
      if ! "$py" -m venv .venv >/dev/null 2>&1; then echo '无法创建项目虚拟环境，请检查 Python 和项目目录权限。' >&2; exit 1; fi
      break
    fi
  done
fi
if [[ ! -x .venv/bin/python ]] || ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 12))' >/dev/null 2>&1; then
  echo '需要 Python 3.12 或更新版本的项目虚拟环境，请安装 Python 或自行修复 .venv。' >&2; exit 1
fi
if [[ ! -e .venv/.hm-ready || requirements.txt -nt .venv/.hm-ready ]] || ! .venv/bin/python -c 'import yaml, PIL' >/dev/null 2>&1; then
  if ! .venv/bin/python -m pip install -r requirements.txt >/dev/null 2>&1; then echo '项目依赖安装失败，请检查网络和虚拟环境后重试。' >&2; exit 1; fi
  touch .venv/.hm-ready
fi
# 私人简报仅通过管道进入检查进程，不写临时文件或日志。
if ! bash scripts/desktop.sh 2>/dev/null | .venv/bin/python -c 'import json,sys
try:
 d=json.load(sys.stdin)
 h=d.get("本地接续")
 if d.get("数据来源") != "飞书" or h.get("类型") not in ("续稿", "推荐线索", "请选择作品", "暂无推荐"):
  sys.exit(1)
except Exception:
 sys.exit(1)' >/dev/null 2>&1; then
  echo '只读开工检查失败，请检查飞书网络、权限、本机钥匙串配置及本地进度。' >&2; exit 1
fi
echo '检查通过。已读取飞书，本地接续可用。请回到桌面项目说「开工」。'
