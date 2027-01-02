"""DART 재무제표·감사의견 전체 수집 (사업보고서 2015년~작년, 분기·반기보고서 2026년~올해)

- 대상: `data/raw/dart/corp_codes.csv`에서 종목코드가 있는 회사 (상장사 + 상장폐지사, 약 4,000개)
- 분기·반기보고서를 최신 보고서부터 먼저 수집하고, 이어서 사업보고서를 수집 (리포트가 최신 실적을 쓰므로)
- 사업보고서 호출 순서 (회사·사업연도별)
  1. 감사의견 (`accnutAdtorNmNdAdtOpinion`). status 013(데이터 없음)이면 그 해 사업보고서가 없는 것으로 보고 재무제표 호출 생략
  2. 연결재무제표 (`fnlttSinglAcntAll`, `fs_div=CFS`)
  3. 2가 013이면 별도재무제표 (`fs_div=OFS`)
- 감사의견을 먼저 호출하는 이유: 상장 전·폐지 후 연도는 1회 호출로 건너뛸 수 있고, 의견거절 연도는 재무제표가 없어도 감사의견은 남음
- 분기·반기보고서는 감사의견 없이 재무제표만 수집 (연결이 013이면 별도). 보고 기간이 끝난 보고서만 호출
  - 손익계산서(IS·CIS): `thstrm_amount`는 3개월 값, `thstrm_add_amount`는 연초부터 누적 값.
    전년 같은 기간은 `frmtrm_q_amount`(3개월), `frmtrm_add_amount`(누적)
  - 현금흐름표(CF): `thstrm_amount`가 누적 값이고 `thstrm_add_amount`는 없음. 재무상태표(BS)는 기말 잔액
- 결과: `data/raw/dart/full/` 아래 JSONL 파일 (한 줄에 응답 1건, git 미포함)
  - `audit_opinions.jsonl`, `financials.jsonl`
- 재시작: 이미 저장된 (회사, 사업연도, 보고서 종류) 조합은 건너뜀. 중간에 멈춰도 다시 실행하면 이어서 수집
  - 보고서 종류(`reprt_code`)가 없는 예전 기록은 사업보고서로 봄
- 증분 수집 (`run_all.py --schedule weekly`)
  - 사업연도 범위는 실행 시점 기준 2015년~작년으로 자동 계산
  - 가장 최근 사업보고서와 올해 분기·반기보고서는 "데이터 없음"(013, 보고서 없음)으로 기록된 조합을 다시 확인
    (제출 기한 전이거나 늦게 제출되는 경우 대비)
  - 한도에 닿으면 다음 날까지 대기하지 않고 종료 (`wait_on_limit=False`), 다음 실행 때 이어서 수집
  - 이미 받은 보고서가 정정되면 `dart_corrected.py`가 다시 수집
- 일일 한도: 개인 키 일 20,000회 기준으로 하루 19,000회에서 멈추고 다음 날 0시 5분(한국 시간)까지 대기 후 재개
  - 날짜별 호출 수는 `call_count.json`에 기록
  - status 020(요청 제한 초과)을 받아도 다음 날까지 대기
- 실행: 저장소 루트에서 `.venv/Scripts/python pipeline/collect/dart_full_collect.py`
  - 시험 실행: `--max-calls 30` (지정한 횟수만 호출하고 종료)
"""
import argparse
import csv
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

from safe_log import hide_keys

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / '.env')
API_KEY = os.getenv('DART_API_KEY') or os.getenv('DART_API_KEY_1')
BASE_URL = 'https://opendart.fss.or.kr/api'

CORP_PATH = ROOT / 'data' / 'raw' / 'dart' / 'corp_codes.csv'
OUT_DIR = ROOT / 'data' / 'raw' / 'dart' / 'full'
AUDIT_PATH = OUT_DIR / 'audit_opinions.jsonl'
FS_PATH = OUT_DIR / 'financials.jsonl'
COUNT_PATH = OUT_DIR / 'call_count.json'

FIRST_YEAR = 2015
NO_DATA = ('013', 'skipped_no_report')  # 보고서·재무제표가 아직 없음으로 기록된 상태
REPRT_CODE = '11011'  # 사업보고서
FIRST_QUARTER_YEAR = 2026  # 분기·반기보고서 수집 시작 연도
QUARTER_REPORTS = {'11014': 10, '11012': 7, '11013': 4}  # 3분기·반기·1분기보고서와 보고 기간이 끝난 다음 달 (최신순)
DAILY_LIMIT = 19000  # 안내 한도 20,000회에서 여유분 제외
CALL_INTERVAL = 0.2  # 연속 호출 간격(초)
KST = timezone(timedelta(hours=9))


class DailyLimitReached(Exception):
    """오늘 호출 한도 도달"""


def log(message):
    """시각을 붙여 출력 (백그라운드 로그 파일에 바로 기록되도록 flush)"""
    print(f'[{datetime.now(KST):%Y-%m-%d %H:%M:%S}] {message}', flush=True)


def today():
    return datetime.now(KST).strftime('%Y-%m-%d')


def load_counts():
    if COUNT_PATH.exists():
        return json.loads(COUNT_PATH.read_text(encoding='utf-8'))
    return {}


def save_counts(counts):
    COUNT_PATH.write_text(json.dumps(counts, ensure_ascii=False, indent=1), encoding='utf-8')


def wait_until_tomorrow():
    """다음 날 0시 5분(한국 시간)까지 대기"""
    now = datetime.now(KST)
    resume = (now + timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
    log(f'일일 한도 도달. {resume:%m-%d %H:%M}까지 대기')
    time.sleep((resume - now).total_seconds())


class Caller:
    """호출 수를 세면서 DART API를 호출"""

    def __init__(self, max_calls=None):
        self.counts = load_counts()
        self.max_calls = max_calls
        self.session_calls = 0

    def call(self, endpoint, **params):
        if self.max_calls is not None and self.session_calls >= self.max_calls:
            raise SystemExit(f'시험 실행 종료: {self.session_calls}회 호출')
        if self.counts.get(today(), 0) >= DAILY_LIMIT:
            raise DailyLimitReached

        params['crtfc_key'] = API_KEY
        for attempt in range(5):
            try:
                res = requests.get(f'{BASE_URL}/{endpoint}.json', params=params, timeout=30)
                data = res.json()
            except (requests.RequestException, ValueError) as error:
                log(f'요청 실패({attempt + 1}/5): {hide_keys(error)}')
                time.sleep(30 * (attempt + 1))
                continue
            finally:
                self.counts[today()] = self.counts.get(today(), 0) + 1
                self.session_calls += 1
                save_counts(self.counts)
                time.sleep(CALL_INTERVAL)

            status = data.get('status')
            if status == '020':
                raise DailyLimitReached
            if status in ('800', '900'):  # 시스템 점검, 정의되지 않은 오류
                log(f'status {status}: {data.get("message")}. 10분 후 재시도')
                time.sleep(600)
                continue
            if status in ('010', '011', '012', '901'):  # 키 오류: 계속해도 의미 없음
                raise SystemExit(f'인증키 오류 status {status}: {data.get("message")}')
            return data
        raise RuntimeError(f'{endpoint} 5회 연속 실패: {params.get("corp_code")} {params.get("bsns_year")}')


def load_targets():
    with open(CORP_PATH, encoding='utf-8-sig', newline='') as f:
        rows = [r for r in csv.DictReader(f) if r['stock_code'].strip()]
    return [(r['corp_code'], r['stock_code'].strip(), r['corp_name']) for r in rows]


def target_years(now=None):
    '''수집 대상 사업연도: 2015년~작년 (올해 사업보고서는 다음 해 3월에 제출)'''
    now = now or datetime.now(KST)
    return range(FIRST_YEAR, now.year)


def target_quarters(now=None):
    '''수집 대상 분기·반기보고서 (사업연도, 보고서 종류). 보고 기간이 끝난 것만 최신순'''
    now = now or datetime.now(KST)
    return [(year, code) for year in range(now.year, FIRST_QUARTER_YEAR - 1, -1)
            for code, month in QUARTER_REPORTS.items() if (now.year, now.month) >= (year, month)]


def load_done(path, recheck=()):
    '''이미 저장된 (corp_code, bsns_year, reprt_code) 조합

    - recheck에 속한 (사업연도, 보고서 종류)는 "데이터 없음" 기록을 완료로 보지 않음 (다시 호출 대상)
    '''
    done = set()
    if path.exists():
        with open(path, encoding='utf-8') as f:
            for line in f:
                if not line.strip():
                    continue
                record = json.loads(line)
                report = (record['bsns_year'], record.get('reprt_code') or REPRT_CODE)
                if report in recheck and record['status'] in NO_DATA:
                    continue
                done.add((record['corp_code'], *report))
    return done


def append(path, record):
    with open(path, 'a', encoding='utf-8') as f:
        f.write(json.dumps(record, ensure_ascii=False) + '\n')


def collect_statements(caller, base, params, fs_done):
    '''재무제표 1건 수집. 연결이 없으면 별도'''
    for fs_div in ('CFS', 'OFS'):
        data = caller.call('fnlttSinglAcntAll', fs_div=fs_div, **params)
        if data['status'] != '013' or fs_div == 'OFS':
            append(FS_PATH, {**base, 'fs_div': fs_div, 'status': data['status'], 'list': data.get('list', [])})
            fs_done.add((base['corp_code'], base['bsns_year'], base['reprt_code']))
            return


def collect_one(caller, corp_code, stock_code, year, reprt_code, audit_done, fs_done):
    """회사 1곳, 보고서 1개 수집. 사업보고서는 감사의견을 먼저 받고, 감사의견이 없으면 재무제표 호출 생략"""
    key = (corp_code, year, reprt_code)
    base = {'corp_code': corp_code, 'stock_code': stock_code, 'bsns_year': year, 'reprt_code': reprt_code}
    params = {'corp_code': corp_code, 'bsns_year': str(year), 'reprt_code': reprt_code}

    audit_status = None  # 분기·반기보고서이거나 이전 실행에서 수집됨
    if reprt_code == REPRT_CODE and key not in audit_done:
        data = caller.call('accnutAdtorNmNdAdtOpinion', **params)
        append(AUDIT_PATH, {**base, 'status': data['status'], 'list': data.get('list', [])})
        audit_done.add(key)
        audit_status = data['status']

    if key in fs_done:
        return
    if audit_status == '013':
        append(FS_PATH, {**base, 'fs_div': None, 'status': 'skipped_no_report', 'list': []})
        fs_done.add(key)
        return
    collect_statements(caller, base, params, fs_done)


def run(max_calls=None, wait_on_limit=True):
    '''재무제표·감사의견 수집

    - max_calls: 시험 실행용 최대 호출 수
    - wait_on_limit: 일일 한도에 닿으면 다음 날까지 대기 후 계속(True) 또는 바로 종료(False)
    '''
    if not API_KEY:
        raise SystemExit('.env에 DART_API_KEY(또는 DART_API_KEY_1)가 없음')
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    targets = load_targets()
    now = datetime.now(KST)
    years, quarters = target_years(now), target_quarters(now)
    recheck = {(years[-1], REPRT_CODE)} | {q for q in quarters if q[0] == now.year}
    audit_done, fs_done = load_done(AUDIT_PATH, recheck), load_done(FS_PATH, recheck)
    jobs = [(corp, *quarter) for quarter in quarters for corp in targets]
    jobs += [(corp, year, REPRT_CODE) for corp in targets for year in years]

    def is_done(corp_code, year, reprt_code):
        key = (corp_code, year, reprt_code)
        return key in fs_done and (reprt_code != REPRT_CODE or key in audit_done)

    left = [(corp, year, code) for corp, year, code in jobs if not is_done(corp[0], year, code)]
    total, finished = len(jobs), len(jobs) - len(left)
    log(f'대상 {len(targets)}개사 x (사업보고서 {len(years)}개년({years[0]}~{years[-1]}) + 분기·반기보고서 {len(quarters)}건) '
        f'= {total}건, 완료 {finished}건')

    caller = Caller(max_calls)
    for (corp_code, stock_code, _), year, reprt_code in left:
        while True:
            try:
                collect_one(caller, corp_code, stock_code, year, reprt_code, audit_done, fs_done)
                break
            except DailyLimitReached:
                if not wait_on_limit:
                    log(f'일일 한도 도달로 종료: {finished}/{total}. 다음 실행 때 이어서 수집')
                    return
                wait_until_tomorrow()
        finished += 1
        if finished % 200 == 0:
            log(f'진행 {finished}/{total} ({finished / total:.1%}), 오늘 호출 {caller.counts.get(today(), 0)}회')
    log(f'수집 완료: {finished}/{total}')
    report_summary(quarters)


def report_summary(quarters):
    '''분기·반기보고서별 수집 회사 수와 자료 없음 건수 출력 (같은 조합을 다시 받았으면 마지막 결과 기준)'''
    last = {}
    with open(FS_PATH, encoding='utf-8') as f:
        for line in f:
            record = json.loads(line) if line.strip() else {}
            if (record.get('bsns_year'), record.get('reprt_code')) in quarters:
                last[(record['corp_code'], record['bsns_year'], record['reprt_code'])] = record['status']
    for year, code in quarters:
        statuses = [status for (_, y, c), status in last.items() if (y, c) == (year, code)]
        log(f'{year}년 {code}: 수집 {statuses.count("000")}개사, 자료 없음 {statuses.count("013")}개사')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--max-calls', type=int, default=None, help='시험 실행용 최대 호출 수')
    run(parser.parse_args().max_calls)
