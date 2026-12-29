'''cron 등록 파일의 실행 순서와 등록 스크립트 테스트 (실제 cron은 바꾸지 않음)'''
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
JOB = re.compile(r'^(\d+) (\d+) \* \* (\*|\d) (.*--schedule (\w+).*)$', re.M)
OTHER = '15 3 * * * /usr/bin/true\n'


def jobs():
    '''{schedule: (한국 요일, 한국 시각(분), 명령)}. 요일은 일요일 0, 매일이면 None'''
    found = {}
    for minute, hour, day, command, schedule in JOB.findall((ROOT / 'pipeline/crontab.example').read_text(encoding='utf-8')):
        at = int(hour) * 60 + int(minute) + 9 * 60
        found[schedule] = (None if day == '*' else (int(day) + at // 1440) % 7, at % 1440, command)
    return found


def test_order_in_korean_time():
    found = jobs()
    assert set(found) == {'daily', 'news', 'weekly'}
    assert found['daily'][:2] == (None, 6 * 60)
    assert found['news'][:2] == (None, 8 * 60)
    assert found['weekly'][:2] == (0, 30)  # 일요일 daily보다 5시간 30분 먼저


def test_log_name_uses_korean_date():
    for schedule, (_, _, command) in jobs().items():
        assert rf'cron_{schedule}_$(TZ=Asia/Seoul date +\%Y\%m\%d).log 2>&1' in command


@pytest.fixture
def server(tmp_path):
    '''저장소 사본과 가짜 crontab. install()로 등록하고 table로 결과 확인'''
    if sys.platform == 'win32':
        pytest.skip('서버(Linux)에서 쓰는 bash 스크립트')
    app, table, bin_dir = tmp_path / 'app', tmp_path / 'table', tmp_path / 'bin'
    for name in ('deploy/install_cron.sh', 'pipeline/crontab.example'):
        (app / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, app / name)
    bin_dir.mkdir()
    fake = bin_dir / 'crontab'
    fake.write_text(f'#!/bin/sh\nif [ "$1" = -l ]; then cat "{table}"; else cat > "{table}.new" && mv "{table}.new" "{table}"; fi\n')
    fake.chmod(0o755)

    def install():
        env = os.environ | {'PATH': f'{bin_dir}:{os.environ["PATH"]}'}
        return subprocess.run(['bash', app / 'deploy/install_cron.sh'], env=env, capture_output=True).returncode
    install.app, install.table = app, table
    return install


def test_install_twice_keeps_one_copy_and_other_jobs(server):
    server.table.write_text(OTHER)
    assert server() == 0
    first = server.table.read_text(encoding='utf-8')
    assert server() == 0
    assert server.table.read_text(encoding='utf-8') == first
    assert first.startswith(OTHER) and len(JOB.findall(first)) == 3
    assert f'APP_DIR={server.app}\n' in first


def test_install_without_existing_crontab(server):
    assert server() == 0
    assert len(JOB.findall(server.table.read_text(encoding='utf-8'))) == 3


def test_failed_install_keeps_existing_jobs(server):
    server.table.write_text(OTHER)
    server()
    before = server.table.read_text(encoding='utf-8')
    (server.app / 'pipeline/crontab.example').unlink()
    assert server() != 0
    assert server.table.read_text(encoding='utf-8') == before
