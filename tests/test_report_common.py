'''리포트 문장 작성·검사·묶기 테스트 (네트워크·DB 없음, LLM은 가짜 클라이언트)'''
import json
import sys
from contextlib import nullcontext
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
            'body': {'filing_date': '2026-12-04', 'trend': trend, 'events': {'전환사채': {'recent': 8, 'monthly_average': 2.58}},
                     'new_events': [], 'fiscal_year': 2025, 'audit_unknown': 0, 'watch': ['증권사 의견의 변경 여부'], 'calendar': [],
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
    assert all((c['values']['rule_name'], c['values']['criteria']) == (common.RULES[c['rule']], common.CRITERIA[c['rule']])
               for c in DRAFT['claims'])


def test_group_claims_limits():
    turns = [finding('earnings_turn', str(n), f'회사{n}', fiscal_year=2025, turn='흑자 전환' if n % 3 else '적자 전환') for n in range(9)]
    audit = finding('audit_risk', 'A', '가나전자', fiscal_year=2025, opinions=['의견거절'], going_concern=True)
    together = finding('sector_move', sector_median=3.0, market_median=0.2, same_direction=4, stock_count=5)
    listing = listed('가나전자', '상장폐지 사유 발생')
    assert len(common.group_claims([*FINDINGS, *turns, audit, together], STOCKS)) == 7
    claims = common.group_claims([*FINDINGS, *turns, audit, together, listing], STOCKS)
    assert len(claims) == 7 and 'stock_move' not in {c['rule'] for c in claims}
    turn = next(c for c in claims if c['rule'] == 'earnings_turn')
    assert (turn['values']['count'], turn['values']['to_profit'], turn['values']['to_loss']) == (9, 6, 3)
    assert len(turn['values']['items']) == len(turn['evidence']) == 5
    assert common.claim_text(turn) == '2025년 영업이익이 흑자로 바뀐 회사는 6개, 적자로 바뀐 회사는 3개예요'
    turn['values']['items'][0]['period'] = '2026년 1~3분기'
    assert common.claim_text(turn) == '2026년 1~3분기 영업이익이 전년 같은 기간과 비교해 흑자로 바뀐 회사는 6개, 적자로 바뀐 회사는 3개예요'
    assert turn['values']['reclassified'] == []
    small = finding('earnings_turn', '99', '작은회사', fiscal_year=2026, turn='흑자 전환', reclassified=True)
    [marked] = common.group_claims([*turns, small], STOCKS)
    assert marked['values']['reclassified'] == ['작은회사']  # 표시하는 5곳 밖의 회사도 안내에 포함
    assert common.item_line('earnings_turn', small['values'] | {'stock_name': '작은회사'}) == '작은회사 영업이익 흑자 전환 (손익 재분류 영향 있음)'
    assert common.claim_text(claims[-2]).endswith('감사의견 의견거절 1개, 계속기업 불확실성 1개')
    assert claims[0]['tone'] == 'positive'


def test_pick_evidence_prefers_disclosures_and_alternates():
    price = {'type': 'price', 'date': '2026-12-02'}
    found = [move('A', '가', 1), move('B', '나', 1)]
    found[0]['evidence'] = [price, {'type': 'disclosure', 'rcept_no': '1'}, {'type': 'disclosure', 'rcept_no': '2'}]
    found[1]['evidence'] = [price]
    assert [(e['stock_code'], e.get('rcept_no')) for e in common.pick_evidence(found)] == [('A', '1'), ('B', None), ('A', '2'), ('A', None)]


def surge(sector, kind, recent=5):
    rows = [{'type': 'disclosure', 'rcept_no': f'{sector}-{kind}-{n}', 'stock_code': f'{n}', 'stock_name': f'회사{n}'} for n in range(recent)]
    return {**finding('event_surge', event_type=kind, recent=recent, monthly_average=1.0, evidence=rows), 'sector_name': sector}


SURGES = [surge('제약', '유상증자', 9), surge('제약', '전환사채', 8), surge('자본재', '유상증자', 7), surge('자본재', '최대주주변경', 6), surge('IT', '전환사채')]
MARKET_NAMES = common.name_pattern(['제약', '자본재', 'IT', '은행', '한국제약'])


@pytest.mark.parametrize(('text', 'expected'), [
    ('최근 1개월 제약 유상증자 공시는 9건이에요', {'제약-유상증자'}),                      # 서버에서 어긋난 문장과 같은 형태
    ('제약 유상증자 9건, 자본재 최대주주 변경 6건이에요', {'제약-유상증자', '자본재-최대주주변경'}),  # 띄어 쓴 종류
    ('제약과 자본재의 유상증자 공시가 늘었어요', {'제약-유상증자', '자본재-유상증자'}),
    ('제약은 유상증자와 전환사채가 모두 늘었어요', {'제약-유상증자', '제약-전환사채'}),
    ('유상증자는 제약에서 9건, 전환사채는 IT에서 5건이에요', {'제약-유상증자', 'IT-전환사채'}),   # 종류가 먼저 나옴
    ('유상증자는 제약과 자본재에서 늘었어요', {'제약-유상증자', '자본재-유상증자'}),
    ('자본재에서 공시가 늘었어요', {'자본재-유상증자', '자본재-최대주주변경'}),              # 종류가 없음
    ('한국제약이 있는 IT의 전환사채 공시가 늘었어요', {'IT-전환사채'}),                     # 회사 이름 속의 산업군
])
def test_match_evidence_follows_sentence(text, expected):
    claim = common.group_claims(SURGES, STOCKS)[0]
    picked = common.match_evidence(claim, text, MARKET_NAMES)
    assert {e['rcept_no'].rpartition('-')[0] for e in picked} == expected and 0 < len(picked) <= common.MAX_EVIDENCE
    assert all(e['rcept_no'].startswith(e['sector_name'] + '-') for e in picked)  # 관계 보기가 회사를 산업군에 연결할 때 사용


def test_match_evidence_keeps_first_pick_without_target():
    claim = common.group_claims(SURGES, STOCKS)[0]
    for text in ('평소보다 늘어난 공시가 있어요', '은행 유상증자 공시가 늘었어요'):
        assert common.match_evidence(claim, text, MARKET_NAMES) == claim['evidence']
    burdens = DRAFT['claims'][3]  # 회사가 대상인 규칙은 바꾸지 않음
    assert common.match_evidence(burdens, TEXTS[3], MARKET_NAMES) == burdens['evidence']


def test_match_evidence_in_sector_report_uses_kind():
    claim = common.group_claims(SURGES[:2], STOCKS)[0]
    picked = common.match_evidence(claim, '전환사채 공시가 8건으로 늘었어요', MARKET_NAMES, '제약')
    assert {e['rcept_no'].rpartition('-')[0] for e in picked} == {'제약-전환사채'}


def test_match_evidence_for_sector_move():
    moves = [{**finding('sector_move', sector_median=3.0, market_median=0.2, same_direction=4, stock_count=5,
                        evidence=[{'type': 'price', 'stock_code': s, 'stock_name': s}]), 'sector_name': s} for s in ('제약', 'IT')]
    claim = common.group_claims(moves, STOCKS)[0]
    assert [e['stock_code'] for e in common.match_evidence(claim, 'IT가 하루 +3.00%로 함께 올랐어요', MARKET_NAMES)] == ['IT']


def test_save_stores_matching_evidence_with_titles():
    saved = []

    class Conn:
        def execute(self, sql, params):
            rows = [(no, f'제목 {no}') for no in params[0]] if 'raw_disclosures' in sql else [(1,)]
            return SimpleNamespace(fetchone=lambda: rows[0], fetchall=lambda: rows)

        def cursor(self):
            return nullcontext(SimpleNamespace(executemany=lambda sql, rows: saved.extend(rows)))

        def commit(self):
            pass

    draft = {**make_draft(SURGES), 'names': ['제약', '자본재', 'IT'], 'sector_name': None}
    draft['body'] = {**draft['body'], 'leaders': []}
    common.save(Conn(), draft, written(['제약 유상증자 공시는 9건이에요'], status='generated', llm_model='m', usage={}))
    (_, _, text, _, _, values, evidence), = saved
    assert text == '제약 유상증자 공시는 9건이에요' and values.obj['count'] == 5
    assert (values.obj['rule_name'], values.obj['criteria']) == ('사건 집중', common.CRITERIA['event_surge'])
    assert [e['title'] for e in evidence.obj] == [f'제목 제약-유상증자-{n}' for n in range(5)]
    assert {e['sector_name'] for e in evidence.obj} == {'제약'}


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


def audit(name, *opinions, going_concern=False):
    return finding('audit_risk', name, name, fiscal_year=2025, opinions=list(opinions), going_concern=going_concern)


# 저장된 리포트의 회사와 사유. '회사6'처럼 번호가 있는 이름은 개수를 맞추는 가상 회사이고 values.items에는 앞의 5개만 저장
AUDITS = {
    '반도체': [audit('아이에이', going_concern=True)],
    '배터리': [*(audit(n, '의견거절') for n in ('성원에너텍', '대진첨단소재', '광명전기', '캐리')), audit('하이드로리튬', going_concern=True)],
    '제약': [*(audit(n, '의견거절') for n in ('아이티켐', '엔지켐생명과학', '카이노스메드', '유틸렉스')), audit('텔콘RF제약', going_concern=True),
           audit('회사6', '의견거절'), audit('회사7', going_concern=True)],
    '자본재': [audit('삼영이엔씨', '의견거절', going_concern=True), *(audit(n, '의견거절') for n in ('다원시스', '셀루메드', '제일엠앤에스', '테라사이언스', '회사6', '회사7', '회사8')),
            audit('회사9', going_concern=True), audit('회사10', '한정'), audit('회사11', '한정')],
}


def check_audit(sector, text, **change):
    draft = make_draft(AUDITS[sector])
    draft['names'] = [*draft['names'], '대상', *(f['stock_name'] for f in AUDITS[sector])]
    common.check(draft, written([text or common.claim_text(draft['claims'][0])], **change))


@pytest.mark.parametrize('sector, text', [
    ('반도체', '2025년 감사보고서에 주의할 내용이 있는 회사는 1개였고, 아이에이는 계속기업 불확실성이 있었어요.'),
    ('배터리', '2025년 감사보고서에서 성원에너텍은 감사의견 의견거절, 대진첨단소재는 감사의견 의견거절, 광명전기는 감사의견 의견거절, '
            '캐리는 감사의견 의견거절, 하이드로리튬은 계속기업 불확실성이 있었어요.'),
    ('자본재', '2025년 감사보고서에 주의할 내용이 있는 회사는 11개예요; 의견거절은 8개, 계속기업 불확실성은 2개, 한정은 2개이며 '
            '삼영이엔씨는 의견거절과 계속기업 불확실성이 함께 있어요.'),
    ('배터리', '성원에너텍, 광명전기와 캐리는 의견거절이고 하이드로리튬은 계속기업 불확실성이 있어요'),
    ('배터리', '의견거절은 성원에너텍, 캐리 등 4개, 계속기업 불확실성은 하이드로리튬이에요'),
    ('제약', '의견거절 5개와 계속기업 불확실성 2개로 주의할 대상이 7개이며 아이티켐과 엔지켐생명과학은 의견거절이에요'),
    ('제약', '아이티켐 등 7개 회사의 감사보고서에 의견거절이나 계속기업 불확실성이 있어요'),
    ('자본재', '삼영이엔씨는 의견거절, 계속기업 불확실성이 함께 있어요'),
    ('제약', '텔콘RF제약은 계속기업 불확실성이 있고, 의견거절을 받은 회사도 있어요'),   # 뒤 구절은 다른 회사
    *((sector, None) for sector in AUDITS),   # 기본 문장
])
def test_check_accepts_audit_reasons(sector, text):
    check_audit(sector, text)


@pytest.mark.parametrize('text', [
    '2025년 감사보고서에 주의할 내용이 있는 회사는 7개로, 감사의견 의견거절 5개와 계속기업 불확실성 2개예요; '
    '아이티켐은 계속기업 불확실성, 엔지켐생명과학은 의견거절이에요.',
    '아이티켐은 의견거절과 계속기업 불확실성이 함께 있어요',   # 없는 사유 추가
    '아이티켐과 텔콘RF제약은 의견거절이에요',               # 묶은 회사 중 하나가 다름
    '계속기업 불확실성이 있는 회사는 아이티켐이에요',         # 사유를 먼저 쓴 문장
    '아이티켐 등 2개는 계속기업 불확실성이 있어요',
    '유틸렉스는 감사의견 한정이에요',
    '유틸렉스는 감사의견 부적정이에요',
    '아이티켐은 의견거절, 계속기업 불확실성이 있어요',        # 이름이 앞 구절에만 있는 문장
    '아이티켐은 의견거절을 받았고 계속기업 불확실성도 있어요',
])
def test_check_rejects_wrong_audit_reason(text):
    with pytest.raises(ValueError, match='감사 사유'):
        check_audit('제약', text)


@pytest.mark.parametrize('change', [{'headline': '아이티켐 계속기업 불확실성'}, {'summary': ['아이티켐은 계속기업 불확실성이 있어요']},
                                    {'summary': ['가나전자는 의견거절이에요']}])   # 감사 위험이 없는 회사
def test_check_rejects_wrong_audit_reason_in_headline_and_summary(change):
    with pytest.raises(ValueError, match='감사 사유'):
        check_audit('제약', None, **change)


def test_check_ignores_general_word_like_audit_reason():
    check_audit('제약', None, summary=['가나전자처럼 일부 회사에 한정된 변화예요'])


def listed(name, *stages, not_traded=True):
    kinds = [next(kind for kind in ('횡령·배임', '회생절차', '불성실공시', '상장폐지') if stage.startswith(kind[:2])) for stage in stages]
    return finding('listing_risk', name, name, not_traded=not_traded,
                   reasons=[{'kind': kind, 'stage': stage, 'date': '2026-11-02', 'rcept_no': '20261102000001'} for kind, stage in zip(kinds, stages)])


LISTINGS = [listed('아이티켐', '상장폐지 사유 발생', '회생절차 개시 결정'), listed('유틸렉스', '상장폐지 결정에 대한 가처분 신청'),
            listed('카이노스메드', '횡령·배임 혐의 금액 자기자본의 30.6%', not_traded=False), listed('캐리', '불성실공시 누계 벌점 12점', not_traded=False)]


def check_listing(text=None, findings=LISTINGS, **change):
    draft = make_draft(findings)
    draft['names'] = [*draft['names'], *(f['stock_name'] for f in LISTINGS)]
    common.check(draft, written([text or common.claim_text(draft['claims'][0])], **change))


def test_check_separates_review_result_from_decision():
    '''실질심사에서 상장폐지 기준에 해당한다고 정한 것은 상장폐지 결정이 아님'''
    findings = [listed('아이티켐', '상장폐지 기준 해당 결정')]
    check_listing(findings=findings)
    check_listing('아이티켐은 상장폐지 기준 해당 결정을 받았어요', findings)
    with pytest.raises(ValueError, match='상장 위험 사유'):
        check_listing('아이티켐은 상장폐지가 결정됐어요', findings)


def test_listing_claim():
    [claim] = make_draft(LISTINGS)['claims']
    assert (claim['tone'], claim['values']['not_traded']) == ('negative', 2)
    assert claim['values']['reasons'] == {'상장폐지': 2, '회생절차': 1, '횡령·배임': 1, '불성실공시': 1}
    assert common.claim_lines(claim)[:2] == [
        '공시로 볼 때 상장 유지 여부를 확인해야 하는 회사가 4개예요: 상장폐지 2개, 회생절차 1개, 횡령·배임 1개, 불성실공시 1개. '
        '시세 기준일에 거래가 없던 회사는 2개예요', '아이티켐 상장폐지 사유 발생, 회생절차 개시 결정 (거래 없음)']


@pytest.mark.parametrize('text', [
    None,
    '아이티켐은 상장폐지 사유가 발생했고 회생절차 개시 결정도 받았어요',
    '유틸렉스는 상장폐지가 결정된 뒤 가처분을 신청했어요',
    '카이노스메드는 횡령·배임 혐의 금액이 자기자본의 30.6%이고, 캐리는 불성실공시 벌점이 12점이에요',
    '상장 유지 여부를 확인해야 하는 회사는 4개이고, 상장폐지 2개와 횡령·배임 1개가 포함돼요',
])
def test_check_accepts_listing_reasons(text):
    check_listing(text)


@pytest.mark.parametrize('text, reason', [
    ('아이티켐은 상장폐지가 결정됐어요', '상장 위험 사유'),        # 사유만 발생한 회사
    ('캐리는 회생절차가 진행 중이에요', '상장 위험 사유'),
    ('아이티켐과 유틸렉스는 회생절차 개시 결정을 받았어요', '상장 위험 사유'),
    ('카이노스메드는 횡령·배임 금액이 자기자본의 30.6%예요', '혐의라는 표시'),
])
def test_check_rejects_wrong_listing_reason(text, reason):
    with pytest.raises(ValueError, match=reason):
        check_listing(text)
    with pytest.raises(ValueError, match=reason):
        check_listing(summary=[text])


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
    request = client.calls[0][1]['content']  # 기준 문장은 화면에만 쓰고 LLM에는 보내지 않음
    assert not any(c['values']['criteria'] in request for c in DRAFT['claims'])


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


NEW_EVENT = {'stock_code': 'B', 'stock_name': '다라화학', 'event_type': '유상증자', 'rcept_no': '20261204000001',
             'title': '주요사항보고서(유상증자결정)', 'event_date': '2026-12-04'}
PERIOD = '시세 기준일(2026-12-02) 뒤부터 공시 기준일(2026-12-04)까지'


@pytest.mark.parametrize('events, recent', [({'전환사채': {'recent': 8, 'monthly_average': 2.58}}, 8),
                                            ({'전환사채': {'recent': 0, 'monthly_average': 0.08}}, 0), ({}, 0)])   # 최근 1개월 사건 없음
@pytest.mark.parametrize('new_events, lines', [
    ([NEW_EVENT], [f'{PERIOD} 새로 접수된 사건 공시 1건', '새로 접수된 사건 공시: 다라화학 유상증자, 2026-12-04 접수']),
    ([], [f'{PERIOD} 새로 접수된 사건 공시 0건']),
])
def test_report_facts_add_sector_facts(events, recent, new_events, lines):
    draft = make_draft()
    draft['body'] |= {'events': events, 'new_events': new_events}
    added = [f'최근 1개월 사건 공시 {recent}건', *lines, '2025년 사업연도 감사의견을 확인할 수 없는 회사 0개', '확인할 점: 증권사 의견의 변경 여부']
    assert common.report_facts(draft) == [*common.body_lines(draft), *added, *(line for c in draft['claims'] for line in common.claim_lines(c))]


EVENT = {'date': '2027-01-14', 'kind': 'rate_kr', 'title': '한국 기준금리 결정', 'stock_code': None, 'rcept_no': None, 'since': '2026-12-29',
         'moves': [{'name': 'KOSPI', 'change': 1.2, 'unit': '%'}, {'name': '국고채 3년 금리', 'change': -0.012, 'unit': '%p'}]}


@pytest.mark.parametrize('text, allowed', [
    ('1월 14일 한국 기준금리 결정을 앞두고 KOSPI는 12월 29일부터 +1.20% 움직였어요', True),
    ('1월 14일 한국 기준금리 결정을 앞두고 KOSPI가 1.20% 내렸어요', False),      # 방향이 다름
    ('1월 15일 한국 기준금리 결정을 앞두고 KOSPI는 +1.20% 움직였어요', False),     # 날짜가 다름
    ('기준금리 결정이 KOSPI에 +1.20% 선반영됐어요', False),                       # 움직임의 해석
    ('1월 14일 기준금리 인하가 예상돼 KOSPI는 +1.20% 움직였어요', False),
])
def test_summary_about_upcoming_event_is_checked(text, allowed):
    draft = make_draft()
    draft['body']['calendar'] = [EVENT]
    assert common.calendar_line(EVENT) in common.report_facts(draft)
    if allowed:
        return common.check(draft, written(summary=[text]))
    with pytest.raises(ValueError):
        common.check(draft, written(summary=[text]))


def test_profit_turn_keeps_compared_period():
    items = [{'fiscal_year': 2026, 'period': '2026년 1~3분기'}]
    for text in ('2026년 1~3분기 영업이익이 흑자로 바뀐 회사는 3개예요', '영업이익률은 5.10%예요', '의견거절은 1개예요'):
        common.check_profit_period(text, items)
    for text in ('2026년 영업이익이 흑자로 바뀐 회사는 3개예요', '흑자 전환 회사는 3개예요'):
        with pytest.raises(ValueError, match='기간'):
            common.check_profit_period(text, items)
        common.check_profit_period(text, [{'fiscal_year': 2025, 'period': '2025년'}])
        common.check_profit_period(text, [{'fiscal_year': 2025}])  # 기간 이름을 저장하기 전의 값


def test_quarter_claims_pass_check():
    stocks = {'A': {'market_cap': 2}, 'B': {'market_cap': 1}}
    found = [finding('financial_burden', 'A', '가나전자', fiscal_year=2026, balance_date='2026년 9월 말', debt_ratio=181.13,
                     capital_impaired=False, sector_cutoff=100.0),
             finding('earnings_turn', 'B', '다라화학', fiscal_year=2026, period='2026년 1~3분기', turn='흑자 전환')]
    draft = {**DRAFT, 'claims': common.group_claims(found, stocks)}
    answer = common.default_written(draft)
    assert answer['claims'][0].startswith('2026년 9월 말 부채비율이 산업군')
    common.check(draft, answer)
    with pytest.raises(ValueError, match='기간'):
        common.check(draft, {**answer, 'claims': [answer['claims'][0], '영업이익이 흑자로 바뀐 회사는 1개, 적자로 바뀐 회사는 0개예요']})


def test_cause_word_is_banned_but_check_word_is_not():
    check_listing('아이티켐은 회생절차 개시 결정을 받아 다음 공시를 확인해야 해요')
    with pytest.raises(ValueError, match='금지 표현'):
        check_listing('아이티켐은 회생절차로 인해 거래가 없었어요')
