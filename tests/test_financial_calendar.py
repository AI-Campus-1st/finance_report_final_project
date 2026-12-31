'''금융 캘린더: 공시에서 날짜 읽기, 배당락일과 만기일, 일정 전 움직임 (DB·네트워크 없음)'''
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

PIPELINE = Path(__file__).resolve().parents[1] / 'pipeline'
sys.path[:0] = [str(PIPELINE / name) for name in ('collect', 'process', 'llm')]
import financial_calendar as fc  # noqa: E402
import report_common  # noqa: E402

OFFICIAL = fc.load_official()
CLOSED = {day for day, kind, _ in OFFICIAL if kind == 'holiday_kr'}
PAST = [d.date() for d in pd.bdate_range('2026-10-12', '2026-12-28') if f'{d:%m-%d}' != '12-25']
DAYS = fc.trading_days(PAST, CLOSED, date(2027, 12, 31))

KOSPI_IR = '''기업설명회(IR) 개최(안내공시)
1. 일시 및 장소 | 일시 | 2027-01-28 | 09:00
3. 개최목적 | {}
8. IR 자료 | 게재일시 | 2027-01-27'''
KOSDAQ_IR = '''기업설명회(IR) 개최
1. 일시 | 행사일 | 시간(현지시간)
시작일 | 종료일 | 시작시간 | 종료시간
2027-02-04 | 2027-02-05 | 10:00 | 11:00
4. 실시목적 | {}'''


@pytest.mark.parametrize('title, body, expected', [
    ('결산실적공시예고(안내공시)', '3. 결산실적 공시예정일 | 2027-02-11', ('earnings', '2027-02-11')),
    ('기업설명회(IR)개최(안내공시)', KOSPI_IR.format('2026년 4분기 경영실적 발표'), ('earnings', '2027-01-28')),
    ('기업설명회(IR)개최', KOSDAQ_IR.format('2026년 결산 실적발표'), ('earnings', '2027-02-04')),
    ('기업설명회(IR)개최', KOSDAQ_IR.format('국내 NDR 참가'), None),
    ('현금ㆍ현물배당결정', '6. 배당기준일 | 2026-12-31\n7. 배당금지급 예정일자 | -', ('record', '2026-12-31')),
    ('현금ㆍ현물배당을위한주주명부폐쇄(기준일)결정', '종료일 | -\n기준일 | 2026-12-31', ('record', '2026-12-31')),
    ('현금ㆍ현물배당결정', '6. 배당기준일 | -', None),
    # 정정 공시는 정정 전후 표가 아니라 뒤에 붙은 서식의 값 사용
    ('[기재정정]결산실적공시예고', '3. 결산실적 공시예정일 | 2027-02-11 | 2027-02-12\n3. 결산실적 공시예정일 | 2027-02-12',
     ('earnings', '2027-02-12')),
])
def test_dates_are_read_from_disclosures(title, body, expected):
    assert fc.parse_filing(title, body) == expected


def filing(no, kind, day, title='현금ㆍ현물배당결정', corrects=None):
    return {'rcept_no': no, 'stock_code': 'A', 'name': '가나전자', 'title': title, 'kind': kind, 'date': day, 'corrects': corrects}


@pytest.mark.parametrize('record, expected', [
    ('2026-12-04', date(2026, 12, 3)),    # 휴온스글로벌, 휴메딕스의 배당락 공시와 같은 날짜
    ('2026-12-31', date(2026, 12, 29)),   # 연말 휴장일. 성우테크론 등의 배당락 공시와 같은 날짜
    ('2027-02-07', date(2027, 2, 4)),     # 일요일
])
def test_ex_dividend_day_is_one_trading_day_before_record_day(record, expected):
    assert list(fc.company_events([filing('20261201000001', 'record', record)], DAYS)) == [('ex_dividend', 'A', expected)]


def test_correction_replaces_the_original_date():
    first = filing('20270104000001', 'earnings', '2027-02-11', '결산실적공시예고')
    fixed = filing('20270105000001', 'earnings', '2027-02-12', '결산실적공시예고', corrects='20270104')
    assert list(fc.company_events([fixed, first], DAYS)) == [('earnings', 'A', date(2027, 2, 12))]


@pytest.mark.parametrize('day, shown', [('2026-11-16', True), ('2026-11-17', False), ('2027-01-28', True), ('2027-06-02', False)])
def test_investor_meetings_after_report_deadline_are_not_earnings(day, shown):
    # 2026년 3분기 보고서의 기한 11월 14일은 토요일이라 16일까지
    assert bool(fc.company_events([filing('20261101000001', 'earnings', day, '기업설명회(IR)개최')], DAYS)) is shown


def test_expiry_moves_before_holiday():
    expiry = dict(fc.expiry_days(DAYS))
    assert date(2027, 5, 13) in CLOSED
    assert expiry[date(2027, 5, 12)] == '옵션 만기' and expiry[date(2027, 3, 11)] == '선물·옵션 동시 만기'
    assert len([day for day in expiry if day.year == 2027]) == 12


def test_official_dates_are_weekdays_and_run_up_starts_ten_trading_days_before():
    assert all(day.weekday() < 5 for day, _, _ in OFFICIAL)
    assert len({(day, kind) for day, kind, _ in OFFICIAL}) == len(OFFICIAL)
    rows = {(day, kind): start for day, kind, _, _, _, start in fc.build_events(OFFICIAL, [], PAST)}
    assert rows[date(2027, 1, 14), 'rate_kr'] == date(2026, 12, 29)   # 12월 31일과 1월 1일 휴장
    assert rows[date(2027, 1, 1), 'holiday_kr'] == date(2026, 12, 16)


def test_upcoming_moves_use_only_prices_until_base_date():
    base, since = date(2026, 12, 28), date(2026, 12, 23)
    days = [date(2026, 12, 22), since, date(2026, 12, 24), base]
    closes = {'A': [90, 100, 110, 121], 'B': [100, 100, 100, 90]}
    prices = pd.DataFrame([{'stock_code': code, 'trade_date': day, 'close': float(close), 'volume': 1, 'market_cap': cap,
                            'listed_shares': 1.0, 'reference_price': None, 'source_change_pct': None}
                           for code, cap in (('A', 300.0), ('B', 100.0)) for day, close in zip(days, closes[code])])
    data = {'base_date': base, 'prices': prices, 'sectors': pd.DataFrame({
        'stock_code': ['A', 'B'], 'stock_name': ['가나전자', '다라화학'], 'market': ['KOSPI', 'KOSDAQ'], 'sector_name': ['반도체', '화학']})}
    events = [(date(2027, 1, 7), 'cpi_us', '미국 소비자물가지수 발표', None, None, since),
              (date(2027, 1, 7), 'earnings', '가나전자 실적발표', 'A', '20261229000001', since),
              (date(2027, 1, 7), 'earnings', '상장폐지 실적발표', 'Z', '20261229000002', since)]
    indicators = [('KS11', since, 4000.0), ('KS11', base, 4100.0), ('KQ11', base, 900.0), ('KTB3Y', since, 3.5), ('KTB3Y', base, 3.45)]

    class Conn:
        def execute(self, sql, params):
            if 'calendar_events' in sql:
                assert params == (date(2026, 12, 30), base, '20261230')
                return type('Rows', (), {'fetchall': lambda self: events})()
            return indicators

    found = fc.upcoming(Conn(), data, date(2026, 12, 30))
    rate, earnings = fc.report_events(found)
    assert [(m['name'], m['change']) for m in rate['moves']] == [('KOSPI', 2.5), ('KOSDAQ', None), ('국고채 3년 금리', -0.05)]
    assert [(m['name'], m['change']) for m in earnings['moves']] == [('가나전자', 21.0), ('KOSPI', 2.5)]
    assert report_common.calendar_line(rate) == ('예정된 일정 1월 7일 미국 소비자물가지수 발표: 12월 23일부터 시세 기준일까지 '
                                                 'KOSPI +2.50%, KOSDAQ 자료 없음, 국고채 3년 금리 -0.050%p')
    [sector] = fc.report_events(found, '화학')   # 다른 산업군 회사의 실적발표 제외
    assert sector['moves'][0] == {'name': '화학', 'change': -10.0, 'unit': '%'}
