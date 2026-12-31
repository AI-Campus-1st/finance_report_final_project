'''회사의 주가를 묻는 질문에 일별 시세의 종가와 등락률로 답변. 회사는 분류 LLM이 고르고(price_filter) 코드가 확인'''

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.chat.company_financials import Company, find_listed, parse_company
from app.chat.events import EventAnswer
from app.models import Report
from app.stock_prices import LONG_PERIOD, price_facts, price_query

MAX_STOCKS = 5


@dataclass(frozen=True)
class PriceFilter:
    companies: tuple[Company, ...]
    day: date | None = None  # 질문에 적힌 날짜. None이면 시세 기준일


def parse_price_filter(raw) -> PriceFilter | None:
    '''허용한 항목만 읽고 형식이 맞지 않으면 사용하지 않음'''
    if not isinstance(raw, dict) or not isinstance(raw.get('companies'), list):
        return None
    companies = [parse_company(item) for item in raw['companies']]
    if not companies or None in companies or len(companies) > MAX_STOCKS:
        return None
    try:
        day = date.fromisoformat(raw['date']) if raw.get('date') else None
    except (TypeError, ValueError):
        return None
    return PriceFilter(tuple(dict.fromkeys(companies)), day)


def answer_prices(db: Session, report: Report, ask: PriceFilter, question: str, find_code: Callable[[str], str | None]) -> EventAnswer | None:
    '''회사마다 종가, 하루 등락률, 최근 20거래일 등락률. 한 곳이라도 찾지 못하면 None'''
    if ask.day is not None and ask.day > report.base_date:
        return None
    lines, links = [], {}
    for company in ask.companies:
        stock = find_listed(db, report, company, find_code)
        prices = db.scalars(price_query(stock.stock_code, ask.day or report.base_date).limit(LONG_PERIOD + 1)).all() if stock else []
        if not prices:
            return None
        changes = {claim.values['rule_name']: claim.values['change'] for claim in price_facts(prices, stock.stock_name, stock.stock_code)[1]}
        line = f'- {stock.stock_name}: {prices[0].trade_date} 종가 {prices[0].close:,.0f}원'
        for label, names in (('전 거래일보다', ('KRX 기준가격 등락률', '원 종가 비교')), (f'최근 {LONG_PERIOD}거래일', ('20거래일 KRX 기준가격 연결 등락률',))):
            line += next((f', {label} {changes[name]:+.2f}%' for name in names if name in changes), '')
        lines.append(line)
        links[f'/reports/stocks/{stock.stock_code}'] = f'{stock.stock_name} 종목 리포트'
    if ask.day is None:
        lines.append('가장 최근 시세 기준일의 종가예요. 현재가는 종목 리포트 화면에서 볼 수 있어요.')
    return EventAnswer('\n'.join(['한국거래소 일별 시세로 확인한 주가예요.', *lines]), [], [],
                       links=[{'label': label, 'path': path} for path, label in links.items()])
