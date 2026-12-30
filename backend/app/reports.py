'''홈 리포트 카드 (HOM-01·HOM-02, docs/spec/technical_spec.md 7-1)

GET /api/reports/today
- market: 리포트 날짜가 오늘(한국 시간) 이하인 가장 최근 시장 리포트. 비로그인 포함 전체. 없으면 null
- sector: 로그인 사용자의 개인화 업종, 선택 업종 순서로 찾아 리포트가 있는 첫 산업군의 최신 리포트
  - 시장 리포트와 날짜가 달라도 표시 (산업군 1건의 생성이 실패한 날에 직전 리포트를 보여 주기 위함)
- sector_trend: 두 업종 모두 리포트가 없을 때만 선택 업종의 흐름. 최신 시장 리포트에 저장된 값을 그대로 사용

리포트 상세 (GET /api/reports/{report_id})는 app/report_detail.py
'''

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.activity import today_kst
from app.auth import get_member_or_guest
from app.db import get_db
from app.models import Report, ReportClaim
from app.report_detail import suggested_questions
from app.sectors import chosen_sector, personal_sector

router = APIRouter(prefix='/api/reports')


class ReportCard(BaseModel):
    report_id: int
    kind: Literal['market', 'sector']
    sector_name: str | None
    report_date: date
    base_date: date
    headline: str
    summary: list[str]
    suggested_questions: list[str]


class SectorTrend(BaseModel):
    '''수익률은 %, 시장 대비 차이는 %p. 계산할 시세가 부족하면 null'''
    sector_name: str
    return_1m: float | None = None
    excess_1m: float | None = None
    return_3m: float | None = None
    excess_3m: float | None = None
    return_6m: float | None = None
    excess_6m: float | None = None


class ReportsToday(BaseModel):
    market: ReportCard | None
    sector: ReportCard | None
    sector_trend: SectorTrend | None


def latest_report(db: Session, today: date, sector_name: str | None = None) -> Report | None:
    '''오늘 이하의 최신 리포트. sector_name이 없으면 시장 리포트'''
    kind = Report.kind == 'market' if sector_name is None else (Report.kind == 'sector') & (Report.sector_name == sector_name)
    return db.scalar(select(Report).where(kind, Report.report_date <= today)
                     .order_by(Report.report_date.desc()).limit(1))


def report_cards(db: Session, reports: list[Report]) -> list[ReportCard]:
    '''추천 질문에 쓸 규칙은 리포트 수와 관계없이 1번에 조회'''
    rules = {r.report_id: set() for r in reports}
    for report_id, rule in db.execute(
            select(ReportClaim.report_id, ReportClaim.rule).where(ReportClaim.report_id.in_(rules))):
        rules[report_id].add(rule)
    return [ReportCard(
        report_id=r.report_id, kind=r.kind, sector_name=r.sector_name,
        report_date=r.report_date, base_date=r.base_date, headline=r.headline,
        summary=r.summary, suggested_questions=suggested_questions(r, rules[r.report_id]),
    ) for r in reports]


def card(db: Session, report: Report) -> ReportCard:
    return report_cards(db, [report])[0]


def sector_report(db: Session, user_id: int, today: date) -> Report | None:
    for name in dict.fromkeys((personal_sector(db, user_id, today), chosen_sector(db, user_id))):
        report = latest_report(db, today, name) if name else None
        if report:
            return report
    return None


def sector_trend(market: Report | None, sector_name: str | None) -> SectorTrend | None:
    values = next((s for s in market.body.get('sectors', []) if s['sector_name'] == sector_name), None) if market else None
    return SectorTrend(**values) if values else None


@router.get('/today')
def reports_today(user_id: int | None = Depends(get_member_or_guest), db: Session = Depends(get_db)) -> ReportsToday:
    today = today_kst()
    market = latest_report(db, today)
    sector = sector_report(db, user_id, today) if user_id is not None else None
    trend = sector_trend(market, chosen_sector(db, user_id)) if user_id is not None and sector is None else None
    return ReportsToday(market=card(db, market) if market else None, sector=card(db, sector) if sector else None,
                        sector_trend=trend)
