'''시장·산업군 리포트 내용 선정 테스트 (DB 조회 부분은 대체)'''
import json
import sys
from pathlib import Path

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
STOCKS = {s.stock_code: {'stock_name': s.stock_name, 'sector_name': s.sector_name, 'market_cap': 1} for s in SOURCE['sectors'].itertuples()}


def replace_queries(monkeypatch):
    for module in (report_market, report_sector):
        monkeypatch.setattr(module, 'stock_table', lambda conn, base_date: STOCKS)
        monkeypatch.setattr(module, 'fill_titles', lambda conn, claims: None)
    monkeypatch.setattr(report_sector, 'analyst_opinions', lambda *args: [])
    monkeypatch.setattr(report_market, 'major_events', lambda *args: [])
    monkeypatch.setattr(report_market, 'news_date', lambda *args: BASE)
    monkeypatch.setattr(report_market, 'new_opinions', lambda *args: [])
    monkeypatch.setattr(report_market, 'indicators', lambda conn, base_date, codes: {
        c: [(BASE, 102.0), (BASE.replace(day=1), 100.0)] for c in codes})


def sample(kind):
    return json.loads((ROOT / 'tests' / 'fixtures' / f'report_{kind}.json').read_text(encoding='utf-8'))


def test_sector_draft_matches_sample_format(monkeypatch):
    replace_queries(monkeypatch)
    draft, expected = report_sector.build(None, RESULT, CHIP), sample('sector')
    assert draft['body'].keys() == expected['body'].keys()
    assert draft['body']['trend'].keys() >= expected['body']['trend'].keys()
    assert draft['body']['leaders'][0].keys() == expected['body']['leaders'][0].keys()
    assert [c['rule'] for c in draft['claims']] == ['sector_move', 'financial_burden', 'earnings_turn', 'audit_risk']
    assert all(c['evidence'] and c['values'].keys() >= {'count', 'items'} for c in draft['claims'])
    assert draft['body']['watch'][0].startswith('자금 조달 공시')
    report_common.check(draft, report_common.default_written(draft))


def test_market_draft_matches_sample_format(monkeypatch):
    replace_queries(monkeypatch)
    draft, expected = report_market.build(None, RESULT), sample('market')
    assert draft['body'].keys() == expected['body'].keys()
    for part in ('indices', 'rates'):
        assert draft['body']['market'][part][0].keys() == expected['body']['market'][part][0].keys()
    assert draft['body']['sectors'][0].keys() == expected['body']['sectors'][0].keys()
    assert draft['body']['market']['indices'][0]['change'] == 2.0
    assert {c['rule'] for c in draft['claims']} == {'sector_move', 'stock_move'}
    assert {i['sector_name'] for c in draft['claims'] for i in c['values']['items']} == {CHIP, BANK}
    report_common.check(draft, report_common.default_written(draft))
