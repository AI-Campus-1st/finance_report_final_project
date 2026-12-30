'''종목 리포트의 기준일 시세와 같은 시기 자료 조회'''

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EventLink, MartPriceAdjustEvent, RawPrice, Report
from app.stock_prices import PRICE_LIMIT, price_query

PRICE_DAYS = 730
MOVE_DAYS = 60
MOVING_AVERAGES = (5, 20, 60, 120, 200)
# 2년의 거래일은 500일 이하. 첫날의 200일 이동평균에 앞선 199거래일 필요
MAX_ROWS = 700
# 기준가격은 호가 단위로 맞춰져 조정이 없어도 직전 종가와 조금 다름 (2,072원 → 2,075원)
REFERENCE_TOLERANCE = 0.3


def price_adjustment(prev: RawPrice, row: RawPrice) -> str | None:
    '''조정일 표는 수동으로 적재하므로 표에 없는 날은 시세로 판정'''
    change = (row.reference_price or row.close) / prev.close - 1
    # 기준가격이 없으면 하루 가격제한폭을 넘은 변화만 조정으로 판정
    if abs(change) * 100 <= (REFERENCE_TOLERANCE if row.reference_price else PRICE_LIMIT):
        return None
    shares = row.listed_shares / prev.listed_shares if row.listed_shares and prev.listed_shares else 1
    if shares > 1.01 and change < 0:
        return 'split'
    if shares < 0.99 and change > 0:
        return 'merge'
    return 'other' if row.reference_price else None


def chart_prices(db: Session, code: str, base_date) -> list[dict]:
    '''원 시세와 이동평균. 가격 조정일을 포함하는 이동평균은 None'''
    rows = db.scalars(price_query(code, base_date).limit(MAX_ROWS)).all()[::-1]
    known = dict(db.execute(select(MartPriceAdjustEvent.event_date, MartPriceAdjustEvent.kind).where(
        MartPriceAdjustEvent.stock_code == code)).all())
    start = base_date - timedelta(days=PRICE_DAYS - 1)
    closes, prices = [], []  # closes: 마지막 가격 조정일부터의 종가
    for i, row in enumerate(rows):
        adjustment = known.get(row.trade_date) or (price_adjustment(rows[i - 1], row) if i else None)
        if adjustment:
            closes = []
        closes.append(float(row.close))
        if row.trade_date < start:
            continue
        prices.append({
            'date': row.trade_date.isoformat(), 'close': closes[-1],
            **{key: float(value) if (value := getattr(row, key)) else None for key in ('open', 'high', 'low')},
            **{f'ma{n}': round(sum(closes[-n:]) / n, 2) if len(closes) >= n else None for n in MOVING_AVERAGES},
            'adjustment': adjustment,
        })
    return prices


def stock_timeline(db: Session, report: Report) -> dict:
    rows = db.scalars(select(EventLink).where(
        EventLink.stock_code == report.stock_code,
        EventLink.trade_date.between(report.base_date - timedelta(days=MOVE_DAYS - 1), report.base_date),
    ).order_by(EventLink.trade_date.desc(), EventLink.report_id.is_not(None), EventLink.link_id))
    moves = {}
    for row in rows:
        day = row.trade_date.isoformat()
        move = moves.setdefault(day, {'date': day, 'change': float(row.change), 'links': []})
        move['links'].append({
            **row.evidence, 'link_id': row.link_id, 'rcept_no': row.rcept_no, 'report_id': row.report_id,
        })
    return {'prices': chart_prices(db, report.stock_code, report.base_date), 'moves': list(moves.values())}
