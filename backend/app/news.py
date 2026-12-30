'''오늘의 뉴스 카드 (화면에서 호출하지 않음, docs/spec/technical_spec.md 10장)

카드 (GET /api/news/today)
- 일반 시황 카드: 카드 날짜(brief_date)가 오늘(한국 시간) 이하인 가장 최근 카드. 비로그인 포함 전체
- 개인화 카드: 로그인 사용자의 개인화 업종(app.sectors.personal_sector) 카드 중 일반 시황 카드와 같은 날짜 카드
  - 그날 그 업종 카드가 없으면(당일 업종 변경, 생성 실패) null

카드 상세 (GET /api/news/{brief_id}): 헤드라인, 요약(줄 목록), 심화 내용, 카드 날짜, 출처
- 없는 카드 404 BRIEF_NOT_FOUND, 업종 카드는 비로그인이면 401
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
from app.errors import AppError
from app.models import NewsBrief
from app.sectors import personal_sector

router = APIRouter(prefix='/api')


class NewsCard(BaseModel):
    brief_id: int
    kind: Literal['market', 'sector']
    sector_name: str | None
    brief_date: date
    headline: str
    summary: list[str]


class NewsToday(BaseModel):
    market: NewsCard | None
    sector: NewsCard | None  # 로그인 사용자의 개인화 업종 카드. 비로그인·업종 없음·그날 카드 없음이면 null


class NewsDetail(NewsCard):
    body: str
    sources: list[dict]


def card_fields(brief: NewsBrief) -> dict:
    return {'brief_id': brief.brief_id, 'kind': brief.kind, 'sector_name': brief.sector_name,
            'brief_date': brief.brief_date, 'headline': brief.headline, 'summary': brief.summary.splitlines()}


def today_briefs(db: Session, user_id: int | None, today: date) -> tuple[NewsBrief | None, NewsBrief | None]:
    '''홈 탭에 보여 줄 (일반 시황 카드, 개인화 업종 카드). 없는 카드는 None'''
    market = db.scalar(select(NewsBrief).where(NewsBrief.kind == 'market', NewsBrief.brief_date <= today)
                       .order_by(NewsBrief.brief_date.desc()).limit(1))
    sector = None
    if user_id is not None:
        name = personal_sector(db, user_id, today)
        day = market.brief_date if market else today
        if name is not None:
            sector = db.scalar(select(NewsBrief).where(NewsBrief.kind == 'sector', NewsBrief.sector_name == name,
                                                       NewsBrief.brief_date == day))
    return market, sector


def brief_or_404(db: Session, brief_id: int, user_id: int | None) -> NewsBrief:
    brief = db.get(NewsBrief, brief_id)
    if brief is None:
        raise AppError(404, 'BRIEF_NOT_FOUND', '없는 뉴스 카드예요')
    if brief.kind == 'sector' and user_id is None:
        raise AppError(401, 'UNAUTHORIZED', '로그인이 필요해요')
    return brief


@router.get('/news/today', response_model=NewsToday)
def get_news_today(user_id: int | None = Depends(get_member_or_guest), db: Session = Depends(get_db)):
    market, sector = today_briefs(db, user_id, today_kst())
    return NewsToday(market=NewsCard(**card_fields(market)) if market else None,
                     sector=NewsCard(**card_fields(sector)) if sector else None)


@router.get('/news/{brief_id}', response_model=NewsDetail)
def get_news_detail(brief_id: int, user_id: int | None = Depends(get_member_or_guest), db: Session = Depends(get_db)):
    brief = brief_or_404(db, brief_id, user_id)
    return NewsDetail(**card_fields(brief), body=brief.body, sources=brief.sources or [])
