'''종목과 시세 기준일로 공유하는 리포트 생성 및 조회'''

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.activity import today_kst
from app.auth import get_current_user_id
from app.db import get_db
from app.errors import AppError
from app.models import RawPrice, Report, StockSector
from app.stock_profile import stock_profile
from app.stock_prices import LONG_PERIOD, RULE_VERSION, price_facts, price_query
from app.stock_summary import stock_summary

router = APIRouter(prefix='/api/reports', dependencies=[Depends(get_current_user_id)])


class StockReportResult(BaseModel):
    report_id: int | None


def cached_id(db, code, base_date):
    return db.scalar(select(Report.report_id).where(
        Report.kind == 'stock', Report.stock_code == code, Report.base_date == base_date,
    ))


def try_lock(db, code, base_date):
    '''요청을 처리하는 연결의 트랜잭션 종료 시 잠금 해제'''
    return db.scalar(text(
        'SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))'
    ), {'key': f'stock-report:{code}:{base_date}'})


def make_report(db, code, prices, today):
    current = prices[0]
    stock = db.scalar(select(StockSector).where(
        StockSector.stock_code == code, StockSector.base_date <= current.trade_date,
    ).order_by(StockSector.base_date.desc()).limit(1))
    name = stock.stock_name if stock else code
    close = float(current.close)
    facts, claims, complete = price_facts(prices, name, code)
    profile = stock_profile(db, code, current.trade_date)
    summary, basis = stock_summary(db, code, name, current.trade_date, facts, claims, prices, today, profile['financial'])
    report = Report(report_date=today, base_date=current.trade_date, kind='stock', stock_code=code,
                    headline=f'{name[:51]} 종목 리포트', summary=summary,
                    body={'stock_name': name, 'close': close, **basis,
                          'profile': profile,
                          'price_basis_complete': complete},
                    status='data_only', rule_version=RULE_VERSION)
    db.add(report)
    db.flush()
    for claim in claims:
        claim.report_id = report.report_id
    db.add_all(claims)
    report_id = report.report_id
    db.commit()
    return report_id


@router.post('/stocks/{code}')
def open_stock_report(code: Annotated[str, Path(pattern=r'^[0-9A-Z]{6}$')], response: Response,
                      db: Session = Depends(get_db)) -> StockReportResult:
    today = today_kst()
    query = price_query(code, today)
    base_date = db.scalar(query.with_only_columns(RawPrice.trade_date).limit(1))
    if base_date is None:
        raise AppError(404, 'STOCK_PRICE_NOT_FOUND', '이 종목의 기준 시세가 없어요')
    report_id = cached_id(db, code, base_date)
    if report_id is not None:
        return StockReportResult(report_id=report_id)
    if not try_lock(db, code, base_date):
        response.status_code = 202
        response.headers['Retry-After'] = '2'
        return StockReportResult(report_id=None)
    # 잠금 직전에 선행 요청이 커밋했을 수 있어 다시 조회
    report_id = cached_id(db, code, base_date)
    if report_id is None:
        prices = db.scalars(query.where(RawPrice.trade_date <= base_date).limit(LONG_PERIOD + 1)).all()
        report_id = make_report(db, code, prices, today)
    return StockReportResult(report_id=report_id)
