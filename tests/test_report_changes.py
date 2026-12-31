'''직전 리포트와 달라진 회사: 새 공시로 바뀐 것만 표시, 기간이 지나 빠진 회사와 기준이 바뀐 경우의 구분'''
import os
import sys
from datetime import date
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'pipeline' / name) for name in ('collect', 'process', 'llm')]
import report_changes as rc  # noqa: E402
import report_common  # noqa: E402
import sector_rules as sr  # noqa: E402

CHIP, BANK = '반도체 및 디스플레이', '금융'
BASE_SINCE, SINCE = date(2026, 12, 23), date(2026, 12, 24)
TODAY = '2026-12-28'


def finding(rule, code, values, *evidence, sector=CHIP):
    return {'rule': rule, 'rule_name': sr.RULES[rule], 'sector_name': sector, 'stock_code': code, 'stock_name': f'{code}회사',
            'values': values, 'evidence': list(evidence)}


def filed(day, n=1, **more):
    return {'type': 'disclosure', 'rcept_no': f'{day.replace("-", "")}{n:06d}', **more}


def listing(code, *reasons, sector=CHIP):
    '''reasons: (종류, 단계, 날짜)'''
    return finding('listing_risk', code, {'not_traded': True, 'reasons': [
        {'kind': kind, 'stage': stage, 'date': day, 'rcept_no': filed(day, n)['rcept_no']} for n, (kind, stage, day) in enumerate(reasons)]},
        *(filed(day, n, title=f'{stage} 안내') for n, (_, stage, day) in enumerate(reasons)), sector=sector)


def burden(code, *evidence, report='2026년 3분기보고서', ratio=312.5):
    return finding('financial_burden', code, {'report_name': report, 'debt_ratio': ratio, 'capital_impaired': ratio is None}, *evidence)


def turn(code, name='적자 전환', report='2026년 3분기보고서', day='2026-11-14'):
    return finding('earnings_turn', code, {'report_name': report, 'period': '2026년 1~3분기', 'turn': name}, filed(day))


def compare(before, now, solved=None, version=sr.RULE_VERSION):
    sectors = {CHIP: {'findings': [f for f in now if f['sector_name'] == CHIP]}, BANK: {'findings': [f for f in now if f['sector_name'] == BANK]}}
    return rc.compare((BASE_SINCE, SINCE, version, before),
                      {'rule_version': sr.RULE_VERSION, 'sectors': sectors, 'listing_solved': solved or {}})


def short(changes):
    return [(i['stock_code'], i['change'], i['before'], i['after']) for i in changes['items']]


def test_listing_risk_new_stage_and_added_reason():
    decided = ('상장폐지', '상장폐지 결정', TODAY)
    before = [listing('A1', ('상장폐지', '상장폐지 이의신청', '2026-12-01')), listing('A2', ('상장폐지', '상장폐지 결정', '2026-12-01'))]
    now = [listing('A1', decided, ('회생절차', '회생절차 개시 신청', TODAY)), listing('A2', ('상장폐지', '상장폐지 결정', TODAY)), listing('A3', decided)]
    changes = compare(before, now)
    assert short(changes) == [('A1', 'stage', '상장폐지 이의신청', '상장폐지 결정'), ('A1', 'new', None, '회생절차 개시 신청'),
                              ('A3', 'new', None, '상장폐지 결정')]  # 같은 단계의 공시가 다시 나온 A2는 제외
    assert changes['items'][0] | {'title': '상장폐지 결정 안내', 'date': TODAY, 'sector_name': CHIP, 'rule_name': '상장 위험'} == changes['items'][0]
    assert (changes['since'], changes['rule_changed'], changes['skipped'], changes['dropped']) == ('2026-12-24', False, [], [])


def test_expired_and_solved_are_different():
    reason = '상장폐지', '상장폐지 사유 발생', '2025-12-26'
    before = [listing(code, reason) for code in ('A1', 'A2')] + [listing('A3', reason, ('회생절차', '회생절차 개시 결정', '2026-05-01'))]
    done = {'kind': '상장폐지', 'date': TODAY, 'rcept_no': '20261228000009', 'title': '상장유지 결정'}
    solved = {'A2': {'상장폐지': done}, 'A3': {'회생절차': done | {'kind': '회생절차'}}, 'A9': {'상장폐지': done}}
    changes = compare(before, [listing('A3', reason)], solved)
    assert short(changes) == [('A3', 'solved', '회생절차 개시 결정', None), ('A2', 'solved', '상장폐지 사유 발생', None)]
    assert changes['dropped'] == [(CHIP, 'A1')]  # 해소 공시가 없는 A1만
    old = {'A2': {'상장폐지': done | {'date': '2026-12-24'}}}
    assert short(compare(before[1:2], [], old)) == []


def test_stage_changed_only_by_period_is_ignored():
    before = [listing('A1', ('상장폐지', '상장폐지 결정', '2025-12-26'))]
    assert short(compare(before, [listing('A1', ('상장폐지', '상장폐지 사유 발생', '2026-04-07'))])) == []


def test_financial_burden_needs_new_filing():
    report, old = filed('2026-11-14', role='financial'), filed('2026-10-01', role='funding', event_type='유상증자')
    fresh = filed(TODAY, 7, role='funding', event_type='전환사채', event_date=TODAY)
    late = filed('2026-12-24', role='financial')  # 시세 기준일 뒤에 낸 정기보고서
    changes = compare([burden('A4', report, old)], [burden('A1', report, old), burden('A2', report, old, fresh), burden('A3', late, old, ratio=None),
                                                    burden('A4', report, old, fresh)])
    assert short(changes) == [('A2', 'new', None, '부채비율 312.50%, 유상증자·전환사채 공시'), ('A3', 'new', None, '자본잠식, 유상증자 공시')]
    assert [i['rcept_no'] for i in changes['items']] == [fresh['rcept_no'], late['rcept_no']]


def test_earnings_and_audit():
    audit = [finding('audit_risk', 'A3', {'fiscal_year': 2025, 'opinions': [], 'going_concern': True}, filed('2026-03-20')),
             finding('audit_risk', 'A3', {'fiscal_year': 2025, 'opinions': ['한정'], 'going_concern': True}, filed(TODAY))]
    changes = compare([turn('A1'), turn('A2'), audit[0]], [turn('A1', '흑자 전환', day=TODAY), turn('A2'), turn('A4', day=TODAY), audit[1]])
    assert short(changes) == [('A3', 'stage', '계속기업 불확실성', '감사의견 한정, 계속기업 불확실성'),
                              ('A1', 'stage', '2026년 1~3분기 영업이익 적자 전환', '2026년 1~3분기 영업이익 흑자 전환'),
                              ('A4', 'new', None, '2026년 1~3분기 영업이익 적자 전환')]


def test_changed_report_or_rule_is_not_compared():
    half = '2026년 반기보고서'
    before = [turn('A1', report=half), burden('A2', filed('2026-08-14'), report=half), listing('A3', ('상장폐지', '상장폐지 결정', '2026-12-01'))]
    now = [turn('A4', day=TODAY), burden('A5', filed(TODAY, role='funding', event_type='유상증자'))]
    changes = compare(before, now)
    assert (short(changes), changes['skipped'], changes['dropped']) == ([], ['재무 부담', '실적 전환'], [(CHIP, 'A3')])
    changes = compare(before, now, version='sector-rules-v1')
    assert changes['rule_changed'] and not changes['items'] and not changes['dropped']
    assert rc.compare(None, {}) is None


def test_select_by_sector_and_facts():
    decided = '상장폐지', '상장폐지 결정', TODAY
    audit = finding('audit_risk', 'B2', {'fiscal_year': 2025, 'opinions': ['한정'], 'going_concern': False}, filed('2026-03-20'), sector=BANK)
    changes = compare([listing('B2', ('상장폐지', '상장폐지 사유 발생', '2025-12-26'), sector=BANK), audit],  # 두 규칙에서 빠져도 1곳
                      [turn('A1', day=TODAY), listing('A2', decided), listing('A3', decided), listing('B1', decided, sector=BANK)])
    stocks = {'A3': {'market_cap': 9}, 'A2': {'market_cap': 1}, 'B1': {'market_cap': 5}}
    assert [i['stock_code'] for i in rc.select(changes, stocks)['items']] == ['A3', 'B1', 'A2', 'A1']
    bank = rc.select(changes, stocks, BANK)
    assert ([i['stock_code'] for i in bank['items']], bank['dropped'], rc.select(changes, stocks, CHIP)['dropped']) == (['B1'], 1, 0)
    assert rc.select(None, stocks) is None
    assert report_common.change_lines(bank) == [
        '직전 리포트의 공시 기준일(2026-12-24) 뒤에 새 공시로 달라진 회사 1곳', '달라진 회사: B1회사 상장 위험 새로 해당, 상장폐지 결정, 2026-12-28 공시']
    assert report_common.change_lines(None) == report_common.change_lines(bank | {'rule_changed': True}) == []


def test_previous_findings_postgres():
    dsn = os.getenv('RULE_FINDINGS_TEST_DSN')
    if not dsn:
        pytest.skip('임시 PostgreSQL 연결 필요')

    def result(day, *found):
        return {'base_date': day, 'rule_version': sr.RULE_VERSION, 'sectors': {CHIP: {'findings': list(found)}}, 'listing_solved': {}}

    with psycopg.connect(dsn) as conn:
        conn.execute('TRUNCATE rule_findings')
        first, second = turn('A1'), turn('A2', day=TODAY)
        today = result('2026-12-24', first, second) | {'filing_date': date(2026, 12, 28)}
        assert rc.load(conn, today) is None
        sr.save_findings(conn, result('2026-12-22', second), date(2026, 12, 23))
        sr.save_findings(conn, result('2026-12-23', first), SINCE)
        sr.save_findings(conn, result('2026-12-24'), SINCE)  # 시세 기준일이 같은 판단은 직전 리포트가 아님
        sr.save_findings(conn, today, date(2026, 12, 28))
        changes = rc.load(conn, today)
        assert (changes['since'], short(changes)) == ('2026-12-24', [('A2', 'new', None, '2026년 1~3분기 영업이익 적자 전환')])
