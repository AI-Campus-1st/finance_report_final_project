'''종목 리포트 공유, 실패 시 기본 문장 저장 및 동시 생성 검증'''

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Event

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app import stock_reports
from app.chat.llm import LLMUnavailable
from app.db import get_db
from app.main import app
from app.models import RawPrice, Report

URL = '/api/reports/stocks/005930'


def seed(factory, trade_date, close, source='krx'):
    with factory.begin() as db:
        db.add(RawPrice(stock_code='005930', trade_date=trade_date, close=close, source=source))


def test_stock_report_shared_by_users_on_same_trade_date(client, db_session, monkeypatch):
    monkeypatch.setattr(stock_reports, 'try_lock', lambda *args: True)
    calls = []

    def summarize(facts):
        calls.append(facts)
        return facts, 'test-model'

    monkeypatch.setattr(stock_reports, 'summarize', summarize)
    seed(db_session, date(2026, 1, 5), 100)
    seed(db_session, date(2026, 1, 6), 110)
    seed(db_session, date(2026, 1, 7), 999, source='pykrx')

    first = client.post(URL)
    assert first.status_code == 200
    shared_id = first.json()['report_id']
    second_user = {'X-Dev-User': 'otheruser'}
    assert client.post(URL, headers=second_user).json()['report_id'] == shared_id
    detail = client.get(f'/api/reports/{shared_id}', headers=second_user).json()
    assert detail['kind'] == 'stock'
    assert detail['base_date'] == '2026-01-06'
    assert detail['claims'][0]['values']['change'] == 10.0
    assert len(calls) == 1

    seed(db_session, date(2026, 1, 7), 121)
    assert client.post(URL).json()['report_id'] != shared_id
    assert client.get(f'/api/reports/{shared_id}').json() == detail
    assert len(calls) == 2


def test_stock_report_waits_without_calling_model(client, db_session, monkeypatch):
    seed(db_session, date(2026, 1, 5), 100)
    monkeypatch.setattr(stock_reports, 'try_lock', lambda *args: False)

    response = client.post(URL)

    assert response.status_code == 202
    assert response.json() == {'report_id': None}
    with db_session() as db:
        assert db.scalar(select(func.count()).select_from(Report)) == 0


def test_stock_report_caches_data_when_model_unavailable(client, db_session, monkeypatch):
    seed(db_session, date(2026, 1, 5), 100)
    monkeypatch.setattr(stock_reports, 'try_lock', lambda *args: True)
    calls = []

    def fail(*args, **kwargs):
        calls.append(True)
        raise LLMUnavailable()

    monkeypatch.setattr(stock_reports, 'OpenAIClient', fail)
    report_id = client.post(URL).json()['report_id']
    assert client.post(URL).json()['report_id'] == report_id
    assert client.get(f'/api/reports/{report_id}').json()['status'] == 'data_only'
    assert len(calls) == 1


def test_postgres_concurrent_users_share_stock_report(monkeypatch):
    url = os.getenv('STOCK_REPORT_TEST_DATABASE_URL')
    if not url:
        pytest.skip('임시 PostgreSQL 연결 필요')
    engine = create_engine(url)
    factory = sessionmaker(bind=engine)
    seed(factory, date(2026, 1, 5), 100)
    seed(factory, date(2026, 1, 6), 110)

    def get_test_db():
        with factory() as db:
            yield db

    model_started, finish_model = Event(), Event()
    calls = []

    def summarize(facts):
        calls.append(facts)
        model_started.set()
        assert finish_model.wait(timeout=15)
        return facts, 'test-model'

    monkeypatch.setattr(stock_reports, 'summarize', summarize)
    monkeypatch.setitem(app.dependency_overrides, get_db, get_test_db)
    try:
        with TestClient(app, headers={'X-Dev-User': 'firstuser'}) as first, \
                TestClient(app, headers={'X-Dev-User': 'seconduser'}) as second, \
                ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(first.post, URL)
            try:
                assert model_started.wait(timeout=10), future.result(timeout=1).text
                assert second.post(URL).status_code == 202
            finally:
                finish_model.set()
            generated = future.result(timeout=10)
            assert generated.status_code == 200
            assert second.post(URL).json() == generated.json()
            assert len(calls) == 1
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(Report)
                                 .where(Report.kind == 'stock')) == 1
    finally:
        engine.dispose()



def test_stock_detail_shows_only_timeline_links_through_its_base_date(client, db_session, monkeypatch):
    from app.models import EventLink

    monkeypatch.setattr(stock_reports, 'try_lock', lambda *args: True)
    monkeypatch.setattr(stock_reports, 'summarize', lambda facts: (facts, 'test-model'))
    base_date = date(2026, 1, 6)
    seed(db_session, date(2026, 1, 5), 100)
    seed(db_session, base_date, 110)
    report_id = client.post(URL).json()['report_id']
    seed(db_session, date(2026, 1, 7), 115)
    with db_session.begin() as db:
        for code, day in [('005930', base_date), ('005930', date(2026, 1, 7)), ('000660', base_date)]:
            db.add(EventLink(stock_code=code, trade_date=day, change=10, rcept_no='20260106000001',
                             evidence={'title': '표본 공시', 'date': day.isoformat()}))
    timeline = client.get(f'/api/reports/{report_id}').json()['timeline']
    assert [row['date'] for row in timeline['prices']] == ['2026-01-05', '2026-01-06']
    assert [move['date'] for move in timeline['moves']] == ['2026-01-06']
    assert [link['rcept_no'] for link in timeline['moves'][0]['links']] == ['20260106000001']
