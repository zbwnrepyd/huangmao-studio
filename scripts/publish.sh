#!/usr/bin/env bash
# 仅在解压的独立目录中运行；不会向已有仓库提交或覆盖现有密钥。
set -euo pipefail
cd "$(dirname "$0")/.."
command -v gh >/dev/null || { echo '请安装 GitHub CLI，然后运行 gh auth login'; exit 1; }
gh auth status >/dev/null 2>&1 || { echo '需要先 gh auth login，确保有 workflow 权限'; exit 1; }
[[ -f .github/workflows/studio.yml && -f hm/store.py ]] || { echo '请完整解压项目，包含隐藏目录'; exit 1; }
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then echo '请在现有仓库以外重新解压'; exit 1; fi
read -r -p '新建 GitHub 私有仓库的名称 [huangmao-studio] ' name
name=${name:-huangmao-studio}
[[ "$name" =~ ^[A-Za-z0-9][A-Za-z0-9_-]*$ ]] || { echo '仓库名仅支持字母、数字、下划线和短横线'; exit 1; }
owner=$(gh api user --jq .login)
echo "将创建 $owner/$name 私有仓库并推送源码。不会推送 runtime 或 .env。"
read -r -p '输入 YES 确认 ' consent
[[ "$consent" == YES ]] || exit 0
git init -b main
git add -- .gitignore .env.example .agents .github README.md AGENTS.md docs examples hm tests sources.json scripts requirements.txt
git diff --cached --stat
git -c user.name="$owner" -c user.email="$owner@users.noreply.github.com" commit -m "Initialize Huangmao editorial workspace"
gh repo create "$owner/$name" --private --source=. --remote=origin --push
echo "https://github.com/$owner/$name/settings/secrets/actions"
echo '按照 README 在 GitHub 网页配置三个仓库密钥。'
