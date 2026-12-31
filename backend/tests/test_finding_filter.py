'''저장된 판단 조회와 챗봇 연결 검증'''

from datetime import date

import pytest
from sqlalchemy import text

from app.chat.findings import CONDITIONS, answer_findings, parse_finding_filter
from app.chat.prompts import FINDING_FILTER_RULES
from app.models import Report, RuleFinding, StockSector
from tests.test_chat import FakeRetriever, chunk, use  # noqa: F401
from tests.test_report_chat import ReportLLM, ask_report, with_facts

GOODS, BIO = '자본재', '제약 및 바이오'
BASE, FILING = date(2026, 12, 28), date(2026, 12, 29)
CRITERIA = {'audit_risk': '감사 기준', 'financial_burden': '부담 기준', 'earnings_turn': '실적 기준', 'event_surge': '공시 기준',
            'listing_risk': '상장 기준'}


def audit(*opinions, going=False):
    return 'audit_risk', {'fiscal_year': 2025, 'opinions': list(opinions), 'going_concern': going}


def burden(ratio=250.5):
    return 'financial_burden', {'fiscal_year': 2025, 'debt_ratio': ratio, 'capital_impaired': ratio is None, 'sector_cutoff': 200.0}


def turn(name):
    return 'earnings_turn', {'fiscal_year': 2025, 'operating_income': 1, 'previous_operating_income': -1, 'turn': name}


def listing(*reasons, not_traded=True):
    return 'listing_risk', {'not_traded': not_traded, 'reasons': [
        {'kind': kind, 'stage': stage, 'date': '2026-11-02', 'rcept_no': '20261102000001'} for kind, stage in reasons]}


def annual(code):
    return f'20260320{code}'


def save(db, rows, base=BASE, filing=FILING):
    '''(종목코드, 산업군, (규칙, 값)) 목록 저장'''
    for seq, (code, sector, (rule, values)) in enumerate(rows, start=1):
        evidence = [{'type': 'financials', 'corp_code': code}, {'type': 'disclosure', 'rcept_no': annual(code)}]
        if rule == 'financial_burden':
            evidence += [{'type': 'disclosure', 'rcept_no': f'{day}{code}', 'event_type': '전환사채'} for day in ('20261220', '20261201')]
        db.add(RuleFinding(base_date=base, filing_date=filing, seq=seq, rule=rule, sector_name=sector, stock_code=code,
                           stock_name=f'회사{code}', values=values, evidence=evidence, criteria=CRITERIA[rule], rule_version='test'))
    db.commit()


ROWS = [
    ('000001', GOODS, audit('의견거절', going=True)), ('000002', GOODS, audit('한정')), ('000003', BIO, audit(going=True)),
    ('000001', GOODS, burden()), ('000003', BIO, burden(None)), ('000004', GOODS, burden(1234.5)),
    ('000001', GOODS, turn('적자 전환')), ('000005', GOODS, turn('흑자 전환')),
]


def open_report(db_session, kind='market', sector=GOODS, filing='2026-12-29', facts=('업종 등락률 -4.20%',)):
    rid = with_facts(db_session, kind=kind, facts=facts)
    with db_session() as db:
        report = db.get(Report, rid)
        report.base_date = BASE
        report.sector_name = sector if kind == 'sector' else None
        report.body = {**{k: v for k, v in report.body.items() if k != 'filing_date'}, **({'filing_date': filing} if filing else {})}
        db.execute(text('CREATE TABLE raw_disclosures (rcept_no text PRIMARY KEY, report_nm text NOT NULL)'))
        db.execute(text('INSERT INTO raw_disclosures VALUES (:key, :title)'), {'key': annual('000001'), 'title': '사업보고서 (2025.12) '})
        db.add_all(StockSector(base_date=BASE, stock_code=code, stock_name=f'회사{code}', market='KOSPI', sector_name=name)
                   for code, name in (('000001', GOODS), ('000003', BIO), ('000007', '반도체 및 디스플레이')))
        db.commit()
    return rid


def answer(db_session, rid, conditions, sector=None):
    with db_session() as db:
        return answer_findings(db, db.get(Report, rid), parse_finding_filter({'sector': sector, 'conditions': conditions}))


def listed(result):
    return [line[2:].split(' · ')[0] for line in result.text.split('\n') if line.startswith('- ')]


@pytest.mark.parametrize('raw', [
    None, {}, [], {'conditions': []}, {'conditions': '감사 위험'}, {'conditions': ['위험']}, {'conditions': [1]},
    {'conditions': ['감사 위험'], 'sector': ['자본재']}, {'conditions': ['감사 위험'], 'year': 2025},
])
def test_invalid_filter(raw):
    assert parse_finding_filter(raw) is None


def test_prompt_names_every_condition():
    assert all(f'"{name}"' in FINDING_FILTER_RULES for name in CONDITIONS)


def test_different_rules_must_all_match(db_session):
    rid = open_report(db_session)
    with db_session() as db:
        save(db, ROWS)
    result = answer(db_session, rid, ['감사 위험', '재무 부담'])
    assert '전체 산업군에서 아래 조건에 모두 해당하는 회사는 2곳' in result.text
    assert '- 회사000001 · 자본재 · 의견거절 · 계속기업 불확실성 · 부채비율 250.50%' in result.text
    assert '- 회사000003 · 제약 및 바이오 · 계속기업 불확실성 · 자본잠식' in result.text
    assert '감사 기준' in result.text and '부담 기준' in result.text
    assert '2025년 사업보고서, 시세 2026-12-28, 공시 2026-12-29' in result.text
    # 사업보고서는 두 규칙에 함께 쓰여도 1장, 자금 조달 공시는 가장 늦은 1건
    assert result.keys == [annual('000001'), '20261220000001', annual('000003'), '20261220000003']
    assert [s['title'] for s in result.sources[:2]] == ['회사000001 · 사업보고서 (2025.12)', '회사000001 · 전환사채 공시']
    assert result.sources[0]['published_at'] == '2026-03-20' and [s['n'] for s in result.sources] == [1, 2, 3, 4]


def test_listing_risk(db_session):
    rid = open_report(db_session)
    decided, court = ('상장폐지', '상장폐지 결정'), ('회생절차', '회생절차 개시 결정')
    with db_session() as db:
        save(db, [('000001', GOODS, listing(decided, court)), ('000002', GOODS, listing(('상장폐지', '상장폐지 사유 발생'))),
                  ('000003', BIO, listing(('횡령·배임', '횡령·배임 혐의 금액 자기자본의 30.6%'), not_traded=False)), ('000001', GOODS, audit('한정'))])
    result = answer(db_session, rid, ['상장 위험'])
    assert listed(result) == ['회사000001', '회사000002', '회사000003']
    assert '조건: 상장 위험 (상장 기준)' in result.text and '기준: 시세 2026-12-28, 공시 2026-12-29' in result.text
    assert '구분: 상장폐지 2곳, 회생절차 1곳, 횡령·배임 1곳 (한 회사가 여러 항목에 해당할 수 있어요)' in result.text
    assert '이 중 2곳은 시세 기준일에 거래가 없었어요' in result.text and '매매 판단은 아니에요' in result.text
    assert '- 회사000001 · 자본재 · 상장폐지 결정 · 회생절차 개시 결정 · 거래 없음' in result.text
    assert listed(answer(db_session, rid, ['회생절차', '횡령·배임'])) == ['회사000001', '회사000003']
    assert listed(answer(db_session, rid, ['상장폐지', '감사 위험'])) == ['회사000001']
    assert listed(answer(db_session, rid, ['불성실공시'])) == []


def test_quarter_report_is_named_with_the_annual_report(db_session):
    '''감사 위험은 사업보고서, 재무 부담은 분기보고서로 판단하므로 둘 다 표시'''
    rid = open_report(db_session)
    rule, values = burden()
    with db_session() as db:
        save(db, [('000001', GOODS, audit('한정')),
                  ('000001', GOODS, (rule, {**values, 'fiscal_year': 2026, 'report_name': '2026년 3분기보고서'}))])
    result = answer(db_session, rid, ['감사 위험', '재무 부담'])
    assert '기준: 2025년 사업보고서, 2026년 3분기보고서, 시세 2026-12-28' in result.text


@pytest.mark.parametrize('conditions,expected', [
    (['감사 위험'], ['회사000001', '회사000002', '회사000003']),
    (['의견거절', '한정'], ['회사000001', '회사000002']),
    (['계속기업 불확실성'], ['회사000001', '회사000003']),
    (['감사 위험', '의견거절'], ['회사000001', '회사000002', '회사000003']),
    (['흑자 전환'], ['회사000005']),
    (['적자 전환', '재무 부담'], ['회사000001']),
    (['흑자 전환', '재무 부담'], []),
    (['부적정'], []),
])
def test_conditions(db_session, conditions, expected):
    rid = open_report(db_session)
    with db_session() as db:
        save(db, ROWS)
    result = answer(db_session, rid, conditions)
    assert listed(result) == expected and f'회사는 {len(expected)}곳' in result.text


@pytest.mark.parametrize('kind,asked,expected', [
    ('sector', None, ['회사000001', '회사000002']),
    ('sector', '전체', ['회사000001', '회사000002', '회사000003']),
    ('market', '바이오', ['회사000003']),
    ('market', '반도체 산업', []),
])
def test_sector_scope(db_session, kind, asked, expected):
    rid = open_report(db_session, kind)
    with db_session() as db:
        save(db, ROWS)
    assert listed(answer(db_session, rid, ['감사 위험'], asked)) == expected


@pytest.mark.parametrize('asked', ['없는 산업군', '및', '산업'])
def test_unknown_or_ambiguous_sector_is_not_answered(db_session, asked):
    rid = open_report(db_session)
    with db_session() as db:
        save(db, ROWS)
    assert answer(db_session, rid, ['감사 위험'], asked) is None


def test_only_the_snapshot_of_the_report_is_used(db_session):
    rid = open_report(db_session)
    with db_session() as db:
        save(db, ROWS[1:2], filing=date(2026, 12, 30))
        save(db, ROWS[:1], base=date(2026, 12, 29))
    assert answer(db_session, rid, ['감사 위험']) is None
    with db_session() as db:
        save(db, ROWS[2:3])
    assert listed(answer(db_session, rid, ['감사 위험'])) == ['회사000003']


@pytest.mark.parametrize('filing,expected', [(None, ['회사000002']), ('날짜 아님', None)])
def test_report_without_filing_date_uses_latest_snapshot(db_session, filing, expected):
    rid = open_report(db_session, filing=filing)
    with db_session() as db:
        save(db, ROWS[:1])
        save(db, ROWS[1:2], filing=date(2026, 12, 30))
    result = answer(db_session, rid, ['감사 위험'])
    assert (listed(result) if result else None) == expected


def test_long_lists_keep_the_full_count(db_session):
    rid = open_report(db_session)
    with db_session() as db:
        save(db, [(f'{n:06d}', GOODS if n % 2 else BIO, turn('흑자 전환' if n % 3 else '적자 전환')) for n in range(1, 71)])
    everywhere = answer(db_session, rid, ['실적 전환'])
    assert '70곳' in everywhere.text and len(everywhere.sources) == 10
    assert '구분: 영업이익 흑자 전환 47곳, 영업이익 적자 전환 23곳' in everywhere.text
    assert '산업군별 회사 수: 자본재 35곳, 제약 및 바이오 35곳' in everywhere.text and '회사000070' not in everywhere.text
    one = answer(db_session, rid, ['실적 전환'], GOODS)
    assert '35곳' in one.text and '그 밖의 25곳: ' in one.text and '회사000069' in one.text


def route_with(conditions, sector=None, **route):
    llm = ReportLLM({'answer': '업종 등락률은 -4.20%예요', 'citations': [1]})
    llm.route = {**llm.route, 'stock': None, 'stock_code': None,
                 'finding_filter': {'sector': sector, 'conditions': conditions}, **route}
    return llm


def test_chat_answers_before_the_shortened_report(client, use, db_session):
    rid = open_report(db_session)
    with db_session() as db:
        save(db, ROWS)
    llm, search = use(route_with(['감사 위험', '재무 부담']), FakeRetriever([]))
    data = ask_report(client, rid, '감사보고서 확인이 필요하면서 재무 부담도 있는 회사는?').json()
    assert data['answer_type'] == 'events' and '2곳' in data['answer']
    assert 'finding_filter' in llm.calls[0][0] and len(llm.calls) == 1 and search.searched == []


@pytest.mark.parametrize('saved,route,expected', [
    (False, {}, 'report'),
    (True, {'advice': True}, 'advice'),
    (True, {'stock': '회사000001'}, 'report'),
    (True, {'finding_filter': {'conditions': ['위험']}}, 'report'),
])
def test_other_questions_keep_existing_flow(client, use, db_session, saved, route, expected):
    '''판단이 저장되지 않은 날짜, 매매 질문, 회사 1곳 질문, 잘못된 조건'''
    rid = open_report(db_session)
    if saved:
        with db_session() as db:
            save(db, ROWS)
    use(route_with(['감사 위험'], **route), FakeRetriever([chunk(1, 'disclosure')], corp='00000001'))
    assert ask_report(client, rid, '감사의견을 확인해야 하는 회사가 있어?').json()['answer_type'] == expected


def test_reclassified_turn_is_explained(db_session):
    rid = open_report(db_session)
    rule, values = turn('흑자 전환')
    with db_session() as db:
        save(db, [('000001', GOODS, (rule, {**values, 'reclassified': True})), ('000005', GOODS, (rule, {**values, 'reclassified': False}))])
    result = answer(db_session, rid, ['흑자 전환'])
    assert listed(result) == ['회사000001', '회사000005']  # 판단은 그대로 유지
    assert '손익 재분류 영향이 있는 1곳: 회사000001.' in result.text
    with db_session() as db:
        db.query(RuleFinding).delete()
        save(db, [('000001', GOODS, turn('흑자 전환'))])  # 표시를 저장하기 전의 판단
    assert '재분류' not in answer(db_session, rid, ['흑자 전환']).text
