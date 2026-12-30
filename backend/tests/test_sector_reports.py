'''산업군 흐름과 지난 리포트 API 테스트. 실제 앱(app.main)의 라우터 등록까지 확인'''

from datetime import timedelta

import pytest

from tests.test_accounts import web  # noqa: F401 (web은 픽스처)
from tests.test_reports import TODAY, TREND, add_report  # noqa: F401 (add_report는 픽스처)


def reports(client, **params):
    response = client.get('/api/reports', params=params)
    assert response.status_code == 200
    return response.json()


def test_overview_without_market_report(web, add_report):  # noqa: F811
    add_report(sector='반도체')
    assert web.get('/api/sectors/overview').json() == {'report_date': None, 'base_date': None, 'sectors': []}


def test_overview_uses_latest_market_report(web, add_report):  # noqa: F811
    add_report(days=-2)
    add_report(days=-1)
    add_report(days=1)  # 내일 날짜 제외
    add_report(sector='반도체', days=-3)
    latest = add_report(sector='반도체', days=-2)
    add_report(sector='반도체', days=1)
    response = web.get('/api/sectors/overview')
    assert response.status_code == 200  # 비로그인 포함
    assert response.json() == {
        'report_date': (TODAY - timedelta(days=1)).isoformat(), 'base_date': (TODAY - timedelta(days=3)).isoformat(),
        'sectors': [{'sector_name': '반도체', **TREND, 'report_id': latest},
                    {'sector_name': '통신 서비스', **TREND, 'report_id': None}]}


def test_past_reports_latest_first(client, add_report):  # noqa: F811
    add_report(days=0)
    add_report(sector='은행')
    ids = [add_report(sector='반도체', days=d) for d in (-3, -1, -2)]
    add_report(sector='반도체', days=1)
    rows = reports(client, sector_name='반도체')
    assert [r['report_id'] for r in rows] == [ids[1], ids[2], ids[0]]
    assert rows[0] == {'report_id': ids[1], 'kind': 'sector', 'sector_name': '반도체',
                       'report_date': (TODAY - timedelta(days=1)).isoformat(),
                       'base_date': (TODAY - timedelta(days=3)).isoformat(), 'headline': '반도체 -1',
                       'summary': ['첫 줄', '둘째 줄'], 'suggested_questions': []}
    assert [r['report_id'] for r in reports(client, sector_name='반도체', limit=1)] == [ids[1]]


def test_suggested_questions_use_own_rules(client, add_report):  # noqa: F811
    add_report(sector='반도체', days=-1, rules=['earnings_turn'])
    add_report(sector='반도체', days=-2, rules=['audit_risk'])
    add_report(sector='반도체', days=-3)
    questions = [r['suggested_questions'] for r in reports(client, sector_name='반도체')]
    assert questions == [['영업이익이 흑자나 적자로 바뀐 회사는 몇 개야?'], ['감사의견을 확인해야 하는 회사가 있어?'], []]


def test_past_reports_default_limit(client, add_report):  # noqa: F811
    for day in range(31):
        add_report(sector='반도체', days=-day)
    rows = reports(client, sector_name='반도체')
    assert len(rows) == 30 and rows[0]['report_date'] == TODAY.isoformat()


def test_sector_without_report_is_empty(client, add_report):  # noqa: F811
    add_report()
    assert reports(client, sector_name='통신 서비스') == []
    assert reports(client, sector_name='없는 산업군') == []


def test_past_reports_need_login(web, add_report):  # noqa: F811
    add_report(sector='반도체')
    response = web.get('/api/reports', params={'sector_name': '반도체'})
    assert response.status_code == 401 and response.json()['error']['code'] == 'UNAUTHORIZED'


@pytest.mark.parametrize('params', [{}, {'sector_name': ''}, {'sector_name': '반도체', 'limit': 0},
                                    {'sector_name': '반도체', 'limit': 31}, {'sector_name': '반도체', 'limit': 'a'}])
def test_invalid_query(client, params):
    assert client.get('/api/reports', params=params).status_code == 422
