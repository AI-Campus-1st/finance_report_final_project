'''리포트 문맥을 지정한 챗봇 요청 검증'''

import pytest
from sqlalchemy import select

from app.chat import prompts
from app.models import LlmUsage, Report
from tests.test_chat import FakeLLM, FakeRetriever, ROUTE_FACT, chunk, use  # noqa: F401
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
