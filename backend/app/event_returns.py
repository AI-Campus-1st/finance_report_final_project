'''종목 리포트가 사용할 사건 유형별 과거 수익률 요약'''

from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.activity import today_kst
from app.auth import get_current_user_id
from app.chat.events import EVENT_TYPES
from app.db import get_db
from app.errors import AppError
from app.models import Report

router = APIRouter(prefix='/api/reports', dependencies=[Depends(get_current_user_id)])
NOTICE = '지난 기록이며 앞으로의 주가를 뜻하지 않아요'

SUMMARY = '''
    SELECT e.event_type, r.days, count(*) AS sample_count, count(r.sector_return) AS sector_sample_count,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY r.stock_return) AS stock_median,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY r.sector_return) AS sector_median,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY r.control_return) AS control_median
    FROM event_returns r JOIN events e USING (rcept_no)
    WHERE e.event_type = ANY(:event_types) AND e.withdrawn_on IS NULL
      AND NOT (r.rcept_no::text = ANY(:exclude_receipts))
      AND r.end_date <= :as_of AND r.control_return IS NOT NULL
    GROUP BY e.event_type, r.days ORDER BY r.days
'''

RECENT_EVENTS = '''
    SELECT DISTINCT ON (event_type) event_type, event_date, rcept_no
    FROM events
    WHERE stock_code = :stock_code AND event_date <= :as_of AND withdrawn_on IS NULL
    ORDER BY event_type, event_date DESC, rcept_no DESC
'''


class PeriodSummary(BaseModel):
    days: int
    sample_count: int
    sector_sample_count: int
    stock_median: float
    sector_median: float | None
    control_median: float


class EventReturnsSummary(BaseModel):
    event_type: str
    as_of: date
    periods: list[PeriodSummary]
    notice: str = NOTICE


class SimilarCase(BaseModel):
    event_type: str
    event_date: date
    rcept_no: str
    periods: list[PeriodSummary]


class SimilarCases(BaseModel):
    as_of: date
    cases: list[SimilarCase]
    notice: str = NOTICE


def summarize_periods(db, event_types, cutoff, exclude_receipts=()):
    periods = {event_type: [] for event_type in event_types}
    if periods:
        rows = db.execute(text(SUMMARY), {
            'event_types': list(periods), 'as_of': cutoff, 'exclude_receipts': list(exclude_receipts),
        }).mappings()
        for row in rows:
            periods[row['event_type']].append(PeriodSummary(**row))
    return periods


@router.get('/event-returns')
def event_returns_summary(event_type: str, as_of: date | None = None,
                          db: Session = Depends(get_db)) -> EventReturnsSummary:
    if event_type not in EVENT_TYPES:
        raise AppError(422, 'INVALID_EVENT_TYPE', '지원하는 공시 사건 유형을 골라 주세요')
    today = today_kst()
    cutoff = min(as_of or today, today)
    periods = summarize_periods(db, [event_type], cutoff)
    return EventReturnsSummary(event_type=event_type, as_of=cutoff, periods=periods[event_type])


@router.get('/{report_id:int}/similar-cases')
def stock_similar_cases(report_id: int, db: Session = Depends(get_db)) -> SimilarCases:
    report = db.get(Report, report_id)
    if report is None or report.kind != 'stock':
        raise AppError(404, 'REPORT_NOT_FOUND', '종목 리포트를 찾을 수 없어요')
    events = db.execute(text(RECENT_EVENTS), {
        'stock_code': report.stock_code, 'as_of': report.base_date,
    }).mappings().all()
    periods = summarize_periods(db, [row['event_type'] for row in events], report.base_date,
                                [row['rcept_no'] for row in events])
    return SimilarCases(as_of=report.base_date, cases=[
        SimilarCase(**row, periods=periods[row['event_type']])
        for row in sorted(events, key=lambda row: (row['event_date'], row['rcept_no']), reverse=True)
    ])
