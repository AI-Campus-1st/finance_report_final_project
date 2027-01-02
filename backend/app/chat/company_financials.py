'''분류 LLM이 고른 회사, 항목, 기간(financial_filter)을 최근 정기보고서로 답변. 회사 이름과 기간은 코드가 다시 확인'''

import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.activity import today_kst
from app.chat.company_compare import compare_companies
from app.chat.company_profit import PROFITS, THAN_LAST_YEAR, answer_company_profit
from app.chat.events import EventAnswer, join_answers, report_filing_date, sector_day
from app.chat.guard import COMPANY_MARK, alias_code, is_stock_code
from app.chat.rights_burden import answer_company_burden, asks_other_period, awaits_annual_report
from app.chat.statements import ACCOUNTS, HALF, LATEST, RATIOS, REPORTS, answer_amounts, load_statement
from app.models import Report, StockSector

METRICS = (*ACCOUNTS, *RATIOS)
PERIODS = (*REPORTS, LATEST)
QUARTER = re.compile(r'([1-4])\s*분기')
# 같은 보고서에 있는 전년 같은 기간의 값으로 답할 수 있는 말
SAME_PERIOD = re.compile(r'(?:전년|작년|지난\s*해)\s*(?:동기|같은\s*(?:기간|분기)|[1-4]\s*분기)?\s*(?:대비|보다|에\s*비해|와\s*비교|과\s*비교)|전년\s*동기')
OTHER_YEAR = re.compile(r'(?<!\d)(?:\d{4}|\d{2})\s*년|올해|금년|작년|재작년|지난\s*해|전년')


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
    period: str | None = None  # PERIODS 중 하나. None이면 최근 사업보고서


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
    period = raw.get('period') or None
    if (not companies or None in companies or not metrics or any(metric not in METRICS for metric in metrics)
            or period not in (None, *PERIODS)):
        return None
    return FinancialFilter(tuple(dict.fromkeys(companies)), tuple(dict.fromkeys(metrics)), period)


def with_open_stock(ask, question: str, opened: Company, this_stock: re.Pattern):
    '''companies가 있는 조건(재무, 주가)에 사용. 열어 본 종목을 묻는 질문에서 "이 회사"를 그 종목으로 바꾸고, 빠졌으면 넣음'''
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


def asks_other_quarter(question: str, year: int, period: str) -> bool:
    '''분기·반기보고서의 사업연도나 분기가 아닌 기간을 물었는지'''
    rest = re.sub(rf'(?<!\d)(?:{year}|{year % 100:02d})\s*년', '', SAME_PERIOD.sub('', question))
    this_year = today_kst().year
    if this_year in (year, year + 1):
        rest = re.sub(r'올해|금년' if this_year == year else r'(?<!재)작년|지난\s*해|전년', '', rest)
    return (OTHER_YEAR.search(rest) is not None or '하반기' in rest or ('상반기' in rest and period != HALF)
            or any(f'{n}분기' != period for n in QUARTER.findall(rest)))


def with_note(note: str, answer: EventAnswer | None) -> EventAnswer | None:
    return replace(answer, text=f'{note}\n{answer.text}') if note and answer else answer


def answer_company_financials(db: Session, report: Report, ask: FinancialFilter, question: str,
                              find_code: Callable[[str], str | None]) -> EventAnswer | None:
    '''회사 하나의 값이나 두 곳의 비교. 상장사를 찾지 못했거나 보고서에 없는 기간을 물었으면 None'''
    last = report_filing_date(report)
    if last is None or len(ask.companies) > 2:
        return None
    stocks = [find_listed(db, report, company, find_code) for company in ask.companies]
    if None in stocks or len({stock.stock_code for stock in stocks}) != len(stocks):
        return None
    cutoff = last.strftime('%Y%m%d')
    found = [load_statement(db, stock, cutoff, ask.period) for stock in stocks]
    asked = THAN_LAST_YEAR.sub('', question)
    for item in found:
        if item is None or (asks_other_period(asked, item.year) if ask.period is None else
                            asks_other_quarter(question, item.year, item.period or ask.period)):
            return None
    note = ''
    if ask.period is None and all(awaits_annual_report(asked, item.year) for item in found):
        year = found[0].year
        note = f'이 앱의 자료에는 {year + 1}년 사업보고서가 아직 없어 가장 최근인 {year}년 값으로 답해요.'
    if len(found) == 2:
        return with_note(note, compare_companies(found, ask.metrics))

    [item], metrics = found, list(ask.metrics)
    if item.period is not None:
        return answer_amounts(item, metrics)
    answers = []
    if profits := [metric for metric in metrics if metric in PROFITS]:
        answers.append(answer_company_profit(db, item, profits, cutoff))
    if '부채총계' in metrics:
        answers.append(answer_amounts(item, ['부채총계']))
    if '부채비율' in metrics:
        answers.append(answer_company_burden(db, report, item.stock.stock_code))
    return with_note(note, join_answers(answers))
