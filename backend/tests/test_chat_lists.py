'''관심 종목, 날짜 지정, 이어 보기, 회사 하나의 재무 질문, 공시 뒤 주가 답변 검증'''

from datetime import date
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from sqlalchemy import select

from app.chat import returns, rights_burden, service
from app.chat.company_financials import Company, FinancialFilter, find_listed, parse_financial_filter, with_open_stock
from app.chat.company_profit import amount_text
from app.chat.page_links import parse_open_pages
from app.chat.events import EventFilter, named_sectors, parse_event_filter, pick_sector
from app.models import RawCorpCode, RawFinancial, Report, ServerSession, StockSector, UserWatchlist
from tests.conftest import user_id_of
from tests.test_chat import FakeRetriever, ask, chunk, use  # noqa: F401
from tests.test_event_filter import BATTERY, BIO, filing, tables  # noqa: F401
from tests.test_finding_filter import BASE, FILING, GOODS, audit, burden, save, turn
from tests.test_report_chat import ReportLLM, with_facts

RIGHTS = {'sector': None, 'event_types': ['유상증자'], 'months': 1}


@pytest.fixture
def market(db_session, tables):  # noqa: F811
    '''시장 리포트 1건과 회사 40곳의 유상증자 공시 (12월에 35곳, 11월에 5곳)'''
    rid = with_facts(db_session)
    with db_session() as db:
        report = db.get(Report, rid)
        report.base_date = BASE
        report.body = {**report.body, 'filing_date': FILING.isoformat(),
                       'sectors': [{'sector_name': n} for n in (BATTERY, BIO, GOODS)]}
        for n in range(1, 41):
            code = f'{n:06d}'
            db.add(StockSector(base_date=BASE, stock_code=code, stock_name=f'회사{code}', market='KOSPI',
                               sector_name=BATTERY if n % 2 else BIO))
            day = '2026-12-10' if n <= 35 else '2026-11-10'
            filing(db, code, f'{day.replace("-", "")}{n:06d}', day, kind='유상증자')
        db.commit()
    return rid


def watch(client, db_session, *codes):
    user_id = user_id_of(client, db_session)
    with db_session() as db:
        db.add_all(UserWatchlist(user_id=user_id, stock_code=code, added_on=BASE) for code in codes)
        db.commit()


def chat(client, use, question, route=None, retriever=None):  # noqa: F811
    llm = ReportLLM({'answer': '', 'citations': []})
    llm.route = {'topic': 'finance', 'advice': False, 'kind': 'fact', 'stock': None, 'search_query': question, 'keywords': [], **(route or {})}
    use(llm, retriever or FakeRetriever([]))
    return ask(client, question).json(), llm


def financial(*metrics, names=('회사000001',)):
    '''분류 LLM이 회사와 항목을 고른 결과'''
    return {'stock': names[0], 'financial_filter': {'companies': [{'name': name, 'official': None, 'code': None} for name in names], 'metrics': list(metrics)}}


def listed(answer):
    return [line[2:].split(' · ')[0] for line in answer.split('\n') if line.startswith('- ')]


# ---------- 이어 보기 ----------

def test_next_pages_continue_without_llm(client, use, market):  # noqa: F811
    first, _ = chat(client, use, '최근 한 달 유상증자 공시 낸 회사 알려 줘', {'event_filter': RIGHTS})
    assert '35개 회사' in first['answer'] and '나머지 25곳' in first['answer']
    second, llm = chat(client, use, '나머지 회사도 보여 줘')
    third, _ = chat(client, use, '더 보여줘')
    assert llm.calls == [] and second['answer_type'] == 'events'
    assert '11~30번째' in second['answer'] and '나머지 5곳' in second['answer'] and '31~35번째' in third['answer']
    names = [name for page in (first, second, third) for name in listed(page['answer'])]
    assert len(names) == len(set(names)) == 35 and len(second['sources']) == 20
    assert '모두 보여 드렸어요' in chat(client, use, '나머지 보여 줘')[0]['answer']


def test_next_page_keeps_first_report(client, use, market, db_session):  # noqa: F811
    '''이어 보기 전에 새 리포트가 나와도 처음 답변의 기준일로 조회'''
    chat(client, use, '최근 한 달 유상증자 공시 낸 회사 알려 줘', {'event_filter': RIGHTS})
    with db_session() as db:
        old = db.get(Report, market)
        db.add(Report(kind='market', report_date=date(2026, 12, 30), base_date=date(2026, 12, 30), headline='새 리포트', summary=[],
                      body={'filing_date': '2026-12-30', 'facts': ['값']}, status='data_only', rule_version=old.rule_version))
        db.commit()
    assert f'~{FILING}' in chat(client, use, '나머지 보여 줘')[0]['answer']


@pytest.mark.parametrize('question,matched', [
    ('나머지 회사도 보여 줘', True), ('나머지는?', True), ('더 보여 줘', True), ('다음 20개 보여 줘', True), ('전부 다 보여 주세요', True),
    ('그럼 나머지 종목은 뭐가 있어?', True), ('다른 회사는?', True), ('다 보여 줘', True),
    ('나머지 전환사채 공시도 보여 줘', False), ('다음 달 금리는?', False), ('보여 줘', False), ('더 오를까?', False), ('반도체 회사도 더 보여 줘', False),
])
def test_only_plain_requests_continue(question, matched):
    assert bool(service.MORE.fullmatch(''.join(question.split()))) == matched


def test_more_words_without_list_use_existing_flow(client, use, market):  # noqa: F811
    assert chat(client, use, '나머지도 보여 줘')[0]['answer_type'] == 'no_evidence'


def test_next_page_of_findings(client, use, market, db_session):  # noqa: F811
    with db_session() as db:
        save(db, [(f'{n:06d}', GOODS, turn('흑자 전환')) for n in range(1, 16)])
    route = {'finding_filter': {'sector': None, 'conditions': ['흑자 전환']}}
    first, _ = chat(client, use, '흑자로 바뀐 회사는?', route)
    second, _ = chat(client, use, '나머지도 알려 줘')
    assert len(listed(first['answer'])) == 10 and listed(second['answer']) == [f'회사{n:06d}' for n in range(11, 16)]
    assert '15곳' in second['answer'] and '나머지 보여' not in second['answer']


# ---------- 날짜 지정 ----------

@pytest.mark.parametrize('dates', [
    {'start_date': '2026-13-01'}, {'start_date': '11월'}, {'end_date': '2026-11-30'}, {'start_date': 20261101},
    {'start_date': '2026-11-30', 'end_date': '2026-11-01'}, {'start_date': '2021-11-30'},
])
def test_invalid_dates(dates):
    assert parse_event_filter({**RIGHTS, 'months': None, **dates}) is None


def test_filter_survives_saving():
    filters = parse_event_filter({**RIGHTS, 'months': None, 'start_date': '2026-11-01', 'end_date': '2026-11-30'})
    assert filters == EventFilter(None, ('유상증자',), 1, date(2026, 11, 1), date(2026, 11, 30))
    assert parse_event_filter(filters.raw()) == filters


def test_asked_month_is_counted(client, use, market, db_session):  # noqa: F811
    with db_session() as db:
        # 11월에 냈지만 지금은 철회한 공시는 제외
        filing(db, '000001', '20261115000001', '2026-11-15', kind='유상증자', withdrawn='2026-12-05')
        db.commit()
    data, llm = chat(client, use, '11월 유상증자 공시 낸 회사 알려 줘',
                     {'event_filter': {**RIGHTS, 'months': None, 'start_date': '2026-11-01', 'end_date': '2026-11-30'}})
    assert '2026-11-01~2026-11-30' in data['answer'] and '총 5건, 5개 회사' in data['answer']
    assert 'start_date' in llm.calls[0][0] and FILING.isoformat() in llm.calls[0][0]


def test_period_after_report_is_not_zero(client, use, market):  # noqa: F811
    data, _ = chat(client, use, '2027년 1월 유상증자 공시는?',
                   {'event_filter': {**RIGHTS, 'months': None, 'start_date': '2027-01-01', 'end_date': '2027-01-31'}})
    assert f'{FILING}까지의 공시만' in data['answer'] and '0건' not in data['answer']


@pytest.mark.parametrize('question,dated', [
    ('11월 유상증자', True), ('지난달 감자', True), ('올해 회사 분할', True), ('12월 1일부터 5일까지', True), ('3분기 전환사채', True),
    ('최근 3개월 유상증자', False), ('최근 20일 동안 유상증자', False), ('최근 한 달 유상증자', False), ('오늘 시장 어땠어?', False),
])
def test_date_rules_only_for_dated_questions(client, use, market, question, dated):  # noqa: F811
    _, llm = chat(client, use, question)
    assert ('start_date' in llm.calls[0][0]) == dated and '관심 종목 중' not in llm.calls[0][0]


# ---------- 관심 종목 ----------

def test_watchlist_limits_findings_and_follow_up(client, use, market, db_session):  # noqa: F811
    with db_session() as db:
        save(db, [('000001', BATTERY, audit('의견거절')), ('000002', BIO, audit('한정')), ('000003', BATTERY, audit('한정')),
                  ('000001', BATTERY, burden())])
    watch(client, db_session, '000001', '000002', '000040')
    data, llm = chat(client, use, '내 관심 종목 중 감사 위험 회사 알려 줘', {'finding_filter': {'sector': None, 'conditions': ['감사 위험']}})
    assert '관심 종목 3개에서' in data['answer'] and listed(data['answer']) == ['회사000001', '회사000002']
    assert '000001' not in llm.calls[0][0]  # 관심 종목은 LLM에 보내지 않음
    data, _ = chat(client, use, '그중 재무 부담도 있는 회사는?',
                   {'sectors': [BATTERY, BIO], 'finding_filter': {'sector': None, 'conditions': ['감사 위험', '재무 부담']}})
    assert '앞 답변의 회사 2곳에서' in data['answer'] and listed(data['answer']) == ['회사000001']


def test_watchlist_limits_events(client, use, market, db_session):  # noqa: F811
    watch(client, db_session, '000001', '000002', '000040')
    route = {'topic': 'app_help', 'event_filter': RIGHTS}
    data, _ = chat(client, use, '내 관심 종목 중 유상증자 공시 낸 회사 있어?', route)
    assert '총 2건, 2개 회사' in data['answer'] and set(listed(data['answer'])) == {'회사000001', '회사000002'}
    data, _ = chat(client, use, f'관심종목 중 {BIO} 산업군에서 유상증자 공시 낸 회사는?', route)
    assert f'관심 종목 3개 중 {BIO}' in data['answer'] and listed(data['answer']) == ['회사000002']


def test_empty_watchlist_is_explained(client, use, market):  # noqa: F811
    data, _ = chat(client, use, '내 관심 종목 중 유상증자 공시 낸 회사는?', {'event_filter': RIGHTS})
    assert '등록한 관심 종목이 없어요' in data['answer'] and data['sources'] == []


def test_watchlist_help_is_unchanged(client, use, market):  # noqa: F811
    assert '앱 사용법' in chat(client, use, '관심 종목은 어떻게 등록해?', {'topic': 'app_help'})[0]['answer']


# ---------- 앞 답변의 회사 안에서 다시 찾기 ----------

AUDIT = {'finding_filter': {'sector': None, 'conditions': ['감사 위험']}}


@pytest.fixture
def audited(db_session, market):
    '''감사 위험 회사 12곳: 유상증자 공시가 있는 12곳 중 000036은 11월, 나머지는 12월'''
    with db_session() as db:
        save(db, [(f'{n:06d}', BATTERY if n % 2 else BIO, audit('의견거절')) for n in (*range(1, 12), 36)] + [('000002', BIO, burden())])
        filing(db, '000011', '20261212000011', '2026-12-12', kind='전환사채')
        filing(db, '000020', '20261212000020', '2026-12-12', kind='전환사채')
        db.commit()


def test_follow_up_searches_whole_previous_list(client, use, audited):  # noqa: F811
    '''화면에 나오지 않은 11번째 회사도 포함하고, 앞 목록에 없는 회사는 제외'''
    first, llm = chat(client, use, '감사 위험이 있는 회사는?', AUDIT)
    assert '12곳' in first['answer'] and '앞 답변의 회사 목록을 가리킨다' not in llm.calls[0][0]
    data, llm = chat(client, use, '그중 유상증자 공시를 낸 회사는?', {'event_filter': RIGHTS})
    assert '앞 답변의 회사 12곳에서' in data['answer'] and '총 11건, 11개 회사' in data['answer']
    assert '앞 답변의 회사 목록을 가리킨다' in llm.calls[0][0]
    # 이어 보기도 같은 범위를 유지하고, 그 뒤의 "그중"도 전체 목록에서 찾음
    more, _ = chat(client, use, '나머지 보여 줘')
    assert '앞 답변의 회사 12곳에서' in more['answer'] and len(listed(more['answer'])) == 1
    data, _ = chat(client, use, '그중 전환사채 공시도 낸 회사는?', {'stock': '회사000001', 'event_filter': {**RIGHTS, 'event_types': ['전환사채']}})
    assert '앞 답변의 회사 11곳에서' in data['answer'] and listed(data['answer']) == ['회사000011']


def test_follow_up_after_end_of_list(client, use, audited):  # noqa: F811
    chat(client, use, '감사 위험이 있는 회사는?', AUDIT)
    chat(client, use, '나머지 보여 줘')
    assert '모두 보여 드렸어요' in chat(client, use, '나머지 보여 줘')[0]['answer']
    data, _ = chat(client, use, '이 중에서 유상증자 공시를 낸 회사는?', {'event_filter': RIGHTS})
    assert '앞 답변의 회사 12곳에서' in data['answer']


def test_follow_up_keeps_rights_and_debt_inside_list(client, use, audited):  # noqa: F811
    '''산업군 전체를 답하는 유상증자·부채비율 조회로 넘어가지 않음'''
    chat(client, use, '감사 위험이 있는 회사는?', AUDIT)
    data, _ = chat(client, use, '그중 유상증자 공시를 냈고 부채비율이 높은 회사는?', {'finding_filter': {'sector': None, 'conditions': ['재무 부담']}})
    assert '앞 답변의 회사 12곳에서' in data['answer'] and listed(data['answer']) == ['회사000002']


def test_follow_up_after_empty_list(client, use, audited):  # noqa: F811
    chat(client, use, '감자 공시를 낸 회사는?', {'event_filter': {**RIGHTS, 'event_types': ['감자']}})
    data, _ = chat(client, use, '그중 유상증자 공시를 낸 회사는?', {'event_filter': RIGHTS})
    assert '더 좁혀 찾을 수 없어요' in data['answer'] and data['sources'] == []


def test_follow_up_with_watchlist(client, use, audited, db_session):  # noqa: F811
    watch(client, db_session, '000002', '000020')
    chat(client, use, '감사 위험이 있는 회사는?', AUDIT)
    data, _ = chat(client, use, '그중 내 관심 종목에서 유상증자 공시를 낸 회사는?', {'event_filter': RIGHTS})
    assert '앞 답변의 회사 중 관심 종목 1개에서' in data['answer'] and listed(data['answer']) == ['회사000002']


def test_follow_up_uses_only_last_answer(client, use, audited, db_session):  # noqa: F811
    '''목록이 아닌 답변 뒤에는 예전 목록으로 좁히지 않고, 목록은 마지막 대화에만 저장'''
    chat(client, use, '감사 위험이 있는 회사는?', AUDIT)
    chat(client, use, '오늘 날씨 어때?', {'topic': 'off_topic'})
    data, _ = chat(client, use, '그중 유상증자 공시를 낸 회사는?', {'event_filter': RIGHTS})
    assert '앞 답변의 회사' not in data['answer'] and '35개 회사' in data['answer']
    with db_session() as db:
        turns = db.scalars(select(ServerSession)).one().data['chat']
    assert ['stocks' in t for t in turns] == [False, False, True] and len(turns[-1]['stocks']) == 35
    assert 'stocks' not in client.get('/api/chat/history').text


def test_follow_up_carries_dates(client, use, audited):  # noqa: F811
    chat(client, use, '11월 유상증자 공시 낸 회사 알려 줘',
         {'event_filter': {**RIGHTS, 'months': None, 'start_date': '2026-11-01', 'end_date': '2026-11-30'}})
    _, llm = chat(client, use, '그중 감사 위험이 있는 회사는?', AUDIT)
    assert 'start_date' in llm.calls[0][0]


NOVEMBER = {'months': None, 'start_date': '2026-11-01', 'end_date': '2026-11-30'}
BONDS = {**RIGHTS, 'event_types': ['전환사채']}


@pytest.mark.parametrize('between', [[], [('나머지 보여 줘', None)], [('그중 감사 위험이 있는 회사는?', AUDIT)]])
def test_follow_up_keeps_period(client, use, audited, db_session, between):  # noqa: F811
    '''이어 보기나 다른 조건을 거쳐도 처음 물은 기간으로 조회하고, 새 기간을 적으면 그 기간 사용'''
    with db_session() as db:
        filing(db, '000036', '20261120000036', '2026-11-20', kind='전환사채')
        filing(db, '000036', '20261220000036', '2026-12-20', kind='전환사채')
        db.commit()
    chat(client, use, '11월 유상증자 공시 낸 회사 알려 줘', {'event_filter': {**RIGHTS, **NOVEMBER}})
    for question, route in between:
        chat(client, use, question, route)
    data, _ = chat(client, use, '그중 전환사채 공시도 낸 회사는?', {'event_filter': BONDS})
    assert '2026-11-01~2026-11-30' in data['answer'] and listed(data['answer']) == ['회사000036']
    data, _ = chat(client, use, '그중 최근 한 달 전환사채 공시를 낸 회사는?', {'event_filter': BONDS})
    assert f'~{FILING}' in data['answer'] and '총 1건' in data['answer']
    assert 'period' not in client.get('/api/chat/history').text


def test_follow_up_keeps_period_after_next_page(client, use, audited):  # noqa: F811
    chat(client, use, '최근 3개월 유상증자 공시 낸 회사 알려 줘', {'event_filter': {**RIGHTS, 'months': 3}})
    assert '11~30번째' in chat(client, use, '나머지 보여 줘')[0]['answer']
    data, _ = chat(client, use, '그중 전환사채 공시도 낸 회사는?', {'event_filter': BONDS})
    assert '앞 답변의 회사 40곳에서 2026-09-' in data['answer']


def test_follow_up_without_earlier_period(client, use, audited):  # noqa: F811
    '''앞 답변에 공시 기간이 없으면 분류한 기간 사용. 형식이 틀린 분류도 오류 없이 처리'''
    chat(client, use, '감사 위험이 있는 회사는?', AUDIT)
    data, _ = chat(client, use, '그중 전환사채 공시도 낸 회사는?', {'event_filter': {**BONDS, 'months': 3}})
    assert '2026-09-' in data['answer']
    assert chat(client, use, '그중 유상증자 공시는?', {'event_filter': '유상증자'})[0]['answer_type'] == 'no_evidence'


@pytest.mark.parametrize('question,points', [
    ('그중 감자한 곳은?', True), ('그 중에서 흑자 전환은?', True), ('이 중에 감사 위험은?', True), ('그 회사들 중 어디가 유상증자했어?', True),
    ('거기서 전환사채 낸 곳은?', True), ('위 회사 중 감자한 곳은?', True), ('방금 알려 준 종목들 유상증자는?', True),
    ('집중 투자한 회사는?', False), ('그 회사 부채비율은?', False), ('이 산업 중 감자한 회사는?', False), ('최근 한 달 유상증자 회사는?', False),
])
def test_words_for_previous_list(question, points):
    assert bool(service.PREVIOUS_LIST.search(question)) == points


# ---------- 회사 하나의 유상증자와 부채비율 ----------

@pytest.fixture
def company(db_session, market):
    with db_session() as db:
        db.add(RawCorpCode(corp_code='00000001', corp_name='회사000001', stock_code='000001'))
        for n, (name, amount) in enumerate((('부채총계', 300), ('자본총계', 200)), start=1):
            db.add(RawFinancial(corp_code='00000001', bsns_year=2025, reprt_code='11011', fs_div='CFS', sj_div='BS', row_no=n,
                                account_id='', account_nm=name, thstrm_amount=amount, rcept_no='20260320000001'))
        db.commit()


@pytest.mark.parametrize('question', ['회사000001 유상증자와 부채비율 알려 줘', '회사000001은 유상증자를 한 회사야? 부채비율은 얼마야?'])
def test_company_question_is_not_asked_for_sector(client, use, company, question):  # noqa: F811
    data, _ = chat(client, use, question, {'stock': '회사000001'}, FakeRetriever([], corp='00000001'))
    assert '2025년 사업보고서 기준 150.0%' in data['answer'] and '총 1건' in data['answer'] and '산업군' not in data['answer']
    assert [s['url'][-14:] for s in data['sources']] == ['20261210000001', '20260320000001']


@pytest.fixture
def compared(db_session, company):
    '''같은 시장·산업군의 비교 회사 3곳. 부채비율 50%, 100%, 120%'''
    with db_session() as db:
        for code, debt in (('000003', 50), ('000005', 100), ('000007', 120)):
            corp = f'00{code}'
            db.add(RawCorpCode(corp_code=corp, corp_name=f'회사{code}', stock_code=code))
            for n, (name, amount) in enumerate((('부채총계', debt), ('자본총계', 100)), start=1):
                db.add(RawFinancial(corp_code=corp, bsns_year=2025, reprt_code='11011', fs_div='CFS', sj_div='BS', row_no=n,
                                    account_id='', account_nm=name, thstrm_amount=amount, rcept_no=f'20260320{code}'))
        db.commit()


@pytest.mark.parametrize('question', ['회사000001 부채비율은?', '회사000001은 빚이 자본의 몇 배야?', '회사000001 작년 부채비율은?', '회사000001 2025년 부채비율은?'])
def test_company_debt_ratio_uses_annual_report(client, use, compared, question, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rights_burden, 'today_kst', lambda: date(2026, 12, 31))
    data, llm = chat(client, use, question, financial('부채비율'), FakeRetriever([chunk(1, 'press')], corp='00000001'))
    assert data['answer'].split('\n') == ['회사000001의 부채비율은 2025년 사업보고서 기준 150.0%예요.',
                                          f'같은 KOSPI {BATTERY} 회사 3곳의 중앙값은 100.0%이고, 이보다 50.0%p 높아요.']
    assert [s['url'][-14:] for s in data['sources']] == ['20260320000001'] and len(llm.calls) == 1


@pytest.mark.parametrize('question', [
    '회사000001 2023년 부채비율은?', '회사000001 재작년 부채비율은?', '회사000001 3분기 부채비율은?', '회사000001 상반기 영업이익률은?', '회사000001 올해 영업이익은?'])
def test_other_periods_use_existing_flow(client, use, margin, question):  # noqa: F811
    '''분류 LLM이 기간을 놓쳐도 최근 사업보고서로 답하지 않음'''
    data, _ = chat(client, use, question, financial('부채비율', '영업이익률'), FakeRetriever([], corp='00000001'))
    assert '사업보고서' not in data['answer']


def test_question_without_financial_filter_uses_existing_flow(client, use, margin):  # noqa: F811
    data, _ = chat(client, use, '회사000001 부채비율은 언제부터 높아졌어?', {'stock': '회사000001', 'financial_filter': None}, FakeRetriever([], corp='00000001'))
    assert '사업보고서' not in data['answer']


def test_company_without_annual_report_is_searched(client, use, compared, db_session):  # noqa: F811
    with db_session() as db:
        db.add(RawCorpCode(corp_code='00000009', corp_name='회사000009', stock_code='000009'))
        db.commit()
    data, _ = chat(client, use, '회사000009 부채비율은?', financial('부채비율', names=['회사000009']), FakeRetriever([], corp='00000009'))
    assert data['answer_type'] == 'no_evidence'


def test_capital_impaired_company_is_not_compared(client, use, compared, db_session):  # noqa: F811
    with db_session() as db:
        equity = db.scalars(select(RawFinancial).where(RawFinancial.corp_code == '00000001', RawFinancial.account_nm == '자본총계')).one()
        equity.thstrm_amount = -200
        db.commit()
    data, _ = chat(client, use, '회사000001 부채비율은?', financial('부채비율'), FakeRetriever([], corp='00000001'))
    assert '자본잠식' in data['answer'] and '중앙값' not in data['answer'] and '%' not in data['answer']


# ---------- 회사 하나의 영업이익 ----------

@pytest.fixture
def profit(db_session, company, monkeypatch):
    '''회사000001의 2025년 연결 영업이익. 전년 206억 원 흑자'''
    monkeypatch.setattr(rights_burden, 'today_kst', lambda: date(2026, 12, 31))

    def save_profit(now, before=20_600_000_000, year=2025, **values):
        with db_session() as db:
            db.add(RawFinancial(**{'corp_code': '00000001', 'bsns_year': year, 'reprt_code': '11011', 'fs_div': 'CFS', 'sj_div': 'IS', 'row_no': 9,
                                   'account_id': 'dart_OperatingIncomeLoss', 'account_nm': '영업이익(손실)', 'thstrm_amount': now,
                                   'frmtrm_amount': before, 'currency': 'KRW', 'rcept_no': f'{year + 1}0320000001', **values}))
            db.commit()
    return save_profit


@pytest.mark.parametrize('question', ['회사000001 영업이익은?', '회사000001은 본업으로 얼마 벌었어?', '회사000001 작년 영업이익은?', '회사000001 영업이익이 전년보다 늘었어?'])
def test_company_profit_uses_annual_report(client, use, profit, question):  # noqa: F811
    profit(-404_531_815_195, year=2023)
    profit(52_789_167_779)
    profit(1_000_000_000, fs_div='OFS')
    data, llm = chat(client, use, question, financial('영업이익'), FakeRetriever([chunk(1, 'press')], corp='00000001'))
    assert data['answer'].split('\n') == ['회사000001의 영업이익은 2025년 사업보고서(연결) 기준 527억 8,917만 원 흑자예요.',
                                          '전년(2024년)에는 206억 원 흑자였고, 156.3% 늘었어요.']
    assert [s['url'][-14:] for s in data['sources']] == ['20260320000001'] and len(llm.calls) == 1


@pytest.fixture
def margin(db_session, profit, compared):
    '''회사000001의 영업이익률 10%(전년 8%)와 같은 산업군 회사의 5%, 6%, 9%'''
    def revenue(corp, amount, before=None):
        with db_session() as db:
            db.add(RawFinancial(corp_code=corp, bsns_year=2025, reprt_code='11011', fs_div='CFS', sj_div='IS', row_no=1, account_id='ifrs-full_Revenue',
                                account_nm='매출액', thstrm_amount=amount, frmtrm_amount=before, currency='KRW', rcept_no='20260320000001'))
            db.commit()
    profit(20_000_000_000, 8_000_000_000)
    revenue('00000001', 200_000_000_000, 100_000_000_000)
    for code, percent in (('000003', 5), ('000005', 6), ('000007', 9)):
        profit(percent, corp_code=f'00{code}')
        revenue(f'00{code}', 100)


MARGIN = ['영업이익률은 2025년 사업보고서(연결) 기준 10.0%예요.', '전년(2024년) 8.0%보다 2.0%p 높아졌어요.',
          f'같은 KOSPI {BATTERY} 회사 3곳의 중앙값은 6.0%이고, 이보다 4.0%p 높아요.']


@pytest.mark.parametrize('question', ['회사000001 영업이익률은?', '회사000001은 팔아서 얼마나 남겨?', '회사000001 영업이익률이 업종 평균보다 높아?'])
def test_company_margin_uses_annual_report(client, use, margin, question):  # noqa: F811
    data, llm = chat(client, use, question, financial('영업이익률'), FakeRetriever([chunk(1, 'press')], corp='00000001'))
    assert data['answer'].split('\n') == ['회사000001의 ' + MARGIN[0], *MARGIN[1:]]
    assert [s['url'][-14:] for s in data['sources']] == ['20260320000001'] and len(llm.calls) == 1


def test_profit_and_margin_together(client, use, margin):  # noqa: F811
    data, _ = chat(client, use, '회사000001 영업이익과 영업이익률은?', financial('영업이익', '영업이익률'), FakeRetriever([], corp='00000001'))
    lines = data['answer'].split('\n')
    assert lines[0] == '회사000001의 영업이익은 2025년 사업보고서(연결) 기준 200억 원 흑자예요.' and lines[2:] == MARGIN


@pytest.mark.parametrize('amount', [None, 0])
def test_margin_without_revenue(client, use, profit, db_session, amount):  # noqa: F811
    profit(20_000_000_000)
    if amount is not None:
        with db_session() as db:
            db.add(RawFinancial(corp_code='00000001', bsns_year=2025, reprt_code='11011', fs_div='CFS', sj_div='IS', row_no=1, account_id='',
                                account_nm='매출액', thstrm_amount=amount, rcept_no='20260320000001'))
            db.commit()
    data, _ = chat(client, use, '회사000001 영업이익률은?', financial('영업이익률'), FakeRetriever([chunk(1, 'press')], corp='00000001'))
    assert data['answer'] == '회사000001의 영업이익률은 2025년 사업보고서에서 매출액을 확인할 수 없어 계산할 수 없어요.'


def test_financial_company_margin_is_not_compared(client, use, margin, db_session):  # noqa: F811
    with db_session() as db:
        db.get(StockSector, (BASE, '000001')).sector_name = '금융'
        db.commit()
    data, _ = chat(client, use, '회사000001 영업이익률은?', financial('영업이익률'), FakeRetriever([], corp='00000001'))
    assert data['answer'].split('\n') == ['회사000001의 ' + MARGIN[0], MARGIN[1]]


@pytest.mark.parametrize('now,before,expected', [
    (-300_000_000, 500_000_000, ['3억 원 적자예요', '5억 원 흑자였고, 적자로 바뀌었어요']),
    (300_000_000, -500_000_000, ['3억 원 흑자예요', '5억 원 적자였고, 흑자로 바뀌었어요']),
    (-300_000_000, -500_000_000, ['3억 원 적자예요', '5억 원 적자였고, 적자가 줄었어요']),
    (300_000_000, None, ['3억 원 흑자예요']),
])
def test_profit_change_sentence(client, use, profit, now, before, expected):  # noqa: F811
    profit(now, before)
    data, _ = chat(client, use, '회사000001 영업이익은?', financial('영업이익'), FakeRetriever([], corp='00000001'))
    lines = data['answer'].split('\n')
    assert len(lines) == len(expected) and all(text in line for text, line in zip(expected, lines))


def test_profit_uses_only_reports_filed_by_report_date(client, use, profit):  # noqa: F811
    '''리포트의 공시 기준일 뒤에 접수된 사업보고서는 쓰지 않음'''
    profit(52_789_167_779)
    profit(99_000_000_000, year=2026)
    data, _ = chat(client, use, '회사000001 영업이익은?', financial('영업이익'), FakeRetriever([], corp='00000001'))
    assert '2025년 사업보고서' in data['answer']


@pytest.mark.parametrize('question,companies', [
    ('두산에너빌리티 영업이익은?', {'두산에너빌리티'}), ('KT&G 부채비율은?', {'KT&G'}), ('두산과 두산에너빌리티 영업이익 비교', {'두산', '두산에너빌리티'}),
    ('두산 영업이익은?', {'두산'}), ('KT영업이익은?', {'KT'}), ('KT와 KT&G 중 어디가 높아?', {'KT', 'KT&G'})])
def test_name_inside_longer_name_is_not_another_company(db_session, market, question, companies):
    with db_session() as db:
        for n, name in enumerate(('두산', '두산에너빌리티', 'KT', 'KT&G')):
            db.add(StockSector(base_date=BASE, stock_code=f'90000{n}', stock_name=name, market='KOSPI', sector_name=GOODS))
        db.commit()
        assert set(rights_burden.named_companies(db, db.get(Report, market), question)) == companies


# ---------- 회사 2곳 비교 ----------

PAIR = ('회사000001', '회사000003')


@pytest.mark.parametrize('stock', [None, '회사000001'])
def test_two_companies_are_compared(client, use, margin, stock):  # noqa: F811
    data, llm = chat(client, use, '회사000001 및 회사000003 중 누가 더 알차게 벌었어?', {**financial('영업이익률', names=PAIR), 'stock': stock},
                     FakeRetriever([chunk(1, 'press')], corp='00000001'))
    assert data['answer'].split('\n') == ['2025년 사업보고서(연결)의 영업이익률을 비교했어요.', '- 회사000001: 10.0%', '- 회사000003: 5.0%',
                                          '회사000001 쪽이 5.0%p 더 높아요.']
    assert [s['title'].split(' · ')[0] for s in data['sources']] == ['회사000001', '회사000003'] and len(llm.calls) == 1


def test_two_companies_debt_and_amount(client, use, margin):  # noqa: F811
    data, _ = chat(client, use, '회사000003과 회사000001의 부채비율과 영업이익을 비교해 줘', financial('부채비율', '영업이익', names=PAIR[::-1]))
    assert data['answer'].split('\n') == [
        '2025년 사업보고서(연결)의 부채비율을 비교했어요.', '- 회사000003: 50.0%', '- 회사000001: 150.0%', '회사000001 쪽이 100.0%p 더 높아요.',
        '2025년 사업보고서(연결)의 영업이익을 비교했어요.', '- 회사000003: 5원 흑자', '- 회사000001: 200억 원 흑자', '회사000001 쪽이 200억 원 더 많아요.']


@pytest.mark.parametrize('names', [('회사000001', '테슬라'), ('회사000001', '회사000003', '회사000005'), ('회사000001', '회사 000001')])
def test_comparison_needs_two_listed_companies(client, use, margin, names):  # noqa: F811
    '''찾지 못한 회사를 빼고 답하지 않음'''
    data, _ = chat(client, use, '영업이익률 비교해 줘', financial('영업이익률', names=names), FakeRetriever([], corp={}))
    assert '사업보고서' not in data['answer']


@pytest.mark.parametrize('first,second,expected', [
    (300_000_000, -500_000_000, '회사000001 쪽만 흑자예요.'), (-300_000_000, -500_000_000, '회사000003 쪽의 적자가 2억 원 더 커요.'),
    (300_000_000, 300_000_000, '두 회사가 같아요.')])
def test_profit_comparison_sentence(client, use, profit, compared, first, second, expected):  # noqa: F811
    profit(first)
    profit(second, corp_code='00000003')
    data, _ = chat(client, use, '회사000001과 회사000003 영업이익 비교해 줘', financial('영업이익', names=PAIR))
    assert data['answer'].split('\n')[-1] == expected


def test_profits_in_other_currencies_are_not_compared(client, use, profit, compared):  # noqa: F811
    profit(300_000_000)
    profit(500_000_000, corp_code='00000003', currency='USD')
    data, _ = chat(client, use, '회사000001과 회사000003 영업이익 비교해 줘', financial('영업이익', names=PAIR))
    assert '- 회사000003: 5억 달러 흑자' in data['answer'] and '통화가 달라' in data['answer'] and '더 많아요' not in data['answer']


def test_comparison_shows_different_reports(client, use, profit, compared, db_session):  # noqa: F811
    with db_session() as db:
        db.add(RawCorpCode(corp_code='00000002', corp_name='회사000002', stock_code='000002'))
        db.commit()
    profit(300_000_000)
    profit(500_000_000, corp_code='00000002', year=2024, fs_div='OFS')
    data, _ = chat(client, use, '회사000001과 회사000002 영업이익 비교해 줘', financial('영업이익', names=('회사000001', '회사000002')))
    assert '- 회사000001: 3억 원 흑자 (2025년 연결)' in data['answer'] and '- 회사000002: 5억 원 흑자 (2024년 별도)' in data['answer']
    assert data['answer'].endswith('차이는 참고로만 봐 주세요.')


def test_comparison_without_ratio(client, use, margin, db_session):  # noqa: F811
    with db_session() as db:
        db.scalars(select(RawFinancial).where(RawFinancial.corp_code == '00000001', RawFinancial.account_nm == '자본총계')).one().thstrm_amount = -200
        db.scalars(select(RawFinancial).where(RawFinancial.corp_code == '00000003', RawFinancial.account_nm == '매출액')).one().thstrm_amount = 0
        db.commit()
    data, _ = chat(client, use, '회사000001과 회사000003 부채비율과 영업이익률 비교해 줘', financial('부채비율', '영업이익률', names=PAIR))
    assert '- 회사000001: 자본총계가 0보다 작아' in data['answer'] and '- 회사000003: 매출액을 확인할 수 없어' in data['answer']
    assert '더 높아요' not in data['answer']


REVENUE_ROW = {'sj_div': 'IS', 'row_no': 1, 'account_id': 'ifrs-full_Revenue', 'account_nm': '매출액'}
NET_ROW = {'sj_div': 'IS', 'row_no': 20, 'account_id': 'ifrs-full_ProfitLoss', 'account_nm': '당기순이익(손실)'}


@pytest.mark.parametrize('now,before,expected', [
    (150_000_000_000, 100_000_000_000, ['1,500억 원이에요.', '전년(2024년) 1,000억 원보다 50.0% 늘었어요.']),
    (80_000_000_000, 100_000_000_000, ['800억 원이에요.', '전년(2024년) 1,000억 원보다 20.0% 줄었어요.']),
    (5, 0, ['5원이에요.', '전년(2024년) 0원보다 늘었어요.']), (5, 5, ['5원이에요.', '전년(2024년) 5원과 같았어요.']),
    (0, None, ['0원이에요.'])])
def test_company_revenue_uses_annual_report(client, use, profit, now, before, expected):  # noqa: F811
    profit(now, before, **REVENUE_ROW)
    profit(1, 1, **{**REVENUE_ROW, 'fs_div': 'OFS'})
    data, llm = chat(client, use, '회사000001은 얼마나 팔았어?', financial('매출'), FakeRetriever([chunk(1, 'press')], corp='00000001'))
    assert data['answer'].split('\n') == [f'회사000001의 매출은 2025년 사업보고서(연결) 기준 {expected[0]}', *expected[1:]]
    assert [s['url'][-14:] for s in data['sources']] == ['20260320000001'] and len(llm.calls) == 1


def test_operating_revenue_name_and_currency_are_shown(client, use, profit):  # noqa: F811
    profit(50_000, None, **{**REVENUE_ROW, 'account_id': '', 'account_nm': '영업수익', 'currency': 'USD'})
    data, _ = chat(client, use, '회사000001 매출은?', financial('매출'))
    assert data['answer'] == '회사000001의 매출(영업수익)은 2025년 사업보고서(연결) 기준 5만 달러예요.'


def test_company_net_income_uses_annual_report(client, use, profit):  # noqa: F811
    profit(-300_000_000, 200_000_000, **NET_ROW)
    profit(900_000_000, 200_000_000, **{**NET_ROW, 'row_no': 21, 'account_id': 'ifrs-full_ProfitLossBeforeTax', 'account_nm': '법인세비용차감전순이익(손실)'})
    data, _ = chat(client, use, '회사000001은 결국 얼마 남겼어?', financial('순이익'))
    assert data['answer'].split('\n') == ['회사000001의 순이익은 2025년 사업보고서(연결) 기준 3억 원 적자예요.',
                                          '전년(2024년)에는 2억 원 흑자였고, 적자로 바뀌었어요.']


def test_amounts_are_answered_in_statement_order(client, use, margin, profit):  # noqa: F811
    profit(7_000_000_000, None, **NET_ROW)
    data, _ = chat(client, use, '회사000001 순이익, 영업이익, 매출은?', financial('순이익', '영업이익', '매출'))
    assert [line.split(' 2025년')[0] for line in data['answer'].split('\n') if '사업보고서(연결)' in line] == ['회사000001의 매출은', '영업이익은', '순이익은']
    assert len(data['sources']) == 1


def test_missing_accounts(client, use, profit):  # noqa: F811
    '''매출액 항목이 없는 회사는 알려 주고, 순이익을 찾지 못하면 기존 순서로 진행'''
    profit(5)
    data, _ = chat(client, use, '회사000001 매출은?', financial('매출'), FakeRetriever([], corp='00000001'))
    assert data['answer'] == '회사000001의 매출은 확인할 수 없어요. 2025년 사업보고서에 매출액 항목이 없어요.'
    data, _ = chat(client, use, '회사000001 순이익은?', financial('순이익'), FakeRetriever([], corp='00000001'))
    assert '사업보고서' not in data['answer']


def test_two_companies_revenue_and_net_income(client, use, margin, profit):  # noqa: F811
    profit(-7, None, **NET_ROW)
    profit(-3, None, corp_code='00000003', **NET_ROW)
    data, _ = chat(client, use, '회사000001과 회사000003 매출이랑 순이익 비교', financial('매출', '순이익', names=PAIR))
    assert data['answer'].split('\n') == [
        '2025년 사업보고서(연결)의 매출을 비교했어요.', '- 회사000001: 2,000억 원', '- 회사000003: 100원', '회사000001 쪽이 2,000억 원 더 많아요.',
        '2025년 사업보고서(연결)의 순이익을 비교했어요.', '- 회사000001: 7원 적자', '- 회사000003: 3원 적자', '회사000001 쪽의 적자가 4원 더 커요.']


def test_compared_company_without_revenue(client, use, profit, compared):  # noqa: F811
    profit(100, None, **REVENUE_ROW)
    data, _ = chat(client, use, '회사000001과 회사000003 매출 비교', financial('매출', names=PAIR))
    assert data['answer'].split('\n')[1:] == ['- 회사000001: 100원', '- 회사000003: 사업보고서에 매출액 항목이 없어요']


def test_debt_ratio_and_margin_share_one_source(client, use, margin):  # noqa: F811
    data, _ = chat(client, use, '회사000001 부채비율과 영업이익률은?', financial('부채비율', '영업이익률'))
    assert '부채비율은 2025년 사업보고서 기준 150.0%' in data['answer'] and MARGIN[0] in data['answer'] and [s['n'] for s in data['sources']] == [1]


# ---------- 분류 LLM이 고른 회사와 항목 ----------

@pytest.mark.parametrize('raw', [
    None, [], {}, {'companies': [], 'metrics': ['영업이익']}, {'companies': [{'name': '가나'}], 'metrics': []}, {'companies': [{'name': '가나'}], 'metrics': ['배당']},
    {'companies': ['가나'], 'metrics': ['영업이익']}, {'companies': [{'name': ' '}], 'metrics': ['영업이익']}, {'companies': [{'name': '가나'}, None], 'metrics': ['영업이익']}])
def test_invalid_financial_filter_is_ignored(raw):
    assert parse_financial_filter(raw) is None


@pytest.fixture
def names(db_session, market):
    with db_session() as db:
        for code, name in (('005930', '삼성전자'), ('034730', 'SK'), ('000660', 'SK하이닉스'), ('005490', 'POSCO홀딩스'), ('036570', 'NC')):
            db.add(StockSector(base_date=BASE, stock_code=code, stock_name=name, market='KOSPI', sector_name=GOODS))
        db.commit()

    def find(name, official=None, code=None, former=None):
        with db_session() as db:
            stock = find_listed(db, db.get(Report, market), Company(name, official, code), (former or {}).get)
            return stock and stock.stock_name
    return find


def test_listed_company_is_found_by_checked_name(names):
    assert names('sk 하이닉스') == 'SK하이닉스' and names('㈜SK') == 'SK'
    assert names('포스코홀딩스', 'POSCO홀딩스') == 'POSCO홀딩스' and names('포스코') == 'POSCO홀딩스'
    assert names('엔씨소프트', former={'엔씨소프트': '036570'}) == 'NC'


def test_code_from_llm_is_used_only_with_similar_name(names):
    assert names('삼전', code='005930') == '삼성전자' and names('하닉', code='000660') == 'SK하이닉스'
    assert names('하닉', code='005930') is None and names('테슬라', code='005930') is None and names('전', code='005930') is None
    assert names('삼전', code='999999') is None


OPENED = Company('회사000001', '회사000001', '000001')


@pytest.mark.parametrize('companies,question,expected', [
    (['이 회사', '회사000003'], '이 회사와 회사000003 비교', ['회사000001', '회사000003']), (['회사000003'], '회사000003보다 높아?', ['회사000001', '회사000003']),
    (['회사000003'], '이 회사 영업이익률은?', ['회사000001']), (['회사000001'], '영업이익률은?', ['회사000001'])])
def test_open_stock_is_always_included(companies, question, expected):
    ask = with_open_stock(FinancialFilter(tuple(Company(c, None, None) for c in companies), ('영업이익률',)), question, OPENED, service.THIS_STOCK)
    assert [c.name for c in ask.companies] == expected


def test_company_name_with_excluded_word(client, use, profit, db_session):  # noqa: F811
    profit(52_789_167_779)
    with db_session() as db:
        db.get(StockSector, (BASE, '000001')).stock_name = '미래산업'
        db.commit()
    data, _ = chat(client, use, '미래산업 영업이익은?', financial('영업이익', names=['미래산업']), FakeRetriever([], corp='00000001'))
    assert '미래산업의 영업이익은 2025년' in data['answer']


@pytest.mark.parametrize('amount,currency,text', [
    (43_601_051_000_000, 'KRW', '43조 6,011억 원'), (999_999_999_999, 'KRW', '1조 원'), (4_492_321, None, '449만 원'),
    (482_437_000, 'USD', '4억 8,244만 달러'), (-9_245_487, 'KRW', '925만 원'), (5_000, 'KRW', '5,000원'), (2_000_000, 'JPY', '200만 JPY'),
])
def test_amount_text(amount, currency, text):
    assert amount_text(amount, currency) == text


def test_company_like_word_still_finds_companies(client, use, market, db_session):  # noqa: F811
    '''회사 이름과 같은 일반 낱말이 있어도 분류 결과에 회사가 없으면 산업군 질문으로 답함'''
    with db_session() as db:
        db.add(StockSector(base_date=BASE, stock_code='001680', stock_name='대상', market='KOSPI', sector_name='필수소비재'))
        db.commit()
    data, _ = chat(client, use, '대상 회사 중 유상증자 공시를 냈고 부채비율이 높은 곳은?')
    assert '산업군 이름을 적거나' in data['answer']


def test_battery_words_find_sector():
    names = [BATTERY, BIO, '자동차 및 부품']
    assert [pick_sector(names, asked) for asked in ('2차전지', '이차전지 산업', '2차 전지 업종', '우주 산업')] == [BATTERY] * 3 + [None]


# ---------- 공시 뒤 주가 ----------

@pytest.mark.parametrize('question,kinds', [
    ('유상증자 공시 뒤에 주가는 보통 어떻게 됐어?', ['유상증자']), ('전환사채 발행 공시 후 주가 수익률은 어땠어?', ['전환사채']),
    ('유상증자한 회사들은 그 뒤 주가가 올랐어 내렸어?', ['유상증자']), ('최대주주가 바뀐 뒤 주가는?', ['최대주주변경']),
    ('무상감자 이후 주가는 어땠어?', ['감자']), ('유상증자하면 주가가 왜 떨어져?', []), ('유상증자 후 권리락 주가 계산 방법', []),
    ('유상증자 공시 낸 회사는?', []), ('실적 발표 뒤 주가는 어땠어?', []), ('유상증자 뒤 주가가 오른 회사 알려 줘', []),
])
def test_asked_kinds(question, kinds):
    assert returns.asked_kinds(question) == kinds


def test_past_returns_replace_old_press(client, use, market, monkeypatch):  # noqa: F811
    asked = []

    def summary(db, kinds, cutoff):
        asked.append((kinds, cutoff))
        return {'유상증자': [SimpleNamespace(days=5, sample_count=1866, stock_median=-0.83, control_median=-0.47)]}

    monkeypatch.setattr(returns, 'summarize_periods', summary)
    question = '유상증자 공시 뒤에 주가는 보통 어떻게 됐어?'
    data, _ = chat(client, use, question, {'kind': 'concept'})
    assert '- 5거래일 뒤: 공시 종목 -0.83%, 같은 기간 비교 종목 -0.47% (1,866건)' in data['answer']
    assert '앞으로의 주가를 뜻하지 않아요' in data['answer'] and asked == [(['유상증자'], BASE)]
    # 회사 하나를 묻거나 매매를 묻는 질문은 전체 통계로 답하지 않음
    for route in ({'stock': '회사000001'}, {'advice': True}):
        chat(client, use, question, route, FakeRetriever([chunk(1, 'press')]))
    assert len(asked) == 1


# ---------- 종목·산업군 화면 링크 ----------

def open_pages(stocks=(), sectors=()):
    return {'open_pages': {'stocks': [{'name': name, 'official': None, 'code': None} for name in stocks], 'sectors': [s if isinstance(s, dict) else {'name': s, 'companies': []} for s in sectors]}}


def test_page_links_are_saved_with_the_turn(client, use, market):  # noqa: F811
    data, llm = chat(client, use, '회사000001이랑 배터리 산업 띄워 줘', open_pages(['회사000001'], [BATTERY]))
    assert data['answer_type'] == 'links' and data['answer'] == '아래 링크를 누르면 화면이 열려요.' and len(llm.calls) == 1
    assert data['links'] == [{'label': '회사000001 종목 리포트', 'path': '/reports/stocks/000001'},
                             {'label': f'{BATTERY} 산업군', 'path': f'/sectors/{quote(BATTERY, safe="")}'}]
    assert client.get('/api/chat/history').json()[-1]['links'] == data['links']


@pytest.fixture
def industries(db_session, market):
    '''회사 5곳의 산업군: 배터리 2곳, 제약 2곳, 나머지 1곳'''
    with db_session() as db:
        for code, name, sector in (('900001', '갑조선', BATTERY), ('900002', '을조선', BATTERY), ('900003', '갑약품', BIO), ('900004', '을약품', BIO), ('900005', '병상사', GOODS)):
            db.add(StockSector(base_date=BASE, stock_code=code, stock_name=name, market='KOSPI', sector_name=sector))
        db.commit()


@pytest.mark.parametrize('companies,expected', [
    (['갑조선', '을조선', '병상사'], [BATTERY]), (['갑조선', '을조선', '갑약품', '을약품'], [BATTERY, BIO]),  # 반씩 나뉘면 둘 다
    (['갑조선', '을조선', '갑조선', '없는회사'], [BATTERY]),
    (['갑조선'], []), (['갑조선', '갑약품', '병상사'], []), (['없는회사', '다른회사'], []), ([], [])])
def test_industry_is_linked_through_its_companies(client, use, industries, companies, expected):  # noqa: F811
    data, _ = chat(client, use, '선박 업종 띄워 줘', open_pages(sectors=[{'name': '선박', 'companies': companies}]), FakeRetriever([], corp={}))
    assert [link['label'] for link in data['links']] == [f'{name} 산업군' for name in expected]
    assert (f'선박: 대표 상장사가 {", ".join(expected)} 산업군에 속해 있어요.' if expected else '선박 화면은 찾지 못했어요') in data['answer']


def test_sector_name_is_used_before_companies(client, use, industries):  # noqa: F811
    data, _ = chat(client, use, '배터리 산업 띄워 줘', open_pages(sectors=[{'name': '배터리 산업', 'companies': ['갑약품', '을약품']}]))
    assert [link['label'] for link in data['links']] == [f'{BATTERY} 산업군'] and '대표 상장사' not in data['answer']


def test_name_in_several_sectors():
    names = ['IT 서비스', 'IT 하드웨어', '통신 서비스']
    assert named_sectors(names, 'IT 산업') == ['IT 서비스', 'IT 하드웨어'] and pick_sector(names, 'IT 산업') is None
    assert named_sectors(names, '산업') == [] and named_sectors(names, '통신') == ['통신 서비스']


def test_unknown_page_is_reported(client, use, market):  # noqa: F811
    data, _ = chat(client, use, '테슬라랑 회사000001 띄워 줘', open_pages(['테슬라', '회사000001']), FakeRetriever([], corp={}))
    assert '테슬라 화면은 찾지 못했어요' in data['answer'] and [link['label'] for link in data['links']] == ['회사000001 종목 리포트']
    data, _ = chat(client, use, '테슬라 띄워 줘', open_pages(['테슬라']), FakeRetriever([], corp={}))
    assert data['links'] == [] and data['answer'].startswith('테슬라 화면은 찾지 못했어요')


@pytest.mark.parametrize('raw', [None, [], {}, {'stocks': None, 'sectors': [' ', 3, {'name': ' '}, {'companies': ['회사000001']}]}, {'stocks': ['회사000001']}])
def test_invalid_open_pages_is_ignored(raw):
    assert parse_open_pages(raw) is None


def test_trading_question_has_no_page_link(client, use, market):  # noqa: F811
    data, _ = chat(client, use, '회사000001 사도 돼? 화면도 띄워 줘', {**open_pages(['회사000001']), 'stock': '회사000001'})
    assert data['answer_type'] == 'advice' and data['links'] == []
