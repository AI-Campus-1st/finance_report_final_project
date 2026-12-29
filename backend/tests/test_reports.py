'''홈 리포트 카드 (GET /api/reports/today) 테스트. 실제 앱(app.main)의 라우터 등록까지 확인'''

from datetime import timedelta

import pytest

from app.activity import today_kst
from app.models import Report, ReportClaim, UserSectorPref, UserSectorSignal
from tests.conftest import user_id_of
from tests.test_accounts import web  # noqa: F401 (web은 픽스처)

TODAY = today_kst()
TREND = {'return_1m': 1.2, 'excess_1m': -0.4, 'return_3m': 2.0, 'excess_3m': 0.1, 'return_6m': None, 'excess_6m': None}


@pytest.fixture
def add_report(db_session):
    '''리포트 1건 저장 → report_id. days: 오늘부터의 날짜 차이'''
    def add(days=0, sector=None, rules=()):
        body = {'facts': ['챗봇용 근거']}
        if sector is None:
            body['sectors'] = [{'sector_name': name, 'median_1d': 0.5, **TREND} for name in ('반도체', '통신 서비스')]
        with db_session() as db:
            report = Report(report_date=TODAY + timedelta(days=days), base_date=TODAY + timedelta(days=days - 2),
                            kind='sector' if sector else 'market', sector_name=sector, headline=f'{sector or "시장"} {days}',
                            summary=['첫 줄', '둘째 줄'], body=body, status='generated', rule_version='v2')
            db.add(report)
            db.flush()
            db.add_all(ReportClaim(report_id=report.report_id, seq=i, text='문장', tone='neutral', rule=rule, values={},
                                   evidence=[]) for i, rule in enumerate(rules, 1))
            db.commit()
            return report.report_id
    return add


@pytest.fixture
def member(client, db_session):
    '''관심 업종과 챗봇 신호를 정하는 함수. 같은 회원으로 요청하는 client와 함께 사용'''
    def set_sectors(chosen, signal=None):
        uid = user_id_of(client, db_session)
        with db_session() as db:
            db.add(UserSectorPref(user_id=uid, sector_name=chosen))
            if signal:
                db.add(UserSectorSignal(user_id=uid, sector_name=signal, source='chat', ref_key='1'))
            db.commit()
    return set_sectors


def today(client):
    response = client.get('/api/reports/today')
    assert response.status_code == 200
    return response.json()


def test_no_report(web, client, member):  # noqa: F811
    empty = {'market': None, 'sector': None, 'sector_trend': None}
    assert today(web) == empty
    member('반도체')
    assert today(client) == empty


def test_guest_gets_latest_market_report_up_to_today(web, add_report):  # noqa: F811
    add_report(days=-2)
    report_id = add_report(days=-1, rules=['event_surge', 'stock_move'])
    add_report(days=1)
    add_report(sector='반도체')
    body = today(web)
    market = body['market']
    assert market['report_id'] == report_id and market['kind'] == 'market' and market['sector_name'] is None
    assert market['report_date'] == (TODAY - timedelta(days=1)).isoformat()
    assert market['base_date'] == (TODAY - timedelta(days=3)).isoformat()
    assert market['summary'] == ['첫 줄', '둘째 줄']
    assert len(market['suggested_questions']) == 3
    assert not {'body', 'facts', 'status'} & market.keys()
    assert body['sector'] is None and body['sector_trend'] is None  # 비로그인은 개인 정보 제외


def test_personal_sector_comes_first(client, add_report, member):
    add_report()
    add_report(sector='은행')
    add_report(sector='반도체', days=-3)
    report_id = add_report(sector='반도체', days=-1)  # 시장 리포트와 날짜가 달라도 표시
    member('은행', signal='반도체')
    body = today(client)
    assert body['sector']['report_id'] == report_id and body['sector']['sector_name'] == '반도체'
    assert body['sector_trend'] is None


def test_falls_back_to_chosen_sector(client, add_report, member):
    add_report()
    report_id = add_report(sector='은행')
    member('은행', signal='반도체')  # 반도체 리포트가 없음
    assert today(client)['sector']['report_id'] == report_id


def test_trend_of_chosen_sector_without_report(client, add_report, member):
    add_report()
    add_report(sector='은행')
    member('통신 서비스', signal='반도체')
    body = today(client)
    assert body['sector'] is None
    assert body['sector_trend'] == {'sector_name': '통신 서비스', **TREND}


def test_trend_missing_in_market_report(client, add_report, member):
    add_report()
    member('없는 업종')
    body = today(client)
    assert body['sector'] is None and body['sector_trend'] is None


def test_detail_is_registered_after_today(web, add_report):  # noqa: F811
    report_id = add_report()
    assert web.get(f'/api/reports/{report_id}').json()['report_id'] == report_id
