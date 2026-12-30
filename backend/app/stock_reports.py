'''종목과 시세 기준일로 공유하는 리포트 생성 및 조회'''

import json
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.activity import today_kst
from app.auth import get_current_user_id
from app.chat.llm import LLMUnavailable, OpenAIClient
from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.models import RawPrice, Report, ReportClaim, StockSector
from app.stock_profile import stock_profile

router = APIRouter(prefix='/api/reports', dependencies=[Depends(get_current_user_id)])
PROMPT_VERSION = 'stock-summary-v1'
DAILY_LLM_LIMIT = 10
SYSTEM = (
    '종목 리포트에 제시할 중요 사실을 입력 목록에서 골라 중요도 순서로 최대 3개 선택. '
    '사실은 새로 작성하지 말고 JSON 객체 {"fact_ids": [1, 2]}로 목록의 정수 번호만 반환.'
)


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


def summarize(facts):
    '''검증된 사실 목록의 순서와 선택만 LLM에 맡김'''
    settings = get_settings()
    try:
        client = OpenAIClient(settings.openai_api_key, settings.llm_chat_model, settings.embed_model,
                              min(settings.llm_timeout_seconds, 25), max_retries=0)
        answer = client.complete_json(SYSTEM, [{
            'role': 'user', 'content': json.dumps(dict(enumerate(facts, 1)), ensure_ascii=False),
        }], max_tokens=512)
    except LLMUnavailable:
        return facts[:3], None
    ids = answer.get('fact_ids')
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 3
            or any(type(i) is not int or not 1 <= i <= len(facts) for i in ids)
            or len(set(ids)) != len(ids)):
        return facts[:3], None
    return [facts[i - 1] for i in ids], settings.llm_chat_model


def make_report(db, code, prices, today, *, use_llm):
    current = prices[0]
    stock = db.scalar(select(StockSector).where(
        StockSector.stock_code == code, StockSector.base_date <= current.trade_date,
    ).order_by(StockSector.base_date.desc()).limit(1))
    name = stock.stock_name if stock else code
    close = float(current.close)
    facts = [f'{name} 종가는 {close:,.2f}원이에요.']
    claims = []
    for offset, period in ((1, '직전 거래일'), (20, '20거래일 전')):
        if len(prices) <= offset:
            continue
        previous = prices[offset]
        change = round((current.close / previous.close - 1) * 100, 2)
        sentence = f'{name} 종가는 {period} 대비 {change:+.2f}% 변했어요.'
        facts.append(sentence)
        claims.append(ReportClaim(
            seq=len(claims) + 1, text=sentence, tone='neutral', rule='stock_price_change',
            values={'rule_name': 'KRX 종가 비교', 'change': float(change)},
            evidence=[{'type': 'price', 'stock_code': code, 'stock_name': name,
                       'date': current.trade_date.isoformat(), 'previous_date': previous.trade_date.isoformat(),
                       'close': close, 'previous_close': float(previous.close), 'change': float(change)}],
        ))
    summary, model = summarize(facts) if use_llm else (facts[:3], None)
    report = Report(report_date=today, base_date=current.trade_date, kind='stock', stock_code=code,
                    headline=f'{name[:51]} 종목 리포트', summary=summary,
                    body={'stock_name': name, 'close': close, 'facts': facts,
                          'profile': stock_profile(db, code, current.trade_date)},
                    status='generated' if model else 'data_only', rule_version='stock-price-v1',
                    prompt_version=PROMPT_VERSION if model else None, llm_model=model)
    db.add(report)
    db.flush()
    for claim in claims:
        claim.report_id = report.report_id
    db.add_all(claims)
    report_id = report.report_id
    db.commit()
    return report_id


def created_today(db, today):
    return db.scalar(select(func.count()).select_from(Report).where(
        Report.kind == 'stock', Report.report_date == today,
    ))


@router.post('/stocks/{code}')
def open_stock_report(code: Annotated[str, Path(pattern=r'^[0-9A-Z]{6}$')], response: Response,
                      db: Session = Depends(get_db)) -> StockReportResult:
    today = today_kst()
    price_query = select(RawPrice).where(
        RawPrice.stock_code == code, RawPrice.source == 'krx',
        RawPrice.trade_date <= today, RawPrice.close > 0,
    ).order_by(RawPrice.trade_date.desc())
    base_date = db.scalar(price_query.with_only_columns(RawPrice.trade_date).limit(1))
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
        use_llm = False
        if created_today(db, today) < DAILY_LLM_LIMIT:
            # 다른 종목의 요청과도 LLM 한도를 공유. 잠금 후 생성 건수를 다시 조회
            if not try_lock(db, 'daily-limit', today):
                response.status_code = 202
                response.headers['Retry-After'] = '2'
                return StockReportResult(report_id=None)
            use_llm = created_today(db, today) < DAILY_LLM_LIMIT
        prices = db.scalars(price_query.where(RawPrice.trade_date <= base_date).limit(21)).all()
        report_id = make_report(db, code, prices, today, use_llm=use_llm)
    return StockReportResult(report_id=report_id)
