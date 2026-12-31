'''회사 2곳의 부채비율, 매출, 영업이익, 영업이익률, 순이익을 최근 사업보고서로 비교'''

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.chat.company_profit import AMOUNTS, NO_REVENUE, amount_text, annual_rows, percent, rounded
from app.chat.events import EventAnswer, disclosure_source
from app.chat.findings import TITLES
from app.chat.rights_burden import receipt_date
from app.models import RawFinancial, StockSector
from app.peers import EQUITY, FINANCIAL_SECTOR, LIABILITIES, OPERATING_INCOME, REVENUE, find_account


@dataclass(frozen=True)
class Annual:
    '''회사 하나의 최근 사업보고서'''
    stock: StockSector
    year: int
    rows: list[RawFinancial]

    @property
    def basis(self) -> str:
        return '연결' if self.rows[0].fs_div == 'CFS' else '별도'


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


def amount_lines(metric: str, pair: list[Annual], marks: list[str]) -> list[str] | None:
    '''금액의 비교. 이익 자료가 없으면 None'''
    found = [find_account(item.rows, AMOUNTS[metric]) for item in pair]
    if None in found and metric != '매출':
        return None
    lines = []
    for item, row, mark in zip(pair, found, marks):
        state = NO_REVENUE if row is None else amount_text(row.thstrm_amount, row.currency)
        if metric != '매출' and row.thstrm_amount:
            state += ' 흑자' if row.thstrm_amount > 0 else ' 적자'
        lines.append(f'- {item.stock.stock_name}: {state}{mark}')
    if None in found:
        return lines
    if len({row.currency or 'KRW' for row in found}) > 1:
        return [*lines, '두 회사가 사업보고서에 쓴 통화가 달라 금액의 크기는 비교할 수 없어요.']
    (low, _), (high, name) = values = sorted((rounded(row.thstrm_amount), item.stock.stock_name) for item, row in zip(pair, found))
    gap = amount_text(high - low, found[0].currency)
    if high == low:
        lines.append('두 회사가 같아요.')
    elif low >= 0:
        lines.append(f'{name} 쪽이 {gap} 더 많아요.')
    elif high <= 0:  # 매출은 0 이상이라 이익만 해당
        lines.append(f'{values[0][1]} 쪽의 적자가 {gap} 더 커요.')
    else:
        lines.append(f'{name} 쪽만 흑자예요.')
    return lines


def compare_companies(db: Session, stocks: list[StockSector], metrics: tuple[str, ...], cutoff: str) -> EventAnswer | None:
    '''회사 2곳의 최근 사업보고서 값을 비교. 이익 자료가 없으면 None'''
    pair = [Annual(stock, *annual_rows(db, stock.stock_code, cutoff)) for stock in stocks]
    same = len({(item.year, item.basis) for item in pair}) == 1
    marks = ['' if same else f' ({item.year}년 {item.basis})' for item in pair]
    title = f'{pair[0].year}년 사업보고서({pair[0].basis})' if same else '최근 사업보고서'

    lines = []
    for metric in metrics:
        compared = amount_lines(metric, pair, marks) if metric in AMOUNTS else ratio_lines(metric, pair, marks)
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
