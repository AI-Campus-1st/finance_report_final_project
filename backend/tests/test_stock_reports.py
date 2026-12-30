'''종목 리포트 공유, 실패 시 기본 문장 저장 및 동시 생성 검증'''

import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.orm import sessionmaker

from app import stock_reports
from app.chat.llm import LLMUnavailable
from app.config import get_settings
from app.db import get_db
from app.main import app
from app.models import MartPriceAdjustEvent, RawAnalystOpinion, RawPrice, Report
from app.stock_timeline import chart_prices

URL = '/api/reports/stocks/005930'


def seed(factory, trade_date, close, source='krx', *, code='005930', cap=1000):
    with factory.begin() as db:
        db.add(RawPrice(stock_code=code, trade_date=trade_date, close=close, source=source,
                        market='KOSPI', market_cap=cap))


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


def use_settings(monkeypatch, **values):
    settings = replace(get_settings(), llm_chat_model='chat-model', embed_model='embed-model', **values)
    monkeypatch.setattr(stock_reports, 'get_settings', lambda: settings)


def test_summary_without_api_key_uses_default_sentences(monkeypatch):
    '''OpenAIClient를 바꾸지 않고 실제 생성자까지 실행'''
    use_settings(monkeypatch, openai_api_key='')
    assert stock_reports.summarize(['가', '나', '다', '라']) == (['가', '나', '다'], None)


@pytest.mark.parametrize('configured,expected', [(60.0, 25), (10.0, 10.0)])
def test_summary_calls_model_with_time_limit(monkeypatch, configured, expected):
    '''실제 OpenAIClient를 거치고 외부로 요청하는 SDK만 대체'''
    use_settings(monkeypatch, openai_api_key='test-key', llm_timeout_seconds=configured)
    options, requests = [], []

    def create(**kwargs):
        requests.append(kwargs)
        message = SimpleNamespace(content=json.dumps({'fact_ids': [2, 1]}))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    def sdk(**kwargs):
        options.append(kwargs)
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    monkeypatch.setattr('openai.OpenAI', sdk)
    assert stock_reports.summarize(['가', '나']) == (['나', '가'], 'chat-model')
    assert options == [{'api_key': 'test-key', 'timeout': expected, 'max_retries': 0}]
    assert requests[0]['model'] == 'chat-model'


def test_postgres_concurrent_users_share_stock_report(monkeypatch):
    url = os.getenv('STOCK_REPORT_TEST_DATABASE_URL')
    if not url:
        pytest.skip('임시 PostgreSQL 연결 필요')
    engine = create_engine(url)
    factory = sessionmaker(bind=engine)
    seed(factory, date(2026, 1, 5), 100)
    seed(factory, date(2026, 1, 6), 110)
    seed(factory, date(2026, 1, 6), 200, code='000660')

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
                assert second.post('/api/reports/stocks/000660').status_code == 202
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


def price_row(day, close, **values):
    return RawPrice(**{'stock_code': '005930', 'trade_date': day, 'source': 'krx', 'open': close, 'high': close,
                       'low': close, 'close': close, 'volume': 1, 'listed_shares': 1000, **values})


def test_chart_prices_use_earlier_prices_for_averages_and_skip_halted_days(db_session):
    last = date(2026, 12, 28)
    with db_session.begin() as db:
        db.add_all(price_row(last - timedelta(days=n), 1000 + n) for n in range(1, 760))
        db.add(price_row(last, 1000, open=990, high=1010, low=980))
        db.add(price_row(last + timedelta(days=1), 5000))
    with db_session() as db:
        rows = chart_prices(db, '005930', last)
    assert rows[-1] == {'date': '2026-12-28', 'open': 990, 'high': 1010, 'low': 980, 'close': 1000, 'ma5': 1002,
                        'ma20': 1009.5, 'ma60': 1029.5, 'ma120': 1059.5, 'ma200': 1099.5, 'adjustment': None}

    with db_session.begin() as db:
        halted = db.get(RawPrice, ('005930', last - timedelta(days=1), 'krx'))
        halted.open = halted.high = halted.low = halted.volume = 0
        db.get(RawPrice, ('005930', last - timedelta(days=2), 'krx')).open = 0
    with db_session() as db:
        rows = chart_prices(db, '005930', last)
    assert [row['date'] for row in rows[-2:]] == ['2026-12-26', '2026-12-28']
    assert rows[-2]['open'] is None
    assert rows[-1]['ma5'] == (1000 + 1002 + 1003 + 1004 + 1005) / 5


@pytest.mark.parametrize('kind, values, known', [
    ('merge', {'close': 5500, 'listed_shares': 200}, False),
    ('split', {'close': 210, 'listed_shares': 5000}, False),
    ('rights', {'close': 900}, True),
    ('other', {'close': 900, 'reference_price': 910}, False),
    (None, {'close': 900, 'reference_price': 1000}, False),
    (None, {'close': 900, 'reference_price': 1002}, False),
    (None, {'close': 900, 'listed_shares': 1200}, False),
])
def test_chart_averages_restart_at_price_adjustment(db_session, kind, values, known):
    start = date(2026, 12, 1)
    with db_session.begin() as db:
        db.add(price_row(start - timedelta(days=730), 1000))
        db.add_all(price_row(start + timedelta(days=n), 1000) for n in range(10))
        db.add_all(price_row(start + timedelta(days=n), **{**values, 'reference_price': values.get('reference_price') if n == 10 else None})
                   for n in range(10, 15))
        if known:
            db.add(MartPriceAdjustEvent(stock_code='005930', event_date=start + timedelta(days=10), kind=kind))
    with db_session() as db:
        rows = chart_prices(db, '005930', start + timedelta(days=14))
    assert [row['adjustment'] for row in rows] == [None] * 10 + [kind] + [None] * 4
    assert rows[9]['ma5'] == 1000
    assert (rows[10]['ma5'] is None) == bool(kind)
    assert rows[14]['ma5'] == values['close']


def test_daily_limit_uses_data_only_without_blocking_new_stock_reports(client, db_session, monkeypatch):
    monkeypatch.setattr(stock_reports, 'try_lock', lambda *args: True)
    monkeypatch.setattr(stock_reports, 'DAILY_LLM_LIMIT', 1)
    calls = []

    def summarize(facts):
        calls.append(facts)
        return facts, 'test-model'

    monkeypatch.setattr(stock_reports, 'summarize', summarize)
    day = date(2026, 1, 6)
    seed(db_session, day, 100, cap=10000)
    seed(db_session, day, 200, code='000660', cap=1)
    first = client.post(URL)
    basic = client.post('/api/reports/stocks/000660')
    assert first.status_code == basic.status_code == 200
    report_id = basic.json()['report_id']
    assert client.get(f'/api/reports/{report_id}').json()['status'] == 'data_only'
    assert client.post('/api/reports/stocks/000660').json() == basic.json()
    assert client.post(URL).json() == first.json()
    assert len(calls) == 1


def test_stock_can_generate_without_market_cap(client, db_session, monkeypatch):
    monkeypatch.setattr(stock_reports, 'try_lock', lambda *args: True)
    monkeypatch.setattr(stock_reports, 'summarize', lambda facts: (facts, 'test-model'))
    seed(db_session, date(2026, 1, 6), 100, cap=None)
    assert client.post(URL).status_code == 200


def test_stock_profile_uses_same_year_peers_and_excludes_future_filings(client, db_session, monkeypatch):
    from app.models import RawAuditOpinion, RawCorpCode, RawFinancial, StockSector

    monkeypatch.setattr(stock_reports, 'try_lock', lambda *args: True)
    monkeypatch.setattr(stock_reports, 'summarize', lambda facts: (facts, 'test-model'))
    day = date(2026, 12, 2)
    seed(db_session, day, 100)
    seed(db_session, day, 100, code='000660', cap=2000)
    seed(db_session, day, 100, code='035420', cap=3000)
    with db_session.begin() as db:
        for i, (code, sales, last_sales, profit, debt) in enumerate([
            ('005930', 120, 100, 24, 40), ('000660', 110, 100, 11, 60), ('035420', 130, 100, 13, 80),
        ], 1):
            corp = f'{i:08d}'
            db.add(RawCorpCode(corp_code=corp, corp_name=code, stock_code=code))
            db.add(StockSector(stock_code=code, base_date=day, stock_name=code, market='KOSPI',
                               sector_name='반도체 및 디스플레이', market_cap=i * 100))
            rows = [('IS', '매출액', sales, last_sales), ('IS', '영업이익', profit, None),
                    ('BS', '부채총계', debt, None), ('BS', '자본총계', 100, None)]
            for n, (kind, label, current, previous) in enumerate(rows, 1):
                db.add(RawFinancial(corp_code=corp, bsns_year=2025, reprt_code='11011', fs_div='CFS',
                                    row_no=n, sj_div=kind, account_nm=label, thstrm_amount=current,
                                    frmtrm_amount=previous, rcept_no=f'2026033000000{i}'))
        db.add(RawFinancial(corp_code='00000001', bsns_year=2026, reprt_code='11011', fs_div='CFS',
                            row_no=1, sj_div='IS', account_nm='매출액', thstrm_amount=999,
                            frmtrm_amount=100, rcept_no='20270330000001'))
        db.add(RawAuditOpinion(corp_code='00000001', bsns_year=2025, reprt_code='11011', row_no=1,
                               term='당기', auditor='표본회계', opinion_group='적정', emphasis='표본 강조사항',
                               rcept_no='20260330000001'))
        for i, broker, published in [(1, '표본증권', date(2026, 11, 1)), (2, '표본증권', date(2026, 11, 30)),
                                     (3, '예시증권', date(2026, 10, 1)), (4, '미래날짜증권', date(2026, 12, 3))]:
            db.add(RawAnalystOpinion(broker=broker, post_id=str(i), title='표본 의견',
                                     target_type='stock', stock_code='005930', published_at=published,
                                     opinion='바이', opinion_raw='buy'))
    report_id = client.post(URL).json()['report_id']
    data = client.get(f'/api/reports/{report_id}').json()['body']['profile']
    assert data['position']['rank'] == 3
    assert data['financial']['year'] == 2025
    assert data['financial']['metrics']['debt_ratio'] == {
        'value': 40, 'peer_median': 70, 'gap': -30, 'sample_count': 2,
    }
    assert data['financial']['metrics']['op_margin']['gap'] == 10
    assert data['audit']['opinions'][0]['opinion'] == '적정'
    assert [row['broker'] for row in data['opinions']] == ['표본증권', '예시증권']
    assert data['opinions'][0] == {'broker': '표본증권', 'opinion': '바이', 'published_at': '2026-11-30'}

    # 5단계로 저장한 이전 리포트도 같은 표기로 응답하고 저장된 행은 유지
    old = [{'broker': str(i), 'level': level, 'published_at': '2026-11-30'}
           for i, level in enumerate(['매우긍정', '긍정', '중립', '부정', '매우부정'])]
    with db_session.begin() as db:
        report = db.get(Report, report_id)
        db.execute(delete(RawAnalystOpinion).where(RawAnalystOpinion.stock_code == '005930'))
        report.body = {**report.body, 'profile': {**report.body['profile'], 'opinions': old}}
    data = client.get(f'/api/reports/{report_id}').json()['body']['profile']
    assert [row['opinion'] for row in data['opinions']] == ['바이', '바이', '홀드', '셀', '셀']
    assert all('level' not in row for row in data['opinions'])
    with db_session() as db:
        assert db.get(Report, report_id).body['profile']['opinions'] == old


def test_existing_stock_report_shows_late_loaded_opinions_without_regeneration(client, db_session, monkeypatch):
    day = date(2026, 12, 28)
    seed(db_session, day, 100)
    monkeypatch.setattr(stock_reports, 'try_lock', lambda *args: True)
    model_calls = []

    def summarize(facts):
        model_calls.append(facts)
        return facts, 'test-model'

    monkeypatch.setattr(stock_reports, 'summarize', summarize)
    report_id = client.post(URL).json()['report_id']
    path = f'/api/reports/{report_id}'
    original = client.get(path).json()
    assert original['body']['profile']['opinions'] == []

    with db_session.begin() as db:
        rows = [
            ('1', '예시증권', '005930', date(2026, 12, 1)),
            ('2', '예시증권', '005930', day),
            ('3', '미래날짜증권', '005930', date(2026, 12, 29)),
            ('4', '다른종목증권', '000660', day),
            ('5', '표본증권', '005930', date(2026, 12, 22)),
        ]
        db.add_all(RawAnalystOpinion(broker=broker, post_id=post_id, title='표본 의견',
                                     target_type='stock', stock_code=code, published_at=published,
                                     opinion='바이', opinion_raw='buy')
                   for post_id, broker, code, published in rows)

    assert client.post(URL).json()['report_id'] == report_id
    current = client.get(path).json()
    assert [(row['broker'], row['published_at']) for row in current['body']['profile']['opinions']] == [
        ('예시증권', '2026-12-28'), ('표본증권', '2026-12-22'),
    ]
    current['body']['profile']['opinions'] = []
    assert current == original
    assert len(model_calls) == 1
    with db_session() as db:
        assert db.get(Report, report_id).body['profile']['opinions'] == []


def test_stock_profile_ranks_by_market_cap_on_price_date(client, db_session, monkeypatch):
    '''업종 분류일의 시가총액과 순서가 달라도 시세 기준일의 KRX 시가총액으로 순위 계산'''
    from app.models import StockSector
    from app.stock_profile import stock_profile

    monkeypatch.setattr(stock_reports, 'try_lock', lambda *args: True)
    monkeypatch.setattr(stock_reports, 'summarize', lambda facts: (facts, 'test-model'))
    sector_day, day = date(2026, 12, 1), date(2026, 12, 2)
    with db_session.begin() as db:
        for code, cap in [('005930', 100), ('000660', 200), ('035420', 300), ('035720', 400)]:
            db.add(StockSector(stock_code=code, base_date=sector_day, stock_name=code, market='KOSPI',
                               sector_name='반도체 및 디스플레이', market_cap=cap))
    seed(db_session, day, 100, cap=2000)
    seed(db_session, day, 100, code='000660', cap=3000)
    seed(db_session, day, 100, code='035420', cap=1000)
    # 기준일의 KRX 시세가 없는 종목은 순위와 종목 수에서 제외
    seed(db_session, sector_day, 100, code='035720', cap=9000)
    seed(db_session, day, 100, source='pykrx', code='035720', cap=9000)

    report_id = client.post(URL).json()['report_id']
    position = client.get(f'/api/reports/{report_id}').json()['body']['profile']['position']
    assert position == {'sector': '반도체 및 디스플레이', 'market': 'KOSPI', 'date': '2026-12-02',
                        'rank': 2, 'ranked_count': 3}
    with db_session() as db:
        missing = stock_profile(db, '035720', day)['position']
    assert (missing['rank'], missing['ranked_count']) == (None, 3)


@pytest.mark.parametrize('code, before, after, reference, official', [
    ('035720', 558000, 120500, 112000, '7.59'),
    ('247540', 497400, 135900, 124700, '8.98'),
    ('366030', 89900, 19500, 15000, '30.00'),
])
def test_official_change_replaces_legacy_cached_facts(client, db_session, code, before, after, reference, official):
    from decimal import Decimal
    from app.chat.report import report_chunks
    from app.report_detail import load_report

    day = date(2026, 1, 8)
    with db_session.begin() as db:
        db.add_all([
            RawPrice(stock_code=code, trade_date=date(2026, 1, 7), source='krx', close=before),
            RawPrice(stock_code=code, trade_date=day, source='krx', close=after,
                     reference_price=reference, source_change_pct=Decimal(official)),
        ])
        legacy = Report(kind='stock', stock_code=code, base_date=day, report_date=day,
                        headline=code, summary=['이전 산식'], body={'stock_name': code, 'facts': ['이전 산식']},
                        status='generated', rule_version='stock-price-v1')
        db.add(legacy)
        db.flush()
        report_id = legacy.report_id

    response = client.get(f'/api/reports/{report_id}')
    assert response.status_code == 200
    report = response.json()
    assert report['report_id'] == report_id
    evidence, = report['claims'][0]['evidence']
    assert evidence['reference_price'] == reference
    assert evidence['change'] == float(official)
    assert any(f'+{official}%' in line for line in report['summary'])
    with db_session() as db:
        db_report, claims = load_report(db, report_id, 1)
        assert f'+{official}%' in report_chunks(db_report, claims)[0].content
        assert db.get(Report, report_id).summary == ['이전 산식']


def test_twenty_day_return_compounds_reference_moves():
    from types import SimpleNamespace
    from decimal import Decimal
    from datetime import timedelta
    from app.stock_prices import price_facts

    # 첫 거래일의 분할 후 기준가격 100과 나머지 거래일 기준가격 100
    before = date(2026, 1, 1)
    prices = [
        SimpleNamespace(trade_date=before + timedelta(days=offset), close=Decimal('101'),
                        reference_price=Decimal('100'), source_change_pct=Decimal('1'))
        for offset in range(20, 0, -1)
    ]
    prices.append(SimpleNamespace(trade_date=before, close=Decimal('500')))
    _, claims, complete = price_facts(prices, '표본', '005930')
    assert complete
    assert claims[1].values['change'] == 22.02
    missing = prices[5]
    missing.reference_price = None
    facts, claims, complete = price_facts(prices, '표본', '005930')
    assert not complete
    assert len(claims) == 1
    assert any('최근 20거래일' in line for line in facts)
