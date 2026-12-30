'''서버 DB 교체 스크립트가 실패했을 때 되돌리는지 확인 (실제 Docker는 쓰지 않음)'''
import io
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(sys.platform == 'win32', reason='서버(Linux)에서 쓰는 bash 스크립트')
# 볼륨은 STATE 아래 폴더로 대신하고, docker run의 명령은 그 폴더에서 실제로 실행. FAIL이 든 명령은 실패
FAKE_DOCKER = '''#!{python}
import os, re, shutil, subprocess, sys
state, args = os.environ['STATE'], sys.argv[1:]
line = ' '.join(args)
with open(f'{{state}}/calls', 'a') as f:
    f.write(line + '\\n')
if os.environ.get('FAIL') and os.environ['FAIL'] in line:
    sys.exit(1)
if args[0] == 'volume':
    path = f'{{state}}/{{args[-1]}}'
    if args[1] == 'inspect':
        sys.exit(not os.path.isdir(path))
    os.mkdir(path) if args[1] == 'create' else shutil.rmtree(path, ignore_errors=True)
elif args[0] == 'run':
    image = args.index('image')
    mounts = dict(reversed(a.split(':')) for a in args[:image] if ':' in a)
    command = [re.sub(r'/[vb]\\b', lambda m: f'{{state}}/{{mounts[m[0]]}}', a) for a in args[image + 1:]]
    sys.exit(subprocess.run(command).returncode)
elif 'config' in args:
    print('{{"name": "app"}}' if '--format' in args else 'image')
elif 'exec' in args and 'pg_dump' in line:
    print('members')
elif 'exec' in args and 'psql' in line and 'ALTER' not in line:
    print('t' if 'to_regclass' in sys.stdin.read() else 1)
'''


@pytest.fixture
def server(tmp_path):
    '''저장소 사본과 가짜 docker. receive()로 실행하고 state 폴더로 결과 확인'''
    app, state, bin_dir = tmp_path / 'app', tmp_path / 'state', tmp_path / 'bin'
    for folder in (app / 'deploy', app / 'data/db_backup', state / 'app_db_data', bin_dir):
        folder.mkdir(parents=True)
    shutil.copy(ROOT / 'deploy/receive_db.sh', app / 'deploy')
    (state / 'app_db_data/db').write_text('old')
    for name, text in (('docker', FAKE_DOCKER.format(python=sys.executable)), ('chown', '#!/bin/sh\n')):
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)

    def receive(data, fail='', stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL):
        env = os.environ | {'PATH': f'{bin_dir}:{os.environ["PATH"]}', 'STATE': str(state), 'FAIL': fail}
        return subprocess.run(['bash', app / 'deploy/receive_db.sh'], input=data, env=env,
                              stdout=stdout, stderr=stderr).returncode
    receive.state, receive.members = state, app / 'data/db_backup/members.dump'
    receive.db = lambda name='app_db_data': (state / name / 'db').read_text()
    receive.last_call = lambda: (state / 'calls').read_text().splitlines()[-1]
    return receive


def backup():
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz') as tar:
        info = tarfile.TarInfo('db')
        info.size = 3
        tar.addfile(info, io.BytesIO(b'new'))
    return buffer.getvalue()


def test_replaces_db_and_keeps_previous_one(server):
    assert server(backup()) == 0
    assert (server.db(), server.db('app_db_data_before')) == ('new', 'old')
    assert not server.members.exists()
    assert server.last_call() == 'compose --profile app up -d'


@pytest.mark.parametrize('data, fail', [
    (backup()[:-20], ''), (b'', ''),  # 전송이 도중에 끊김, PC에서 백업이 시작되지 않음
    (backup(), 'alembic upgrade'), (backup(), 'pg_restore'),
], ids=['cut', 'empty', 'migration', 'members'])
def test_failure_after_replacing_restores_previous_db(server, data, fail):
    assert server(data, fail) != 0
    assert (server.db(), server.db('app_db_data_before')) == ('old', 'old')
    assert not server.members.exists()
    assert server.last_call() == 'compose --profile app up -d'


@pytest.mark.parametrize('fail', ['pg_dump', 'cp -a /v/. /b/'])
def test_failure_before_replacing_restarts_service_and_can_retry(server, fail):
    assert server(backup(), fail) != 0
    assert server.db() == 'old' and not (server.state / 'app_db_data_before').exists()
    assert server.last_call() == 'compose --profile app up -d'
    assert server(backup()) == 0 and server.db() == 'new'


def test_restores_previous_db_after_ssh_is_disconnected(server):
    '''접속이 끊기면 입력이 끝나고, 출력을 쓰는 순간 SIGPIPE를 받음'''
    read, write = os.pipe()
    os.close(read)
    try:
        assert server(backup()[:-20], stdout=write, stderr=write) != 0
    finally:
        os.close(write)
    assert server.db() == 'old'
    assert server.last_call() == 'compose --profile app up -d'


def test_failed_restore_keeps_previous_db_for_manual_recovery(server):
    assert server(b'', 'cp -a /b/. /v/') != 0
    assert server.db('app_db_data_before') == 'old'


def test_previous_backup_is_not_touched(server):
    (server.state / 'app_db_data_before').mkdir()
    (server.state / 'app_db_data_before/db').write_text('older')
    assert server(backup()) != 0
    assert (server.db(), server.db('app_db_data_before')) == ('old', 'older')
    assert 'stop' not in (server.state / 'calls').read_text()
