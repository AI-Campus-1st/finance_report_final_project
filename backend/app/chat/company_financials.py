'''분류 LLM이 고른 회사와 항목(financial_filter)을 최근 사업보고서로 답변. 회사 이름과 기간은 코드가 다시 확인'''

import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chat.company_compare import compare_companies
from app.chat.company_profit import THAN_LAST_YEAR, answer_company_profit, annual_rows
from app.chat.events import EventAnswer, report_filing_date, sector_day
from app.chat.guard import COMPANY_MARK, alias_code, is_stock_code
from app.chat.rights_burden import answer_company_burden, asks_other_period
from app.models import Report, StockSector

METRICS = ('매출', '영업이익', '영업이익률', '순이익', '부채비율')


@dataclass(frozen=True)
class Company:
    '''질문이 가리키는 회사. 분류 LLM이 적은 값이라 find_listed로 확인한 뒤 사용'''
    name: str             # 질문에 적힌 이름
    official: str | None  # 분류 LLM이 아는 상장 종목명
    code: str | None      # 분류 LLM이 아는 종목코드


@dataclass(frozen=True)
class FinancialFilter:
    companies: tuple[Company, ...]
    metrics: tuple[str, ...]


def parse_company(raw) -> Company | None:
    if not isinstance(raw, dict):
        return None
    name, official, code = (v.strip() if isinstance(v := raw.get(key), str) else '' for key in ('name', 'official', 'code'))
    if not name and not official:
        return None
    return Company((name or official)[:40], official[:40] or None, code if is_stock_code(code) else None)


def parse_financial_filter(raw) -> FinancialFilter | None:
    '''허용한 항목만 읽고 형식이 맞지 않으면 사용하지 않음'''
    if not isinstance(raw, dict) or not isinstance(raw.get('companies'), list) or not isinstance(raw.get('metrics'), list):
        return None
    companies, metrics = [parse_company(item) for item in raw['companies']], raw['metrics']
    if not companies or None in companies or not metrics or any(metric not in METRICS for metric in metrics):
        return None
    return FinancialFilter(tuple(dict.fromkeys(companies)), tuple(dict.fromkeys(metrics)))


def with_open_stock(ask: FinancialFilter, question: str, opened: Company, this_stock: re.Pattern) -> FinancialFilter:
    '''열어 본 종목을 묻는 질문에서 "이 회사"를 그 종목으로 바꾸고, 빠졌으면 넣음'''
    companies = [opened if this_stock.fullmatch(c.name) or opened.code == c.code or opened.name in (c.name, c.official) else c for c in ask.companies]
    if opened not in companies:
        # 질문에 적지 않은 회사는 앞 대화에서 온 것
        companies = [opened, *(c for c in companies if c.name in question)]
    return replace(ask, companies=tuple(dict.fromkeys(companies)))


def plain(name: str) -> str:
    return re.sub(r'\s', '', COMPANY_MARK.sub('', name)).casefold()


def shortened(short: str, full: str) -> bool:
    '''줄여 쓴 이름인지. short의 글자가 full에 순서대로 모두 있으면 True'''
    letters = iter(full)
    return len(short) > 1 and all(letter in letters for letter in short)


def find_listed(db: Session, report: Report, company: Company, find_code: Callable[[str], str | None]) -> StockSector | None:
    '''기준일의 상장 종목. 이름, 별칭 표, 예전 회사명 순으로 찾고, 분류 LLM의 종목코드는 이름이 맞을 때만 사용'''
    day = sector_day(db, report.base_date)
    if day is None:
        return None
    listed = {plain(name): code for name, code in db.execute(select(StockSector.stock_name, StockSector.stock_code).where(StockSector.base_date == day))}
    words = [word for word in (company.name, company.official) if word]
    for find in (lambda word: listed.get(plain(word)), alias_code, find_code):
        for word in words:
            stock = db.get(StockSector, (day, code)) if (code := find(word)) else None
            if stock is not None:
                return stock
    stock = db.get(StockSector, (day, company.code)) if company.code else None
    if stock is None or not any(shortened(plain(word), plain(stock.stock_name)) or shortened(plain(stock.stock_name), plain(word)) for word in words):
        return None
    return stock


def answer_company_financials(db: Session, report: Report, ask: FinancialFilter, question: str,
                              find_code: Callable[[str], str | None]) -> EventAnswer | None:
    '''회사 하나의 값이나 두 곳의 비교. 상장사를 찾지 못했거나 최근 사업연도가 아닌 기간을 물었으면 None'''
    last = report_filing_date(report)
    if last is None or len(ask.companies) > 2:
        return None
    stocks = [find_listed(db, report, company, find_code) for company in ask.companies]
    if None in stocks or len({stock.stock_code for stock in stocks}) != len(stocks):
        return None
    cutoff = last.strftime('%Y%m%d')
    for stock in stocks:
        year, rows = annual_rows(db, stock.stock_code, cutoff)
        if not rows or asks_other_period(THAN_LAST_YEAR.sub('', question), year):
            return None
    if len(stocks) == 2:
        return compare_companies(db, stocks, ask.metrics, cutoff)

    answers = []
    if '부채비율' in ask.metrics:
        answers.append(answer_company_burden(db, report, stocks[0].stock_code))
    if profits := [metric for metric in ask.metrics if metric != '부채비율']:
        answers.append(answer_company_profit(db, stocks[0], profits, cutoff))
    if None in answers:
        return None
    cards = {card['url']: card for answer in answers for card in answer.sources}  # 두 답변의 사업보고서가 같으면 출처는 하나
    return EventAnswer('\n'.join(answer.text for answer in answers), [{**card, 'n': n} for n, card in enumerate(cards.values(), start=1)],
                       list(dict.fromkeys(key for answer in answers for key in answer.keys)))
