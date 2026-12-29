'''리포트 문맥을 지정한 챗봇 요청 검증'''

from dataclasses import replace

import pytest
from sqlalchemy import select

from app.chat import prompts
from app.chat.report import numbers_supported
from app.models import LlmUsage, Report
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
