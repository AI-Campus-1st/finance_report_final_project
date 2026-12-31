'''상장 위험 공시의 단계 판정 테스트. 제목과 본문은 실제 공시의 형식을 따르고 회사는 가상'''
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline' / 'process'))
from listing_risk import TITLES, listing_risks, listing_states, split_solved  # noqa: E402

UNTIL = date(2026, 12, 28)
DELIST = '기타시장안내 (상장적격성 실질심사 사유 발생)'


def judge(*filings, until=UNTIL, halted=()):
    '''(제목, 본문, 날짜) 목록의 판정. 날짜가 없으면 순서대로 하루씩'''
    rows = []
    for n, (title, *rest) in enumerate(filings, 1):
        body, day = (*rest, None, None)[:2]
        day = day or date(2026, 11, n)
        rows.append((f'{day:%Y%m%d}{n:06d}', day, 'A1', title, body))
    frame = pd.DataFrame(rows, columns=['rcept_no', 'rcept_dt', 'stock_code', 'report_nm', 'body'])
    return [r['stage'] for r in listing_risks(frame, until, 12, 36, 5, 10, halted).get('A1', [])]


@pytest.mark.parametrize('title, stage', [
    (DELIST, '상장폐지 사유 발생'),
    ('주권매매거래정지기간변경 (상장적격성 실질심사 대상 결정)', '상장폐지 심사 대상 결정'),
    ('기타시장안내 (상장적격성 실질심사 대상결정 기한 안내)', '상장폐지 사유 발생'),
    ('기타시장안내 (상장폐지 관련 이의신청서 접수)', '상장폐지 이의신청'),
    ('기타시장안내 (상장폐지 관련 이의신청서 접수 및 개선기간 부여)', '상장폐지 개선기간 부여'),
    ('기타시장안내 (코스닥시장위원회 개최 결과 및 상장폐지 결정 안내)', '상장폐지 결정'),
    ('주권매매거래정지해제 (상장폐지에 따른 정리매매 개시)', '상장폐지 결정'),
    ('기타경영사항(자율공시) (상장폐지결정 등 효력정지 가처분 신청)', '상장폐지 결정에 대한 가처분 신청'),
    ('기타시장안내 (정기보고서 미제출 관련 상장폐지 절차 미진행)', '상장폐지 사유 발생'),
    ('[기재정정]기타시장안내 (개선기간 부여)', '상장폐지 개선기간 부여'),
    ('주요사항보고서(회생절차개시신청)', '회생절차 개시 신청'),
    ('회생절차개시결정', '회생절차 개시 결정'),
    ('회생계획인가결정', '회생계획 인가'),
    ('회생절차폐지결정', '회생절차 폐지'),
])
def test_stage_from_title(title, stage):
    assert judge((title,)) == [stage]


@pytest.mark.parametrize('title', [
    '투자유의안내 (시가총액요건 미달로 인한 상장폐지 우려 예고)',   # 주가·시가총액 우려
    '투자유의안내 (가나전자 13WR의 신주인수권 행사기간 만료 및 상장폐지 예고)',
    '상장폐지결정', '상장폐지결정 (코스닥시장 이전상장)',             # 자진 상장폐지, 시장 이전
    '주주총회소집결의 (자진상장폐지 승인을위한)',
    '주권매매거래정지 (관리종목지정사유발생)', '주권매매거래정지해제 (감자 주권 변경상장)',
    '내부결산시점관리종목지정ㆍ형식적상장폐지ㆍ상장적격성실질심사사유발생',
    '회생절차개시신청 (자회사의 주요경영사항)', '회생절차 관련 조회공시 요구',
    '불성실공시법인지정예고 (공시불이행)',
])
def test_unrelated_titles(title):
    assert judge((title, '누계벌점 | 20')) == []


@pytest.mark.parametrize('title', ['기타시장안내 (상장적격성 실질심사 대상 제외 결정)', '주권매매거래정지해제 (상장유지 결정)',
                                   '주권매매거래정지기간변경 (상장폐지 사유 해소)'])
def test_solved_company_is_excluded_until_new_reason(title):
    assert judge((DELIST,), (title,)) == []
    assert judge((DELIST,), (title,), (DELIST,)) == ['상장폐지 사유 발생']


def test_unrelated_resume_does_not_solve():
    '''감자 뒤의 변경상장이나 우회상장 심사로 거래가 다시 시작돼도 상장폐지 사유는 그대로'''
    for title in ('주권매매거래정지해제 (감자 주권 변경상장)', '주권매매거래정지해제 (우회상장 미해당)'):
        assert judge((DELIST,), (title,)) == ['상장폐지 사유 발생']


def test_added_reason_keeps_further_stage():
    decided = '기타시장안내 (상장공시위원회 개최 결과 및 상장폐지 결정)'
    assert judge((decided,), ('기타시장안내 (상장적격성 실질심사 사유 추가 관련 절차 미진행)',)) == ['상장폐지 결정']
    injunction = '기타경영사항(자율공시) (상장폐지결정 효력정지 가처분 신청)'
    assert judge((decided,), (injunction,), ('기타시장안내 (정리매매 보류 관련)',)) == ['상장폐지 결정에 대한 가처분 신청']
    assert judge((decided,), (injunction,), ('기타경영사항(자율공시) (상장폐지결정 효력정지 가처분 신청 취하)',)) == ['상장폐지 결정']


def test_reason_only_in_body():
    assert judge(('주권매매거래정지', '1.대상종목 | 가나전자\n2.정지사유 | 상장폐지 사유 발생')) == ['상장폐지 사유 발생']
    assert judge(('주권매매거래정지', '2.정지사유 | 주식의 병합')) == []


def test_review_result_only_in_body():
    title = '기타시장안내 (상장적격성 실질심사 결과 안내 )'
    unfit = '개선기간을 부여한 바 있습니다. 심의한 결과 상장폐지기준에 해당한다고 결정하였습니다.(2026.12.9)'
    improving = '기타시장안내 (개선기간 부여 결정)'
    assert judge((improving,), (title, unfit)) == judge((title, unfit.replace('폐지기준', '폐지 기준'))) == ['상장폐지 기준 해당 결정']
    assert judge((improving,), (title,)) == ['상장폐지 개선기간 부여']  # 결과를 확인할 수 없으면 앞 단계 유지
    assert judge((title, unfit), ('기타시장안내 (상장폐지 관련 이의신청서 접수)',)) == ['상장폐지 이의신청']


def test_subsidiary_marked_only_in_body():
    assert judge(('[기재정정]회생절차개시신청', '종속회사인 | 나다건설의 주요경영사항 신고')) == []


@pytest.mark.parametrize('title', ['회생절차종결결정', '회생절차개시신청기각', '회생절차개시신청취하'])
def test_finished_rehabilitation(title):
    assert judge(('주요사항보고서(회생절차개시신청)',), (title,)) == []


def test_embezzlement_ratio():
    def alleged(ratio):
        return '횡령ㆍ배임혐의발생', f'혐의발생금액(원) | 6,752,000,000\n자기자본대비(%) | {ratio}'
    assert judge(alleged('5')) == ['횡령·배임 혐의 금액 자기자본의 5%']
    assert judge(alleged('4.99')) == judge(alleged('-')) == judge(alleged('6,752,000,000')) == []
    # 진행 공시에 금액이 없으면 앞 공시의 비율 사용
    assert judge(alleged('12.3'), ('횡령ㆍ배임혐의진행사항', '진행사항 | 1심 징역 3년 선고')) == ['횡령·배임 혐의 금액 자기자본의 12.3%']
    assert judge(('횡령ㆍ배임사실확인', '자기자본대비(%) | 30.6')) == ['횡령·배임 확인 금액 자기자본의 30.6%']


@pytest.mark.parametrize('detail, left', [('불송치(혐의없음) 결정', 0), ('무죄 선고', 0), ('일부 무죄, 나머지는 유죄', 1), ('검찰 송치)', 1)])
def test_embezzlement_cleared(detail, left):
    first = '횡령ㆍ배임혐의발생', '자기자본대비(%) | 10'
    assert len(judge(first, ('횡령ㆍ배임혐의진행사항', f'진행사항 | {detail}'))) == left


def test_unfaithful_disclosure_points():
    title = '불성실공시법인지정 (공시불이행)'
    assert judge((title, '부과벌점 | 4.0\n최근 1년간 불성실공시법인 부과벌점(당해 부과벌점 포함) | 10.0')) == ['불성실공시 누계 벌점 10점']
    assert judge((title, '누계벌점 | 12')) == ['불성실공시 누계 벌점 12점']
    assert judge((title, '누계벌점 | 9.5')) == judge((title,)) == []
    assert judge((title, '누계벌점 | 12'), (title, '누계벌점 | 6')) == []  # 오래된 벌점이 빠진 경우


def test_period_and_order():
    assert judge((DELIST, None, date(2025, 12, 28))) == []
    assert judge((DELIST, None, date(2025, 12, 29))) == ['상장폐지 사유 발생']
    assert judge((DELIST, None, date(2026, 12, 29))) == []  # 공시 기준일 뒤
    assert judge(('회생절차개시결정',), ('불성실공시법인지정', '누계벌점 | 12'), (DELIST,)) == [
        '상장폐지 사유 발생', '회생절차 개시 결정', '불성실공시 누계 벌점 12점']


def test_unfinished_procedure_of_halted_company():
    '''오래 거래가 없는 회사만 12개월이 지난 상장폐지·회생절차 공시 사용. 나머지 두 종류는 12개월 유지'''
    old = date(2025, 3, 3)
    improving = '기타시장안내 (개선기간 부여 결정)', None, old
    assert judge(improving) == judge(improving, halted=['B1']) == []
    assert judge(improving, halted=['A1']) == ['상장폐지 개선기간 부여']
    assert judge(('회생절차개시결정', None, old), halted=['A1']) == ['회생절차 개시 결정']
    assert judge(improving, ('주권매매거래정지해제 (상장유지 결정)',), halted=['A1']) == []
    # 절차 안내만 다시 나와도 오래된 단계 유지
    assert judge(improving, (DELIST,), halted=['A1']) == ['상장폐지 개선기간 부여'] and judge(improving, (DELIST,)) == ['상장폐지 사유 발생']
    assert judge(('기타시장안내 (개선기간 부여 결정)', None, date(2023, 12, 28)), halted=['A1']) == []
    assert judge(('횡령ㆍ배임혐의발생', '자기자본대비(%) | 10', old), ('불성실공시법인지정', '누계벌점 | 12', old), halted=['A1']) == []


def test_solved_reasons_are_kept_apart():
    '''해소 공시는 따로 남겨 직전 리포트와 비교할 때 사용. 비율이 기준보다 낮아진 것은 해소가 아님'''
    titles = [(DELIST, None), ('회생절차개시결정', None), ('횡령ㆍ배임혐의발생', '자기자본대비(%) | 10'), ('회생절차종결결정', None),
              ('횡령ㆍ배임혐의진행사항', '진행사항 | 불송치 결정')]
    frame = pd.DataFrame([(f'202611{n:02d}000001', date(2026, 11, n), 'A1', *row) for n, row in enumerate(titles, 1)],
                         columns=['rcept_no', 'rcept_dt', 'stock_code', 'report_nm', 'body'])
    risks, solved = split_solved(listing_states(frame, UNTIL, 12, 36, 5, 10))
    assert [r['kind'] for r in risks['A1']] == ['상장폐지']
    assert {kind: r['date'] for kind, r in solved['A1'].items()} == {'회생절차': '2026-11-04', '횡령·배임': '2026-11-05'}
    frame.loc[4, 'body'] = '자기자본대비(%) | 1'
    assert list(split_solved(listing_states(frame, UNTIL, 12, 36, 5, 10))[1]['A1']) == ['회생절차']


def test_no_filings():
    assert listing_risks(pd.DataFrame(), UNTIL, 12, 36, 5, 10) == {}


def test_server_check_reads_same_titles():
    '''서버 확인용 조회문이 규칙과 같은 공시를 세는지 확인. 제목이 바뀌면 문서의 조회문과 기준 건수를 함께 수정'''
    assert f"report_nm ~ '{TITLES}'" in (ROOT / 'docs' / 'ops' / 'data_collection.md').read_text(encoding='utf-8')
