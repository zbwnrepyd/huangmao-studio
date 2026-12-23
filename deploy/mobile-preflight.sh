#!/usr/bin/env bash
# 只检查本机部署条件，不读取环境文件内容或连接远程服务。
set -u
project=/opt/studio
state=/var/lib/readnews
python="$project/.venv/bin/python"
failed=0
check() { printf '通过：%s\n' "$1"; }
fail() { printf '未通过：%s\n' "$1"; failed=1; }

if [[ -x "$python" ]] && (cd "$project" && "$python" -c 'import sys; assert sys.version_info >= (3, 12); import hm.mobile') >/dev/null 2>&1; then
  check 'Python 3.12+、虚拟环境及读报模块'
else
  fail '需要 /opt/studio/.venv、Python 3.12+ 和项目依赖'
fi
if id readnews >/dev/null 2>&1; then check 'readnews 用户'; else fail '缺少 readnews 用户'; fi
if [[ -d "$state" ]] && [[ $(stat -c '%U:%a' "$state") == readnews:700 ]]; then
  check '私有数据目录归 readnews 所有且权限为 700'
else
  fail '需要 readnews 拥有、权限 700 的 /var/lib/readnews'
fi
for path in /etc/readnews.env /etc/readnews-refresh.env; do
  if [[ -f "$path" && ! -L "$path" ]] && [[ $(stat -c '%U:%a' "$path") =~ ^root:(400|600)$ ]]; then
    check "$path 权限"
  else
    fail "$path 须为 root 所有的普通文件，权限 400 或 600"
  fi
done
if command -v caddy >/dev/null 2>&1; then check 'Caddy 已安装'; else fail '未找到 Caddy'; fi
if command -v systemctl >/dev/null 2>&1; then check 'systemctl 可用'; else fail '未找到 systemctl'; fi
printf '%s\n' '仍需人工核验：域名解析、80/443 入站、HTTPS 证书、飞书只读权限和记录跳转模板。'
exit "$failed"
