'''FastAPI 진입점

- 실행: 저장소 루트에서 `python -m uvicorn app.main:app --app-dir backend --env-file .env --reload`
'''

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import models  # noqa: F401  (테이블 메타데이터 등록)
from app.accounts import router as accounts_router
from app.analyst import router as analyst_router
from app.auth import register_origin_check
from app.chat.router import router as chat_router
from app.config import get_settings
from app.data_status import router as data_status_router
from app.db import Base, get_db, get_engine
from app.errors import register_error_handlers
from app.event_returns import router as event_returns_router
from app.financial_calendar import router as calendar_router
from app.glossary import router as glossary_router
from app.interest import router as interest_router
from app.market import router as market_router
from app.news import router as news_router
from app.peers import router as peers_router
from app.report_detail import router as report_detail_router
from app.reports import router as reports_router
from app.sector_reports import router as sector_reports_router
from app.sectors import router as sectors_router
from app.stock_quote import router as stock_quote_router
from app.stock_reports import router as stock_reports_router
from app.watchlist import router as watchlist_router
from app.watchlist_report import router as watchlist_report_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    if get_settings().create_tables:
        Base.metadata.create_all(get_engine())
    yield


app = FastAPI(title='산업·종목 분석 리포트 API', lifespan=lifespan)
register_error_handlers(app)
register_origin_check(app)
app.include_router(accounts_router)
app.include_router(news_router)
app.include_router(calendar_router)
app.include_router(reports_router)
app.include_router(report_detail_router)
app.include_router(event_returns_router)
app.include_router(stock_quote_router)
app.include_router(stock_reports_router)
app.include_router(sector_reports_router)
app.include_router(sectors_router)
app.include_router(interest_router)
app.include_router(analyst_router)
app.include_router(watchlist_router)
app.include_router(watchlist_report_router)
app.include_router(peers_router)
app.include_router(chat_router)
app.include_router(glossary_router)
app.include_router(data_status_router)
app.include_router(market_router)


@app.get('/api/health')
def health(db: Session = Depends(get_db)):
    '''DB 연결까지 확인. 연결하지 못하면 503 DB_UNAVAILABLE (배포 스크립트의 상태 확인에 사용)'''
    db.execute(text('SELECT 1'))
    return {'status': 'ok'}
