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
        db.execute(text('CREATE TABLE raw_disclosures (rcept_no text PRIMARY KEY, report_nm text NOT NULL, stock_code text, rcept_dt date)'))
        db.execute(text('''CREATE TABLE events (
            rcept_no text PRIMARY KEY REFERENCES raw_disclosures(rcept_no), corp_code text NOT NULL,
            stock_code text, event_type text NOT NULL, event_date date NOT NULL, withdrawn_on date, details text NOT NULL DEFAULT '{}'
        )'''))
        db.commit()


def sector_row(code, sector=BATTERY, day=BASE):
    return StockSector(base_date=day, stock_code=code, stock_name=f'회사{code}', market='KOSPI', sector_name=sector)


def filing(db, code, receipt, day, *, kind='전환사채', withdrawn=None, corp=None, details='{}'):
    db.execute(text('INSERT INTO raw_disclosures (rcept_no, report_nm) VALUES (:receipt, :title)'), {'receipt': receipt, 'title': f'{kind} 결정'})
    db.execute(text('INSERT INTO events VALUES (:receipt, :corp, :stock, :kind, :day, :withdrawn, :details)'),
               {'receipt': receipt, 'corp': corp or code, 'stock': code, 'kind': kind, 'day': day, 'withdrawn': withdrawn, 'details': details})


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
        assert result.sources[0]['title'] == '회사000001 · 전환사채 결정'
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


@pytest.mark.parametrize(('types', 'expected'), [(['전환사채'], 'events'), (None, 'report')])
def test_named_filing_type_is_looked_up_before_report(client, use, db_session, tables, types, expected):
    '''리포트에는 회사가 일부만 있어, 종류를 지정한 질문은 리포트로 답할 수 있어도 공시 목록 전체로 답함'''
    rid = with_facts(db_session, kind='sector', facts=('전환사채 공시: 회사000001',))
    with db_session() as db:
        for n in (1, 2):
            db.add(sector_row(f'00000{n}'))
            filing(db, f'00000{n}', f'2026122900000{n}', '2026-12-29')
        db.commit()
    llm = ReportLLM({'answer': '회사000001이에요', 'citations': [1]})
    llm.route = {**llm.route, 'stock': None, 'event_filter': {'event_types': types, 'months': 1}}
    use(llm, FakeRetriever([]))
    data = ask_report(client, rid, '이 업종에서 전환사채 공시를 낸 회사는 어디야?').json()
    assert data['answer_type'] == expected
    assert ('총 2건, 2개 회사' in data['answer']) == (expected == 'events')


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


STOCK_ROUTE = {'topic': 'finance', 'advice': False, 'kind': 'fact', 'search_query': '공시', 'keywords': []}
CB_FILTER = {'sector': None, 'event_types': ['전환사채'], 'months': 3}


@pytest.fixture
def stock_report(db_session, tables):
    '''회사000001의 종목 리포트. 같은 산업군과 다른 산업군의 회사도 같은 종류의 공시를 냄'''
    with db_session() as db:
        report = Report(kind='stock', stock_code='000001', headline='회사000001 종목 리포트', report_date=BASE, base_date=BASE,
                        summary=[], status='data_only', rule_version='test',
                        body={'stock_name': '회사000001', 'facts': ['기준 거래일 종가 1,000원'],
                              'profile': {'position': {'sector': BATTERY}}})
        db.add_all([report, sector_row('000001'), sector_row('000002'), sector_row('000003', BIO)])
        filing(db, '000001', '20261201000001', '2026-12-01')
        filing(db, '000001', '20261202000001', '2026-12-02')
        filing(db, '000001', '20261203000001', '2026-12-03', withdrawn='2026-12-10')
        filing(db, '000001', '20261230000001', '2026-12-30')
        filing(db, '000001', '20260901000001', '2026-09-01')
        filing(db, '000002', '20261204000001', '2026-12-04')
        filing(db, '000003', '20261205000001', '2026-12-05')
        db.commit()
        return report.report_id


def ask_stock(client, use, rid, question, route, retriever=None):
    llm = ReportLLM({'answer': '', 'citations': []})
    llm.route = {**STOCK_ROUTE, **route}
    use(llm, retriever or FakeRetriever([]))
    return ask_report(client, rid, question).json(), llm


@pytest.mark.parametrize('question,stock', [
    ('이 종목이 낸 전환사채 공시는?', '회사000001'),
    ('이 종목이 낸 전환사채 공시는?', '이 종목'),
    ('이 회사가 낸 전환사채 공시는?', None),
    ('회사 000001의 전환사채 공시는?', '회사 000001'),
])
def test_stock_report_counts_only_that_stock(client, use, stock_report, question, stock):
    data, llm = ask_stock(client, use, stock_report, question, {'stock': stock, 'event_filter': CB_FILTER})
    assert data['answer_type'] == 'events'
    assert data['answer'] == ('회사000001의 2026-09-30~2026-12-29 전환사채 공시는 총 2건이에요.\n'
                              '- 전환사채 · 2026-12-02\n- 전환사채 · 2026-12-01')
    assert [s['url'][-14:] for s in data['sources']] == ['20261202000001', '20261201000001']
    system = llm.calls[0][0]
    assert '회사000001(000001) 종목 리포트' in system and '시장 리포트' not in system and BATTERY in system


def test_stock_report_without_matching_event_is_zero(client, use, stock_report):
    data, _ = ask_stock(client, use, stock_report, '이 종목 감자했어?',
                        {'stock': '회사000001', 'event_filter': {**CB_FILTER, 'event_types': ['감자']}})
    assert data['answer_type'] == 'events' and data['answer'].endswith('감자 공시는 0건이에요.') and data['sources'] == []


@pytest.mark.parametrize('sector,companies', [(BATTERY, 2), (None, 3)])
def test_stock_report_still_answers_wider_scope(client, use, stock_report, sector, companies):
    data, _ = ask_stock(client, use, stock_report, '전환사채 공시를 낸 회사는 어디야?',
                        {'stock': None, 'event_filter': {**CB_FILTER, 'sector': sector}})
    assert data['answer_type'] == 'events' and f'{companies}개 회사' in data['answer']


@pytest.mark.parametrize('sector,count', [('배터리', 2), ('배터리 산업', 2), ('배터리 업종', 2), ('제약 산업군', 1)])
def test_stock_report_finds_short_sector_name(client, use, stock_report, sector, count):
    data, _ = ask_stock(client, use, stock_report, f'{sector}에서 전환사채 공시를 낸 회사는?',
                        {'stock': None, 'event_filter': {**CB_FILTER, 'sector': sector}})
    assert data['answer_type'] == 'events' and f'{count}개 회사' in data['answer']


@pytest.mark.parametrize('sector', ['없는 산업', '산업', '및'])
def test_unclear_sector_is_not_answered_with_whole_market(client, use, stock_report, sector):
    '''여러 산업군에 걸치거나 없는 이름은 전체 산업군 건수로 답하지 않음'''
    data, _ = ask_stock(client, use, stock_report, '그 산업에서 전환사채 공시를 낸 회사는?',
                        {'stock': None, 'event_filter': {**CB_FILTER, 'sector': sector}})
    assert data['answer_type'] == 'no_evidence'


@pytest.mark.parametrize('stock,types', [('다른회사', ['전환사채']), ('회사000001', None)])
def test_other_company_or_any_filing_uses_search(client, use, stock_report, stock, types):
    '''다른 회사 질문을 전체 산업군 건수로 답하지 않고, 종류 없는 공시 질문은 사건 5종으로 좁히지 않음'''
    data, _ = ask_stock(client, use, stock_report, '최근에 낸 공시 알려 줘',
                        {'stock': stock, 'event_filter': {**CB_FILTER, 'event_types': types}},
                        FakeRetriever([chunk(1, 'disclosure')], corp='00000001'))
    assert data['answer_type'] == 'answer'


def test_stock_report_searches_by_its_code(client, use, stock_report):
    retriever = FakeRetriever([chunk(1, 'disclosure')], corp='00000001')
    asked = []
    retriever.find_corp = lambda value: asked.append(value) or '00000001'
    ask_stock(client, use, stock_report, '이 종목이 최근에 낸 공시 알려 줘', {'stock': None}, retriever)
    assert asked == ['000001']


OTHER = {'stock': '다른전자', 'search_query': '다른전자 전환사채 공시', 'event_filter': None}


class CarryingLLM(ReportLLM):
    '''앞 대화가 있으면 앞 대화의 회사로 분류하는 LLM'''

    def complete_json(self, system, messages, max_tokens):
        raw = super().complete_json(system, messages, max_tokens)
        return {**raw, **OTHER} if len(self.calls) == 1 and len(messages) > 1 else raw


def ask_after_other(client, use, rid, question, retriever=None):
    ask_stock(client, use, rid, '다른전자 전환사채 공시는?', OTHER)
    llm = CarryingLLM({'answer': '', 'citations': []})
    llm.route = {**STOCK_ROUTE, 'stock': '회사000001', 'event_filter': CB_FILTER}
    use(llm, retriever or FakeRetriever([]))
    return ask_report(client, rid, question).json(), llm


@pytest.mark.parametrize('question', ['이 회사 전환사채 공시는?', '전환사채 공시 알려 줘', '이 회사 중요한 전환사채 공시는?'])
def test_stock_report_is_not_answered_with_earlier_company(client, use, stock_report, question):
    '''분류가 앞 대화의 회사를 적으면 앞 대화를 빼고 다시 분류해 열어 본 종목으로 답변'''
    data, llm = ask_after_other(client, use, stock_report, question)
    assert data['answer'].startswith('회사000001의 ') and '총 2건' in data['answer']
    assert len(llm.calls) == 2 and [m['content'] for m in llm.calls[1][1]] == [question]


@pytest.mark.parametrize('question', ['그 회사 전환사채 금액은?', '그럼 전환사채 금액은?', '왜 그렇게 많아?', '다른 전자 전환사채 금액은?', '이 회사들 중 전환사채를 낸 곳은?'])
def test_earlier_company_is_kept_when_continued(client, use, stock_report, question):
    retriever = FakeRetriever([], corp='00000003')
    asked = []
    retriever.find_corp = lambda value: asked.append(value) or '00000003'
    ask_after_other(client, use, stock_report, question, retriever)
    assert asked[0] == '다른전자'


def test_particle_is_not_this_company(client, use, stock_report):
    '''"주식이 회사에"의 "이 회사"는 열어 본 종목을 가리키는 말이 아님'''
    retriever = FakeRetriever([chunk(1, 'press')])
    asked = []
    retriever.find_corp = lambda value: asked.append(value)
    ask_stock(client, use, stock_report, '늘어난 주식이 회사에 주는 영향은?', {'stock': None}, retriever)
    assert asked == []
