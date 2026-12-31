'''정정된 정기보고서의 재수집과 보고서 단위 교체'''
import json
import os
import sys
from contextlib import nullcontext
from datetime import date, timedelta
from pathlib import Path

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline' / 'collect'))
import dart_corrected  # noqa: E402
import dart_full_collect as dart  # noqa: E402
import load_raw  # noqa: E402

TODAY = date.today()
CODE = dart.REPRT_CODE


def rcept(days_ago, n=1):
    return f'{TODAY - timedelta(days=days_ago):%Y%m%d}{n:06d}'


def audit(corp, *rows, year=2025):
    '''rows: (접수번호, 의견)'''
    return {'corp_code': corp, 'stock_code': corp[-6:], 'bsns_year': year, 'reprt_code': CODE, 'status': '000', 'list': [
        {'rcept_no': no, 'bsns_year': '제2기(당기)', 'adtor': '가상회계법인', 'adt_opinion': opinion} for no, opinion in rows]}


def statement(corp, no, amounts, fs_div='CFS', year=2025):
    return {'corp_code': corp, 'stock_code': corp[-6:], 'bsns_year': year, 'reprt_code': CODE, 'fs_div': fs_div, 'status': '000',
            'list': [{'rcept_no': no, 'reprt_code': CODE, 'sj_div': 'BS', 'account_nm': f'계정{i}', 'thstrm_amount': str(a)}
                     for i, a in enumerate(amounts)]}


def write(path, *records):
    path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records), encoding='utf-8')
    return path


@pytest.fixture
def files(tmp_path, monkeypatch):
    '''수집 파일을 임시 폴더로'''
    full = tmp_path / 'full'
    full.mkdir()
    monkeypatch.setattr(load_raw, 'DART_DIR', tmp_path)
    for name, file in (('OUT_DIR', ''), ('AUDIT_PATH', 'audit_opinions.jsonl'), ('FS_PATH', 'financials.jsonl'),
                       ('COUNT_PATH', 'call_count.json')):
        monkeypatch.setattr(dart, name, full / file)
    monkeypatch.setattr(dart, 'API_KEY', 'test')
    return full


def test_latest_reports_uses_last_success(tmp_path):
    '''정정으로 다시 받은 보고서는 마지막 정상 응답만. 다시 받기에 실패한 기록은 무시'''
    path = write(tmp_path / 'a.jsonl', audit('A', ('1', '의견거절')), audit('B', ('1', '적정')), audit('A', ('2', '적정')),
                 {**audit('A'), 'status': '013'}, {**audit('C'), 'status': 'in_db'})
    assert [(r['corp_code'], r['list'][0]['rcept_no']) for r in load_raw.latest_reports(path)] == [('B', '1'), ('A', '2')]
    assert [r['corp_code'] for r in load_raw.latest_reports(path, {('B', 2025, CODE)})] == ['B']


def test_batches_do_not_split_a_report(monkeypatch):
    batches = []
    monkeypatch.setattr(load_raw, 'BATCH', 2)
    monkeypatch.setattr(load_raw, 'upsert', lambda conn, table, columns, key, rows, keep, group: batches.append(rows) or len(rows))
    rows = [('A', 1), ('A', 2), ('A', 3), ('B', 1), ('C', 1)]
    load_raw.load_batches(None, 't', ['corp', 'n'], ['corp', 'n'], iter(rows), group=('corp',))
    assert batches == [rows[:3], rows[3:]]
    batches.clear()
    load_raw.load_batches(None, 't', ['corp', 'n'], ['corp', 'n'], iter(rows))
    assert batches == [rows[:2], rows[2:4], rows[4:]]


def test_limit_loads_only_fetched_reports(files, monkeypatch):
    '''한도에 닿으면 그때까지 받은 보고서만 적재하고 종료'''
    def collect_one(caller, corp_code, *_):
        if corp_code == 'B':
            raise dart.DailyLimitReached
    loaded = []
    monkeypatch.setattr(load_raw, 'connect', nullcontext)
    monkeypatch.setattr(dart_corrected, 'find', lambda conn, since: [('A', '1', 2025, CODE), ('B', '2', 2025, CODE), ('C', '3', 2025, CODE)])
    monkeypatch.setattr(dart, 'collect_one', collect_one)
    monkeypatch.setattr(load_raw, 'load_financials', lambda conn, only: loaded.append(set(only)))
    monkeypatch.setattr(load_raw, 'load_audit', lambda conn, only: loaded.append(set(only)))
    dart_corrected.run()
    assert loaded == [{('A', 2025, CODE)}] * 2


@pytest.fixture
def conn():
    dsn = os.getenv('DART_CORRECTED_TEST_DSN')
    if not dsn:
        pytest.skip('임시 PostgreSQL 연결 필요')
    with psycopg.connect(dsn) as conn:
        for table in ('raw_audit_opinions', 'raw_financials', 'raw_disclosures', 'raw_corp_codes'):
            conn.execute(f'TRUNCATE {table} CASCADE')
        conn.commit()
        yield conn


def opinions(conn, corp):
    return conn.execute('SELECT rcept_no, opinion_group FROM raw_audit_opinions WHERE corp_code = %s ORDER BY row_no', (corp,)).fetchall()


def amounts(conn, corp):
    return [(fs, int(a)) for fs, a in conn.execute(
        'SELECT fs_div, thstrm_amount FROM raw_financials WHERE corp_code = %s ORDER BY row_no', (corp,))]


def add_filing(conn, corp, no, name):
    conn.execute('INSERT INTO raw_disclosures (rcept_no, corp_code, corp_name, report_nm, rcept_dt) VALUES (%s, %s, %s, %s, %s)',
                 (no, corp, corp, name, f'{no[:4]}-{no[4:6]}-{no[6:8]}'))


def test_corrected_reports_replace_stored_values_postgres(conn, files, monkeypatch):
    old, new = rcept(200), rcept(5)
    corps = {n: f'{n:08d}' for n in range(1, 8)}
    for corp in corps.values():
        conn.execute('INSERT INTO raw_corp_codes (corp_code, corp_name, stock_code) VALUES (%s, %s, %s)', (corp, corp, corp[-6:]))
    write(files / 'audit_opinions.jsonl', *(audit(c, (old, '의견거절'), (old, '의견거절')) for n, c in corps.items() if n != 5))
    write(files / 'financials.jsonl', *(statement(c, old, [1, 2, 3]) for n, c in corps.items() if n != 5))
    load_raw.load_financials(conn)
    load_raw.load_audit(conn)

    name = '사업보고서 (2025.12)'
    add_filing(conn, corps[1], new, f'[기재정정]{name}')
    add_filing(conn, corps[2], rcept(5, 2), f'[첨부정정]{name}')  # DART 값이 바뀌지 않는 정정
    add_filing(conn, corps[3], rcept(100), f'[기재정정]{name}')  # 조회 기간 밖
    add_filing(conn, corps[4], rcept(5, 3), '[기재정정]분기보고서 (2025.09)')
    add_filing(conn, corps[5], rcept(5, 4), f'[기재정정]{name}')  # DB에 없는 보고서
    add_filing(conn, corps[6], rcept(5, 5), '[기재정정]사업보고서 (2025.06)')  # 6월 결산. DART에 아직 정정 전 값
    add_filing(conn, corps[7], rcept(5, 6), '[기재정정]사업보고서 (2024.12)')  # 저장하지 않은 연도
    conn.commit()
    since = TODAY - timedelta(days=dart_corrected.LOOKBACK_DAYS)
    assert dart_corrected.find(conn, since) == [(corps[1], '000001', 2025, CODE), (corps[6], '000006', 2025, CODE)]

    calls = []

    def call(self, endpoint, corp_code, bsns_year, reprt_code, fs_div=None):
        calls.append((corp_code, endpoint, fs_div))
        no = new if corp_code == corps[1] else old
        if endpoint == 'accnutAdtorNmNdAdtOpinion':
            return audit(corp_code, (no, '적정의견' if no == new else '의견거절'))
        if corp_code == corps[1] and fs_div == 'CFS':  # 정정본은 연결재무제표가 없고 행도 줄어듦
            return {'status': '013'}
        return statement(corp_code, no, [10, 20] if no == new else [1, 2, 3])

    monkeypatch.setattr(dart.Caller, 'call', call)
    monkeypatch.setattr(load_raw, 'connect', lambda: nullcontext(conn))
    dart_corrected.run()
    assert {c for c, *_ in calls} == {corps[1], corps[6]}
    assert opinions(conn, corps[1]) == [(new, '적정')]
    assert amounts(conn, corps[1]) == [('OFS', 10), ('OFS', 20)]
    for n in (2, 3, 4, 7):
        assert opinions(conn, corps[n]) == [(old, '의견거절')] * 2 and amounts(conn, corps[n]) == [('CFS', 1), ('CFS', 2), ('CFS', 3)]
    assert dart_corrected.find(conn, since) == [(corps[6], '000006', 2025, CODE)]  # 다음 실행 때 다시 요청

    # 매주 하는 전체 적재 뒤에도 정정된 값 유지
    load_raw.load_financials(conn)
    load_raw.load_audit(conn)
    assert opinions(conn, corps[1]) == [(new, '적정')] and amounts(conn, corps[1]) == [('OFS', 10), ('OFS', 20)]
    assert amounts(conn, corps[2]) == [('CFS', 1), ('CFS', 2), ('CFS', 3)]


def test_corrected_quarter_reports_replace_statements_postgres(conn, files, monkeypatch):
    '''정정된 분기보고서는 같은 기간의 저장된 보고서로 종류를 찾아 재무제표만 다시 받음'''
    old, new = rcept(40), rcept(5)
    december, june, first = '00000001', '00000002', '00000003'
    for corp in (december, june, first):
        conn.execute('INSERT INTO raw_corp_codes (corp_code, corp_name, stock_code) VALUES (%s, %s, %s)', (corp, corp, corp[-6:]))

    def quarter(corp, no, amounts, code):
        record = statement(corp, no, amounts, year=2026)
        return {**record, 'reprt_code': code, 'list': [{**row, 'reprt_code': code} for row in record['list']]}

    rows = {december: '11014', june: '11013', first: '11013'}  # 6월 결산 회사는 9월 분기보고서가 1분기보고서
    write(files / 'financials.jsonl', *(quarter(corp, f'{old[:-1]}{corp[-1]}', [1, 2], code) for corp, code in rows.items()))
    load_raw.load_financials(conn)
    for corp in rows:
        add_filing(conn, corp, f'{old[:-1]}{corp[-1]}', '분기보고서 (2026.03)' if corp == first else '분기보고서 (2026.09)')
        add_filing(conn, corp, f'{new[:-1]}{corp[-1]}', '[기재정정]분기보고서 (2026.09)')
    conn.commit()
    since = TODAY - timedelta(days=dart_corrected.LOOKBACK_DAYS)
    assert dart_corrected.find(conn, since) == [(december, '000001', 2026, '11014'), (june, '000002', 2026, '11013')]

    calls = []

    def call(self, endpoint, corp_code, bsns_year, reprt_code, fs_div=None):
        calls.append((corp_code, endpoint, reprt_code))
        return quarter(corp_code, f'{new[:-1]}{corp_code[-1]}', [10, 20], reprt_code)

    monkeypatch.setattr(dart.Caller, 'call', call)
    monkeypatch.setattr(load_raw, 'connect', lambda: nullcontext(conn))
    dart_corrected.run()
    assert calls == [(december, 'fnlttSinglAcntAll', '11014'), (june, 'fnlttSinglAcntAll', '11013')]  # 감사의견은 요청하지 않음
    assert amounts(conn, december) == amounts(conn, june) == [('CFS', 10), ('CFS', 20)]
    assert amounts(conn, first) == [('CFS', 1), ('CFS', 2)]
    assert dart_corrected.find(conn, since) == []


def test_old_file_does_not_overwrite_newer_report_postgres(conn, files):
    path = files / 'audit_opinions.jsonl'
    write(path, audit('00000001', (rcept(5), '적정')))
    load_raw.load_audit(conn)
    write(path, audit('00000001', (rcept(200), '의견거절'), (rcept(200), '의견거절')))
    load_raw.load_audit(conn)
    assert opinions(conn, '00000001') == [(rcept(5), '적정')]


def test_two_reports_in_one_year_are_kept_postgres(conn, files):
    '''결산월을 바꿔 한 사업연도에 사업보고서가 2개인 회사는 두 접수번호를 모두 유지'''
    rows = [(rcept(300), '적정'), (rcept(100), '적정')] * 2
    write(files / 'audit_opinions.jsonl', audit('00000001', *rows))
    load_raw.load_audit(conn)
    load_raw.load_audit(conn)
    assert opinions(conn, '00000001') == rows
