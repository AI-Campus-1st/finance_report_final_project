'''헤더의 코스피·코스닥 지수 API 테스트 (COM-01)'''

from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app.market import GRAPH_DAYS
from tests.test_accounts import web  # noqa: F401 (web은 픽스처)

LAST = date(2026, 12, 29)


@pytest.fixture
def add_closes(db_session):
    with db_session() as db:
        db.execute(text('CREATE TABLE raw_indicators (indicator_code TEXT, obs_date DATE, value NUMERIC)'))
        db.commit()

    def add(code, closes):
        '''마지막 값이 LAST의 종가가 되도록 하루 간격으로 저장'''
        with db_session() as db:
            for i, value in enumerate(reversed(closes)):
                db.execute(text('INSERT INTO raw_indicators VALUES (:c, :d, :v)'),
                           {'c': code, 'd': (LAST - timedelta(days=i)).isoformat(), 'v': value})
            db.commit()
    return add


def test_indices_without_login(web, add_closes):  # noqa: F811
    add_closes('KQ11', [800, 760])
    add_closes('KS11', [5000, 5139.25, 5238.44])
    add_closes('KTB3Y', [3.4, 3.5])  # 금리는 제외
    response = web.get('/api/market/indices')
    assert response.status_code == 200
    assert response.json() == [
        {'code': 'KS11', 'name': '코스피', 'date': '2026-12-29', 'value': 5238.44, 'change': 1.93, 'closes': [5000, 5139.25, 5238.44]},
        {'code': 'KQ11', 'name': '코스닥', 'date': '2026-12-29', 'value': 760, 'change': -5.0, 'closes': [800, 760]}]


def test_recent_days_only(web, add_closes):  # noqa: F811
    add_closes('KS11', list(range(100, 100 + GRAPH_DAYS + 5)))
    [kospi] = web.get('/api/market/indices').json()
    assert kospi['closes'] == list(range(105, 105 + GRAPH_DAYS))


def test_too_few_closes(web, add_closes):  # noqa: F811
    assert web.get('/api/market/indices').json() == []
    add_closes('KS11', [5000])
    assert web.get('/api/market/indices').json() == []
