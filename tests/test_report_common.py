'''리포트 문장 작성·검사·묶기 테스트 (네트워크·DB 없음, LLM은 가짜 클라이언트)'''
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

PIPELINE = Path(__file__).resolve().parents[1] / 'pipeline'
sys.path[:0] = [str(PIPELINE / name) for name in ('collect', 'process', 'llm')]
import report_common as common  # noqa: E402

SECTOR = '반도체 및 디스플레이'
STOCKS = {'A': {'market_cap': 3e12}, 'B': {'market_cap': 2e12}, 'C': {'market_cap': 1e12}}


def finding(rule, code=None, name=None, evidence=None, **values):
    stock = {'stock_code': code, 'stock_name': name} if code else {}
    return {'rule': rule, 'sector_name': SECTOR, **stock, 'values': values,
            'evidence': [{'type': 'disclosure', 'rcept_no': f'{rule}{code}'}] if evidence is None else evidence}


def move(code, name, change):
    return finding('stock_move', code, name, change=change, sector_median=0.41)


def burden(code, name, ratio):
    return finding('financial_burden', code, name, fiscal_year=2025, debt_ratio=ratio, capital_impaired=False, sector_cutoff=100.0)


FINDINGS = [
    burden('B', '다라화학', 181.13), burden('A', '가나전자', 29.94), move('C', '마바3S', -10.29), move('A', '가나전자', 12.37),
    finding('event_surge', event_type='전환사채', recent=8, monthly_average=2.58),
    finding('opinion_gap', 'A', '가나전자', opinion='매수', return_1m=-16.79, market_return_1m=-5.89),
]


def make_draft(findings=FINDINGS):
    trend = {'median_1d': 0.41, **{f'{k}_{m}m': v for m in (1, 3, 6) for k, v in (('return', -8.92), ('excess', -3.8), ('median', -5.07))}}
    return {'kind': 'sector', 'sector_name': SECTOR, 'base_date': '2026-12-02', 'claims': common.group_claims(findings, STOCKS),
            'names': ['가나전자', '다라화학', '마바3S', '레이', '바사제약', SECTOR],
            'body': {'trend': trend, 'events': {'전환사채': {'recent': 8, 'monthly_average': 2.58}}, 'fiscal_year': 2025,
                     'leaders': [{'stock_name': '가나전자', 'revenue_growth': 10.88, 'op_margin': None, 'debt_ratio': 29.94}]}}


DRAFT = make_draft()
TEXTS = ['가나전자는 +12.37%, 마바3S는 -10.29%로 크게 움직였어요', '전환사채 공시가 최근 1개월 8건으로 월평균 2.58건보다 많아요',
         '가나전자는 매수 의견과 달리 최근 1개월 -16.79%예요', '부채비율이 산업군 상위 25%이고 최근 6개월에 자금 조달 공시를 낸 회사는 2개이고, 다라화학은 181.13%예요']


def written(texts=TEXTS, **change):
    return {'headline': f'{SECTOR}, 최근 1개월 8.92% 하락했어요', 'summary': ['시장보다 3.80%p 낮아요'], 'claims': list(texts), **change}


def test_group_claims_by_rule():
    assert [c['rule'] for c in DRAFT['claims']] == ['stock_move', 'event_surge', 'opinion_gap', 'financial_burden']
    assert [c['tone'] for c in DRAFT['claims']] == ['neutral', 'neutral', 'neutral', 'negative']
    burden_claim = DRAFT['claims'][3]
    assert burden_claim['values']['count'] == 2 and [i['stock_code'] for i in burden_claim['values']['items']] == ['A', 'B']
    assert [e['rcept_no'] for e in burden_claim['evidence']] == ['financial_burdenA', 'financial_burdenB']


def test_group_claims_limits():
    turns = [finding('earnings_turn', str(n), f'회사{n}', fiscal_year=2025, turn='흑자 전환' if n % 3 else '적자 전환') for n in range(9)]
    audit = finding('audit_risk', 'A', '가나전자', fiscal_year=2025, opinions=['의견거절'], going_concern=True)
    together = finding('sector_move', sector_median=3.0, market_median=0.2, same_direction=4, stock_count=5)
    claims = common.group_claims([*FINDINGS, *turns, audit, together], STOCKS)
    assert len(claims) == 6 and 'stock_move' not in {c['rule'] for c in claims}
    turn = next(c for c in claims if c['rule'] == 'earnings_turn')
    assert (turn['values']['count'], turn['values']['to_profit'], turn['values']['to_loss']) == (9, 6, 3)
    assert len(turn['values']['items']) == len(turn['evidence']) == 5
    assert common.claim_text(turn) == '2025년 영업이익이 흑자로 바뀐 회사는 6개, 적자로 바뀐 회사는 3개예요'
    assert common.claim_text(claims[-1]).endswith('감사의견 의견거절 1개, 계속기업 불확실성 1개')
    assert claims[0]['tone'] == 'positive'


def test_pick_evidence_prefers_disclosures_and_alternates():
    price = {'type': 'price', 'date': '2026-12-02'}
    found = [move('A', '가', 1), move('B', '나', 1)]
    found[0]['evidence'] = [price, {'type': 'disclosure', 'rcept_no': '1'}, {'type': 'disclosure', 'rcept_no': '2'}]
    found[1]['evidence'] = [price]
    assert [(e['stock_code'], e.get('rcept_no')) for e in common.pick_evidence(found)] == [('A', '1'), ('B', None), ('A', '2'), ('A', None)]


def test_check_accepts_correct_text():
    common.check(DRAFT, written())
    common.check(DRAFT, written(summary=['다라화학 부채비율은 약 181%예요', '가나전자는 12.37% 올랐어요', '마바3S는 10.29% 떨어졌어요']))


def test_check_accepts_headline_with_period():
    common.check(DRAFT, written(headline='가나전자 하루 강세'))


def test_check_accepts_default_sentences():
    default = common.default_written(DRAFT)
    assert default['status'] == 'data_only'
    common.check(DRAFT, default)


@pytest.mark.parametrize(('rule', 'lead', 'fields'), [
    ('sector_move', '산업군 전체가 같은 방향으로 움직였어요',
     {'sector_median': 7.44, 'market_median': 3.97, 'stock_count': 212, 'same_direction': 189}),
    ('stock_move', '산업군보다 크게 움직인 종목이 12개 있어요',
     {'change': 13.76, 'sector_median': 5.39}),
    ('opinion_gap', '증권사 의견과 최근 1개월 흐름이 다른 대상이 12개 있어요',
     {'opinion': '바이', 'return_1m': -27.15, 'market_return_1m': -20.66}),
])
def test_default_claim_keeps_whole_examples_within_limit(rule, lead, fields):
    items = [{'stock_name': f'가상예시대형회사{n}', 'sector_name': f'가상산업군이름을길게준예시{n}', **fields}
             for n in range(1, 4)]
    claim = {'rule': rule, 'values': {'count': 12, 'items': items}, 'evidence': [{'rcept_no': '20261202000001'}]}
    lines = [common.item_line(rule, item) for item in items]
    assert len(lead + ': ' + '; '.join(lines)) > common.LINE_MAX

    sentence = common.claim_text(claim)
    examples = sentence.removeprefix(lead + ': ').split('; ')
    assert sentence.startswith(lead + ': ')
    assert examples == lines[:len(examples)] and 0 < len(examples) < len(lines)
    assert len(sentence) <= common.LINE_MAX
    assert common.claim_lines(claim)[1:] == lines
    assert len(claim['evidence']) == 1


@pytest.mark.parametrize('text', [
    '산업군 1개월 수익률은 -8.5%예요',              # 틀린 숫자
    '산업군 1개월 수익률은 8.92% 상승했어요',        # 방향 반대
    '산업군 1개월 수익률은 8.92%예요',              # 부호 누락
    '시장보다 3.80%p 높아요',                       # 차이 방향 반대
    '가나전자 부채비율은 181.13%예요',              # 다른 회사의 값
    '전환사채 공시가 7건이에요',                    # 틀린 개수
    '전환사채 공시가 월평균 3건이에요',             # 개수는 반올림 불가
    '바사제약도 약세예요',                          # 사실에 없는 회사
    '가나전자와 마바3S는 산업군과 다른 방향이에요',  # 가나전자는 같은 방향
    '부채비율이 높은 회사는 두 곳이에요',            # 한글 개수
    '공시 때문에 떨어졌어요', '앞으로 하락이 예상돼요', '지금 매수해도 돼요', '', '가' * 161, '두 줄\n문장', None,
])
def test_check_rejects(text):
    with pytest.raises(ValueError):
        common.check(DRAFT, written(summary=[text]))


@pytest.mark.parametrize('change', [
    {'headline': '가' * 61}, {'headline': '가나전자 강세'}, {'headline': '산업군 수익률은 마이너스예요'}, {'summary': []}, {'summary': ['a'] * 4}, {'summary': '문장'}, {'claims': TEXTS[:3]},
    {'claims': [*TEXTS[:2], '가나전자는 최근 1개월 -16.79%예요', TEXTS[3]]},   # 의견 누락
    {'claims': [*TEXTS[:3], '전환사채 공시가 8건이에요']},   # 다른 항목의 값
    {'claims': [*TEXTS[:3], '최근 6개월에 자금 조달 공시를 낸 회사는 2개예요']},   # 부채비율 조건 누락
    {'claims': [*TEXTS[:3], '부채비율이 산업군 상위 25%인 회사는 2개예요']},   # 공시 조건 누락
    {'summary': ['자금 조달 공시를 낸 회사는 2개예요']},
])
def test_check_rejects_form(change):
    with pytest.raises(ValueError):
        common.check(DRAFT, written(**change))


def test_check_rejects_claim_without_evidence():
    draft = make_draft([{**FINDINGS[0], 'evidence': []}])
    with pytest.raises(ValueError, match='근거'):
        common.check(draft, written(['다라화학 부채비율은 181.13%예요']))


@pytest.mark.parametrize('text, ok', [('2,001억원', True), ('0.2조원', True), ('2,000.5억원', True), ('2,100억원', False), ('2,000.5조원', False)])
def test_amount_units(text, ok):
    assert (not common.missing(text, '금액 2,000.5억원', common.name_pattern(['가나전자']))) == ok


class FakeClient:
    '''정해 둔 응답을 차례로 돌려주는 LLM. 예외는 그대로 올림'''

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs['messages'])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=100, completion_tokens=10),
                               choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(reply, ensure_ascii=False)))])


def reply(**change):
    return written(**{'claims': [{'no': n, 'text': t} for n, t in enumerate(TEXTS, start=1)], **change})


def test_write_first_try():
    client = FakeClient(reply())
    result = common.write(client, 'm', DRAFT)
    assert result['status'] == 'generated' and result['claims'] == TEXTS
    assert result['usage'] == {'input_tokens': 100, 'output_tokens': 10}


def test_write_retries_once_with_reason():
    client = FakeClient(reply(headline='주가 상승 예상'), reply())
    result = common.write(client, 'm', DRAFT)
    assert result['status'] == 'generated' and result['usage']['input_tokens'] == 200
    assert '예상' in client.calls[1][-1]['content']


@pytest.mark.parametrize('bad', [reply(claims=[]), reply(claims=[{'no': 2, 'text': 'a'}] * 4), RuntimeError('API 오류')])
def test_write_uses_default_after_two_failures(bad):
    result = common.write(FakeClient(bad, bad), 'm', DRAFT)
    assert result['status'] == 'data_only' and result['llm_model'] == 'm'
    assert result['claims'] == [common.claim_text(c) for c in DRAFT['claims']]

def test_report_facts_include_calculated_values_and_event_total():
    facts = common.report_facts(make_draft())
    assert '최근 1개월 사건 공시 8건' in facts
    assert any('가나전자' in item and '+12.37%' in item for item in facts)
