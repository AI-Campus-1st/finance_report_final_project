'''회사 2곳의 부채비율, 영업이익, 영업이익률을 비교하는 질문을 최근 사업보고서로 답변'''

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chat.company_profit import NOT_ONE_PROFIT, SECTOR_LEVEL, amount_text, annual_rows, percent, rounded
from app.chat.events import EventAnswer, disclosure_source, report_filing_date, sector_day
from app.chat.findings import TITLES
from app.chat.guard import STOCK_ALIASES
from app.chat.rights_burden import WORD_END, asks_other_period, named_companies, receipt_date
from app.models import RawFinancial, Report, StockSector
from app.peers import EQUITY, FINANCIAL_SECTOR, LIABILITIES, OPERATING_INCOME, REVENUE, find_account

METRIC = re.compile('영업이익률|영업이익|부채비율')
# 두 회사의 최근 연간 값만으로 답할 수 없는 말: 변화, 합계, 비교에서 뺄 회사. 이유나 분기, 다른 재무 항목은 NOT_ONE_PROFIT에서 확인
NOT_COMPARED = re.compile(r'증가|감소|성장|늘|줄|변화|개선|악화|올랐|내렸|올라|내려|전환|합계|합산|합치|합한|말고|대신|제외|빼고|(?:전년|작년|지난해)도?(?:보다|대비)')
# 회사와 항목을 뺀 질문에 있어도 되는 말. 다른 말이 남으면 자료에 없는 회사나 표현할 수 없는 조건으로 봄
KNOWN = re.compile(r'20\d\d년도?|최근|올해|작년|지난해|연간|기준|사업보고서|연결|이회사|이종목|이기업|이주식|두회사|두기업|두곳|둘|양사'
                   r'|어느|어디|어떤|누가|누구|무엇|뭐|얼마나|얼마|몇|퍼센트|각각|서로|더|많[가-힣]*|적[가-힣]*|높[가-힣]*|낮[가-힣]*|큰[가-힣]*|크(?:기|다|고|지|며|나요?|니|게)[가-힣]*|커(?:요|서)?|작[가-힣]*'
                   r'|차이[가-힣]*|나[는요]?|둘다|모두|흑자|적자|회사|기업|종목|쪽|곳|데|중에서|중에|중|가운데|사이|알려[가-힣]*|보여[가-힣]*|말해[가-힣]*|해줘[가-힣]*|해주[가-힣]*|해봐[가-힣]*|해서|하면|하고|줘[가-힣]*|주라|줄래[가-힣]*|주세요|부탁[가-힣]*'
                   r'|어때[가-힣]*|어떻게|어떤가[가-힣]*|돼[가-힣]*|되[가-힣]*|인가[가-힣]*|인지|이야|야|예요|이에요|있[가-힣]*|좀|그리고|vs|대비|보다|에서|에|의|은|는|이|가|을|를|과|와|도|랑|로|으로|[^가-힣A-Za-z0-9]', re.IGNORECASE)

OTHERS = re.compile('보다.*(?:회사|기업|종목|곳)')  # 적은 회사를 기준으로 다른 회사를 찾는 질문


@dataclass(frozen=True)
class Annual:
    '''회사 하나의 최근 사업보고서'''
    stock: StockSector
    year: int
    rows: list[RawFinancial]

    @property
    def basis(self) -> str:
        return '연결' if self.rows[0].fs_div == 'CFS' else '별도'


def compared_stocks(db: Session, report: Report, question: str, open_code: str | None) -> tuple[list[StockSector], str]:
    '''(질문에 적은 회사, 별칭을 정식 이름으로 바꾼 질문). 회사를 1곳만 적었으면 열어 본 종목(open_code)과 비교'''
    day = sector_day(db, report.base_date)
    if day is None:
        return [], question
    names = named_companies(db, report, question)
    for alias in sorted(STOCK_ALIASES, key=len, reverse=True):
        stock = db.get(StockSector, (day, STOCK_ALIASES[alias])) if alias in question.upper() else None
        if stock is not None and stock.stock_name not in question:
            # 'YG PLUS' 안의 'YG'는 바꾸지 않고, 'SK 하이닉스'의 'SK'는 다른 회사로 보지 않음
            official = '|'.join(re.escape(name) for name in names if name.upper() not in alias) or '(?!)'
            word = rf'(?<![가-힣A-Za-z0-9]){alias}(?:{WORD_END}|(?=보다|하고|대비|vs|중(?![가-힣])|{METRIC.pattern}))'
            question = re.sub(rf'({official})|{word}', lambda m: m[1] or stock.stock_name, question, flags=re.IGNORECASE)
    names = named_companies(db, report, question)
    stocks = list(db.scalars(select(StockSector).where(StockSector.base_date == day, StockSector.stock_name.in_(names))))
    if len(names) == 1 and open_code and open_code != stocks[0].stock_code:
        opened = db.get(StockSector, (day, open_code))
        stocks += [opened] if opened else []
    return stocks, question


def ratio_lines(metric: str, pair: list[Annual], marks: list[str]) -> list[str]:
    values, lines = [], []
    for item, mark in zip(pair, marks):
        name = item.stock.stock_name
        if metric == '부채비율':
            debt, equity = find_account(item.rows, LIABILITIES), find_account(item.rows, EQUITY)
            value = percent(debt and debt.thstrm_amount, equity and equity.thstrm_amount)
            missing = '부채비율을 계산할 자료가 없어요'
            if value is not None and value < 0:
                value, missing = None, '자본총계가 0보다 작아 부채비율로 비교할 수 없어요(자본잠식)'
        else:
            profit, revenue = find_account(item.rows, OPERATING_INCOME), find_account(item.rows, REVENUE)
            value = percent(profit and profit.thstrm_amount, revenue and revenue.thstrm_amount)
            missing = '매출액을 확인할 수 없어 계산할 수 없어요'
        values.append((value, name))
        lines.append(f'- {name}: {missing if value is None else f"{value:,.1f}%"}{mark}')
    if all(value is not None for value, _ in values):
        (low, _), (high, name) = sorted(values)
        lines.append(f'{name} 쪽이 {round(high - low, 1):,.1f}%p 더 높아요.' if high != low else '두 회사가 같아요.')  # 화면에 표시한 두 값의 차이
    if metric == '부채비율' and any(item.stock.sector_name == FINANCIAL_SECTOR for item in pair):
        lines.append('금융업은 부채비율로 재무 부담을 판단하지 않아요.')
    return lines


def amount_lines(pair: list[Annual], marks: list[str]) -> list[str] | None:
    found = [find_account(item.rows, OPERATING_INCOME) for item in pair]
    if None in found:
        return None
    lines = []
    for item, row, mark in zip(pair, found, marks):
        state = f'{amount_text(row.thstrm_amount, row.currency)} {"흑자" if row.thstrm_amount > 0 else "적자"}' if row.thstrm_amount else '0원'
        lines.append(f'- {item.stock.stock_name}: {state}{mark}')
    if len({row.currency or 'KRW' for row in found}) > 1:
        return [*lines, '두 회사가 사업보고서에 쓴 통화가 달라 금액의 크기는 비교할 수 없어요.']
    (low, _), (high, name) = values = sorted((rounded(row.thstrm_amount), item.stock.stock_name) for item, row in zip(pair, found))
    gap = amount_text(high - low, found[0].currency)
    if high == low:
        lines.append('두 회사가 같아요.')
    elif low >= 0:
        lines.append(f'{name} 쪽이 {gap} 더 많아요.')
    elif high <= 0:
        lines.append(f'{values[0][1]} 쪽의 적자가 {gap} 더 커요.')
    else:
        lines.append(f'{name} 쪽만 흑자예요.')
    return lines


def answer_company_compare(db: Session, report: Report, question: str, open_code: str | None = None) -> EventAnswer | None:
    '''회사 2곳의 최근 사업보고서 값을 비교. 회사가 2곳이 아니거나 표현할 수 없는 조건이 있으면 None'''
    if not METRIC.search(''.join(question.split())):
        return None
    last = report_filing_date(report)
    stocks, question = compared_stocks(db, report, question, open_code)
    if last is None or len(stocks) != 2:
        return None
    rest = question
    for stock in sorted(stocks, key=lambda s: len(s.stock_name), reverse=True):
        rest = rest.replace(stock.stock_name, '·')
    rest = ''.join(rest.split())
    metrics = list(dict.fromkeys(METRIC.findall(rest)))
    rest = METRIC.sub(' ', rest).replace('비교', ' ')
    if NOT_ONE_PROFIT.search(rest) or SECTOR_LEVEL.search(rest) or NOT_COMPARED.search(rest) or OTHERS.search(rest) or KNOWN.sub('', rest):
        return None

    pair = []
    for stock in stocks:
        year, rows = annual_rows(db, stock.stock_code, last.strftime('%Y%m%d'))
        if not rows or asks_other_period(question, year):
            return None
        pair.append(Annual(stock, year, rows))
    pair.sort(key=lambda item: question.find(item.stock.stock_name) if item.stock.stock_name in question else -1)  # 질문에 적은 순서
    same = len({(item.year, item.basis) for item in pair}) == 1
    marks = ['' if same else f' ({item.year}년 {item.basis})' for item in pair]
    title = f'{pair[0].year}년 사업보고서({pair[0].basis})' if same else '최근 사업보고서'

    lines = []
    for metric in metrics:
        compared = amount_lines(pair, marks) if metric == '영업이익' else ratio_lines(metric, pair, marks)
        if compared is None:
            return None
        lines += [f'{title}의 {metric}을 비교했어요.', *compared]
    if not same:
        lines.append('두 회사의 사업연도나 재무제표 기준(연결·별도)이 달라 차이는 참고로만 봐 주세요.')

    sources, keys = [], []
    receipts = [max(row.rcept_no for row in item.rows) for item in pair]
    titles = dict(db.execute(TITLES, {'keys': receipts}).all())
    for item, receipt in zip(pair, receipts):
        if receipt_date(receipt):
            title = f'{item.stock.stock_name} · {(titles.get(receipt) or "사업보고서").strip()}'
            sources.append(disclosure_source(len(sources) + 1, receipt, title, receipt_date(receipt).isoformat()))
            keys.append(receipt)
    return EventAnswer('\n'.join(lines), sources, keys, stocks=[item.stock.stock_code for item in pair])
