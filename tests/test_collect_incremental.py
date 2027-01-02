'''수집 스크립트 증분 수집 계산 테스트 (API 호출 없이 날짜·대상 계산만 확인)'''
import importlib.util
import json
import sys
from contextlib import nullcontext
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

COLLECT_DIR = Path(__file__).resolve().parents[1] / 'pipeline' / 'collect'
sys.path.insert(0, str(COLLECT_DIR))


def load(name):
    spec = importlib.util.spec_from_file_location(name, COLLECT_DIR / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


krx = load('krx_daily_prices')
load_raw = load('load_raw')
full = load('dart_full_collect')
disc = load('dart_disclosures_collect')


def test_target_years_until_last_year():
    years = full.target_years(datetime(2026, 12, 2, tzinfo=full.KST))
    assert (years[0], years[-1]) == (2015, 2025)


def write_jsonl(path, records):
    path.write_text(''.join(json.dumps(r) + '\n' for r in records), encoding='utf-8')
    return path


def test_load_done_rechecks_no_data_in_recent_year(tmp_path):
    path = write_jsonl(tmp_path / 'audit.jsonl', [
        {'corp_code': 'A', 'bsns_year': 2025, 'status': '013'},  # 최근 연도 데이터 없음 → 다시 확인
        {'corp_code': 'B', 'bsns_year': 2025, 'status': '000'},
        {'corp_code': 'C', 'bsns_year': 2020, 'status': '013'},  # 지난 연도 데이터 없음 → 완료
        {'corp_code': 'D', 'bsns_year': 2025, 'status': 'skipped_no_report'},
    ])
    assert full.load_done(path, {(2025, '11011')}) == {('B', 2025, '11011'), ('C', 2020, '11011')}
    assert len(full.load_done(path)) == 4


def test_load_done_keeps_later_success(tmp_path):
    path = write_jsonl(tmp_path / 'fs.jsonl', [
        {'corp_code': 'A', 'bsns_year': 2025, 'status': 'skipped_no_report'},
        {'corp_code': 'A', 'bsns_year': 2025, 'status': '000'},  # 다시 확인해서 받은 경우
    ])
    assert full.load_done(path, {(2025, '11011')}) == {('A', 2025, '11011')}


def test_target_quarters_only_after_period_end():
    def quarters(*ymd):
        return full.target_quarters(datetime(*ymd, tzinfo=full.KST))
    assert quarters(2026, 3, 31) == []
    assert quarters(2026, 7, 1) == [(2026, '11012'), (2026, '11013')]
    assert quarters(2027, 4, 1) == [(2027, '11013'), (2026, '11014'), (2026, '11012'), (2026, '11013')]


class FakeCaller:
    '''응답을 정해 둔 호출기. responses: (endpoint, 보고서 종류, fs_div) -> status (없으면 000)'''

    responses = {}
    calls = []

    def __init__(self, max_calls=None):
        self.counts = {}

    def call(self, endpoint, **params):
        key = (endpoint, params['reprt_code'], params.get('fs_div'))
        self.calls.append((params['corp_code'], params['bsns_year'], *key))
        return {'status': self.responses.get(key, '000'), 'list': []}


def test_quarterly_collection_resumes_and_keeps_annual(tmp_path, monkeypatch):
    '''사업보고서를 받은 회사도 분기 자료를 받고, 다시 실행하면 받은 자료는 건너뛰고 없던 자료만 다시 확인'''
    old = [{'corp_code': 'A', 'bsns_year': year, 'status': '000'} for year in range(2015, 2026)]  # reprt_code 없는 예전 기록
    monkeypatch.setattr(full, 'OUT_DIR', tmp_path)
    monkeypatch.setattr(full, 'AUDIT_PATH', write_jsonl(tmp_path / 'audit.jsonl', old))
    monkeypatch.setattr(full, 'FS_PATH', write_jsonl(tmp_path / 'fs.jsonl', old))
    monkeypatch.setattr(full, 'API_KEY', 'test')
    monkeypatch.setattr(full, 'load_targets', lambda: [('A', '000001', '가')])
    monkeypatch.setattr(full, 'target_years', lambda now=None: range(2015, 2026))
    monkeypatch.setattr(full, 'target_quarters', lambda now=None: [(full.datetime.now(full.KST).year, c) for c in ('11012', '11013')])
    monkeypatch.setattr(full, 'Caller', FakeCaller)
    statement = 'fnlttSinglAcntAll'
    FakeCaller.responses = {(statement, '11012', 'CFS'): '013', (statement, '11012', 'OFS'): '013'}
    FakeCaller.calls = []
    full.run()
    assert [c[2:] for c in FakeCaller.calls] == [(statement, '11012', 'CFS'), (statement, '11012', 'OFS'), (statement, '11013', 'CFS')]

    FakeCaller.responses, FakeCaller.calls = {}, []
    full.run()
    assert [c[2:] for c in FakeCaller.calls] == [(statement, '11012', 'CFS')]
    FakeCaller.calls = []
    full.run()
    assert FakeCaller.calls == []


def test_failed_dart_request_does_not_log_key(monkeypatch, capsys):
    '''닫힌 포트로 실제 요청을 보내 requests의 오류 문구를 그대로 확인'''
    monkeypatch.setenv('NO_PROXY', '127.0.0.1')
    monkeypatch.setattr('time.sleep', lambda seconds: None)
    for module in (disc, full):
        monkeypatch.setattr(module, 'BASE_URL', 'http://127.0.0.1:9')
    monkeypatch.setattr(disc, 'KEYS', {'KEY_1': 'SECRET1'})
    monkeypatch.setattr(full, 'API_KEY', 'SECRET1')
    monkeypatch.setattr(full, 'load_counts', lambda: {})
    monkeypatch.setattr(full, 'save_counts', lambda counts: None)

    with pytest.raises(RuntimeError, match='5회 연속 실패'):
        disc.request(SimpleNamespace(take=lambda name: None), 'KEY_1', 'list.json', {'bgn_de': '20270101'})
    with pytest.raises(RuntimeError, match='5회 연속 실패'):
        full.Caller().call('fnlttSinglAcntAll', corp_code='00000001', bsns_year='2026')
    output = capsys.readouterr().out
    assert output.count('crtfc_key=***') == 10 and 'SECRET1' not in output


def test_months_split_until_end():
    assert list(disc.months(date(2026, 10, 15), date(2026, 12, 2))) == [
        ('20261015', '20261031'), ('20261101', '20261130'), ('20261201', '20261202')]


def test_list_tasks_refresh_recent_month_only(monkeypatch):
    monkeypatch.setattr(disc, 'START', date(2026, 10, 1))
    monkeypatch.setattr(disc, 'LISTED_CLASSES', ('Y',))
    monkeypatch.setattr(disc, 'ALL_TYPES', ('A',))
    monkeypatch.setattr(disc, 'DELISTED_TYPES', ('B',))
    done = {(cls, ty, bgn) for cls, ty in (('Y', 'A'), ('E', 'B')) for bgn in ('20261001', '20261101', '20261201')}

    tasks = disc.list_tasks(done, date(2026, 12, 2), refresh_from=date(2026, 11, 25))
    # 10월은 끝난 구간이라 제외, 11월(최근 7일과 겹침)·12월(이번 달)은 다시 조회
    assert sorted((cls, bgn) for cls, _, bgn, _ in tasks) == [
        ('E', '20261101'), ('E', '20261201'), ('Y', '20261101'), ('Y', '20261201')]


def test_list_tasks_includes_unfinished_old_month(monkeypatch):
    monkeypatch.setattr(disc, 'START', date(2026, 10, 1))
    monkeypatch.setattr(disc, 'LISTED_CLASSES', ('Y',))
    monkeypatch.setattr(disc, 'ALL_TYPES', ('A',))
    tasks = disc.list_tasks(set(), date(2026, 10, 31), refresh_from=date(2026, 10, 24))
    assert ('Y', 'A', '20261001', '20261031') in tasks


def test_doc_targets_retries_recent_filing_without_original():
    def item(no, dt, ty='B', name='주요사항보고서(유상증자결정)'):
        return {'rcept_no': no, 'rcept_dt': dt, 'pblntf_ty': ty, 'report_nm': name}

    items = [
        item('1', '20261216'),  # 원문 없음, 7일보다 오래됨
        item('2', '20261217'),  # 원문 없음, 7일 전 경계일
        item('3', '20261223'),  # 원문 없음, 최근
        item('4', '20261223'),  # 원문 받음
        item('5', '20261201'),  # 아직 요청하지 않음
        item('6', '20261223', 'I', '단일판매ㆍ공급계약체결'),  # 원문 수집 대상 아님
        item('7', '20261223', 'I', '불성실공시법인지정예고'),
    ]
    targets = disc.doc_targets(items, saved={'4'}, no_doc={'1', '2', '3'}, retry_from=date(2026, 12, 17))
    assert [r['rcept_no'] for r in targets] == ['7', '5', '3', '2']


def test_doc_task_saves_late_original_and_records_missing_once(tmp_path, monkeypatch):
    replies = {'1': ('000', b'PK-zip'), '2': ('014', b''), '3': ('014', b'')}
    monkeypatch.setattr(disc, 'DOC_DIR', tmp_path / 'documents')
    monkeypatch.setattr(disc, 'DOC_STATUS_PATH', tmp_path / 'doc_status.jsonl')
    monkeypatch.setattr(disc, 'request', lambda counter, name, endpoint, params, raw: replies[params['rcept_no']])

    for no in replies:
        disc.doc_task(None, 'KEY_1', {'rcept_no': no, 'rcept_dt': '20261223'}, {'no_doc': {'1', '2'}})

    assert (tmp_path / 'documents' / '2026' / '1.zip').read_bytes() == b'PK-zip'
    # 이미 기록된 2는 다시 쓰지 않고, 처음 응답받은 3만 기록
    assert disc.read_jsonl(tmp_path / 'doc_status.jsonl') == [{'rcept_no': '3', 'status': '014'}]


def test_krx_run_with_nothing_new_makes_no_call(tmp_path, monkeypatch):
    (tmp_path / '20261202.csv').write_text('x', encoding='utf-8')
    monkeypatch.setattr(krx, 'API_KEY', 'test')
    monkeypatch.setattr(krx, 'fetch_day', lambda bas_dd: (_ for _ in ()).throw(AssertionError('호출되면 안 됨')))
    assert krx.run(end=date(2026, 12, 2), out_dir=tmp_path) == 0


def test_krx_run_skips_holiday_without_file(tmp_path, monkeypatch):
    import pandas as pd
    monkeypatch.setattr(krx, 'API_KEY', 'test')
    monkeypatch.setattr(krx, 'time', type('T', (), {'sleep': staticmethod(lambda s: None)}))
    days = {'20261201': pd.DataFrame([{'BAS_DD': '20261201', 'ISU_CD': '005930'}], columns=krx.COLUMNS)}
    monkeypatch.setattr(krx, 'fetch_day', lambda bas_dd: days.get(bas_dd, pd.DataFrame()))
    assert krx.run(start=date(2026, 12, 1), end=date(2026, 12, 2), out_dir=tmp_path) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ['20261201.csv']  # 12-02 0건은 파일 없음


def test_price_rows_from_krx_csv(tmp_path):
    path = tmp_path / '20261202.csv'
    path.write_text(
        ','.join(krx.COLUMNS) + '\n'
        '20261202,005930,삼성전자,KOSPI,,55000,100,0.18,54900,55500,54800,1000,55000000,328000000000000,5969782550\n'
        '20261202,000040,거래정지,KOSDAQ,,1000,0,0.00,0,0,0,0,0,10000000,10000\n',
        encoding='utf-8-sig')
    rows = list(load_raw.price_rows(path))
    assert rows[0][:3] == ('005930', date(2026, 12, 2), 'krx')
    assert rows[0][6] == 55000 and rows[0][-3] == 'KOSPI'
    assert rows[1][3] == 0 and rows[1][7] == 0  # 거래정지일은 원본대로 0


def test_krx_frame_from_fsc_items_keeps_kospi_kosdaq_only():
    items = [
        {'basDt': '20261215', 'srtnCd': '005930', 'isinCd': 'KR7005930003', 'itmsNm': '삼성전자', 'mrktCtg': 'KOSPI',
         'clpr': '55000', 'vs': '100', 'fltRt': '.18', 'mkp': '54900', 'hipr': '55500', 'lopr': '54800', 'trqu': '1000',
         'trPrc': '55000000', 'lstgStCnt': '5969782550', 'mrktTotAmt': '328000000000000'},
        {'basDt': '20261215', 'srtnCd': '0061P0', 'itmsNm': '코넥스종목', 'mrktCtg': 'KONEX', 'clpr': '2065'},
    ]
    frame = krx.to_krx_frame(items)
    assert list(frame.columns) == krx.COLUMNS
    assert len(frame) == 1  # 코넥스 제외
    row = frame.iloc[0]
    assert (row['BAS_DD'], row['ISU_CD'], row['MKT_NM'], row['SECT_TP_NM']) == ('20261215', '005930', 'KOSPI', '')
    assert (row['TDD_CLSPRC'], row['TDD_OPNPRC'], row['MKTCAP'], row['LIST_SHRS']) == (
        '55000', '54900', '328000000000000', '5969782550')


def test_krx_frame_empty_for_holiday():
    assert krx.to_krx_frame([]).empty
    assert krx.to_krx_frame([{'mrktCtg': 'KONEX', 'srtnCd': '0061P0'}]).empty


def test_krx_saved_file_loads_as_raw_prices(tmp_path):
    items = [{'basDt': '20261215', 'srtnCd': '005930', 'itmsNm': '삼성전자', 'mrktCtg': 'KOSPI', 'clpr': '55000',
              'vs': '100', 'fltRt': '.18', 'mkp': '54900', 'hipr': '55500', 'lopr': '54800', 'trqu': '1000',
              'trPrc': '55000000', 'lstgStCnt': '5969782550', 'mrktTotAmt': '328000000000000'}]
    path = tmp_path / '20261215.csv'
    krx.to_krx_frame(items).to_csv(path, index=False, encoding='utf-8-sig')
    (row,) = load_raw.price_rows(path)
    assert row == ('005930', date(2026, 12, 15), 'krx', 54900, 55500, 54800, 55000, 1000, 55000000,
                   328000000000000, 5969782550, 'KOSPI', Decimal('54900'), Decimal('0.18'))


def test_source_price_basis_rejects_inconsistent_or_missing_values():
    assert load_raw.source_price_basis(
        {'CMPPREVDD_PRC': '8500', 'FLUC_RT': '7.59'}, Decimal('120500'),
    ) == (Decimal('112000'), Decimal('7.59'))
    assert load_raw.source_price_basis(
        {'CMPPREVDD_PRC': '8500', 'FLUC_RT': '-78.41'}, Decimal('120500'),
    ) == (None, None)
    assert load_raw.source_price_basis({}, Decimal('120500')) == (None, None)


class PriceConn:
    '''load_prices가 실행한 SQL과 복사한 행을 기록하는 가짜 접속'''
    rowcount = 0

    def __init__(self, last):
        self.last, self.sql, self.rows = last, [], []

    def cursor(self):
        return nullcontext(self)

    def execute(self, sql, params=None):
        self.sql.append(sql)

    def fetchone(self):
        return (self.last,)

    def copy(self, sql):
        return nullcontext(SimpleNamespace(write_row=self.rows.append))

    def commit(self):
        pass


def test_reloading_restored_csv_keeps_stored_price_basis(tmp_path):
    '''DB에서 만든 시세 CSV(전일 대비 값이 빈칸)를 다시 적재해도 저장된 기준가격을 지우지 않음'''
    pd.DataFrame([{'BAS_DD': '20261215', 'ISU_CD': '005930', 'MKT_NM': 'KOSPI', 'TDD_CLSPRC': '55000'}]).reindex(
        columns=krx.COLUMNS).to_csv(tmp_path / '20261215.csv', index=False, encoding='utf-8-sig')
    conn = PriceConn(date(2026, 12, 15))
    load_raw.load_prices(conn, tmp_path)
    assert [row[-2:] for row in conn.rows] == [(None, None)]
    updates = conn.sql[-1].split('DO UPDATE SET ')[1]
    for column in ('reference_price', 'source_change_pct'):
        assert f'{column} = coalesce(EXCLUDED.{column}, raw_prices.{column})' in updates
    assert updates.count('coalesce') == 2 and 'close = EXCLUDED.close' in updates
