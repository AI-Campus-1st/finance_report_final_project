'''종목 리포트의 기준일 시세와 같은 시기 자료 조회'''

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EventLink, RawPrice, Report


def stock_timeline(db: Session, report: Report) -> dict:
    start = report.base_date - timedelta(days=59)
    prices = db.execute(select(RawPrice.trade_date, RawPrice.close).where(
        RawPrice.stock_code == report.stock_code, RawPrice.source == 'krx',
        RawPrice.trade_date.between(start, report.base_date), RawPrice.close > 0,
    ).order_by(RawPrice.trade_date)).all()
    rows = db.scalars(select(EventLink).where(
        EventLink.stock_code == report.stock_code,
        EventLink.trade_date.between(start, report.base_date),
    ).order_by(EventLink.trade_date.desc(), EventLink.report_id.is_not(None), EventLink.link_id))
    moves = {}
    for row in rows:
        day = row.trade_date.isoformat()
        move = moves.setdefault(day, {'date': day, 'change': float(row.change), 'links': []})
        move['links'].append({
            **row.evidence, 'link_id': row.link_id, 'rcept_no': row.rcept_no, 'report_id': row.report_id,
        })
    return {'prices': [{'date': day.isoformat(), 'close': float(close)} for day, close in prices],
            'moves': list(moves.values())}
