'''금융 캘린더 API (CAL-01)와 종목 리포트의 예정된 일정 (RPT-06)

- 일정은 배치(`pipeline/process/financial_calendar.py`)가 매일 저장한 `calendar_events`에서 조회
- 종목 리포트: 10거래일 안으로 다가온 시장 일정과 이 종목의 실적발표·배당락, 일정 10거래일 전부터 시세 기준일까지의 종목과 지수 변화
'''

from datetime import date, timedelta
from math import prod
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Date, Float, func, or_, select, text
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import CalendarEvent

INDICES = {'KOSPI': 'KS11', 'KOSDAQ': 'KQ11'}
# raw_indicators는 백엔드 모델이 없어 SQL로 조회
CLOSES = text('''SELECT obs_date, value FROM raw_indicators
                 WHERE indicator_code = :code AND obs_date BETWEEN :start AND :end''').columns(obs_date=Date, value=Float)

router = APIRouter(prefix='/api')


class CalendarItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_date: date
    kind: str
    title: str
    stock_code: str | None
    rcept_no: str | None


@router.get('/calendar')
def get_calendar(month: Annotated[str, Query(pattern=r'^20\d\d-(0[1-9]|1[0-2])$')], db: Session = Depends(get_db)) -> list[CalendarItem]:
    first = date.fromisoformat(f'{month}-01')
    following = (first + timedelta(days=31)).replace(day=1)
    rows = db.scalars(select(CalendarEvent).where(CalendarEvent.event_date >= first, CalendarEvent.event_date < following)
                      .order_by(CalendarEvent.event_date, CalendarEvent.stock_code.is_not(None), CalendarEvent.title))
    return [CalendarItem.model_validate(row) for row in rows]


def stock_events(db: Session, code, name, market, prices, base_date, report_date) -> list[dict]:
    '''prices는 시세 기준일부터 거꾸로 정렬한 최근 시세. 일정 전 구간은 최대 9거래일'''
    rows = db.scalars(select(CalendarEvent).where(
        CalendarEvent.event_date >= report_date, CalendarEvent.run_up_from < base_date,
        or_(CalendarEvent.stock_code.is_(None), CalendarEvent.stock_code == code),
        or_(CalendarEvent.rcept_no.is_(None), func.substr(CalendarEvent.rcept_no, 1, 8) < f'{report_date:%Y%m%d}'),
    ).order_by(CalendarEvent.event_date, CalendarEvent.kind)).all()
    if not rows:
        return []
    start = min(row.run_up_from for row in rows)
    closes = dict(db.execute(CLOSES, {'code': INDICES.get(market), 'start': start, 'end': base_date}).all())

    def stock_change(since):
        '''거래일마다 KRX 기준가격 대비 변화를 곱함. 기준가격이 빠진 날이 있으면 None'''
        window = [p for p in prices if p.trade_date > since]
        if not window or any(p.reference_price is None for p in window):
            return None
        return round((float(prod(p.close / p.reference_price for p in window)) - 1) * 100, 2)

    def index_change(since):
        before, after = closes.get(since), closes.get(base_date)
        return round((after / before - 1) * 100, 2) if before and after else None

    return [{
        'date': row.event_date.isoformat(), 'kind': row.kind, 'title': row.title, 'stock_code': row.stock_code,
        'rcept_no': row.rcept_no, 'since': row.run_up_from.isoformat(),
        'moves': [{'name': name, 'change': stock_change(row.run_up_from), 'unit': '%'},
                  *([{'name': market, 'change': index_change(row.run_up_from), 'unit': '%'}] if market in INDICES else [])],
    } for row in rows]


def event_fact(event) -> str:
    '''챗봇이 읽는 문장. pipeline/llm/report_common.py의 calendar_line과 같은 형식'''
    def day(iso):
        value = date.fromisoformat(iso)
        return f'{value.month}월 {value.day}일'

    moves = ', '.join(f'{m["name"]} ' + ('자료 없음' if m['change'] is None else f'{m["change"]:+.2f}%') for m in event['moves'])
    return f'예정된 일정 {day(event["date"])} {event["title"]}: {day(event["since"])}부터 시세 기준일까지 {moves}'
