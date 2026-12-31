'''회사의 매출액·순이익·부채총계와 분기 실적, 주가, 금융 일정, 공시 금액 순서를 표에서 찾는 답변 검증'''

import json
from datetime import date

import pytest
from sqlalchemy import text

from app.chat import company_financials, schedule
from app.chat.company_financials import asks_other_quarter, parse_financial_filter
from app.chat.events import parse_event_filter
from app.chat.price import parse_price_filter
from app.chat.schedule import parse_schedule_filter
from app.models import CalendarEvent, RawCorpCode, RawFinancial, RawPrice
from tests.test_chat import FakeRetriever, use  # noqa: F401
from tests.test_chat_lists import chat, financial, market  # noqa: F401
from tests.test_event_filter import filing, tables  # noqa: F401
from tests.test_finding_filter import BASE

EOK = 100_000_000
NAME, OTHER = '회사000001', '회사000003'
ROWS = {'매출액': ('IS', 1, 'ifrs-full_Revenue'), '영업이익': ('IS', 2, 'dart_OperatingIncomeLoss'), '당기순이익': ('IS', 3, 'ifrs-full_ProfitLoss'),
        '부채총계': ('BS', 1, 'ifrs-full_Liabilities'), '자본총계': ('BS', 2, 'ifrs-full_Equity')}


@pytest.fixture
def filed(db_session, market, monkeypatch):  # noqa: F811
    '''정기보고서 1건 저장. 금액은 억 원. 손익은 (당기, 전년, 누적, 전년 누적), 재무상태는 (기말, 전년 말)'''
    monkeypatch.setattr(company_financials, 'today_kst', lambda: date(2026, 12, 31))
    corps = set()

    def save(report='11014', year=2026, title='분기보고서 (2026.09)', code='000001', **amounts):
        receipt = f'{"20261113" if report == "11014" else "20260814" if report == "11012" else f"{year + 1}0320"}{code}'
        with db_session() as db:
            if code not in corps:
                corps.add(code)
                db.add(RawCorpCode(corp_code=f'00{code}', corp_name=f'회사{code}', stock_code=code))
            db.execute(text('INSERT INTO raw_disclosures (rcept_no, report_nm) VALUES (:r, :t)'), {'r': receipt, 't': title})
            for name, values in amounts.items():
                sheet, n, account = ROWS[name]
                now, before, total, total_before = (v and v * EOK for v in (*values, *[None] * (4 - len(values))))
                interim = sheet == 'IS' and report != '11011'
                db.add(RawFinancial(corp_code=f'00{code}', bsns_year=year, reprt_code=report, fs_div='CFS', sj_div=sheet, row_no=n, account_id=account,
                                    account_nm=name, thstrm_amount=now, frmtrm_amount=None if interim else before,
                                    frmtrm_q_amount=before if interim else None, thstrm_add_amount=total, frmtrm_add_amount=total_before,
                                    currency='KRW', rcept_no=receipt))
            db.commit()
        return receipt
    return save


def ask(client, use, question, *metrics, period=None, names=(NAME,)):  # noqa: F811
    route = financial(*metrics, names=names)
    route['financial_filter']['period'] = period
    data, llm = chat(client, use, question, route, FakeRetriever([], corp={}))
    return data, llm


# ---------- 사업보고서의 금액 ----------

def test_annual_results(client, use, filed):  # noqa: F811
    receipt = filed('11011', 2025, '사업보고서 (2025.12)', 매출액=(1200, 1000), 영업이익=(-30, 50), 당기순이익=(-50, -20))
    data, llm = ask(client, use, f'{NAME} 작년 실적은?', '매출액', '영업이익', '순이익')
    assert data['answer'].split('\n') == [
        f'{NAME}의 2025년 사업보고서(연결) 기준 값이에요.', '- 매출액: 1,200억 원 (전년 1,000억 원, 20.0% 증가)',
        '- 영업이익: 30억 원 적자 (전년 50억 원 흑자, 적자로 전환)', '- 순이익: 50억 원 적자 (전년 20억 원 적자, 적자 확대)']
    assert [s['url'][-14:] for s in data['sources']] == [receipt] and len(llm.calls) == 1


def test_debt_amount_and_ratio(client, use, filed):  # noqa: F811
    filed('11011', 2025, '사업보고서 (2025.12)', 부채총계=(300, 400), 자본총계=(200, 200))
    data, _ = ask(client, use, f'{NAME} 빚이 얼마야?', '부채총계', '부채비율')
    assert data['answer'].split('\n') == [f'{NAME}의 2025년 사업보고서(연결) 기준 값이에요.', '- 부채총계: 300억 원 (전년 말 400억 원, 25.0% 감소)',
                                          f'{NAME}의 부채비율은 2025년 사업보고서 기준 150.0%예요.']
    assert len(data['sources']) == 1


def test_missing_amount_is_not_guessed(client, use, filed):  # noqa: F811
    filed('11011', 2025, '사업보고서 (2025.12)', 영업이익=(10, 5))
    data, _ = ask(client, use, f'{NAME} 작년 실적은?', '매출액', '영업이익')
    assert '- 매출액: 보고서에서 확인할 수 없어요' in data['answer'] and '10억 원 흑자' in data['answer']
    data, _ = ask(client, use, f'{NAME} 작년 매출은?', '매출액')
    assert data['answer_type'] == 'no_evidence'


# ---------- 분기·반기 ----------

def test_quarter_uses_three_months_and_total(client, use, filed):  # noqa: F811
    receipt = filed(매출액=(300, 200, 900, 700), 영업이익=(30, 10, 60, -20), 부채총계=(500, 400), 자본총계=(1000, 800))
    filed('11012', title='반기보고서 (2026.06)', 매출액=(250, 240, 600, 500))
    data, _ = ask(client, use, f'{NAME} 3분기 실적은?', '매출액', '영업이익', '영업이익률', '부채비율', period='3분기')
    assert data['answer'].split('\n') == [
        f'{NAME}의 2026년 3분기(연결) 기준 값이에요.', '- 매출액: 300억 원 (전년 같은 기간 200억 원, 50.0% 증가)',
        '- 영업이익: 30억 원 흑자 (전년 같은 기간 10억 원 흑자, 200.0% 증가)', '- 영업이익률: 10.0% (전년 같은 기간 5.0%)',
        '- 부채비율: 50.0% (전년 말 50.0%)', '- 1~3분기 누적: 매출액 900억 원, 영업이익 60억 원 흑자']
    assert [s['url'][-14:] for s in data['sources']] == [receipt]
    for period, expected in (('최근 분기', '2026년 3분기'), ('2분기', '매출액: 250억 원 (전년 같은 기간 240억 원'), ('상반기', '매출액: 600억 원 (전년 같은 기간 500억 원')):
        assert expected in ask(client, use, f'{NAME} 매출은?', '매출액', period=period)[0]['answer']


def test_total_in_quarter_column_is_not_used(client, use, filed):  # noqa: F811
    '''3개월 금액 자리에 누적 금액을 적은 보고서'''
    filed(매출액=(900, 700, 900, 700))
    data, _ = ask(client, use, f'{NAME} 3분기 매출은?', '매출액', period='3분기')
    assert data['answer_type'] == 'no_evidence'


def test_other_fiscal_year_shows_period_end(client, use, filed):  # noqa: F811
    filed(title='분기보고서 (2026.03)', 매출액=(300, 200, 900, 700))
    data, _ = ask(client, use, f'{NAME} 3분기 매출은?', '매출액', period='3분기')
    assert '2026년 3분기(연결, 2026년 3월까지)' in data['answer']


def test_latest_period_falls_back_to_annual_report(client, use, filed):  # noqa: F811
    filed('11011', 2025, '사업보고서 (2025.12)', 매출액=(1200, 1000))
    assert '2025년 사업보고서' in ask(client, use, f'{NAME} 요즘 매출은?', '매출액', period='최근 분기')[0]['answer']
    assert ask(client, use, f'{NAME} 3분기 매출은?', '매출액', period='3분기')[0]['answer_type'] == 'no_evidence'


@pytest.mark.parametrize('question,year,period,other', [
    ('A사 3분기 실적은?', 2026, '3분기', False), ('A사 2026년 3분기 실적은?', 2026, '3분기', False), ('A사 26년 3분기 매출', 2026, '3분기', False),
    ('A사 올해 매출은?', 2026, '3분기', False), ('A사 3분기 매출이 작년 3분기보다 늘었어?', 2026, '3분기', False),
    ('A사 3분기 매출이 전년 동기 대비 늘었어?', 2026, '3분기', False), ('A사 상반기 매출은?', 2026, '상반기', False),
    ('A사 작년 3분기 실적은?', 2026, '3분기', True), ('A사 2025년 3분기 실적은?', 2026, '3분기', True), ('A사 1분기보다 3분기가 좋아?', 2026, '3분기', True),
    ('A사 4분기 실적은?', 2026, '3분기', True), ('A사 하반기 실적은?', 2026, '3분기', True), ('A사 상반기 실적은?', 2026, '3분기', True)])
def test_other_quarters(question, year, period, other, monkeypatch):
    monkeypatch.setattr(company_financials, 'today_kst', lambda: date(2026, 12, 31))
    assert asks_other_quarter(question, year, period) is other


def test_last_year_after_new_year(monkeypatch):
    monkeypatch.setattr(company_financials, 'today_kst', lambda: date(2027, 1, 4))
    assert not asks_other_quarter('A사 작년 3분기 실적은?', 2026, '3분기') and asks_other_quarter('A사 올해 매출은?', 2026, '3분기')


def test_quarter_comparison(client, use, filed):  # noqa: F811
    filed(매출액=(300, 200), 당기순이익=(-10, 5), 부채총계=(500, 400))
    filed(code='000003', 매출액=(100, 200), 당기순이익=(-30, 5), 부채총계=(700, 400))
    data, _ = ask(client, use, f'{NAME}와 {OTHER} 3분기 비교', '매출액', '순이익', '부채총계', period='3분기', names=(NAME, OTHER))
    lines = data['answer'].split('\n')
    assert lines[:4] == ['2026년 3분기(연결)의 매출액을 비교했어요.', f'- {NAME}: 300억 원', f'- {OTHER}: 100억 원', f'{NAME} 쪽이 200억 원 더 많아요.']
    assert lines[7] == f'{OTHER} 쪽의 적자가 20억 원 더 커요.' and lines[8] == '2026년 3분기(연결)의 부채총계를 비교했어요.'
    assert lines[11] == f'{OTHER} 쪽이 200억 원 더 많아요.' and len(data['sources']) == 2


@pytest.mark.parametrize('period', ['4분기', '하반기', 3, ['3분기']])
def test_unknown_period_is_ignored(period):
    assert parse_financial_filter({**financial('매출액')['financial_filter'], 'period': period}) is None


# ---------- 주가 ----------

@pytest.fixture
def prices(db_session, market):  # noqa: F811
    '''회사000001의 22거래일 시세. 마지막 날은 기준가격 대비 +1.5%'''
    with db_session() as db:
        for n in range(22):
            day = date.fromordinal(BASE.toordinal() - n)
            db.add(RawPrice(stock_code='000001', trade_date=day, source='krx', close=10_150 if n == 0 else 10_000, volume=10,
                            reference_price=10_000, source_change_pct=1.5 if n == 0 else 0))
        db.commit()


def price(*names, day=None):
    return {'stock': names[0], 'price_filter': {'companies': [{'name': n, 'official': None, 'code': None} for n in names], 'date': day}}


def test_price_uses_daily_close(client, use, prices):  # noqa: F811
    data, llm = chat(client, use, f'{NAME} 주가 얼마야?', price(NAME), FakeRetriever([], corp={}))
    assert data['answer'].split('\n')[1] == f'- {NAME}: {BASE} 종가 10,150원, 전 거래일보다 +1.50%, 최근 20거래일 +1.50%'
    assert '현재가는 종목 리포트' in data['answer'] and len(llm.calls) == 1
    assert data['links'] == [{'label': f'{NAME} 종목 리포트', 'path': '/reports/stocks/000001'}]


def test_price_on_asked_day(client, use, prices):  # noqa: F811
    day = date.fromordinal(BASE.toordinal() - 3).isoformat()
    data, _ = chat(client, use, f'{NAME} 그날 종가는?', price(NAME, day=day), FakeRetriever([], corp={}))
    assert f'{day} 종가 10,000원' in data['answer'] and '현재가' not in data['answer']


@pytest.mark.parametrize('names,day', [((NAME, '테슬라'), None), ((OTHER,), None), ((NAME,), '2027-01-04')])
def test_price_without_data_is_not_answered(client, use, prices, names, day):  # noqa: F811
    data, _ = chat(client, use, '주가 얼마야?', price(*names, day=day), FakeRetriever([], corp={}))
    assert data['answer_type'] == 'no_evidence'


def test_price_and_results_together(client, use, prices, filed):  # noqa: F811
    route = {**price(NAME), 'financial_filter': {**financial('매출액')['financial_filter'], 'period': '최근 분기'}}
    data, _ = chat(client, use, f'{NAME} 요즘 어때?', route, FakeRetriever([], corp={}))
    assert data['answer_type'] == 'no_evidence'  # 한쪽 자료가 없으면 일부만 답하지 않음
    filed(매출액=(300, 200))
    data, _ = chat(client, use, f'{NAME} 요즘 어때?', route, FakeRetriever([], corp={}))
    assert '10,150원' in data['answer'] and '매출액: 300억 원' in data['answer'] and len(data['sources']) == 1 and len(data['links']) == 1


def test_trading_question_does_not_quote_price(client, use, prices):  # noqa: F811
    data, _ = chat(client, use, f'{NAME} 지금 사도 돼?', {**price(NAME), 'advice': True}, FakeRetriever([], corp={}))
    assert data['answer_type'] == 'advice' and '10,150' not in data['answer']


@pytest.mark.parametrize('raw', [None, {}, {'companies': []}, {'companies': ['회사']}, {'companies': [{'name': '회사'}] * 6},
                                 {'companies': [{'name': '회사'}], 'date': '12월'}])
def test_invalid_price_filter_is_ignored(raw):
    assert parse_price_filter(raw) is None


# ---------- 금융 일정 ----------

@pytest.fixture
def events_ahead(db_session, market, monkeypatch):  # noqa: F811
    monkeypatch.setattr(schedule, 'today_kst', lambda: date(2026, 12, 31))
    with db_session() as db:
        for day, kind, title in (('2026-11-26', 'rate_kr', '한국 기준금리 결정'), ('2027-01-14', 'rate_kr', '한국 기준금리 결정'),
                                 ('2027-02-25', 'rate_kr', '한국 기준금리 결정'), ('2027-01-28', 'rate_us', '미국 기준금리 결정')):
            db.add(CalendarEvent(event_date=date.fromisoformat(day), kind=kind, title=title, run_up_from=date(2026, 12, 1)))
        db.commit()


@pytest.mark.parametrize('names,days', [(['한국 기준금리'], ['2027-01-14', '2027-02-25']), (['미국 기준금리', '한국 기준금리'], ['2027-01-14', '2027-01-28'])])
def test_next_schedule(client, use, events_ahead, names, days):  # noqa: F811
    data, llm = chat(client, use, '다음 금리 결정일은?', {'schedule_filter': names})
    assert [line[2:12] for line in data['answer'].split('\n')[1:]] == days and len(llm.calls) == 1
    assert data['links'] == [{'label': '금융 캘린더', 'path': '/calendar'}]


def test_schedule_without_rows_is_not_answered(client, use, events_ahead):  # noqa: F811
    assert chat(client, use, '일본 금리 결정일은?', {'schedule_filter': ['일본 기준금리', '한국 기준금리']})[0]['answer_type'] == 'no_evidence'


@pytest.mark.parametrize('raw', [None, [], '한국 기준금리', ['유럽 기준금리'], [None]])
def test_invalid_schedule_filter_is_ignored(raw):
    assert parse_schedule_filter(raw) == ()


# ---------- 공시 금액 순서 ----------

def test_events_in_amount_order(client, use, market, db_session):  # noqa: F811
    with db_session() as db:
        for code, key, amount in (('000002', 'face_amount', 5 * EOK), ('000004', 'face_amount', 90 * EOK), ('000006', 'round', 3)):
            filing(db, code, f'20261215{code}', '2026-12-15', details=json.dumps({key: amount}))
        filing(db, '000002', '20261216000002', '2026-12-16', details=json.dumps({'face_amount': EOK}))
        db.commit()
    bonds = {'sector': None, 'event_types': ['전환사채'], 'months': 1}
    chat(client, use, '최근 전환사채 공시를 낸 회사는?', {'event_filter': bonds})
    data, _ = chat(client, use, '그중 금액이 가장 큰 곳은?', {'event_filter': {**bonds, 'order': 'amount'}})
    assert data['answer'].split('\n')[1:] == ['회사별로 금액이 가장 큰 공시를 금액이 큰 순서로 3개 표시했어요.', '- 회사000004 · 전환사채 · 2026-12-15 · 90억 원',
                                              '- 회사000002 · 전환사채 · 2026-12-15 · 5억 원', '- 회사000006 · 전환사채 · 2026-12-15 · 금액 확인 불가']


def test_amount_order_continues_on_next_page(client, use, market, db_session):  # noqa: F811
    with db_session() as db:
        for n in range(1, 13):
            filing(db, f'{n:06d}', f'20261215{n:06d}', '2026-12-15', details=json.dumps({'face_amount': n * EOK}))
        db.commit()
    data, _ = chat(client, use, '전환사채 금액이 큰 순서로 보여 줘', {'event_filter': {'sector': None, 'event_types': ['전환사채'], 'months': 1, 'order': 'amount'}})
    assert '- 회사000012 · 전환사채 · 2026-12-15 · 12억 원' in data['answer'] and '회사000002' not in data['answer']
    data, _ = chat(client, use, '나머지 보여 줘')
    assert '이 중 금액이 큰 순서로 11~12번째 회사예요.' in data['answer'] and data['answer'].endswith('회사000001 · 전환사채 · 2026-12-15 · 1억 원')


def test_amount_order_only_for_events_with_amount():
    assert parse_event_filter({'event_types': ['감자'], 'order': 'amount'}) is None
    assert parse_event_filter({'event_types': None, 'order': 'amount'}).event_types == ('유상증자', '전환사채')
    assert not parse_event_filter({'event_types': ['감자'], 'order': None}).by_amount
