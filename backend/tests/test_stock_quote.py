'''종목 리포트의 실시간 시세와 핵심 지표 (RPT-06), 관심 종목의 현재가 (WAT-01). 응답 표본은 2026-12-31에 받은 삼성전자 값'''

from datetime import date

import httpx
import pytest

from app import stock_quote
from app.models import Report, UserWatchlist
from tests.conftest import user_id_of
from tests.test_accounts import web  # noqa: F401 (web은 픽스처)


def quote_json(code='005930', **changes):
    return {'datas': [{
        'itemCode': code, 'closePriceRaw': '176500', 'compareToPreviousClosePriceRaw': '-4600', 'fluctuationsRatioRaw': '-2.54',
        'marketStatus': 'CLOSE', 'tradeStopType': {'code': '1', 'name': 'TRADING'},
        'localTradedAt': '2026-12-30T20:00:00+09:00', 'marketValueFullRaw': '1031868174312000', **changes}]}


def earnings_json(eps='31,809원', bps='92,903원', dividend='5,913원'):
    return {'totalInfos': [
        {'code': 'lastClosePrice', 'value': '181,100'},
        {'code': 'eps', 'value': eps, 'valueDesc': '2026.09.'}, {'code': 'bps', 'value': bps, 'valueDesc': '2026.09.'},
        {'code': 'dividend', 'value': dividend, 'valueDesc': None if dividend == 'N/A' else '2025.12.'}]}


@pytest.fixture
def source(monkeypatch):
    '''네이버 응답 대역. 값을 바꾸면 다음 요청부터 그 값을 받고, 예외를 넣으면 실패. calls는 보낸 요청'''
    answers = {'quote': quote_json(), 'earnings': earnings_json(), 'calls': [], 'now': 1000.0}

    def fetch(url):
        kind = 'quote' if 'polling' in url else 'earnings'
        assert '/005930' in url
        answers['calls'].append(kind)
        if isinstance(answers[kind], Exception):
            raise answers[kind]
        return answers[kind]

    monkeypatch.setattr(stock_quote, 'fetch', fetch)
    monkeypatch.setattr(stock_quote, 'monotonic', lambda: answers['now'])
    monkeypatch.setattr(stock_quote, '_cache', {})
    return answers


@pytest.fixture
def url(db_session):
    with db_session.begin() as db:
        for kind, code in (('stock', '005930'), ('market', None)):
            db.add(Report(kind=kind, stock_code=code, base_date=date(2026, 12, 29), report_date=date(2026, 12, 31),
                          headline='표본', summary=[], body={}, status='data_only', rule_version='v3'))
    return '/api/reports/1/quote'


def test_metrics_use_live_price_and_latest_earnings(client, url, source):
    body = client.get(url).json()
    assert body == {
        'price': 176500, 'change': -4600, 'change_pct': -2.54, 'status': 'closed', 'as_of': '2026-12-30T20:00:00+09:00',
        'market_cap': 1031868174312000, 'source_url': 'https://m.stock.naver.com/domestic/stock/005930/total',
        'metrics': {'per': 5.55, 'pbr': 1.9, 'roe': 34.24, 'dividend_yield': 3.35, 'eps': 31809, 'bps': 92903,
                    'dividend': 5913, 'earnings_basis': '2026.09', 'dividend_basis': '2025.12'}}
    source['quote'] = quote_json(closePriceRaw='200000', marketStatus='OPEN')
    source['now'] += stock_quote.QUOTE_TTL
    body = client.get(url).json()
    assert (body['status'], body['metrics']['per'], body['metrics']['pbr']) == ('open', 6.29, 2.15)


def test_requests_are_shared_until_expired(client, url, source):
    client.get(url)
    client.get(url, headers={'X-Dev-User': 'otheruser'})
    assert source['calls'] == ['quote', 'earnings']
    source['now'] += stock_quote.QUOTE_TTL
    client.get(url)
    assert source['calls'] == ['quote', 'earnings', 'quote']
    source['now'] += stock_quote.EARNINGS_TTL
    client.get(url)
    assert source['calls'][3:] == ['quote', 'earnings']


@pytest.mark.parametrize('eps, bps, dividend, expected', [
    ('-3,119원', '1,741원', 'N/A', {'per': None, 'pbr': 101.38, 'roe': -179.15, 'dividend_yield': None}),  # 적자
    ('-983원', '-120원', '0원', {'per': None, 'pbr': None, 'roe': None, 'dividend_yield': 0}),  # 자본잠식
    ('N/A', '-', 'N/A', {'per': None, 'pbr': None, 'roe': None, 'dividend_yield': None}),
])
def test_metrics_without_meaning_are_empty(client, url, source, eps, bps, dividend, expected):
    source['earnings'] = earnings_json(eps, bps, dividend)
    body = client.get(url).json()['metrics']
    assert {key: body[key] for key in expected} == expected


def test_halted_stock(client, url, source):
    source['quote'] = quote_json(marketStatus='OPEN', tradeStopType={'code': '2', 'name': 'HALTED'})
    assert client.get(url).json()['status'] == 'halted'


@pytest.mark.parametrize('failure', [httpx.ConnectTimeout('시간 초과'), {'code': 'StockConflict'}])
def test_source_failure(client, url, source, failure):
    source['earnings'] = failure
    body = client.get(url).json()
    assert body['price'] == 176500 and body['metrics'] is None

    source['quote'] = failure
    source['now'] += stock_quote.QUOTE_TTL
    response = client.get(url)
    assert response.status_code == 502 and response.json()['error']['code'] == 'QUOTE_UNAVAILABLE'
    calls = len(source['calls'])
    client.get(url)
    assert len(source['calls']) == calls  # 실패한 직후에는 다시 요청하지 않음

    source.update(quote=quote_json(), earnings=earnings_json())
    source['now'] += stock_quote.QUOTE_TTL
    assert client.get(url).json()['metrics']['per'] == 5.55


def test_only_members_and_stock_reports(client, web, url, source):  # noqa: F811
    assert web.get(url).status_code == 401
    assert client.get('/api/reports/2/quote').status_code == 404
    assert client.get('/api/reports/99/quote').status_code == 404
    assert source['calls'] == []


def test_watchlist_quotes_in_one_request(client, db_session, source):
    assert client.get('/api/me/watchlist/quotes').json() == {}  # 등록한 종목이 없으면 요청하지 않음
    user_id = user_id_of(client, db_session)
    with db_session.begin() as db:
        for code in ('005930', '035720', '999990'):
            db.add(UserWatchlist(user_id=user_id, stock_code=code, added_on=date(2026, 12, 31)))
    kakao = quote_json('035720', closePriceRaw='31650', compareToPreviousClosePriceRaw='300', fluctuationsRatioRaw='0.96')
    source['quote'] = {'datas': quote_json()['datas'] + kakao['datas']}  # 출처에 없는 999990은 빠짐
    as_of = '2026-12-30T20:00:00+09:00'
    assert client.get('/api/me/watchlist/quotes').json() == {
        '005930': {'price': 176500, 'change': -4600, 'change_pct': -2.54, 'status': 'closed', 'as_of': as_of},
        '035720': {'price': 31650, 'change': 300, 'change_pct': 0.96, 'status': 'closed', 'as_of': as_of}}
    assert source['calls'] == ['quote']


def test_watchlist_quotes_failure_and_login(client, web, db_session, source):  # noqa: F811
    assert web.get('/api/me/watchlist/quotes').status_code == 401
    user_id = user_id_of(client, db_session)
    with db_session.begin() as db:
        db.add(UserWatchlist(user_id=user_id, stock_code='005930', added_on=date(2026, 12, 31)))
    source['quote'] = httpx.ConnectTimeout('시간 초과')
    assert client.get('/api/me/watchlist/quotes').status_code == 502
    assert client.get('/api/me/watchlist').status_code == 200
