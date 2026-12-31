'''헤더의 코스피·코스닥 지수 API (COM-01, docs/spec/functions.md 4-6)

- GET /api/market/indices: 지수마다 마지막 거래일의 종가, 전 거래일 대비 변화율, 최근 종가 목록. 로그인 불필요
- 값은 매일 수집하는 종가(raw_indicators). 장중 시세가 아님
- 계산 방법은 시장 리포트의 시장 흐름과 같음 (pipeline/llm/report_market.py의 market_values)
- 종가가 2일보다 적은 지수는 목록에서 뺌
'''

from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import Date, Float, text
from sqlalchemy.orm import Session

from app.db import get_db

INDICES = {'KS11': '코스피', 'KQ11': '코스닥'}
GRAPH_DAYS = 20  # 그래프에 표시하는 거래일 수 (약 1개월)

# raw_indicators는 백엔드 모델이 없어 SQL로 조회
CLOSES = text('''SELECT obs_date, value FROM raw_indicators WHERE indicator_code = :code
                 ORDER BY obs_date DESC LIMIT :days''').columns(obs_date=Date, value=Float)

router = APIRouter(prefix='/api')


class MarketIndex(BaseModel):
    code: str
    name: str
    date: date             # 마지막 거래일
    value: float           # 그날 종가
    change: float          # 전 거래일 대비 변화율(%)
    closes: list[float]    # 최근 종가, 오래된 날부터


def market_indices(db: Session) -> list[MarketIndex]:
    found = []
    for code, name in INDICES.items():
        rows = db.execute(CLOSES, {'code': code, 'days': GRAPH_DAYS}).all()[::-1]
        if len(rows) < 2:
            continue
        closes = [r.value for r in rows]
        found.append(MarketIndex(code=code, name=name, date=rows[-1].obs_date, value=closes[-1],
                                 change=round((closes[-1] / closes[-2] - 1) * 100, 2), closes=closes))
    return found


@router.get('/market/indices')
def get_market_indices(db: Session = Depends(get_db)) -> list[MarketIndex]:
    return market_indices(db)
