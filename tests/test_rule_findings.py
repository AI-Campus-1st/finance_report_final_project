'''판단 전체 저장: 리포트에 실리지 않는 대상 포함, 같은 기준일의 재실행'''
import os
import sys
from datetime import date
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'pipeline' / name) for name in ('collect', 'process', 'llm')]
import report_common  # noqa: E402
import sector_rules as sr  # noqa: E402

BASE, FILING = date(2026, 12, 28), date(2026, 12, 29)


def audit(n):
    return {'rule': 'audit_risk', 'rule_name': '감사 위험', 'stock_code': f'{n:06d}', 'stock_name': f'표본{n}',
            'values': {'fiscal_year': 2025, 'opinions': ['한정'], 'going_concern': False},
            'evidence': [{'type': 'disclosure', 'rcept_no': f'20260320{n:06d}'}]}


SURGE = {'rule': 'event_surge', 'rule_name': '사건 집중', 'values': {'event_type': '유상증자', 'recent': 8, 'monthly_average': 3.58},
         'evidence': [{'type': 'disclosure', 'rcept_no': f'20261220{n:06d}'} for n in range(8)]}


def result(count, version=sr.RULE_VERSION):
    return {'base_date': f'{BASE}', 'rule_version': version, 'sectors': {
        '금융': {'findings': []}, '자본재': {'findings': [SURGE, *map(audit, range(count))]}}}


@pytest.fixture
def conn():
    dsn = os.getenv('RULE_FINDINGS_TEST_DSN')
    if not dsn:
        pytest.skip('임시 PostgreSQL 연결 필요')
    with psycopg.connect(dsn) as conn:
        conn.execute('TRUNCATE rule_findings')
        conn.commit()
        yield conn


def test_every_target_and_evidence_is_stored_postgres(conn):
    '''리포트 문장은 대상과 근거를 5개까지만 저장하지만 여기에는 모두 저장'''
    count = report_common.MAX_ITEMS + 7
    assert sr.save_findings(conn, result(count), FILING) == count + 1
    conn.rollback()  # save_findings가 직접 확정했는지 확인
    assert conn.execute('SELECT DISTINCT base_date, filing_date, rule_version FROM rule_findings').fetchall() == [
        (BASE, FILING, sr.RULE_VERSION)]
    rows = conn.execute('SELECT rule, sector_name, stock_code, stock_name, values, evidence, criteria FROM rule_findings ORDER BY seq').fetchall()
    assert rows[0] == ('event_surge', '자본재', None, None, SURGE['values'], SURGE['evidence'], sr.CRITERIA['event_surge'])
    assert [r[2] for r in rows[1:]] == [f'{n:06d}' for n in range(count)]
    assert rows[1][4:6] == (audit(0)['values'], audit(0)['evidence'])


def test_same_dates_are_replaced_and_others_kept_postgres(conn):
    sr.save_findings(conn, result(3), BASE)
    sr.save_findings(conn, result(11), FILING)
    sr.save_findings(conn, result(10, 'next'), FILING)
    assert conn.execute('SELECT filing_date, rule_version, count(*) FROM rule_findings GROUP BY 1, 2 ORDER BY 1').fetchall() == [
        (BASE, sr.RULE_VERSION, 4), (FILING, 'next', 11)]


def test_failed_save_keeps_previous_findings_postgres(conn):
    sr.save_findings(conn, result(3), FILING)
    broken = result(1)
    broken['sectors']['자본재']['findings'].append(audit(2) | {'stock_name': None})
    with pytest.raises(psycopg.errors.CheckViolation):
        sr.save_findings(conn, broken, FILING)
    conn.rollback()
    assert conn.execute('SELECT count(*) FROM rule_findings').fetchone() == (4,)


def test_without_filing_date_uses_base_date_postgres(conn):
    sr.save_findings(conn, result(1))
    assert conn.execute('SELECT DISTINCT filing_date FROM rule_findings').fetchall() == [(BASE,)]



def test_event_loading_uses_publication_and_withdrawal_at_cutoff_postgres(conn):
    rows = [
        ('20261227000001', date(2026, 12, 27), date(2026, 12, 29)),
        ('20261229000002', date(2026, 12, 27), None),
    ]
    with conn.cursor() as cur:
        cur.execute("INSERT INTO raw_prices (stock_code, trade_date, source, close) VALUES ('700001', %s, 'krx', 100)",
                    (BASE,))
        cur.executemany(
            'INSERT INTO raw_disclosures (rcept_no, corp_code, corp_name, report_nm, rcept_dt) '
            "VALUES (%s, '70000001', '표본', '유상증자 결정', %s)",
            [(receipt, date.fromisoformat(receipt[:8])) for receipt, _, _ in rows],
        )
        cur.executemany(
            'INSERT INTO events (rcept_no, latest_rcept_no, corp_code, stock_code, event_type, rule_version, event_date, withdrawn_on) '
            "VALUES (%s, %s, '70000001', '700001', '유상증자', 'test', %s, %s)",
            [(receipt, receipt, event_date, withdrawn) for receipt, event_date, withdrawn in rows],
        )
    try:
        before = sr.load(conn, BASE, BASE)['events']
        after = sr.load(conn, BASE, FILING)['events']
        assert before['rcept_no'].tolist() == ['20261227000001']
        assert after['rcept_no'].tolist() == ['20261229000002']
    finally:
        conn.rollback()
