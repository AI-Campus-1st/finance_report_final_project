'''산업군별 값 계산과 분석 규칙 8종 테스트 (합성 데이터, 규칙마다 해당하는 경우와 아닌 경우)'''
import ast
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline' / 'process'))
import sector_rules as sr  # noqa: E402

DAYS = [d.date() for d in pd.bdate_range(end='2026-12-02', periods=130)]
BASE = DAYS[-1]
CHIP, BANK, ETC = '반도체 및 디스플레이', '금융', '소재'
STOCKS = {'A1': CHIP, 'A2': CHIP, 'A3': CHIP, 'A4': CHIP, 'B1': BANK, 'B2': BANK, 'B3': BANK, 'B4': BANK,
          'C1': ETC, 'C2': ETC, 'C3': ETC, 'C4': ETC, 'C5': ETC}
COLUMNS = {
    'events': ['rcept_no', 'stock_code', 'event_type', 'event_date'],
    'disclosures': ['rcept_no', 'stock_code', 'report_nm'],
    'opinions': ['broker', 'post_id', 'published_at', 'target_type', 'stock_code', 'sector', 'opinion'],
    'financials': ['stock_code', 'fs_div', 'sj_div', 'row_no', 'account_id', 'account_nm', 'rcept_no', 'amount', 'previous'],
    'audits': ['stock_code', 'opinion_group', 'emphasis', 'rcept_no'],
    'listing_filings': ['rcept_no', 'rcept_dt', 'stock_code', 'report_nm', 'body'],
}


def data(last=None, month=None, volume=None, **tables):
    '''last: 기준일 하루 등락률(%), month: 10거래일 전 하루 등락률(%). 나머지 날은 변동 없음'''
    prices = []
    for code in STOCKS:
        close = 1000.0
        for day in DAYS:
            close *= 1 + ((last or {}).get(code, 0) if day == BASE else (month or {}).get(code, 0) if day == DAYS[-10] else 0) / 100
            prices.append((code, day, close, (volume or {}).get(code, 10), close * 100, 100.0))
    return {
        'base_date': BASE,
        'sectors': pd.DataFrame([(c, f'{c}회사', 'KOSPI', s) for c, s in STOCKS.items()],
                                columns=['stock_code', 'stock_name', 'market', 'sector_name']),
        'prices': pd.DataFrame(prices, columns=['stock_code', 'trade_date', 'close', 'volume', 'market_cap', 'listed_shares']),
        'index': pd.DataFrame([('KS11', d, 2500.0) for d in DAYS], columns=['indicator_code', 'obs_date', 'value']),
        **{name: pd.DataFrame(tables.get(name, []), columns=columns) for name, columns in COLUMNS.items()},
    }


def found(result, rule):
    return [(sector, f.get('stock_code'), f['values']) for sector, values in result['sectors'].items()
            for f in values['findings'] if f['rule'] == rule]


def statements(code, liabilities, equity, operating=(100, 90)):
    rows = [('BS', 1, 'ifrs-full_Liabilities', '부채총계', liabilities, 1), ('BS', 2, 'ifrs-full_Equity', '자본총계', equity, 1),
            ('IS', 1, 'ifrs-full_Revenue', '매출액', 1000, 800), ('IS', 2, 'dart_OperatingIncomeLoss', '영업이익', *operating)]
    return [(code, 'CFS', sj, no, i, name, f'20260320{code}', float(a), float(b)) for sj, no, i, name, a, b in rows]


def test_sector_move_needs_gap_from_market():
    chip = {c: 3 for c in ('A1', 'A2', 'A3', 'A4')}
    [(sector, _, values)] = found(sr.compute(data(last=chip)), 'sector_move')
    assert sector == CHIP
    assert values == {'sector_median': 3.0, 'market_median': 0.0, 'same_direction': 4, 'stock_count': 4}
    assert found(sr.compute(data(last={c: 3 for c in STOCKS})), 'sector_move') == []  # 시장 전체가 같이 움직임
    assert found(sr.compute(data(last={c: 1.9 for c in chip})), 'sector_move') == []


def test_stock_move_compares_with_sector():
    filed = [('20261202000001', 'B1', '유상증자결정')]
    result = sr.compute(data(last={'A1': 20, 'A2': 14, 'A3': 14, 'A4': 14, 'B1': -12, 'B2': -9}, disclosures=filed))
    assert [(s, c) for s, c, _ in found(result, 'stock_move')] == [(BANK, 'B1')]  # A1은 산업군과 6%p 차이
    evidence = next(f for f in result['sectors'][BANK]['findings'] if f['rule'] == 'stock_move')['evidence']
    assert [e.get('rcept_no') for e in evidence] == [None, '20261202000001']


def test_daily_rules_skip_halted_and_over_limit():
    assert found(sr.compute(data(last={'B1': 12}, volume={'B1': 0})), 'stock_move') == []
    assert found(sr.compute(data(last={'B1': 55})), 'stock_move') == []
    assert len(found(sr.compute(data(last={'B1': 30})), 'stock_move')) == 1


def test_event_surge_by_type():
    def events(recent, before):
        return ([(f'r{i}', 'A1', '유상증자', date(2026, 11, 20)) for i in range(recent)]
                + [(f'b{i}', 'A2', '유상증자', date(2026, 5, 10)) for i in range(before)]
                + [('x', 'A3', '감자', date(2026, 11, 20))])
    result = sr.compute(data(events=events(3, 18)))  # 월평균 1.5건의 2배
    assert found(result, 'event_surge') == [(CHIP, None, {'event_type': '유상증자', 'recent': 3, 'monthly_average': 1.5})]
    assert result['sectors'][CHIP]['events']['감자'] == {'recent': 1, 'monthly_average': 0.0}
    assert found(sr.compute(data(events=events(3, 19))), 'event_surge') == []
    assert found(sr.compute(data(events=events(2, 0))), 'event_surge') == []


def test_event_period_ends_at_filing_date():
    events = [('new', 'A1', '유상증자', date(2026, 12, 3)), ('month', 'A1', '유상증자', date(2026, 11, 5)),
              ('before', 'A1', '유상증자', date(2026, 11, 4))]
    source = data(events=events)
    assert sr.compute({**source, 'filing_date': date(2026, 12, 4)})['sectors'][CHIP]['events'] == {
        '유상증자': {'recent': 2, 'monthly_average': 0.08}}


def test_load_reads_events_and_opinions_until_filing_date():
    calls = []

    class Result:
        description = []
        fetchone = staticmethod(lambda: (BASE,))
        fetchall = staticmethod(list)

    class Conn:
        def execute(self, sql, params):
            calls.append((sql, params))
            return Result()

    filed = date(2026, 12, 4)
    assert sr.load(Conn(), BASE, filed)['filing_date'] == filed
    listing = next(params for sql, params in calls if sr.TITLES in params)
    assert listing == (filed, 36, filed, sr.TITLES)
    calls = [(sql, params) for sql, params in calls if sr.TITLES not in params]
    used = {table: set(params) for table in ('FROM events', 'FROM raw_analyst_opinions', 'FROM raw_disclosures') for sql, params in calls if table in sql}
    assert used == {'FROM events': {filed, f'{filed:%Y%m%d}'},
                   'FROM raw_analyst_opinions': {filed}, 'FROM raw_disclosures': {BASE}}
    assert sr.load(Conn(), BASE)['filing_date'] == BASE


def test_financial_burden_top_quarter_with_funding():
    financials = [row for sector in 'ABC' for n, debt in enumerate((50, 80, 100, 300), 1)
                  for row in statements(f'{sector}{n}', debt, 100)]
    financials += statements('C5', 400, -10)  # 자본잠식
    funding = [(f'e{c}', c, '전환사채', date(2026, 8, 1)) for c in ('A3', 'A4', 'B4', 'C5')] + [('old', 'C4', '전환사채', date(2026, 5, 1))]
    result = sr.compute(data(financials=financials, events=funding))
    burden = {code: values for _, code, values in found(result, 'financial_burden')}
    assert set(burden) == {'A4', 'C5'}  # A3은 상위 25% 아님, B4는 금융, C4는 6개월 이전
    assert burden['A4']['debt_ratio'] == 300 and not burden['A4']['capital_impaired']
    assert burden['C5']['debt_ratio'] is None and burden['C5']['capital_impaired']
    leader = next(x for x in result['sectors'][CHIP]['leaders'] if x['stock_code'] == 'A4')
    assert (leader['revenue_growth'], leader['op_margin'], leader['debt_ratio']) == (25.0, 10.0, 300.0)
    json.dumps(result, allow_nan=False)


def test_audit_risk():
    audits = [('A1', '의견거절', None, 'n1'), ('A2', '적정', '계속 기업 관련 중요한 불확실성', 'n2'), ('A3', '적정', '해당사항 없음', 'n3')]
    assert [(c, v['opinions'], v['going_concern']) for _, c, v in found(sr.compute(data(audits=audits)), 'audit_risk')] == [
        ('A1', ['의견거절'], False), ('A2', [], True)]


def test_listing_risk_with_trading_state():
    title = '기타시장안내 (상장적격성 실질심사 사유 발생) '
    filings = [(f'2026110200000{n}', date(2026, 11, 2), code, title, None) for n, code in enumerate(('A1', 'A2', 'Z9'), 1)]
    filings.append(('20261103000001', date(2026, 11, 3), 'A1', '회생절차개시결정', None))
    source = data(volume={'A1': 0}, listing_filings=filings)
    result = sr.compute(source)
    reasons = [{'kind': '상장폐지', 'stage': '상장폐지 사유 발생', 'date': '2026-11-02', 'rcept_no': '20261102000001'},
               {'kind': '회생절차', 'stage': '회생절차 개시 결정', 'date': '2026-11-03', 'rcept_no': '20261103000001'}]
    assert found(result, 'listing_risk')[0] == (CHIP, 'A1', {'reasons': reasons, 'not_traded': True})
    assert [(c, v['not_traded']) for _, c, v in found(result, 'listing_risk')] == [('A1', True), ('A2', False)]
    evidence = next(f for f in result['sectors'][CHIP]['findings'] if f['rule'] == 'listing_risk')['evidence']
    assert evidence == [{'type': 'disclosure', 'rcept_no': '20261102000001', 'title': title.strip()},
                        {'type': 'disclosure', 'rcept_no': '20261103000001', 'title': '회생절차개시결정'}]
    json.dumps(result, allow_nan=False)
    prices = source['prices']  # 기준일의 시세가 없으면 상장폐지가 끝난 회사
    source['prices'] = prices[(prices['stock_code'] != 'A2') | (prices['trade_date'] != BASE)]
    assert [c for _, c, _ in found(sr.compute(source), 'listing_risk')] == ['A1']


def test_listing_risk_older_filing_needs_long_halt():
    '''기준일 하루만 거래가 없던 회사(A1)는 오래된 공시를 쓰지 않음'''
    filings = [(f'2025030300000{n}', date(2025, 3, 3), code, '기타시장안내 (개선기간 부여 결정)', None) for n, code in enumerate(('A1', 'A2'), 1)]
    source = data(volume={'A1': 0, 'A2': 0}, listing_filings=filings)
    prices = source['prices']
    prices.loc[(prices['stock_code'] == 'A1') & (prices['trade_date'] == DAYS[-2]), 'volume'] = 10
    assert [(c, v['reasons'][0]['date']) for _, c, v in found(sr.compute(source), 'listing_risk')] == [('A2', '2025-03-03')]


def test_audit_unknown_counts_companies_without_confirmed_opinion():
    audits = [('A1', '의견거절', None, 'n1'), ('A2', '확인 불가', None, 'n2'), ('A3', '확인 불가', None, 'n3'), ('A3', '적정', None, 'n3')]
    sectors = sr.compute(data(audits=audits))['sectors']
    assert (sectors[CHIP]['audit_unknown'], sectors[BANK]['audit_unknown']) == (2, 4)
    assert sectors[CHIP]['audit_unknown_companies'] == [
        {'stock_code': 'A2', 'stock_name': 'A2회사'},
        {'stock_code': 'A4', 'stock_name': 'A4회사'},
    ]


def test_opinion_gap_uses_latest_opinion():
    day = date(2026, 11, 20)
    opinions = [('증권', '1', day, 'stock', 'A1', None, '바이'), ('증권', '2', day, 'stock', 'A2', None, '바이'),
                ('증권', '3', day, 'stock', 'B1', None, '셀'), ('증권', '4', day, 'stock', 'B2', None, '바이'),
                ('증권', '5', date(2026, 11, 25), 'stock', 'B2', None, '홀드'), ('증권', '6', day, 'sector', None, '반도체', '비중확대')]
    month = {'A1': -6, 'A2': -4, 'A3': -20, 'A4': -20, 'B1': 6, 'B2': -8}
    result = found(sr.compute(data(month=month, opinions=opinions)), 'opinion_gap')
    assert [(s, c, v['opinion']) for s, c, v in result] == [
        (BANK, 'B1', '셀'), (CHIP, 'A1', '바이'), (CHIP, None, '비중확대')]


def test_earnings_turn():
    financials = statements('A1', 1, 1, (5, -5)) + statements('A2', 1, 1, (-5, 5)) + statements('A3', 1, 1, (5, 4))
    assert [(c, v['turn']) for _, c, v in found(sr.compute(data(financials=financials)), 'earnings_turn')] == [
        ('A1', '흑자 전환'), ('A2', '적자 전환')]


def quarters(rows, code='11014', last=None):
    '''statements()의 행을 분기·반기보고서로 바꿈. last: 최근 3개월의 (올해, 전년) 금액. 없으면 누적과 같음'''
    out = pd.DataFrame(rows, columns=COLUMNS['financials']).assign(reprt_code=code)
    return out.assign(last_amount=out['amount'] if last is None else last[0], last_previous=out['previous'] if last is None else last[1])


def test_financial_rules_use_latest_quarter_filed_by_most_companies():
    annual = [row for code in STOCKS for row in statements(code, 300 if code == 'A1' else 50, 100, (5, -5))]
    third = [row for code in STOCKS if code != 'C5' for row in statements(code, 400 if code == 'A2' else 50, 100, (-7, 3) if code == 'A2' else (9, 8))]
    source = data(financials=annual, events=[(f'e{c}', c, '유상증자', date(2026, 11, 2)) for c in ('A1', 'A2')])
    result = sr.compute({**source, 'quarters': quarters(third)})  # 13개 중 12개 제출

    [(_, code, turn)] = found(result, 'earnings_turn')  # 자료가 없는 C5는 사업보고서로 대신 판단하지 않음
    assert code == 'A2' and turn == {
        'fiscal_year': 2026, 'period': '2026년 1~3분기', 'previous_period': '2025년 1~3분기', 'report_name': '2026년 3분기보고서',
        'operating_income': -7, 'previous_operating_income': 3, 'turn': '적자 전환', 'reclassified': False}
    [(_, code, burden)] = found(result, 'financial_burden')
    assert (code, burden['debt_ratio'], burden['balance_date'], burden['debt_inputs']['equity']['amount']) == ('A2', 400, '2026년 9월 말', '100.0')
    chip = result['sectors'][CHIP]  # 대표 기업은 사업보고서 유지
    assert chip['fiscal_year'] == 2025 and next(x for x in chip['leaders'] if x['stock_code'] == 'A1')['debt_ratio'] == 300


def test_reclassified_turn_is_kept_and_marked():
    # (누적, 최근 3개월, 앞 보고서 누적)마다 (올해, 전년)
    cases = {'A1': ((15, -11), (-24, -36), (-53, 25)),      # 앞 보고서에 더하면 올해가 적자
             'A2': ((-12, 17), (-6, 9), (-6, -30)),          # 전년 값의 부호가 달라짐
             'A3': ((15, -11), (20, -5), (-5, -6)),          # 더한 값이 누적과 같음
             'A4': ((15, -11), (20, -5), (-30, -6))}         # 앞 보고서만 별도 재무제표
    third = pd.concat([quarters(statements(c, 1, 1, total), last=last) for c, (total, last, _) in cases.items()]
                      + [quarters([row for c in STOCKS if c not in cases for row in statements(c, 1, 1, (9, 8))])])
    half = pd.concat([quarters(statements(c, 1, 1, before), '11012') for c, (_, _, before) in cases.items()])
    half.loc[half['stock_code'] == 'A4', 'fs_div'] = 'OFS'
    result = found(sr.compute({**data(), 'quarters': pd.concat([third, half])}), 'earnings_turn')
    assert {c: (v['turn'], v['reclassified']) for _, c, v in result} == {
        'A1': ('흑자 전환', True), 'A2': ('적자 전환', True), 'A3': ('흑자 전환', False), 'A4': ('흑자 전환', False)}
    alone = found(sr.compute({**data(), 'quarters': third}), 'earnings_turn')  # 앞 보고서가 없음
    assert len(alone) == 4 and not any(v['reclassified'] for _, _, v in alone)
    assert sr.reclassified_stocks(half, '11013') == sr.reclassified_stocks(half, None) == set()


def test_annual_report_is_used_until_most_companies_file_quarter():
    rows = [row for code in list(STOCKS)[:11] for row in statements(code, 1, 1)]  # 13개 중 11개
    assert sr.recent_report(quarters(rows), list(STOCKS)) is None
    assert sr.recent_report(pd.DataFrame(), list(STOCKS)) is None
    every = [row for code in STOCKS for row in statements(code, 1, 1)]
    assert sr.recent_report(pd.concat([quarters(rows), quarters(every, '11012'), quarters(every, '11013')]), list(STOCKS)) == '11012'
    assert sr.recent_report(quarters(every).assign(amount=None), list(STOCKS)) is None  # 누적 금액을 적재하지 않은 DB
    result = sr.compute({**data(financials=statements('A1', 1, 1, (5, -5))), 'quarters': quarters(rows)})
    [(_, _, turn)] = found(result, 'earnings_turn')
    assert (turn['period'], turn['previous_period'], turn['report_name']) == ('2025년', '2024년', '2025년 사업보고서')


@pytest.mark.parametrize('close, shares, by_price, adjusted', [
    ((1000, 200), (100, 500), -80, 0),     # 5:1 분할: 시가총액 기준
    ((1000, 910), (100, 110), -9, -9),     # 새 주식 상장일의 실제 하락: 종가 기준
    ((1000, 500), (100, 100), -50, -50),   # 주식 수가 그대로인 권리락: 보정하지 않음
])
def test_daily_returns_adjusts_splits_only(close, shares, by_price, adjusted):
    prices = pd.DataFrame({'stock_code': 'A', 'trade_date': DAYS[:2], 'close': close, 'listed_shares': shares}).astype(
        {'close': float, 'listed_shares': float})
    assert [r['A'].iloc[-1] for r in sr.daily_returns(prices)] == pytest.approx([by_price, adjusted])


def test_period_return_weighted_and_excludes_over_limit():
    result = sr.compute(data(month={'A1': 10, 'A2': -50}))
    chip = result['sectors'][CHIP]
    assert (chip['return_1m'], chip['median_1m']) == (3.33, 0.0)  # A2 제외, A1·A3·A4의 시가총액이 같음
    assert chip['excess_1m'] == pytest.approx(3.33 - 10 / 12, abs=0.01)


def test_fiscal_year_changes_in_april():
    assert (sr.fiscal_year(date(2027, 3, 31)), sr.fiscal_year(date(2027, 4, 1))) == (2025, 2026)


def test_shared_values_match_backend():
    '''pipeline 이미지에 backend가 없어 따로 둔 값이 backend와 같은지 확인'''
    def constants(name):
        tree = ast.parse((ROOT / 'backend' / 'app' / name).read_text(encoding='utf-8'))
        return {n.targets[0].id: n.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
    assert ast.literal_eval(constants('interest.py')['ANALYST_SECTOR_MAP']) == sr.ANALYST_SECTOR_MAP
    peers = constants('peers.py')
    for key, name in {'liabilities': 'LIABILITIES', 'equity': 'EQUITY', 'revenue': 'REVENUE', 'operating': 'OPERATING_INCOME'}.items():
        assert ast.literal_eval(peers[name]) == sr.ACCOUNTS[key]


def test_reference_price_changes_period_ranking_without_changing_daily_rules():
    source = data(last={'A1': -72.68, 'B1': 4})
    before = sr.compute(source)
    prices = source['prices']
    sample = (prices['stock_code'] == 'A1') & (prices['trade_date'] == BASE)
    prices.loc[sample, 'reference_price'] = 250.7
    prices.loc[sample, 'source_change_pct'] = 8.97

    after = sr.compute(source)

    assert before['sectors'][CHIP]['return_1m'] < before['sectors'][BANK]['return_1m']
    for period in ('1m', '3m', '6m'):
        assert after['sectors'][CHIP][f'return_{period}'] == pytest.approx(2.24, abs=0.01)
        assert after['sectors'][BANK][f'return_{period}'] == 1
    assert before['market']['median_1d'] == after['market']['median_1d']
    assert found(before, 'stock_move') == found(after, 'stock_move')
    assert before['sectors'][ETC]['return_1m'] == after['sectors'][ETC]['return_1m']

    prices.loc[sample, 'source_change_pct'] = float('nan')
    assert sr.compute(source)['sectors'][CHIP]['return_1m'] == before['sectors'][CHIP]['return_1m']
