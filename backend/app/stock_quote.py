'''실시간 시세와 종목 리포트의 핵심 지표 (RPT-06, WAT-01, docs/spec/functions.md 4-2, 4-4)

- GET /api/reports/{report_id}/quote: 조회하는 시점의 시세와, 그 시세로 계산한 핵심 지표
- live_quotes: 여러 종목의 시세를 요청 1건으로 조회. 관심 종목 목록(app/watchlist.py)도 사용
- 출처: 네이버페이 증권의 비공식 주소 2개. 예고 없이 바뀌거나 막힐 수 있음 (docs/spec/data_specification.md 3-6)
  - 시세를 받지 못하면 502 QUOTE_UNAVAILABLE, 실적만 받지 못하면 metrics가 null
- DB에 저장하지 않음. 리포트의 요약, 차트, 분석 문장은 KRX 시세(raw_prices)를 그대로 사용
- 받은 값은 서버 메모리에 두고 유효 시간 동안 모든 회원이 함께 사용
'''

import logging
import re
from datetime import datetime
from threading import Lock
from time import monotonic
from typing import Literal

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_current_user_id
from app.db import get_db
from app.errors import AppError
from app.models import Report

QUOTE_URL = 'https://polling.finance.naver.com/api/realtime/domestic/stock/{}'
EARNINGS_URL = 'https://m.stock.naver.com/api/stock/{}/integration'
PAGE_URL = 'https://m.stock.naver.com/domestic/stock/{}/total'
HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
TIMEOUT = 5
QUOTE_TTL = 10  # 초. 화면의 갱신 주기(frontend/src/hooks/useQuote.js)와 같음. 실패한 요청도 이 시간 뒤에 다시 시도
EARNINGS_TTL = 3600

logger = logging.getLogger(__name__)
router = APIRouter(prefix='/api/reports', dependencies=[Depends(get_current_user_id)])

_cache: dict[str, tuple[float, dict | None]] = {}
_lock = Lock()


class Metrics(BaseModel):
    per: float | None
    pbr: float | None
    roe: float | None             # %
    dividend_yield: float | None  # %
    eps: float | None
    bps: float | None
    dividend: float | None        # 주당배당금(원)
    earnings_basis: str | None    # EPS와 BPS에 반영된 마지막 분기. 예: 2026.09
    dividend_basis: str | None


class LiveQuote(BaseModel):
    price: float
    change: float      # 전 거래일 KRX 종가 대비(원)
    change_pct: float
    status: Literal['open', 'closed', 'halted']
    as_of: datetime


class StockQuote(LiveQuote):
    market_cap: int
    source_url: str
    metrics: Metrics | None


def fetch(url: str) -> dict:
    response = httpx.get(url, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def cached(url: str, parse, ttl: int) -> dict | None:
    '''유효 시간 안이면 받아 둔 값, 지났으면 새로 받은 값. 받지 못하면 None'''
    # shortcut: 잠금 하나로 요청을 한 번에 1건씩 보냄, 동시 이용자가 늘어 대기가 길어지면 종목별 잠금으로 변경
    with _lock:
        expires, value = _cache.get(url, (0, None))
        if monotonic() < expires:
            return value
        try:
            value = parse(fetch(url))
        except Exception as error:  # noqa: BLE001 - 비공식 주소라 응답 형식이 바뀐 경우도 받지 못한 것으로 처리
            logger.warning('시세 조회 실패 %s: %r', url, error)
            value, ttl = None, QUOTE_TTL
        _cache[url] = (monotonic() + ttl, value)
        return value


def parse_quote(item: dict) -> dict:
    if item['tradeStopType']['name'] != 'TRADING':
        status = 'halted'
    else:
        status = 'open' if item['marketStatus'] == 'OPEN' else 'closed'
    return {
        'price': float(item['closePriceRaw']), 'change': float(item['compareToPreviousClosePriceRaw']),
        'change_pct': float(item['fluctuationsRatioRaw']), 'status': status, 'as_of': item['localTradedAt'],
        'market_cap': int(item['marketValueFullRaw']),
    }


def live_quotes(codes: list[str]) -> dict[str, dict]:
    '''종목코드별 시세. 출처에 없는 종목은 빠짐'''
    quotes = cached(QUOTE_URL.format(','.join(codes)),
                    lambda data: {item['itemCode']: parse_quote(item) for item in data['datas']}, QUOTE_TTL)
    if not quotes:
        raise AppError(502, 'QUOTE_UNAVAILABLE', '실시간 시세를 불러오지 못했어요')
    return quotes


def number(value: str | None) -> float | None:
    '''"31,809원"에서 숫자만 읽음. "N/A"와 "-"는 None'''
    found = re.match(r'-?\d[\d,]*(\.\d+)?', value or '')
    return float(found[0].replace(',', '')) if found else None


def parse_earnings(data: dict) -> dict:
    info = {row['code']: row for row in data['totalInfos']}

    def read(code):
        row = info.get(code, {})
        return number(row.get('value')), (row.get('valueDesc') or '').strip('.') or None

    (eps, earnings_basis), (bps, _), (dividend, dividend_basis) = read('eps'), read('bps'), read('dividend')
    return {'eps': eps, 'bps': bps, 'dividend': dividend, 'earnings_basis': earnings_basis, 'dividend_basis': dividend_basis}


def ratio(value: float | None, base: float | None, scale: int = 1) -> float | None:
    '''base가 0 이하(적자, 자본잠식)이면 뜻이 없는 값이라 None'''
    return round(value / base * scale, 2) if value is not None and base is not None and base > 0 else None


def metrics(price: float, earnings: dict) -> Metrics:
    eps, bps, dividend = earnings['eps'], earnings['bps'], earnings['dividend']
    return Metrics(per=ratio(price, eps), pbr=ratio(price, bps), roe=ratio(eps, bps, 100),
                   dividend_yield=ratio(dividend, price, 100), **earnings)


@router.get('/{report_id:int}/quote')
def stock_quote(report_id: int, db: Session = Depends(get_db)) -> StockQuote:
    report = db.get(Report, report_id)
    if report is None or report.kind != 'stock':
        raise AppError(404, 'REPORT_NOT_FOUND', '종목 리포트를 찾을 수 없어요')
    code = report.stock_code
    db.close()  # 외부 응답을 기다리는 동안 DB 연결을 잡고 있지 않음
    quote = live_quotes([code])[code]
    earnings = cached(EARNINGS_URL.format(code), parse_earnings, EARNINGS_TTL)
    return StockQuote(**quote, source_url=PAGE_URL.format(code),
                      metrics=metrics(quote['price'], earnings) if earnings else None)
