#!/usr/bin/env bash
# 更新两个现有读报服务；不会加载或输出服务的凭证。
set -Eeuo pipefail
umask 077
project=/opt/studio
state=/var/lib/readnews
releases=$project/.readnews-releases
backups=$project/.readnews-backups
unitdir=/etc/systemd/system
name=50-hm-read-release.conf
repo=zbwnrepyd/huangmao-studio

fail() { printf '更新失败：%s\n' "$*" >&2; return 1; }
check_tree() {
  local tree=$1 py=$2
  for file in hm/public_reader.py hm/public_feed.html hm/mobile.py hm/board_sync.py hm/reading.py hm/ranks.js hm/ranks.css registry/reading-notes.json web/directory.json sources.json agent.yaml; do
    [[ -f $tree/$file ]] || fail "版本缺少 $file"
  done
  (cd "$tree" && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH= "$py" -c 'import json,sys; from hm import mobile,public_reader,board_sync,reading,intake; assert sys.version_info >= (3,12); assert intake.config(); json.load(open("web/directory.json")); json.load(open("registry/reading-notes.json"))') || fail '版本的依赖或数据检查未通过'
}
if [[ ${1-} == --check ]]; then
  [[ $# == 1 ]] || fail '用法：--check'
  root=$(cd "$(dirname "$0")/.." && pwd -P)
  py=$root/.venv/bin/python
  [[ -x $py ]] || py=python3
  check_tree "$root" "$py"
  printf '离线检查通过\n'
  exit 0
fi
[[ $# == 1 && $1 =~ ^[0-9a-f]{40}$ ]] || fail '用法：sudo deploy/update-public-reader.sh <40位小写提交 SHA>，或 --check'
sha=$1
[[ $EUID == 0 ]] || fail '需要 root 执行'
[[ -d $project && ! -L $project && -x $project/.venv/bin/python && -d $state && ! -L $state ]] || fail '缺少固定项目目录、虚拟环境或快照目录'
for cmd in curl systemctl flock tar runuser; do command -v "$cmd" >/dev/null || fail "缺少 $cmd"; done
# 禁止版本及备份目录指向外部；不修改现有目录的权限。
for dir in "$releases" "$backups"; do
  [[ ! -L $dir ]] || fail '版本或备份目录不能是符号链接'
  if [[ ! -d $dir ]]; then
    if [[ $dir == "$releases" ]]; then install -d -m 750 -o root -g readnews "$dir"; else install -d -m 700 "$dir"; fi
  fi
  [[ $(stat -c %u "$dir") == 0 ]] || fail '版本及备份目录须归 root 所有'
done
[[ $(stat -c %a "$backups") == 700 ]] || fail '备份目录权限必须为 700'
runuser -u readnews -- test -x "$releases" || fail 'readnews 无法访问版本目录'
exec 9>"$backups/update.lock"
flock -n 9 || fail '已有读报更新正在执行'
# 必须使用已知的模块入口和路径，避免覆盖其他服务配置。
for unit in hm-read.service mobile-refresh.service; do
  wd=$(systemctl show "$unit" -p WorkingDirectory --value)
  start=$(systemctl show "$unit" -p ExecStart --value)
  [[ $wd == "$project" || $wd == "$releases/"* ]] || fail "$unit 工作目录与预期不符"
  [[ $start == *"$project/.venv/bin/python"* ]] || fail "$unit Python 入口与预期不符"
  case $unit in
    hm-read.service) reader_wd=$wd; [[ $start == *'hm.public_reader serve'* && $start == *"$state/public.json"* ]] || fail '网页服务入口与预期不符';;
    mobile-refresh.service) refresh_wd=$wd; [[ $start == *'hm.mobile refresh'* && $start == *"$state/snapshot.json"* ]] || fail '刷新服务入口与预期不符';;
  esac
done
post=$(systemctl show mobile-refresh.service -p ExecStartPost --value)
[[ $post == *'hm.public_reader publish'* && $post == *"$state/public.json"* ]] || fail '刷新服务缺少公开快照发布入口'
systemctl is-active --quiet hm-read.service || fail '网页服务当前未运行'
if [[ $reader_wd == "$refresh_wd" && $reader_wd == "$releases/$sha."* ]]; then
  check_tree "$reader_wd" "$project/.venv/bin/python"
  curl --fail --silent --output /dev/null --max-time 10 http://127.0.0.1:8765/api/data || fail '现有版本的读报接口不可用'
  printf '读报已处于指定版本 %s\n' "$sha"
  exit 0
fi
timer_active=0
if systemctl is-active --quiet mobile-refresh.timer; then timer_active=1; fi
# 归档从固定 GitHub 仓库按完整提交号获取；curl 校验 TLS，不输出响应内容。
stage=$(mktemp -d "$releases/.stage.XXXXXXXX")
archive=$(mktemp "$backups/.archive.XXXXXXXX")
cleanup() { rm -f -- "$archive"; [[ ! -d $stage ]] || rm -rf -- "$stage"; }
trap cleanup EXIT
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-time 120 --max-filesize 104857600 \
  "https://codeload.github.com/$repo/tar.gz/$sha" -o "$archive" || fail '下载归档失败'
# 检查每个成员及归档根目录后才写入；禁止链接、特殊文件和路径穿越。
"$project/.venv/bin/python" - "$archive" "$stage" "$sha" <<'PY'
import pathlib, sys, tarfile
archive, dest, sha = sys.argv[1:]
root = 'huangmao-studio-' + sha
with tarfile.open(archive, 'r:gz') as tar:
    members = tar.getmembers()
    if not members or len(members) > 30000 or sum(m.size for m in members) > 200_000_000:
        raise SystemExit('归档规模异常')
    for m in members:
        p = pathlib.PurePosixPath(m.name)
        if not p.parts or p.parts[0] != root or '..' in p.parts or p.is_absolute() or not (m.isdir() or m.isfile()):
            raise SystemExit('归档成员不安全')
    tar.extractall(dest, members=members, filter='data')
PY
candidate=$stage/huangmao-studio-$sha
check_tree "$candidate" "$project/.venv/bin/python"
# 版本目录供 readnews 只读；不改变既有项目、虚拟环境和状态目录权限。
chown -R root:readnews "$candidate"
chmod -R u=rwX,g=rX,o= "$candidate"
release=$releases/$sha.$(basename "$stage" | cut -d. -f3)
mv -- "$candidate" "$release"
# 版本文件本身由 root 拥有。
runuser -u readnews -- test -r "$release/hm/public_reader.py" || fail 'readnews 无法读取版本文件'
backup=$(mktemp -d "$backups/$(date +%Y%m%dT%H%M%S).XXXXXXXX")
mkdir -p "$backup/units" "$backup/state"
for unit in hm-read.service mobile-refresh.service; do
  path=$unitdir/$unit.d/$name
  [[ ! -L $path ]] || fail '专用服务配置不能是符号链接'
  if [[ -e $path ]]; then cp -a -- "$path" "$backup/units/$unit"; else : >"$backup/units/$unit.absent"; fi
done
# 先停止定时器及可能正在运行的刷新，再对所有会被刷新覆盖的文件取一致备份。
transaction=1
rollback() {
  local status=${1:-$?}
  trap - ERR INT TERM
  if (( transaction )); then
    printf '更新未完成，正在恢复原配置、快照和定时器状态；备份：%s\n' "$backup" >&2
    systemctl stop mobile-refresh.timer mobile-refresh.service >/dev/null 2>&1 || true
    for file in snapshot.json public.json standings.json; do
      if [[ -f $backup/state/$file.present ]]; then cp -a -- "$backup/state/$file" "$state/$file" || printf '恢复 %s 失败\n' "$file" >&2
      elif [[ -f $backup/state/$file.absent ]]; then rm -f -- "$state/$file" || printf '恢复 %s 的缺省状态失败\n' "$file" >&2; fi
    done
    for unit in hm-read.service mobile-refresh.service; do
      path=$unitdir/$unit.d/$name
      if [[ -e $backup/units/$unit ]]; then cp -a -- "$backup/units/$unit" "$path" || printf '恢复 %s 配置失败\n' "$unit" >&2
      else rm -f -- "$path" || printf '移除 %s 更新配置失败\n' "$unit" >&2; fi
    done
    systemctl daemon-reload || printf '重新加载服务配置失败\n' >&2
    systemctl restart hm-read.service || printf '恢复网页服务失败\n' >&2
    if (( timer_active )); then systemctl start mobile-refresh.timer || printf '恢复定时器失败\n' >&2; fi
  fi
  exit "$status"
}
trap rollback ERR
trap 'rollback 130' INT
trap 'rollback 143' TERM
if (( timer_active )); then systemctl stop mobile-refresh.timer; fi
systemctl stop mobile-refresh.service
for file in snapshot.json public.json standings.json; do
  [[ ! -L $state/$file ]] || fail '快照文件不能是符号链接'
  if [[ -e $state/$file ]]; then cp -a -- "$state/$file" "$backup/state/$file"; : >"$backup/state/$file.present"; else : >"$backup/state/$file.absent"; fi
done
for unit in hm-read.service mobile-refresh.service; do
  [[ -d $unitdir/$unit.d ]] || install -d -m 755 "$unitdir/$unit.d"
  printf '[Service]\nWorkingDirectory=%s\n' "$release" > "$unitdir/$unit.d/$name"
  chmod 644 "$unitdir/$unit.d/$name"
done
systemctl daemon-reload
for unit in hm-read.service mobile-refresh.service; do
  [[ $(systemctl show "$unit" -p WorkingDirectory --value) == "$release" ]] || fail "$unit 的生效工作目录不正确"
done
systemctl start mobile-refresh.service
(cd "$release" && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH= "$project/.venv/bin/python" -c 'import json; from hm.public_reader import validate; validate(json.load(open("/var/lib/readnews/public.json")))') || fail '公开快照校验失败'
systemctl restart hm-read.service
systemctl is-active --quiet hm-read.service
for endpoint in / /models /products /api/data; do
  curl --fail --silent --retry 5 --retry-connrefused --retry-delay 1 --output /dev/null --max-time 10 "http://127.0.0.1:8765$endpoint"
done
if (( timer_active )); then systemctl start mobile-refresh.timer; fi
transaction=0
printf '读报已更新至 %s；备份：%s\n' "$sha" "$backup"
