'''공시 조건 조회와 리포트 챗봇 연결 검증'''

from datetime import date

import pytest
from sqlalchemy import text

from app.chat.events import answer_events, parse_event_filter
from app.models import Report, StockSector
from tests.test_chat import FakeRetriever, chunk, use  # noqa: F401
from tests.test_report_chat import ReportLLM, ask_report, with_facts

BATTERY = '배터리 및 전기 장비'
BIO = '제약 및 바이오'
BASE = date(2026, 12, 29)
FILING = '2026-12-31'


@pytest.fixture
def tables(db_session):
    with db_session() as db:
        db.execute(text('CREATE TABLE raw_disclosures (rcept_no text PRIMARY KEY, report_nm text NOT NULL)'))
        db.execute(text('''CREATE TABLE events (
            rcept_no text PRIMARY KEY REFERENCES raw_disclosures(rcept_no), corp_code text NOT NULL,
            stock_code text, event_type text NOT NULL, event_date date NOT NULL, withdrawn_on date
        )'''))
        db.commit()


def sector_row(code, sector=BATTERY, day=BASE):
    return StockSector(base_date=day, stock_code=code, stock_name=f'회사{code}', market='KOSPI', sector_name=sector)


def filing(db, code, receipt, day, *, kind='전환사채', withdrawn=None, corp=None):
    db.execute(text('INSERT INTO raw_disclosures VALUES (:receipt, :title)'), {'receipt': receipt, 'title': f'{kind} 결정'})
    db.execute(text('INSERT INTO events VALUES (:receipt, :corp, :stock, :kind, :day, :withdrawn)'),
               {'receipt': receipt, 'corp': corp or code, 'stock': code, 'kind': kind, 'day': day, 'withdrawn': withdrawn})


@pytest.mark.parametrize('raw', [
    None,
    {},
    {'sector': ['산업군']},
    {'months': True},
    {'months': 0},
    {'months': 13},
    {'months': '1'},
    {'event_types': '감자'},
    {'event_types': ['공시']},
    {'event_types': []},
    {'months': 1, 'company': 'A'},
])
def test_invalid_filter(raw):
    assert parse_event_filter(raw) is None


def test_valid_types_accept_display_name_and_funding():
    filters = parse_event_filter({'sector': ' ', 'event_types': ['최대주주 변경', '자금 조달', '유상증자']})
    assert filters.sector is None and filters.months == 1
    assert filters.event_types == ('최대주주변경', '유상증자', '전환사채')


def test_counts_match_report_period_and_industry(db_session, tables):
    rid = with_facts(db_session, kind='sector')
    with db_session() as db:
        report = db.get(Report, rid)
        report.base_date = BASE
        report.body = {**report.body, 'filing_date': FILING, 'events': {'전환사채': {'recent': 2}}}
        db.add_all([sector_row('000001'), sector_row('000002', BIO),
                    sector_row('000001', BIO, date(2027, 1, 2))])
        filing(db, '000001', '20261130000001', '2026-11-30')
        filing(db, '000001', '20261201000001', '2026-12-01', withdrawn='2027-01-01')
        filing(db, '000001', '20261231000001', '2026-12-31')
        filing(db, '000001', '20261203000001', '2026-12-03', withdrawn=FILING)
        filing(db, '000002', '20261231000002', '2026-12-31')
        filing(db, '000009', '20261231000003', '2026-12-31')
        filing(db, '000001', '20270101000001', '2027-01-01')
        filing(db, '000001', '20261202000001', '2026-12-02', kind='감자')
        filters = parse_event_filter({'event_types': ['전환사채'], 'months': 1})
        result = answer_events(db, report, filters)
        expected = report.body['events']['전환사채']['recent']
        assert f'총 {expected}건, 1개 회사' in result.text
        assert '2026-12-01~2026-12-31' in result.text
        assert result.keys == ['20261231000001']
        assert result.sources[0]['url'].endswith('rcpNo=20261231000001')
        assert answer_events(db, report, parse_event_filter({'sector': '미등록'})) is None
        empty = answer_events(db, report, parse_event_filter({'event_types': ['회사분할']}))
        assert '0건' in empty.text and empty.sources == []
        report.body = {k: v for k, v in report.body.items() if k != 'filing_date'}
        legacy = answer_events(db, report, filters)
        assert '2026-11-30~2026-12-29' in legacy.text and '총 3건' in legacy.text


def test_limit_is_applied_after_full_counts(db_session, tables):
    rid = with_facts(db_session)
    with db_session() as db:
        report = db.get(Report, rid)
        for n in range(1, 13):
            code = f'{n:06d}'
            db.add(sector_row(code, BATTERY if n % 2 else BIO))
            filing(db, code, f'20261220{n:06d}', '2026-12-20')
        filing(db, '000012', '20261221000012', '2026-12-21')
        result = answer_events(db, report, parse_event_filter({'months': 1}))
        assert '총 13건, 12개 회사' in result.text
        assert len(result.sources) == 10
        assert result.keys[0] == '20261221000012' and '20261220000012' not in result.keys


def test_chat_answers_conditions_without_second_generation(client, use, db_session, tables):
    rid = with_facts(db_session, kind='sector', facts=())
    with db_session() as db:
        db.add(sector_row('000001'))
        filing(db, '000001', '20261229000001', '2026-12-29')
        db.commit()
    llm = ReportLLM({})
    llm.route = {**llm.route, 'event_filter': {'event_types': ['자금 조달'], 'months': 1}}
    _, search = use(llm, FakeRetriever([]))
    response = ask_report(client, rid, '이 업종에서 최근 한 달에 자금 조달 공시 낸 회사 알려줘')
    data = response.json()
    assert response.status_code == 200 and data['answer_type'] == 'events'
    assert '총 1건, 1개 회사' in data['answer']
    assert data['sources'][0]['published_at'] == '2026-12-29'
    assert 'event_filter' in llm.calls[0][0]
    assert len(llm.calls) == 1 and search.searched == []


@pytest.mark.parametrize(('question', 'filter_kwargs', 'expected'), [
    ('이 업종 전환사채 공시가 몇 건이야?', {'sector': '미등록 산업군'}, 'answer'),
    ('이 업종 전환사채 공시가 몇 건이야?', {'months': False}, 'answer'),
    ('이 업종에서 어떤 주식을 사도 돼?', {'months': 1}, 'advice'),
])
def test_invalid_filter_and_advice_preserve_existing_behavior(client, use, db_session, tables,
                                                               question, filter_kwargs, expected):
    rid = with_facts(db_session, kind='sector', facts=())
    llm = ReportLLM({})
    llm.route = {**llm.route, 'event_filter': filter_kwargs}
    use(llm, FakeRetriever([chunk(1, 'disclosure')], corp='00000001'))
    assert ask_report(client, rid, question).json()['answer_type'] == expected



@pytest.mark.parametrize(('question', 'has_filings'), [
    ('이 종목의 최근 공시', True),
    ('이 회사 최신 공시 보여 줘?', True),
    ('최근 공시 알려 줘', False),
])
def test_stock_report_recent_disclosures(client, use, db_session, question, has_filings):
    with db_session() as db:
        report = Report(kind='stock', stock_code='005930', report_date=BASE, base_date=BASE,
                        headline='삼성전자 리포트', summary=[], body={'stock_name': '삼성전자'},
                        status='data_only', rule_version='test')
        db.add(report)
        db.execute(text('''CREATE TABLE raw_disclosures (
            rcept_no text PRIMARY KEY, stock_code text, rcept_dt date, report_nm text
        )'''))
        filings = [
            ('20261229000009', '000660', '2026-12-29', '다른 종목 공시'),
            ('20261230000001', '005930', '2026-12-30', '기준일 이후 공시'),
            ('20261129000001', '005930', '2026-11-29', '조회 기간 이전 공시'),
        ]
        if has_filings:
            filings += [
                ('20261229000001', '005930', '2026-12-29', '자기주식처분결정'),
                ('20261201000001', '005930', '2026-12-01', '분기보고서'),
            ]
        db.execute(text('INSERT INTO raw_disclosures VALUES (:receipt, :stock, :day, :title)'), [
            {'receipt': receipt, 'stock': stock, 'day': day, 'title': title}
            for receipt, stock, day, title in filings
        ])
        db.commit()
        rid = report.report_id

    llm, search = use(ReportLLM({}), FakeRetriever([]))
    response = ask_report(client, rid, question)
    assert response.status_code == 200
    data = response.json()
    assert data['answer_type'] == 'events'
    assert '삼성전자' in data['answer'] and '2026-11-30~2026-12-29' in data['answer']
    assert '다른 종목' not in data['answer'] and '기준일 이후' not in data['answer']
    if has_filings:
        assert '총 2건' in data['answer']
        assert [source['title'] for source in data['sources']] == ['자기주식처분결정', '분기보고서']
        assert [source['url'].rsplit('=', 1)[-1] for source in data['sources']] == [
            '20261229000001', '20261201000001',
        ]
    else:
        assert '0건' in data['answer'] and data['sources'] == []
    assert llm.calls == [] and search.searched == []
