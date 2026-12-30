"""Offline exercise of update and rollback using isolated paths and fake services."""
import os
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
SHA = 'a' * 40


def test_update_rolls_back_snapshots_and_timer(tmp_path):
    project, state, units, bindir = (tmp_path / p for p in ('studio', 'state', 'units', 'bin'))
    for p in (project / '.venv/bin', state, units, bindir):
        p.mkdir(parents=True)
    (project / '.venv/bin/python').symlink_to(sys.executable)
    for name in ('snapshot.json', 'public.json', 'standings.json'):
        (state / name).write_text('old-' + name)
    archive = tmp_path / 'archive.tar.gz'
    with tarfile.open(archive, 'w:gz') as tar:
        for name in ('hm', 'registry', 'web', 'sources.json', 'agent.yaml'):
            tar.add(ROOT / name, arcname=f'huangmao-studio-{SHA}/{name}',
                    filter=lambda info: None if '__pycache__' in info.name else info)
    script = (ROOT / 'deploy/update-public-reader.sh').read_text()
    script = (script.replace('project=/opt/studio', f'project={project}')
              .replace('state=/var/lib/readnews', f'state={state}')
              .replace('unitdir=/etc/systemd/system', f'unitdir={units}')
              .replace('/var/lib/readnews/public.json', str(state / 'public.json'))
              .replace('[[ $EUID == 0 ]]', 'true')
              .replace('-o root -g readnews', '-o ' + str(os.getuid()) + ' -g ' + str(os.getgid()))
              .replace('root:readnews', str(os.getuid()) + ':' + str(os.getgid()))
              .replace('$(stat -c %u "$dir") == 0', '$(stat -c %u "$dir") == ' + str(os.getuid())))
    update = tmp_path / 'update.sh'
    update.write_text(script)
    (bindir / 'runuser').write_text('#!/bin/sh\nshift 3\nexec "$@"\n')
    (bindir / 'curl').write_text('#!/bin/sh\nwhile [ "$#" -gt 0 ]; do if [ "$1" = -o ]; then cp "$ARCHIVE" "$2"; exit; fi; shift; done\nexit 0\n')
    (bindir / 'systemctl').write_text('''#!/usr/bin/env python3
import os, pathlib, sys
args = sys.argv[1:]
state, project, units = map(pathlib.Path, (os.environ['STATE'], os.environ['PROJECT'], os.environ['UNITS']))
if args[0] == 'show':
    unit, prop = args[1], args[3]
    if prop == 'WorkingDirectory':
        f = units / (unit + '.d') / '50-hm-read-release.conf'
        print(f.read_text().split('WorkingDirectory=')[1].strip() if f.exists() else project)
    elif prop == 'ExecStartPost':
        print('python -m hm.public_reader publish --output ' + str(state / 'public.json'))
    elif unit == 'hm-read.service':
        print(str(project / '.venv/bin/python') + ' -m hm.public_reader serve --snapshot ' + str(state / 'public.json'))
    else:
        print(str(project / '.venv/bin/python') + ' -m hm.mobile refresh --output ' + str(state / 'snapshot.json'))
elif args[0] == 'is-active':
    sys.exit(0)
elif args[0] == 'start' and args[1] == 'mobile-refresh.service':
    for name in ('snapshot.json', 'public.json', 'standings.json'):
        (state / name).write_text('new')
    sys.exit(1)
elif args[0] == 'start' and args[1] == 'mobile-refresh.timer':
    (state / 'timer-restored').write_text('yes')
''')
    for file in bindir.iterdir():
        file.chmod(0o755)
    env = {**os.environ, 'PATH': str(bindir) + ':' + os.environ['PATH'], 'ARCHIVE': str(archive),
           'STATE': str(state), 'PROJECT': str(project), 'UNITS': str(units)}
    result = subprocess.run(['bash', str(update), SHA], env=env, capture_output=True, text=True)
    assert result.returncode != 0, result.stdout + result.stderr
    assert '正在恢复' in result.stderr
    for name in ('snapshot.json', 'public.json', 'standings.json'):
        assert (state / name).read_text() == 'old-' + name
    for unit in ('hm-read.service', 'mobile-refresh.service'):
        assert not (units / (unit + '.d') / '50-hm-read-release.conf').exists()
    assert (state / 'timer-restored').read_text() == 'yes'
