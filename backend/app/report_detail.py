'''시장·산업군 상세 API와 챗봇 공용 조회'''

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import get_member_or_guest
from app.chat.rights_burden import rights_burden_snapshot
from app.analyst import stock_opinions
from app.db import get_db
from app.errors import AppError
from app.models import RawAuditOpinion, RawCorpCode, Report, ReportClaim, StockSector
from app.stock_timeline import stock_timeline
from app.stock_profile import stock_profile, with_current_opinions
from app.stock_prices import corrected_stock_view

router = APIRouter(prefix='/api/reports')


class ClaimDetail(BaseModel):
    claim_id: int
    seq: int
    text: str
    tone: str
    rule: str
    rule_name: str | None
    criteria: str | None
    values: dict
    evidence: list[dict]


class ReportDetail(BaseModel):
    report_id: int
    kind: Literal['market', 'sector', 'stock']
    sector_name: str | None
    report_date: date
    base_date: date
    headline: str
    summary: list[str]
    suggested_questions: list[str]
    status: Literal['generated', 'data_only']
    body: dict
    timeline: dict | None = None
    claims: list[ClaimDetail]


def load_report(db: Session, report_id: int, user_id: int | None) -> tuple[Report, list[ReportClaim]]:
    '''재생성 중에도 같은 시점의 본문과 문장을 조회. 문장이 없는 리포트도 포함'''
    rows = db.execute(
        select(Report, ReportClaim).outerjoin(ReportClaim)
        .where(Report.report_id == report_id).order_by(ReportClaim.seq)
    ).all()
    if not rows:
        raise AppError(404, 'REPORT_NOT_FOUND', '없는 리포트예요')
    report = rows[0][0]
    if report.kind in ('sector', 'stock') and user_id is None:
        raise AppError(401, 'UNAUTHORIZED', '로그인이 필요해요')
    claims = [claim for _, claim in rows if claim is not None]
    return corrected_stock_view(db, report, claims) if report.kind == 'stock' else (report, claims)


def suggested_questions(report: Report, rules: set[str], *, has_rights_burden: bool = False) -> list[str]:
    '''기술 명세 8-4 순서대로 근거가 있는 질문을 최대 3개 선택'''
    body = report.body
    if report.kind == 'stock':
        return ['기준 거래일의 종가와 등락률을 알려 줘']
    if report.kind == 'market':
        sectors = body.get('sectors', [])
        rates = body.get('market', {}).get('rates', [])
        choices = [
            (any(s.get('median_1d') is not None for s in sectors), '오늘 가장 약했던 산업군은 어디야?'),
            ('event_surge' in rules, '평소보다 공시가 늘어난 산업군은 어디야?'),
            ('stock_move' in rules, '산업군과 다르게 움직인 종목은 어디야?'),
            (any(s.get('excess_1m') is not None for s in sectors), '최근 1개월 가장 강했던 산업군은 어디야?'),
            (any(r.get('code', '').startswith('KTB') and r.get('change') is not None for r in rates),
             '국고채 금리는 어떻게 변했어?'),
        ]
    else:
        events = body.get('events', {})
        choices = [
            (has_rights_burden,
             '이 산업군에서 최근 6개월 유상증자 공시를 냈고 부채비율이 상위 25%인 회사는 어디야?'),
            (any(events.get(k, {}).get('recent', 0) > 0 for k in ('유상증자', '전환사채')),
             '이 산업에서 자금 조달 공시를 낸 회사는 어디야?'),
            ('earnings_turn' in rules, '영업이익이 흑자나 적자로 바뀐 회사는 몇 개야?'),
            ('audit_risk' in rules, '감사의견을 확인해야 하는 회사가 있어?'),
            ('listing_risk' in rules, '상장폐지 사유나 회생절차가 있는 회사는 어디야?'),
            (body.get('trend', {}).get('excess_1m') is not None, '이 산업은 시장보다 강했어?'),
            (sum(s.get('debt_ratio') is not None for s in body.get('leaders', [])) >= 2,
             '대표 기업의 부채비율을 비교해 줘'),
            (bool(events), '최근 1개월 사건 공시는 몇 건이야?'),
        ]
    return [question for available, question in choices if available][:3]


def existing_audit_unknown_companies(db: Session, report: Report) -> list[dict]:
    '''목록 저장 이전 리포트의 기준일과 사업연도로 미확인 회사 조회'''
    snapshot = db.scalar(select(func.max(StockSector.base_date)).where(StockSector.base_date <= report.base_date))
    if snapshot is None:
        snapshot = db.scalar(select(func.min(StockSector.base_date)))
    cutoff = report.base_date.strftime('%Y%m%d')
    confirmed = (
        select(RawCorpCode.stock_code)
        .join(RawAuditOpinion, RawAuditOpinion.corp_code == RawCorpCode.corp_code)
        .where(RawCorpCode.stock_code == StockSector.stock_code,
               RawAuditOpinion.bsns_year == report.body['fiscal_year'],
               (RawAuditOpinion.term == '당기') | RawAuditOpinion.term.is_(None),
               RawAuditOpinion.opinion_group != '확인 불가',
               func.substr(RawAuditOpinion.rcept_no, 1, 8) <= cutoff)
        .exists()
    )
    rows = db.execute(select(StockSector.stock_code, StockSector.stock_name)
                      .where(StockSector.base_date == snapshot, StockSector.sector_name == report.sector_name, ~confirmed)
                      .order_by(StockSector.stock_code))
    return [{'stock_code': code, 'stock_name': name} for code, name in rows]


@router.get('/{report_id:int}')
def report_detail(report_id: int, db: Session = Depends(get_db),
                  user_id: int | None = Depends(get_member_or_guest)) -> ReportDetail:
    report, claims = load_report(db, report_id, user_id)
    body = {k: v for k, v in report.body.items() if k not in ('facts', 'rights_burden')}
    if report.kind == 'stock':
        profile = body.get('profile')
        if profile is None:
            body['profile'] = stock_profile(db, report.stock_code, report.base_date)
        else:
            # 기준일 이전에 발간됐으나 늦게 적재된 의견도 최신 조회 결과로 표시
            opinions = stock_opinions(db, report.stock_code, report.base_date, all_brokers=True)
            body['profile'] = ({**profile, 'opinions': opinions.model_dump(mode='json')['opinions']}
                               if opinions.opinions else with_current_opinions(profile))
    if (report.kind == 'sector' and body.get('audit_unknown') and body.get('fiscal_year')
            and 'audit_unknown_companies' not in body):
        companies = existing_audit_unknown_companies(db, report)
        if len(companies) == body['audit_unknown']:
            body['audit_unknown_companies'] = companies
    burden = rights_burden_snapshot(db, report) if report.kind == 'sector' else None
    if burden is not None:
        body['rights_burden'] = burden
    return ReportDetail(
        report_id=report.report_id, kind=report.kind, sector_name=report.sector_name,
        report_date=report.report_date, base_date=report.base_date, headline=report.headline,
        summary=report.summary, status=report.status,
        suggested_questions=suggested_questions(
            report, {c.rule for c in claims}, has_rights_burden=bool(burden and burden['matches'])),
        body=body,
        timeline=stock_timeline(db, report) if report.kind == 'stock' else None,
        claims=[ClaimDetail(
            claim_id=c.claim_id, seq=c.seq, text=c.text, tone=c.tone, rule=c.rule,
            rule_name=c.values.get('rule_name'), criteria=c.values.get('criteria'),
            values=c.values, evidence=c.evidence,
        ) for c in claims],
    )
