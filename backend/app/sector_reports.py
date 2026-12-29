'''산업군 화면 API (RPT-04·RPT-05, docs/technical_spec.md 7장)

- GET /api/sectors/overview: 24개 산업군의 흐름. 최신 시장 리포트에 저장된 값을 그대로 사용하고 다시 계산하지 않음. 로그인 불필요
  - 산업군마다 최신 리포트 번호(report_id) 추가. 리포트가 없는 산업군은 null
- GET /api/reports?sector_name=&limit=: 산업군 1개의 리포트, 최신순 1~30건. 로그인 필요. 리포트가 없으면 빈 목록
'''

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.activity import today_kst
from app.auth import get_current_user_id
from app.db import get_db
from app.models import Report
from app.reports import SectorTrend, latest_report

MAX_REPORTS = 30

router = APIRouter(prefix='/api')


class OverviewSector(SectorTrend):
    report_id: int | None


class SectorsOverview(BaseModel):
    '''시장 리포트가 1건도 없으면 날짜는 null, sectors는 빈 목록'''
    report_date: date | None
    base_date: date | None
    sectors: list[OverviewSector]


class ReportListItem(BaseModel):
    report_id: int
    report_date: date
    base_date: date
    headline: str
    summary: list[str]


def latest_report_ids(db: Session, today: date) -> dict[str, int]:
    '''산업군별 최신 리포트 번호'''
    latest = (select(Report.sector_name, func.max(Report.report_date).label('day'))
              .where(Report.kind == 'sector', Report.report_date <= today).group_by(Report.sector_name).subquery())
    rows = db.execute(
        select(Report.sector_name, Report.report_id)
        .join(latest, (Report.sector_name == latest.c.sector_name) & (Report.report_date == latest.c.day))
        .where(Report.kind == 'sector'))
    return {name: report_id for name, report_id in rows}


@router.get('/sectors/overview')
def sectors_overview(db: Session = Depends(get_db)) -> SectorsOverview:
    today = today_kst()
    market = latest_report(db, today)
    if market is None:
        return SectorsOverview(report_date=None, base_date=None, sectors=[])
    report_ids = latest_report_ids(db, today)
    return SectorsOverview(
        report_date=market.report_date, base_date=market.base_date,
        sectors=[OverviewSector(**s, report_id=report_ids.get(s['sector_name'])) for s in market.body.get('sectors', [])])


@router.get('/reports')
def sector_reports(sector_name: Annotated[str, Query(min_length=1, max_length=100)],
                   limit: Annotated[int, Query(ge=1, le=MAX_REPORTS)] = MAX_REPORTS,
                   _: int = Depends(get_current_user_id), db: Session = Depends(get_db)) -> list[ReportListItem]:
    rows = db.scalars(select(Report).where(Report.kind == 'sector', Report.sector_name == sector_name,
                                           Report.report_date <= today_kst())
                      .order_by(Report.report_date.desc()).limit(limit))
    return [ReportListItem(report_id=r.report_id, report_date=r.report_date, base_date=r.base_date,
                           headline=r.headline, summary=r.summary) for r in rows]
