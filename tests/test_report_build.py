'''시장·산업군 리포트 내용 선정 테스트 (DB 조회 부분은 대체)'''
import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'pipeline' / name) for name in ('collect', 'process', 'llm')]
import report_common  # noqa: E402
import report_market  # noqa: E402
import report_sector  # noqa: E402
import sector_rules  # noqa: E402
from test_sector_rules import BANK, BASE, CHIP, data, statements  # noqa: E402

SOURCE = data(last={'A1': 3, 'A2': 3, 'A3': 3, 'A4': 3, 'B1': -12}, events=[('e1', 'A1', '유상증자', BASE)],
              financials=statements('A1', 300, 100, (5, -5)) + statements('A2', 50, 100), audits=[('A3', '의견거절', None, 'n1')])
RESULT = sector_rules.compute(SOURCE)
CALENDAR = [{'event': {'date': '2026-12-10', 'kind': 'rate_us', 'title': '미국 기준금리 결정', 'stock_code': None, 'rcept_no': None,
                       'since': '2026-11-26', 'moves': [{'name': 'KOSPI', 'change': 1.2, 'unit': '%'}]},
             'sectors': {CHIP: {'name': CHIP, 'change': -0.5, 'unit': '%'}}}]
STOCKS = {s.stock_code: {'stock_name': s.stock_name, 'sector_name': s.sector_name, 'market_cap': 1} for s in SOURCE['sectors'].itertuples()}


def replace_queries(monkeypatch):
    for module in (report_market, report_sector):
        monkeypatch.setattr(module, 'stock_table', lambda conn, base_date: STOCKS)
        monkeypatch.setattr(module, 'fill_titles', lambda conn, claims: None)
    monkeypatch.setattr(report_sector, 'analyst_opinions', lambda *args: [])
    monkeypatch.setattr(report_sector, 'new_events', lambda *args: [])
    monkeypatch.setattr(report_market, 'major_events', lambda *args: [])
    monkeypatch.setattr(report_market, 'new_opinions', lambda *args: [])
    monkeypatch.setattr(report_market, 'indicators', lambda conn, base_date, codes: {
        c: [(BASE, 102.0), (BASE.replace(day=1), 100.0)] for c in codes})
    monkeypatch.setattr(report_market, 'investor_flow', lambda *args: sample('market')['body']['market']['investors'])


def sample(kind):
    return json.loads((ROOT / 'tests' / 'fixtures' / f'report_{kind}.json').read_text(encoding='utf-8'))


def test_sector_draft_matches_sample_format(monkeypatch):
    replace_queries(monkeypatch)
    draft, expected = report_sector.build(None, {**RESULT, 'filing_date': BASE, 'calendar': CALENDAR}, CHIP), sample('sector')
    assert draft['body'].keys() == expected['body'].keys() | {'audit_unknown_companies'}
    assert [row['stock_code'] for row in draft['body']['audit_unknown_companies']] == ['A1', 'A2', 'A4']
    assert draft['body']['trend'].keys() >= expected['body']['trend'].keys()
    assert draft['body']['leaders'][0].keys() == expected['body']['leaders'][0].keys()
    assert [c['rule'] for c in draft['claims']] == ['sector_move', 'financial_burden', 'earnings_turn', 'audit_risk']
    assert all(c['evidence'] and c['values'].keys() >= {'rule_name', 'criteria', 'count', 'items'}
               for c in [*draft['claims'], *expected['claims'], *sample('market')['claims']])
    assert draft['body']['watch'][0].startswith('자금 조달 공시')
    assert draft['body']['calendar'][0].keys() == expected['body']['calendar'][0].keys()
    assert [m['name'] for m in draft['body']['calendar'][0]['moves']] == [CHIP, 'KOSPI']
    report_common.check(draft, report_common.default_written(draft))


def test_new_events_order_and_format():
    rows = [('A2', '감자', '20261203000001', '주요사항보고서(감자결정) ', date(2026, 12, 3)),
            ('A1', '유상증자', '20261203000002', '주요사항보고서(유상증자결정)', date(2026, 12, 3))]
    calls = []
    conn = SimpleNamespace(execute=lambda sql, params: calls.append(params) or SimpleNamespace(fetchall=lambda: list(rows)))
    stocks = {code: {**s, 'market_cap': 2 if code == 'A1' else 1} for code, s in STOCKS.items()}
    until = date(2026, 12, 3)
    events = report_sector.new_events(conn, BASE, until, CHIP, stocks)
    assert calls == [(['A1', 'A2', 'A3', 'A4'], BASE, until, until)]
    assert [e['stock_code'] for e in events] == ['A1', 'A2']
    assert events[1] | {'stock_name': ''} == {'stock_code': 'A2', 'stock_name': '', 'event_type': '감자', 'rcept_no': '20261203000001',
                                              'title': '주요사항보고서(감자결정)', 'event_date': '2026-12-03'}
    assert events[0].keys() == sample('sector')['body']['new_events'][0].keys()


def test_investor_flow_uses_base_date_and_complete_months():
    rows = [('KOSPI_NET_FOREIGN', BASE, -4228.0)]
    for month in range(4, 12):
        rows += [(code, date(2026, month, 28), float(month)) for code in report_market.INVESTORS_MONTHLY]
    rows.remove(('KOSPI_NET_FOREIGN_M', date(2026, 11, 28), 11.0))  # 한 투자자의 값이 없는 달은 제외
    conn = SimpleNamespace(execute=lambda sql, params: rows)
    flow = report_market.investor_flow(conn, '2026-12-02')
    assert flow['foreign_daily'] == [{'code': 'KOSPI_NET_FOREIGN', 'name': 'KOSPI', 'value': -4228.0, 'date': '2026-12-02'}]
    assert [m['month'] for m in flow['monthly']] == ['2026-05', '2026-06', '2026-07', '2026-08', '2026-09', '2026-10']
    assert flow['monthly'][0] == {'month': '2026-05', 'individual': 5.0, 'institution': 5.0, 'foreign': 5.0}
    assert report_market.investor_flow(SimpleNamespace(execute=lambda *args: []), '2026-12-02') == {'foreign_daily': [], 'monthly': []}
    expected = sample('market')['body']['market']['investors']
    assert flow['foreign_daily'][0].keys() == expected['foreign_daily'][0].keys()
    assert flow['monthly'][0].keys() == expected['monthly'][0].keys()


def test_investor_flow_is_not_used_in_sentences_or_chatbot_facts(monkeypatch):
    replace_queries(monkeypatch)
    draft = report_market.build(None, {**RESULT, 'filing_date': BASE, 'report_date': BASE, 'calendar': CALENDAR})
    before = report_common.report_facts(draft), report_common.default_written(draft)
    assert draft['body']['market'].pop('investors')['foreign_daily']
    assert (report_common.report_facts(draft), report_common.default_written(draft)) == before


def test_market_draft_matches_sample_format(monkeypatch):
    replace_queries(monkeypatch)
    draft, expected = report_market.build(None, {**RESULT, 'filing_date': BASE, 'report_date': BASE, 'calendar': CALENDAR}), sample('market')
    assert draft['body'].keys() == expected['body'].keys()
    assert draft['body']['market'].keys() == expected['body']['market'].keys()
    for part in ('indices', 'rates'):
        assert draft['body']['market'][part][0].keys() == expected['body']['market'][part][0].keys()
    assert draft['body']['sectors'][0].keys() == expected['body']['sectors'][0].keys()
    assert draft['body']['market']['indices'][0]['change'] == 2.0
    assert [m['name'] for m in draft['body']['calendar'][0]['moves']] == ['KOSPI']
    assert {c['rule'] for c in draft['claims']} == {'sector_move', 'stock_move'}
    assert {i['sector_name'] for c in draft['claims'] for i in c['values']['items']} == {CHIP, BANK}
    report_common.check(draft, report_common.default_written(draft))



def test_financial_burden_keeps_actual_source_inputs_in_saved_finding():
    source = data(financials=statements('A1', 300, 100, (5, -5)) + statements('A2', 50, 100),
                  events=[('20261202000001', 'A1', '유상증자', BASE),
                          ('20261202000002', 'A1', '전환사채', BASE),
                          ('20261202000003', 'A2', '유상증자', BASE)])
    source['financials']['currency'] = 'KRW'
    result = sector_rules.compute(source)
    [finding] = [f for f in result['sectors'][CHIP]['findings'] if f['rule'] == 'financial_burden']
    vals = finding['values']
    assert finding['stock_code'] == 'A1' and vals['debt_ratio'] == 300
    assert vals['debt_inputs']['equity']['amount'] == '100.0'
    assert vals['debt_inputs']['liabilities']['amount'] == '300.0'
    assert vals['debt_inputs']['equity']['currency'] == 'KRW'
    finance, rights, convertible = finding['evidence']
    assert finance['rcept_no'] == vals['debt_inputs']['liabilities']['rcept_no']
    assert {e['stock_code'] for e in finding['evidence']} == {'A1'}
    assert (rights['rcept_no'], convertible['rcept_no']) == ('20261202000001', '20261202000002')
