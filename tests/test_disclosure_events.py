'''공시 사건 추출 테스트 (DB 없이 본문 예시로 확인)'''
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline' / 'process'))

import disclosure_events as de  # noqa: E402

RIGHTS = '''유상증자 결정
1. 신주의 종류와 수 | 보통주식 (주) | {shares}
기타주식 (주) | -
2. 1주당 액면가액 (원) | 500
3. 증자전 발행주식총수 (주) | 보통주식 (주) | 10,000,000
기타주식 (주) | -
4. 자금조달의 목적 | 시설자금 (원) | -
운영자금 (원) | {operating}
타법인 증권취득자금 (원) | {securities}
5. 증자방식 | 제3자배정증자
9. 납입일 | 2026년 12월 08일
15. 이사회결의일(결정일) | {decided}
'''
FILLED = RIGHTS.format(shares='1,500,000', operating='3,000,000,000', securities='500,000,000', decided='2026년 11월 26일')
BLANK = RIGHTS.format(shares='-', operating='-', securities='-', decided='-')


def correction(ref, form, label='2. 정정대상 공시서류의 최초제출일 :'):
    return f'정 정 신 고 (보고)\n{label} | {ref}\n3. 정정사항\n1. 신주의 종류와 수 | 오기 | 1 | 2\n{form}'


def row(rcept_no, name, body, received=None, corp='00000001'):
    received = received or date(int(rcept_no[:4]), int(rcept_no[4:6]), int(rcept_no[6:8]))
    return rcept_no, corp, '000001', name, received, body


ISSUE = '주요사항보고서(유상증자결정)'


def test_event_type_from_title():
    expected = {
        '주요사항보고서(유상증자결정)': '유상증자', '주요사항보고서(유무상증자결정)': '유상증자',
        '[기재정정]주요사항보고서(전환사채권발행결정)': '전환사채', '[기재정정][첨부추가]감자결정': '감자',
        '주요사항보고서(회사분할합병결정)': '회사분할', '최대주주변경': '최대주주변경',
        # 자회사의 결정, 계약 단계, 후속·철회 공시, 다른 사건
        '유상증자결정(종속회사의주요경영사항)': None, '주요사항보고서(감자결정)(자회사의 주요경영사항)': None,
        '최대주주변경을수반하는주식담보제공계약체결': None, '유상증자최종발행가액확정': None,
        '기타주요경영사항(유상증자결정철회)': None, '주식분할결정': None, '감자완료': None,
        '전환사채(해외전환사채포함)발행후만기전사채취득': None, '최대주주등소유주식변동신고서(최대주주변경시)': None,
    }
    assert {title: de.event_type(title) for title in expected} == expected


def test_rights_issue_details():
    assert de.details_of('유상증자', FILLED) == {
        'method': '제3자배정증자', 'new_shares': 1_500_000, 'shares_before': 10_000_000, 'new_share_ratio': 15.0,
        'purposes': {'operating': 3_000_000_000, 'securities_acquisition': 500_000_000}, 'amount': 3_500_000_000,
        'payment_date': '2026-12-08', 'decided_on': '2026-11-26',
    }


def test_rights_issue_ignores_bonus_issue_form():
    body = FILLED + '무상증자 결정\n1. 신주의 종류와 수 | 보통주식 (주) | 9\n기타주식 (주) | -\n'
    assert de.details_of('유상증자', body)['new_shares'] == 1_500_000


def test_other_event_details():
    bond = de.details_of('전환사채', '''1. 사채의 종류 | 회차 | 39 | 종류 | 무기명식 사모 전환사채
2. 사채의 권면(전자등록)총액 (원) | 5,000,000,000
3. 자금조달의 목적 | 시설자금 (원) | -
채무상환자금 (원) | 5,000,000,000
5. 사채만기일 | 2031년 12월 08일
8. 사채발행방법 | 사모
9. 전환에 관한 사항 | 전환비율 (%) | 100
전환가액 (원/주) | 1,737
전환에 따라발행할 주식 | 종류 | 보통주
주식수 | 2,878,526
주식총수 대비비율(%) | 14.14
17. 이사회결의일(결정일) | 2026년 11월 30일''')
    assert bond == {
        'round': 39, 'face_amount': 5_000_000_000, 'purposes': {'debt_repayment': 5_000_000_000}, 'issue_method': '사모',
        'conversion_price': 1737, 'new_shares': 2_878_526, 'new_share_ratio': 14.14, 'maturity_date': '2031-12-08',
        'decided_on': '2026-11-30',
    }
    holder = de.details_of('최대주주변경', '''1. 변경내용 | 변경전 | 최대주주등 | 가나다 외 6인
소유주식수(주) | 1,797,552
소유비율(%) | 14.33
변경후 | 최대주주등 | (유)라마바
소유주식수(주) | 5,716,342
소유비율(%) | 35.05
2. 변경사유 | 신주 취득
4. 변경일자 | 2026-11-27''')
    assert holder == {'holder_before': '가나다 외 6인', 'ratio_before': 14.33, 'holder_after': '(유)라마바',
                      'ratio_after': 35.05, 'reason': '신주 취득', 'changed_on': '2026-11-27'}
    reduction = de.details_of('감자', '''1. 감자주식의 종류와 수 | 보통주 (주) | 600,000
우선주 (주) | -
5. 감자비율 | 보통주 (%) | 1.52
6. 감자기준일 | -
7. 감자방법 | 유상감자
12. 이사회결의일(결정일) | 2022.11.11''')
    assert reduction == {'reduced_shares': 600_000, 'reduction_ratio': 1.52, 'method': '유상감자', 'decided_on': '2022-11-11'}
    split = de.details_of('회사분할', '''1. 분할방법 | 단순ㆍ물적 분할의 방법으로 분할
2. 분할목적 | 전문성 강화
3. 분할의 중요영향 및 효과 | 인적, 물적자원을 집중
7. 분할설립회사 | 회사명 | 주식회사 새회사(가칭)
9. 분할일정 | 이사회결의일 | 2026년 09월 23일
분할기일 | 2026년 11월 01일''')
    assert split == {'method': '물적분할', 'new_company': '주식회사 새회사(가칭)', 'split_date': '2026-11-01',
                     'decided_on': '2026-09-23'}


def test_corrections_join_first_filing():
    '''밤에 제출해 접수일이 다음 영업일인 최초 공시와, 직전 정정일을 적은 정정 공시도 같은 사건'''
    changed = FILLED.replace('1,500,000', '2,000,000')
    events = de.build_events([
        row('20261126000900', ISSUE, FILLED, received=date(2026, 11, 27)),
        row('20261201000302', '[기재정정]' + ISSUE, correction('2026년 11월 26일', FILLED)),
        row('20261203000100', '[기재정정]' + ISSUE, correction('2026-12-01', changed, '2. 정정관련 공시서류제출일')),
    ])
    assert len(events) == 1
    assert (events[0]['rcept_no'], events[0]['latest_rcept_no']) == ('20261126000900', '20261203000100')
    assert events[0]['event_date'] == date(2026, 11, 27)
    assert events[0]['details']['new_shares'] == 2_000_000
    assert events[0]['withdrawn_on'] is None


def test_correction_picks_most_similar_event_of_same_day():
    other = FILLED.replace('1,500,000', '700,000').replace('3,000,000,000', '1,000,000,000')
    events = de.build_events([
        row('20261126000001', ISSUE, FILLED), row('20261126000002', ISSUE, other),
        row('20261201000001', '[기재정정]' + ISSUE, correction('2026년 11월 26일', other)),
    ])
    assert [e['latest_rcept_no'] for e in events] == ['20261126000001', '20261201000001']


def test_separate_decisions_stay_separate():
    events = de.build_events([
        row('20260301000001', ISSUE, FILLED), row('20261126000001', ISSUE, FILLED),
        row('20261126000002', ISSUE, FILLED, corp='00000002'),
    ])
    assert len(events) == 3


def test_correction_without_first_filing_uses_written_date():
    events = de.build_events([
        row('20211201000001', '[기재정정]' + ISSUE, correction('2021년 10월 05일', FILLED)),
        row('20211210000001', '[기재정정]' + ISSUE, correction('2021년 10월 05일', FILLED)),
    ])
    assert [(e['rcept_no'], e['event_date']) for e in events] == [('20211201000001', date(2021, 10, 5))]


def test_blank_correction_is_withdrawal():
    events = de.build_events([
        row('20261126000001', ISSUE, FILLED),
        row('20261201000001', '[기재정정]' + ISSUE, correction('2026년 11월 26일', BLANK)),
    ])
    assert events[0]['withdrawn_on'] == date(2026, 12, 1)
    assert events[0]['details']['new_shares'] == 1_500_000


def test_fully_blank_split_correction_is_withdrawal():
    title = '주요사항보고서(회사분할결정)'
    filled = '1. 분할방법 | 물적분할\n7. 분할설립회사 | 회사명 | 새회사\n11. 분할기일 | 2023.03.01\n13. 이사회결의일(결정일) | 2022.09.23'
    blank = '1. 분할방법 | -\n7. 분할설립회사 | 회사명 | -\n11. 분할기일 | -\n13. 이사회결의일(결정일) | -'
    events = de.build_events([
        row('20220923000001', title, filled),
        row('20221001000001', '[기재정정]' + title, correction('2022년 09월 23일', blank)),
    ])
    assert events[0]['withdrawn_on'] == date(2022, 10, 1)
    assert events[0]['details'] == {'method': '물적분할', 'new_company': '새회사', 'split_date': '2023-03-01',
                                    'decided_on': '2022-09-23'}


def test_correction_without_body_keeps_details():
    events = de.build_events([row('20261126000001', ISSUE, FILLED), row('20261201000001', '[첨부정정]' + ISSUE, None)])
    assert len(events) == 1
    assert events[0]['withdrawn_on'] is None
    assert events[0]['details']['new_shares'] == 1_500_000


def test_withdrawal_stays_until_values_are_filled_again():
    withdrawn = [
        row('20261126000001', ISSUE, FILLED),
        row('20261201000001', '[기재정정]' + ISSUE, correction('2026년 11월 26일', BLANK)),
        row('20261202000001', '[첨부정정]' + ISSUE, None),
    ]
    event, = de.build_events(withdrawn)
    assert (event['withdrawn_on'], event['latest_rcept_no']) == (date(2026, 12, 1), '20261202000001')
    event, = de.build_events([*withdrawn, row('20261203000001', '[기재정정]' + ISSUE, correction('2026년 11월 26일', FILLED))])
    assert event['withdrawn_on'] is None


def test_first_filing_without_body_has_no_withdrawal():
    event, = de.build_events([row('20261126000001', ISSUE, None)])
    assert event['withdrawn_on'] is None and event['details'] == {}
