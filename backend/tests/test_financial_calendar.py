'''금융 캘린더 API (CAL-01)와 종목 리포트의 예정된 일정 (RPT-06)'''

from datetime import date

import pytest
from sqlalchemy import text

from app import stock_reports
from app.models import CalendarEvent, RawPrice, StockSector
from tests.test_accounts import web  # noqa: F401 (web은 픽스처)

SINCE, BASE, TODAY = date(2026, 12, 23), date(2026, 12, 28), date(2026, 12, 30)


def event(day, kind, title, code=None, rcept_no=None, since=SINCE):
    return CalendarEvent(event_date=day, kind=kind, title=title, stock_code=code, rcept_no=rcept_no, run_up_from=since)


def test_month_without_login(web, db_session):  # noqa: F811
    with db_session.begin() as db:
        db.add_all([event(date(2027, 2, 1), 'cpi_kr', '다음 달'), event(date(2026, 12, 31), 'holiday_kr', '지난달'),
                    event(date(2027, 1, 14), 'earnings', '가나전자 실적발표', '005930', '20261229000001'),
                    event(date(2027, 1, 14), 'rate_kr', '한국 기준금리 결정')])
    response = web.get('/api/calendar?month=2027-01')
    assert response.status_code == 200
    assert response.json() == [
        {'event_date': '2027-01-14', 'kind': 'rate_kr', 'title': '한국 기준금리 결정', 'stock_code': None, 'rcept_no': None},
        {'event_date': '2027-01-14', 'kind': 'earnings', 'title': '가나전자 실적발표', 'stock_code': '005930', 'rcept_no': '20261229000001'}]


@pytest.mark.parametrize('query', ['', '?month=2027-13', '?month=2027-1', '?month=0000-01'])
def test_invalid_month(web, query):  # noqa: F811
    assert web.get(f'/api/calendar{query}').status_code == 422


def open_report(client, db_session, monkeypatch, references):
    monkeypatch.setattr(stock_reports, 'try_lock', lambda *args: True)
    monkeypatch.setattr(stock_reports, 'today_kst', lambda: TODAY)
    with db_session.begin() as db:
        db.execute(text('CREATE TABLE raw_indicators (indicator_code TEXT, obs_date DATE, value NUMERIC)'))
        db.execute(text('CREATE TABLE raw_disclosures (rcept_no text, stock_code text, rcept_dt date, report_nm text)'))
        for code, day, value in (('KS11', SINCE, 4000), ('KS11', BASE, 4100), ('KQ11', SINCE, 1), ('KQ11', BASE, 2)):
            db.execute(text('INSERT INTO raw_indicators VALUES (:c, :d, :v)'), {'c': code, 'd': day.isoformat(), 'v': value})
        db.add(StockSector(stock_code='005930', base_date=BASE, stock_name='가나전자', market='KOSPI', sector_name='반도체', market_cap=1))
        for day, close, reference in zip((SINCE, date(2026, 12, 24), BASE), (100, 110, 121), references):
            db.add(RawPrice(stock_code='005930', trade_date=day, close=close, source='krx', reference_price=reference,
                            source_change_pct=reference and 10))
        db.add_all([
            event(date(2027, 1, 7), 'earnings', '가나전자 실적발표', '005930', '20261229000001'),
            event(date(2027, 1, 7), 'earnings', '다른 회사 실적발표', '000660', '20261229000002'),
            event(date(2027, 1, 7), 'ex_dividend', '리포트 날짜에 접수된 공시', '005930', '20261230000001'),
            event(date(2026, 12, 29), 'cpi_kr', '지난 일정'),
            event(date(2027, 1, 13), 'cpi_us', '아직 10거래일보다 많이 남은 일정', since=BASE)])
    report_id = client.post('/api/reports/stocks/005930').json()['report_id']
    return report_id, client.get(f'/api/reports/{report_id}').json()['body']['calendar']


def test_stock_report_uses_only_near_events_known_at_report_date(client, db_session, monkeypatch):
    from app.chat.report import report_chunks
    from app.report_detail import load_report

    report_id, calendar = open_report(client, db_session, monkeypatch, (100, 100, 110))
    assert calendar == [{'date': '2027-01-07', 'kind': 'earnings', 'title': '가나전자 실적발표', 'stock_code': '005930',
                         'rcept_no': '20261229000001', 'since': '2026-12-23',
                         'moves': [{'name': '가나전자', 'change': 21.0, 'unit': '%'}, {'name': 'KOSPI', 'change': 2.5, 'unit': '%'}]}]
    with db_session() as db:
        content = report_chunks(*load_report(db, report_id, 1))[0].content
    assert '예정된 일정 1월 7일 가나전자 실적발표: 12월 23일부터 시세 기준일까지 가나전자 +21.00%, KOSPI +2.50%' in content


def test_stock_change_is_empty_without_reference_price(client, db_session, monkeypatch):
    _, [earnings] = open_report(client, db_session, monkeypatch, (100, None, 110))
    assert [m['change'] for m in earnings['moves']] == [None, 2.5]
