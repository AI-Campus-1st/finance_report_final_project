'''EC2가 받지 못한 자료를 다른 컴퓨터에서 채움 (EC2의 매일 수집이 끝난 뒤 실행)

- 명령
  - `check`: EC2의 단계별 마지막 성공과 자료별 최신 날짜 표시. 아무것도 바꾸지 않음
  - `missing`: EC2가 받을 수 없는 자료를 먼저 채움. 확인 없이 실행되므로 예약 실행 가능
    - KIND 관리종목 목록, 한국거래소 보도자료, 새 공시의 유형 판정
    - 직접 내려받은 파일: 빅카인즈 엑셀(`data/raw/bigkinds/`), KRICS 업종 파일(`data/raw/krx/krics/`). EC2보다 새 파일이 있을 때만
  - `full`: 먼저 확인하고, 실패했거나 실행되지 않은 묶음만 이 컴퓨터에서 다시 수집. 실행 전에 물어봄
    - `--all`이면 성공한 묶음도 포함. LLM을 쓰는 단계(LLM_STEPS)는 비용이 다시 들어 항상 제외
- 접속: SSH 터널로 EC2의 DB에 연결. DB 포트를 열지 않으며, DB 접속 정보는 실행할 때마다 EC2에서 받아 메모리에만 둠
- API 키와 수집 원본은 이 컴퓨터의 `.env`와 `data/raw/` 사용. 이 컴퓨터의 DB는 쓰지 않음
- EC2에서 같은 수집이 실행 중이면 중단 (중복 실행 방지 잠금이 컴퓨터마다 따로라 서로 알 수 없음)
- 실행: 저장소 루트에서 `.venv/Scripts/python pipeline/fill_server.py --server ubuntu@<IP> --key <키.pem> check`
'''
import argparse
import io
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))

import run_all  # noqa: E402  (collect·process·llm 폴더를 경로에 추가)
import disclosure_rule_labels  # noqa: E402
import load_raw  # noqa: E402
import load_realdata_inputs  # noqa: E402
import restore_state  # noqa: E402

KST = timezone(timedelta(hours=9))
APP_DIR = 'finance_report_final_project'
KRICS_DIR = ROOT / 'data' / 'raw' / 'krx' / 'krics'
KRX_MAX_GAP_DAYS = 7  # 한국거래소 보도자료는 거의 매일 나오므로 이보다 오래 새 글이 없으면 수집 실패로 봄
LLM_STEPS = {'summarize_analyst', 'embed_documents'}
# 함께 실행해야 하는 단계. 적재는 이 컴퓨터가 받은 파일로 하므로 하나만 실패해도 묶음 전체를 실행
GROUPS = [
    ('collect_prices', 'load_prices', 'sector_trend'),
    ('collect_index', 'load_index'),
    ('collect_press_fss', 'load_press'),
    ('collect_press_crawl',),
    ('collect_rates', 'load_rates'),
    ('collect_disclosures', 'load_disclosures', 'extract_disclosure_body', 'extract_events'),
    ('collect_analyst', 'load_analyst'),
]
FRESHNESS = {
    '시세': 'SELECT max(trade_date) FROM raw_prices',
    '공시': 'SELECT max(rcept_dt) FROM raw_disclosures',
    '보도자료 (금감원)': "SELECT max(published_at)::date FROM raw_press_releases WHERE source = 'fss'",
    '보도자료 (한국거래소)': "SELECT max(published_at)::date FROM raw_press_releases WHERE source = 'krx'",
    '관리종목 (KIND)': 'SELECT max(snapshot_on) FROM raw_market_actions',
    '업종 대장주': 'SELECT max(base_date) FROM mart_sector_leaders',
    '뉴스 (빅카인즈)': 'SELECT max(news_date) FROM raw_news',
    '공시 유형 판정': 'SELECT max(classified_at)::date FROM mart_disclosure_labels',
}


class Server:
    '''SSH로 EC2 명령 실행'''

    def __init__(self, address, key):
        # Windows는 키 파일 권한을 Windows 방식으로 확인하는 기본 OpenSSH 사용
        builtin = Path(os.environ.get('WINDIR', '')) / 'System32' / 'OpenSSH' / 'ssh.exe'
        ssh = str(builtin) if builtin.exists() else shutil.which('ssh')
        if not ssh:
            sys.exit('ssh 명령이 없음')
        self.command = [ssh, '-i', str(key), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10']
        self.address = address

    def run(self, command, data=None):
        result = subprocess.run([*self.command, self.address, command], input=data, capture_output=True, timeout=120)
        if result.returncode:
            sys.exit(f'EC2 명령 실패: {result.stderr.decode("utf-8", "replace").strip()[-300:]}')
        return result.stdout.decode('utf-8', 'replace')

    @contextmanager
    def database(self):
        '''DB까지 SSH 터널을 열고, 수집 스크립트가 쓰는 접속 정보를 EC2로 바꿈'''
        info = self.run(f"cd {APP_DIR} && docker inspect -f '{{{{range .NetworkSettings.Networks}}}}{{{{.IPAddress}}}}{{{{end}}}}' "
                        '$(docker compose ps -q db) && docker compose exec -T db env').splitlines()
        env = dict(line.split('=', 1) for line in info[1:] if line.startswith('POSTGRES_') and '=' in line)
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        tunnel = subprocess.Popen([*self.command, '-N', '-o', 'ExitOnForwardFailure=yes', '-o', 'ServerAliveInterval=30',
                                   '-L', f'127.0.0.1:{port}:{info[0].strip()}:5432', self.address], stdin=subprocess.DEVNULL)
        try:
            for _ in range(40):
                if tunnel.poll() is not None:
                    sys.exit('SSH 터널을 열지 못함')
                with socket.socket() as s:
                    if s.connect_ex(('127.0.0.1', port)) == 0:
                        break
                time.sleep(0.5)
            else:
                sys.exit('SSH 터널을 열지 못함')
            load_raw.ENV.update({'POSTGRES_HOST': '127.0.0.1', 'POSTGRES_PORT': str(port),
                                 **{k: env[k] for k in ('POSTGRES_DB', 'POSTGRES_USER', 'POSTGRES_PASSWORD')}})
            yield
        finally:
            tunnel.terminate()
            tunnel.wait(10)

    def running(self):
        '''EC2에서 실행 중인 수집의 schedule 이름'''
        out = self.run("docker ps --no-trunc --filter name=pipeline-run --format '{{.Command}}'")
        return set(re.findall(r'--schedule (\w+)', out))


def last_scheduled(crontab, now):
    '''EC2 crontab(UTC)에서 daily의 가장 최근 예정 시각. 등록돼 있지 않으면 하루 전'''
    found = re.search(r'^(\d+) (\d+) \* \* \* .*--schedule daily', crontab, re.M)
    if not found:
        return now - timedelta(days=1)
    due = now.astimezone(timezone.utc).replace(hour=int(found[2]), minute=int(found[1]), second=0, microsecond=0)
    return due if due <= now else due - timedelta(days=1)


def missed_steps(latest, since):
    '''마지막 실행이 성공이 아니거나 since 뒤에 실행된 적이 없는 daily 단계. latest: {단계: (상태, 시작 시각)}'''
    return [name for name, _ in run_all.STEPS['daily']
            if name not in latest or latest[name][0] != 'success' or latest[name][1] < since]


def steps_to_run(missed, include_all=False):
    '''빠진 단계가 들어 있는 묶음의 단계를 daily 순서로'''
    chosen = {step for group in GROUPS if include_all or set(group) & set(missed) for step in group}
    return [(name, step) for name, step in run_all.STEPS['daily'] if name in chosen]


def check(server, conn):
    '''EC2 상태를 출력하고 빠진 단계를 반환'''
    since = last_scheduled(server.run('crontab -l 2>/dev/null || true'), datetime.now(timezone.utc))
    latest = {step: (status, started, error) for step, status, started, error in conn.execute(
        "SELECT DISTINCT ON (step) step, status, started_at, error FROM pipeline_runs "
        "WHERE schedule = 'daily' ORDER BY step, run_id DESC")}
    missed = missed_steps(latest, since)
    print(f'\n매일 수집 (예정 시각 {since.astimezone(KST):%m-%d %H:%M} 이후)')
    for name, _ in run_all.STEPS['daily']:
        status, started, error = latest.get(name, ('기록 없음', None, None))
        when = f'{started.astimezone(KST):%m-%d %H:%M}' if started else '-'
        print(f'  {"다시 필요" if name in missed else "정상":<6} {name:<24} {when}  {status} {(error or "")[:80]}')
    print('\n자료별 최신 날짜')
    for name, query in FRESHNESS.items():
        print(f'  {conn.execute(query).fetchone()[0]}  {name}')
    unlabeled = conn.execute("SELECT count(*) FROM raw_disclosures d WHERE rcept_dt > (SELECT max(rcept_dt) FROM raw_disclosures "
                             'JOIN mart_disclosure_labels USING (rcept_no)) ').fetchone()[0]
    print(f'  유형 판정을 하지 않은 새 공시 {unlabeled:,}건\n')
    return missed


def label_new_disclosures():
    '''판정이 없는 공시만 보고서명 규칙으로 판정해 추가. 기존 판정(본문·검수 포함)은 바꾸지 않음'''
    labels = disclosure_rule_labels.label_all(*disclosure_rule_labels.load_inputs())
    labels = labels[labels['use'].isin(load_realdata_inputs.LABEL_USES) & labels['risk_type'].fillna('').ne('')]
    with load_raw.connect() as conn:
        known = {r[0] for r in conn.execute('SELECT rcept_no FROM mart_disclosure_labels')}
        rows = [(r.rcept_no, r.risk_type, r.use, 'rule:keyword', 'v1', False) for r in labels.itertuples(index=False)
                if r.rcept_no not in known]
        count = load_realdata_inputs.upsert(
            conn, 'mart_disclosure_labels', ['rcept_no', 'risk_type', 'use_type', 'llm_model', 'prompt_version', 'reviewed'],
            ['rcept_no'], rows, where='FALSE')
    print(f'공시 유형 판정: 새로 추가 {count:,}건')


def collect_press_krx():
    '''한국거래소 보도자료 수집. 접속이 막혀도 수집기는 오류 없이 끝나므로 최신 날짜로 실패를 판단'''
    dict(run_all.STEPS['local'])['collect_press_krx']()
    with load_raw.connect() as conn:
        last = conn.execute(FRESHNESS['보도자료 (한국거래소)']).fetchone()[0]
    if last is None or datetime.now(KST).date() - last > timedelta(days=KRX_MAX_GAP_DAYS):
        raise RuntimeError(f'한국거래소 보도자료가 {last}에 멈춰 있음. 접속이 막혔을 수 있음')


def newest(paths):
    return max((p.stat().st_mtime for p in paths), default=0)


def load_new_bigkinds():
    '''마지막 적재 뒤에 내려받은 빅카인즈 엑셀이 있을 때만 적재'''
    with load_raw.connect() as conn:
        last = conn.execute('SELECT max(collected_at) FROM raw_news').fetchone()[0]
    if newest(load_raw.NEWS_DIR.glob('NewsResult_*.xlsx')) <= (last.timestamp() if last else 0):
        print('빅카인즈: 새 파일 없음')
        return
    load_raw.run(['news'])


def upload_new_krics(server):
    '''EC2보다 새로 내려받은 KRICS 업종 파일이 있을 때만 전송. 다음 매일 수집부터 반영'''
    files = sorted(KRICS_DIR.glob('*.xls'))
    remote_dir = f'{APP_DIR}/data/raw/krx/krics'
    remote = server.run(f"mkdir -p {remote_dir} && find {remote_dir} -name '*.xls' -printf '%T@\\n' | sort -n | tail -1").strip()
    if newest(files) <= float(remote or 0) + 1:
        print('KRICS: 새 파일 없음')
        return
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w') as tar:
        for path in files:
            tar.add(path, arcname=path.name)
    server.run(f'tar xf - -C {remote_dir} --no-same-owner', buffer.getvalue())
    print(f'KRICS: {len(files)}개 전송')


def fill(schedule, steps):
    '''단계를 실행하고 EC2의 pipeline_runs에 기록. 실패한 단계가 있으면 1'''
    run_all.setup_logging()
    recorder = run_all.RunRecorder(schedule)
    try:
        failed = run_all.run_steps(steps, recorder)
    finally:
        recorder.close()
    print(f'끝: {len(steps) - len(failed)}단계 성공' + (f', 실패 {", ".join(failed)}' if failed else ''))
    return 1 if failed else 0


def confirmed():
    '''y를 입력했을 때만 True. 입력할 수 없는 환경(예약 실행)에서는 실행하지 않음'''
    try:
        return input('실행할까요? (y/N) ').strip().lower() == 'y'
    except EOFError:
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description='EC2가 받지 못한 자료를 이 컴퓨터에서 채움')
    parser.add_argument('command', choices=['check', 'missing', 'full'])
    parser.add_argument('--server', required=True, help='예: ubuntu@1.2.3.4')
    parser.add_argument('--key', required=True, type=Path, help='접속 키 파일')
    parser.add_argument('--all', action='store_true', help='full에서 성공한 묶음도 다시 수집')
    args = parser.parse_args(argv)

    server = Server(args.server, args.key)
    running = server.running()
    if args.command != 'check' and 'daily' in running:
        sys.exit('EC2에서 매일 수집이 실행 중이라 중단. 끝난 뒤 다시 실행')
    if running:
        print(f'EC2에서 실행 중: {", ".join(sorted(running))}')

    with server.database():
        if args.command == 'missing':
            local = dict(run_all.STEPS['local'])
            return fill('local', [
                *((name, local[name]) for name in ('collect_kind_managed_list', 'load_market_actions')),
                ('collect_press_krx', collect_press_krx),
                ('label_disclosures', label_new_disclosures),
                ('load_bigkinds', load_new_bigkinds),
                ('upload_krics', lambda: upload_new_krics(server)),
            ])
        with load_raw.connect() as conn:
            missed = check(server, conn)
        for name in LLM_STEPS & set(missed):
            print(f'{name}은 EC2에서 다시 실행: docker compose --profile batch run --rm pipeline '
                  f'python pipeline/run_all.py --schedule daily --only {name}')
        steps = steps_to_run(missed, args.all)
        if args.command == 'check':
            return 0
        if not steps:
            print('다시 수집할 단계 없음')
            return 0
        print('이 컴퓨터에서 실행할 단계:', ', '.join(name for name, _ in steps))
        if not confirmed():
            print('실행하지 않음')
            return 0
        restore_state.run()  # 이 컴퓨터의 이어받기 기록을 EC2의 DB에 맞춤
        return fill('daily', steps)


if __name__ == '__main__':
    sys.exit(main())
