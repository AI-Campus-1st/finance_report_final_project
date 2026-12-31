'''리포트 문맥을 지정한 챗봇 요청 검증'''

from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import select, text

from app.chat import prompts, service
from app.chat.events import EventAnswer
from app.chat.report import numbers_supported, report_chunks
from app.models import LlmUsage, Report, ReportClaim, RuleFinding
from tests.test_chat import FakeLLM, FakeRetriever, ROUTE_CONCEPT, ROUTE_FACT, chunk, use  # noqa: F401
from tests.test_report_detail import seed


class ReportLLM(FakeLLM):
    def __init__(self, report_answer):
        super().__init__(ROUTE_FACT, answer={'answer': '공시에서 확인했어요', 'citations': [1]})
        self.report_answer = report_answer

    def complete_json(self, system, messages, max_tokens):
        if system.startswith(prompts.ROUTER_SYSTEM):
            self.calls.append((system, messages))
            return self.route
        if system.endswith(prompts.REPORT_RULES):
            self.calls.append((system, messages))
            return self.report_answer
        return super().complete_json(system, messages, max_tokens)


def with_facts(db_session, kind='market', facts=('업종 등락률 -4.20%',), data_only=False):
    rid, _ = seed(db_session, kind, data_only=data_only)
    with db_session() as db:
        row = db.get(Report, rid)
        row.body = {**row.body, 'facts': list(facts)}
        db.commit()
    return rid


def ask_report(client, report_id, question='이 리포트에서 업종 등락률은 얼마야?'):
    return client.post('/api/chat', json={'report_id': report_id, 'question': question})


def test_cited_report_answer_without_embedding(client, use, db_session):
    rid = with_facts(db_session)
    llm, retriever = use(ReportLLM({'answer': '-4.2%예요 [1]', 'citations': [1, 2, 3]}), FakeRetriever([]))
    result = ask_report(client, rid)
    assert result.status_code == 200
    data = result.json()
    assert data['answer'] == '-4.2%예요' and data['answer_type'] == 'report'
    assert [c['source_type'] for c in data['sources']] == ['report', 'disclosure', 'web']
    report, filing, article = data['sources']
    assert report['url'] == ''
    assert filing['published_at'] == '2026-12-29' and filing['url'].endswith('rcpNo=20261229000001')
    assert article['published_at'] == '' and article['url'] == 'https://example.com/news/1'
    assert retriever.searched == []
    assert '-4.20%' in llm.calls[1][1][0]['content']
    assert '시장 리포트' in llm.calls[0][0]


@pytest.mark.parametrize('answer,citations', [
    ('등락률은 -4.20%예요', [99]),
    ('등락률은 +4.20%예요', [1]),
    ('등락률은 -4.20%p예요', [1]),
    ('등락률은 -4.20%예요', [3]),
    ('', []),
])
def test_missing_citation_or_changed_value_falls_back(client, use, db_session, answer, citations):
    rid = with_facts(db_session)
    use(ReportLLM({'answer': answer, 'citations': citations}), FakeRetriever([chunk(1, 'disclosure')], corp='00000001'))
    data = ask_report(client, rid).json()
    assert data['answer_type'] == 'answer'
    assert data['sources'][0]['source_type'] == 'disclosure'


def test_missing_report_checked_before_quota(client, use, db_session):
    llm, _ = use(ReportLLM({}), FakeRetriever([]))
    response = ask_report(client, 404)
    assert response.status_code == 404 and response.json()['error']['code'] == 'REPORT_NOT_FOUND'
    with db_session() as db:
        assert db.scalar(select(LlmUsage)) is None
    assert llm.calls == []


def test_legacy_report_uses_existing_search(client, use, db_session):
    rid = with_facts(db_session, facts=())
    llm, _ = use(ReportLLM({}), FakeRetriever([chunk(1, 'disclosure')], corp='00000001'))
    assert ask_report(client, rid).json()['answer_type'] == 'answer'
    assert [system for system, _ in llm.calls[1:]] == [prompts.ANSWER_SYSTEM]


def test_advice_keeps_refusal_for_report(client, use, db_session):
    rid = with_facts(db_session, kind='sector', data_only=True)
    llm, _ = use(ReportLLM({'answer': '저장된 등락률은 -4.20%예요', 'citations': [1]}), FakeRetriever([]))
    result = ask_report(client, rid, '이 종목 지금 사도 돼?')
    data = result.json()
    assert data['answer_type'] == 'advice' and data['answer'].startswith(prompts.ADVICE_NOTICE)
    assert llm.calls[1][0].startswith(prompts.ADVICE_SYSTEM)


MARKET_FACTS = """KOSPI 5,246.43, 전 거래일 대비 +0.44%
KOSDAQ 737.23, 전 거래일 대비 -0.45%
국고채 3년 금리 3.456%, 직전 발표일 대비 -0.007%p
국고채 10년 금리 3.642%, 직전 발표일 대비 -0.018%p
최근 1개월 수익률 +9.39%, 시장 대비 -2.06%p"""


def source(content):
    return [replace(chunk(1, 'report'), content=content)]


@pytest.mark.parametrize('answer', [
    '3년은 3.456%로 0.007%p 내렸고, 10년은 3.642%로 0.018%p 내렸어요',
    '3년은 0.007%p, 10년은 0.018%p 하락했어요',
    '3년과 10년이 각각 0.007%p와 0.018%p 떨어졌어요',
    '10년 금리는 0.018%p 더 낮아졌어요',
    '3년 금리는 -0.007%p 하락했어요',
    'KOSPI는 0.44% 올랐고 KOSDAQ은 0.45% 내렸어요',
    '금리는 3.456%로 내렸어요',
    '시장보다 2.06%p 부진해 약한 편이에요',
    '수익률은 9.39%, 시장 대비로는 2.06%p 낮았어요',
    '수익률 9.39%보다 낮아요',
])
def test_falling_words_match_negative_facts(answer):
    assert numbers_supported(answer, source(MARKET_FACTS))


@pytest.mark.parametrize('answer', [
    '3년 금리는 0.007%p 올랐어요',
    '3년 금리 변동은 0.007%p예요',
    '3년은 0.007%p, 10년은 0.018%p 상승했어요',
    '3년 금리는 0.008%p 내렸어요',
    '3년 금리는 0.007% 내렸어요',
    'KOSPI는 0.44% 내렸어요',
    'KOSPI는 0.44%, KOSDAQ은 0.45% 내렸어요',
])
def test_wrong_direction_or_value_is_rejected(answer):
    assert not numbers_supported(answer, source(MARKET_FACTS))


def test_falling_words_in_source_match_signed_answer():
    chunks = source('매출은 전년보다 12.5% 감소')
    assert numbers_supported('매출은 -12.5%예요', chunks)
    assert numbers_supported('매출은 12.5% 줄었어요', chunks)


def test_worded_fall_is_answered_from_report(client, use, db_session):
    rid = with_facts(db_session)
    use(ReportLLM({'answer': '업종은 4.20% 내렸어요', 'citations': [1]}), FakeRetriever([]))
    assert ask_report(client, rid).json()['answer_type'] == 'report'


@pytest.mark.parametrize('answer,supported', [
    ('12월 24일 기준 회사는 5곳이에요', True),
    ('2026년 12월 24일 기준 회사는 5개예요', True),
    ('12월 23일 기준 회사는 5곳이에요', False),
    ('2025년 12월 24일 기준 회사는 5곳이에요', False),
    ('12월 24일 기준 회사는 6곳이에요', False),
    ('12월 24일 기준 공시는 5건이에요', False),
])
def test_date_without_year_and_company_count(answer, supported):
    assert numbers_supported(answer, source('시세 기준일 2026-12-24\n주의할 내용이 있는 회사가 5개예요')) is supported


@pytest.mark.parametrize('route,used', [(ROUTE_CONCEPT, True), (ROUTE_FACT, False)])
def test_concept_question_gets_glossary_with_report(client, use, db_session, route, used):
    '''개념 질문은 리포트와 함께 사전 풀이도 근거로 넣고 출처로 표시. 사실 질문은 리포트만'''
    rid = with_facts(db_session)
    llm = ReportLLM({'answer': '빚 상환 부담이 커질 수 있어요', 'citations': [4 if used else 1]})
    llm.route = route
    use(llm, FakeRetriever([], glossary=[chunk(30, key='glossary:부채비율:a')]))
    data = ask_report(client, rid, '부채비율이 높으면 왜 조심해야 해?').json()
    assert data['answer_type'] == 'report'
    assert [c['source_type'] for c in data['sources']] == ['glossary' if used else 'report']
    assert ('근거 내용 30' in llm.calls[1][1][0]['content']) == used


SECTOR = '배터리 및 전기 장비'
ROUTE_MARKET = {'topic': 'finance', 'advice': False, 'kind': 'fact', 'stock': None, 'search_query': '업종 등락률', 'sectors': []}


def ask_default(client, question='오늘 시장 어땠어?'):
    return client.post('/api/chat', json={'question': question}).json()


def use_default(use, route, answer='업종 등락률은 -4.20%예요', citations=(1,), retriever=None):
    llm = ReportLLM({'answer': answer, 'citations': list(citations)})
    llm.route = {**ROUTE_MARKET, **route}
    return use(llm, retriever or FakeRetriever([]))


def used_report(llm):
    return any(system.endswith(prompts.REPORT_RULES) for system, _ in llm.calls)


def test_question_without_report_uses_latest_market(client, use, db_session):
    with_facts(db_session)
    llm, retriever = use_default(use, {})
    data = ask_default(client)
    assert data['answer_type'] == 'report' and data['sources'][0]['source_type'] == 'report'
    assert retriever.searched == []
    router = llm.calls[0][0]
    assert SECTOR in router and '열어 본 리포트' not in router


def test_sector_in_question_adds_its_latest_report(client, use, db_session):
    with_facts(db_session)
    with_facts(db_session, kind='sector', facts=('산업군 값 +7.70%',))
    llm, _ = use_default(use, {'sectors': [SECTOR, '없는 산업군']}, answer='산업군 값은 +7.70%예요')
    assert ask_default(client, '배터리 산업 요즘 어때?')['answer_type'] == 'report'
    evidence = llm.calls[1][1][0]['content']
    assert evidence.index(f'대상: {SECTOR}') < evidence.index('대상: 시장 전체')


def test_stock_report_evidence_names_the_stock():
    report = Report(report_id=1, kind='stock', headline='가나전자 종목 리포트', report_date=date(2026, 12, 30),
                    base_date=date(2026, 12, 28), body={'stock_name': '가나전자', 'facts': ['종가 1,000원']})
    assert report_chunks(report, [])[0].content.startswith('대상: 가나전자\n')


@pytest.mark.parametrize('kind,member', [('sector', True), ('market', False)])
def test_evidence_tells_membership_and_list_range(kind, member):
    '''산업군 리포트의 회사 소속과, 목록이 전체인지 일부인지를 근거에 표시'''
    report = Report(report_id=1, kind=kind, sector_name=SECTOR if member else None, headline='리포트',
                    report_date=date(2026, 12, 30), base_date=date(2026, 12, 28), body={'facts': ['근거']})
    claims = [ReportClaim(rule=rule, text='', evidence=[], values=values) for rule, values in [
        ('event_surge', {'count': 7, 'items': [{}] * 5}), ('audit_risk', {'count': 5, 'items': [{}] * 5}),
        ('stock_move', {}), ('없는 규칙', {'count': 3, 'items': [{}]})]]
    lines = report_chunks(report, claims)[0].content.split('\n')
    assert (f'아래에 나온 회사는 모두 {SECTOR} 산업군 소속' in lines) == member
    assert [line for line in lines if line.startswith('목록 범위')] == [
        '목록 범위: 평소보다 늘어난 공시(산업군과 공시 종류별) 전체 7개 중 5개만 표시. 나머지 2개는 리포트에 없음',
        '목록 범위: 감사보고서에 주의할 내용이 있는 회사 전체 5개를 모두 표시']
    assert numbers_supported('전체 7개 중 5개이고 나머지 2개는 확인할 수 없어요', report_chunks(report, claims))


def test_market_evidence_names_strongest_and_weakest_of_the_day():
    sectors = [{'sector_name': name, 'median_1d': value} for name, value in
               [('가', -1.98), ('나', 0.1), ('다', None), ('라', -1.98)]]
    report = Report(report_id=1, kind='market', headline='리포트', report_date=date(2026, 12, 30),
                    base_date=date(2026, 12, 28), body={'facts': ['근거'], 'sectors': sectors})
    lines = report_chunks(report, [])[0].content.split('\n')
    assert '하루 중앙값이 가장 높은 산업군: 나 +0.10%' in lines
    assert '하루 중앙값이 가장 낮은 산업군: 가, 라 -1.98%' in lines


def test_sector_return_names_the_sector():
    '''회사의 수익률로 읽지 않게 산업군 이름을 붙이고, 회사가 적힌 문장은 그대로 둠'''
    facts = ['최근 3개월 수익률 -34.62%, 시장 대비 -10.64%p', '가나전자 바이 의견, 최근 1개월 수익률 -2.90%, 시장 +4.05%']
    report = Report(report_id=1, kind='sector', sector_name=SECTOR, headline='리포트', report_date=date(2026, 12, 30),
                    base_date=date(2026, 12, 28), body={'facts': facts})
    lines = report_chunks(report, [])[0].content.split('\n')
    assert f'{SECTOR} 산업군의 {facts[0]}' in lines and facts[1] in lines
    assert facts[0] not in lines


def test_rate_evidence_shows_previous_and_current_value():
    rates = [{'name': '국고채 3년', 'value': 3.47, 'change': 0.014, 'date': '2026-12-28'},
             {'name': '국고채 10년', 'value': 3.627, 'change': -0.015, 'date': '2026-12-28'}]
    facts = ['국고채 3년 금리 3.470%, 직전 발표일 대비 +0.014%p', '국고채 10년 금리 3.627%, 직전 발표일 대비 -0.015%p']
    report = Report(report_id=1, kind='market', headline='리포트', report_date=date(2026, 12, 30),
                    base_date=date(2026, 12, 28), body={'facts': facts, 'market': {'rates': rates}})
    chunks = report_chunks(report, [])
    lines = chunks[0].content.split('\n')
    assert '국고채 3년 금리: 직전 발표일 3.456% → 2026-12-28 3.470% (+0.014%p)' in lines
    assert '국고채 10년 금리: 직전 발표일 3.642% → 2026-12-28 3.627% (-0.015%p)' in lines
    assert numbers_supported('3년은 3.456%에서 3.470%로 0.014%p 올랐고, 10년은 3.642%에서 3.627%로 0.015%p 내렸어요', chunks)
    assert not numbers_supported('10년은 3.627%로 0.015%p 올랐어요', chunks)


def test_sector_without_report_uses_market(client, use, db_session):
    with_facts(db_session)
    llm, _ = use_default(use, {'sectors': [SECTOR]})
    assert ask_default(client, '배터리 산업 요즘 어때?')['answer_type'] == 'report'
    assert f'대상: {SECTOR}' not in llm.calls[1][1][0]['content']


@pytest.mark.parametrize('question,route', [
    ('부채비율이 높으면 왜 조심해야 해?', {'kind': 'concept'}),
    ('가나전자 최근 공시 알려 줘', {'stock': '가나전자'}),
    ('가나전자 지금 사도 돼?', {'stock': '가나전자', 'advice': True}),
])
def test_term_and_company_filing_questions_skip_default_report(client, use, db_session, question, route):
    with_facts(db_session)
    llm, _ = use_default(use, route, retriever=FakeRetriever([chunk(1, 'disclosure'), chunk(2, 'press')], corp='00000001'))
    assert ask_default(client, question)['answer_type'] in ('answer', 'advice')
    assert not used_report(llm)


def test_unanswered_default_report_falls_back_to_search(client, use, db_session):
    with_facts(db_session)
    llm, retriever = use_default(use, {}, answer='', citations=(), retriever=FakeRetriever([chunk(1, 'press')]))
    assert ask_default(client, '공매도는 언제 재개됐어?')['answer_type'] == 'answer'
    assert used_report(llm) and retriever.searched


def test_unanswered_default_advice_still_searches(client, use, db_session):
    with_facts(db_session)
    use_default(use, {'advice': True}, answer='', citations=(), retriever=FakeRetriever([chunk(1, 'press')]))
    data = ask_default(client, '지금 주식 사도 돼?')
    assert data['answer_type'] == 'advice' and data['answer'].startswith(prompts.ADVICE_NOTICE)
    assert data['sources'][0]['source_type'] == 'press'


@pytest.mark.parametrize('sectors,expected', [([SECTOR], SECTOR), ([], None)])
def test_event_lookup_without_open_report(client, use, db_session, monkeypatch, sectors, expected):
    '''산업군을 sectors에만 적은 조건 조회도 전체가 아닌 그 산업군으로 계산'''
    with_facts(db_session)
    seen = []

    def lookup(db, report, filters):
        seen.append((report.kind, filters.sector))
        return EventAnswer('총 0건이에요.', [], [])

    monkeypatch.setattr(service, 'answer_events', lookup)
    use_default(use, {'sectors': sectors, 'event_filter': {'sector': None, 'event_types': ['유상증자'], 'months': 1}},
                answer='', citations=())
    assert ask_default(client, '최근 한 달 유상증자한 회사는?')['answer_type'] == 'events'
    assert seen == [('market', expected)]


def test_two_sectors_are_not_counted_as_all(client, use, db_session, monkeypatch):
    with_facts(db_session)
    with db_session() as db:
        names = [s['sector_name'] for s in db.scalar(select(Report)).body['sectors']][:2]
    assert len(names) == 2
    monkeypatch.setattr(service, 'answer_events', lambda *_: pytest.fail('전체 건수로 조회함'))
    use_default(use, {'sectors': names, 'event_filter': {'sector': None, 'event_types': ['유상증자'], 'months': 1}},
                answer='', citations=())
    assert ask_default(client, '두 산업군에서 유상증자한 회사는?')['answer_type'] == 'no_evidence'



def rights_finding(row, filing_date, *, seq=1, **override):
    funding, financial, code = '20261228000001', '20260329000002', '005930'
    values = {
        'fiscal_year': 2025, 'debt_ratio': 185.25, 'capital_impaired': False,
        'rank_fraction': 0.9, 'rank_threshold': 0.75, 'funding_months': 6,
        'debt_inputs': {
            name: {'amount': amount, 'rcept_no': financial, 'currency': 'KRW', 'fs_div': 'CFS'}
            for name, amount in [('liabilities', '185250'), ('equity', '100000')]
        },
    }
    evidence = [
        {'type': 'disclosure', 'role': 'funding', 'stock_code': code, 'event_type': '유상증자',
         'event_date': '2026-12-28', 'rcept_no': funding},
        {'type': 'disclosure', 'role': 'financial', 'stock_code': code, 'rcept_no': financial},
    ]
    attributes = dict(base_date=row.base_date, filing_date=filing_date, seq=seq,
                      rule='financial_burden', sector_name=row.sector_name, stock_code=code, stock_name='표본회사',
                      values=values, evidence=evidence, criteria='표본 규칙', rule_version='표본')
    return RuleFinding(**(attributes | override))


def test_rights_burden_reuses_sector_report_evidence(client, use, db_session):
    rid = with_facts(db_session, kind='sector')
    with db_session.begin() as db:
        report = db.get(Report, rid)
        report.body = {**report.body, 'filing_date': '2026-12-28'}
        db.add(rights_finding(report, date(2026, 12, 28)))
        db.execute(text('CREATE TABLE raw_disclosures (rcept_no text, report_nm text)'))
        db.execute(text("INSERT INTO raw_disclosures VALUES "
                        "('20261228000001', '유상증자 결정'), ('20260329000002', '사업보고서')"))

    llm, retriever = use(ReportLLM({}), FakeRetriever([]))
    question = '이 산업군에서 최근 6개월 유상증자 공시를 냈고 부채비율 상위 25%인 회사는?'
    response = ask_report(client, rid, question)
    assert response.status_code == 200
    answer = response.json()
    assert answer['answer_type'] == 'events'
    assert '1곳' in answer['answer'] and '부채비율 185.25%' in answer['answer']
    detail = client.get(f'/api/reports/{rid}').json()
    snapshot = detail['body']['rights_burden']
    assert [s['url'].split('=')[-1] for s in answer['sources']] == [
        e['rcept_no'] for e in snapshot['matches'][0]['evidence']]
    assert [s['title'] for s in answer['sources']] == ['유상증자 결정', '사업보고서']
    assert '유상증자' in detail['suggested_questions'][0]
    unsupported = ask_report(client, rid, question.replace('6개월', '3개월')).json()
    assert not unsupported['sources'] and '최근 6개월' in unsupported['answer']
    after = ask_report(client, rid, '유상증자 후 부채비율이 높은 회사는 어디야?').json()
    assert not after['sources'] and '전후의 부채비율 변화' in after['answer']
    assert llm.calls == [] and retriever.searched == []


def test_rights_burden_shows_quarter_end(client, use, db_session):
    '''분기보고서로 판단한 부채비율은 사업연도 대신 기준 시점을 표시'''
    rid = with_facts(db_session, kind='sector')
    with db_session.begin() as db:
        report = db.get(Report, rid)
        report.body = {**report.body, 'filing_date': '2026-12-28'}
        row = rights_finding(report, date(2026, 12, 28))
        row.values = {**row.values, 'fiscal_year': 2026, 'balance_date': '2026년 9월 말'}
        db.add(row)
        db.execute(text('CREATE TABLE raw_disclosures (rcept_no text, report_nm text)'))
    use(ReportLLM({}), FakeRetriever([]))
    answer = ask_report(client, rid, '이 산업군에서 최근 6개월 유상증자 공시를 냈고 부채비율 상위 25%인 회사는?').json()
    assert '표본회사 · 2026년 9월 말 부채비율 185.25%' in answer['answer']
    assert client.get(f'/api/reports/{rid}').json()['body']['rights_burden']['matches'][0]['balance_date'] == '2026년 9월 말'


@pytest.mark.parametrize('broken', ['company', 'funding_date', 'financial_date', 'ratio', 'currency', 'scope', 'rank'])
def test_rights_burden_rejects_unverified_paths(db_session, broken):
    from app.chat.rights_burden import verified_sources

    rid = with_facts(db_session, kind='sector')
    with db_session() as db:
        row = rights_finding(db.get(Report, rid), date(2026, 12, 28))
        one, two = row.evidence
        if broken == 'company':
            one['stock_code'] = '000660'
        elif broken == 'funding_date':
            one['rcept_no'] = '20261229000001'
        elif broken == 'financial_date':
            two['rcept_no'] = '20261229000002'
            for operand in row.values['debt_inputs'].values():
                operand['rcept_no'] = two['rcept_no']
        elif broken == 'ratio':
            row.values['debt_ratio'] = 186
        elif broken == 'currency':
            row.values['debt_inputs']['equity']['currency'] = 'USD'
        elif broken == 'scope':
            row.values['debt_inputs']['equity']['fs_div'] = 'OFS'
        else:
            row.values['rank_fraction'] = 0.75
        assert not verified_sources(row, [one])


def test_rights_burden_does_not_use_later_finding_snapshot(client, use, db_session):
    rid = with_facts(db_session, kind='sector')
    with db_session.begin() as db:
        report = db.get(Report, rid)
        report.body = {**report.body, 'filing_date': '2026-12-28'}
        db.add(rights_finding(report, date(2026, 12, 29)))
    llm, _ = use(ReportLLM({}), FakeRetriever([]))
    answer = ask_report(client, rid, '유상증자 공시가 있고 부채비율이 높은 회사는 어디야?').json()
    assert '해당 기준일' in answer['answer'] and answer['sources'] == [] and llm.calls == []


def test_rights_burden_legacy_snapshot_reports_missing_data(client, use, db_session):
    rid = with_facts(db_session, kind='sector')
    llm, _ = use(ReportLLM({}), FakeRetriever([]))
    data = ask_report(client, rid, '이 업종의 유상증자 공시와 재무 부담에 해당되는 회사는 어디야?').json()
    assert '근거가 없어요' in data['answer'] and data['sources'] == [] and llm.calls == []


SECTOR_NAMES = ['IT 서비스', 'IT 하드웨어', '기업 서비스', '반도체 및 디스플레이', '배터리 및 전기 장비', '소재', '자본재',
                '자유소비재', '제약 및 바이오', '필수소비재']


@pytest.mark.parametrize('asked,expected', [
    ('배터리 산업에서', ['배터리 및 전기 장비']),
    ('배터리 회사 중', ['배터리 및 전기 장비']),
    ('배터리및전기장비 산업군에서', ['배터리 및 전기 장비']),
    ('반도체 장비 업종에서', ['반도체 및 디스플레이']),
    ('제약사 중', ['제약 및 바이오']),
    ('IT 하드웨어에서', ['IT 하드웨어']),
    ('이 산업군에서', []),
    ('해당 업종의 기업 중', []),
    ('', []),
    ('2차전지 산업에서', ['배터리 및 전기 장비']),
    ('이차 전지 업종에서', ['배터리 및 전기 장비']),
    ('우주 산업에서', None),      # 이름에 없는 말
    ('IT 산업에서', None),        # 둘 이상에 들어 있는 말
    ('소비재 업종에서', None),
    ('전체 산업군에서', None),
])
def test_rights_burden_sector_asked_in_question(asked, expected):
    from app.chat.rights_burden import asked_sectors
    assert asked_sectors(f'{asked} 유상증자 공시를 냈고 산업군 부채비율 상위 25%인 회사는?', SECTOR_NAMES) == expected


def test_rights_burden_does_not_answer_with_opened_sector(client, use, db_session):
    '''다른 산업군을 줄여 쓰거나 찾을 수 없는 이름으로 물으면 열어 둔 산업군의 회사를 답하지 않음'''
    rid = with_facts(db_session, kind='sector')
    with db_session.begin() as db:
        report = db.get(Report, rid)
        opened = report.sector_name
        report.body = {**report.body, 'filing_date': '2026-12-28'}
        db.add(rights_finding(report, date(2026, 12, 28)))
        db.execute(text('CREATE TABLE raw_disclosures (rcept_no text, report_nm text)'))
        db.add(Report(report_date=report.report_date, base_date=report.base_date, kind='market', headline='시장', summary=[],
                      body={'sectors': [{'sector_name': n} for n in dict.fromkeys([opened, *SECTOR_NAMES])]},
                      status='data_only', rule_version='표본'))
    other = next(n for n in ('배터리 및 전기 장비', '반도체 및 디스플레이') if n != opened)
    use(ReportLLM({}), FakeRetriever([]))
    question = ' 유상증자 공시를 냈고 부채비율이 높은 회사는?'
    assert '표본회사' in ask_report(client, rid, '이 산업군에서' + question).json()['answer']
    for asked, expected in [(other.split()[0] + ' 산업에서', other), ('우주 산업에서', '어느 산업군인지')]:
        answer = ask_report(client, rid, asked + question).json()['answer']
        assert expected in answer and '표본회사' not in answer
