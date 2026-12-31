'''회사 하나의 매출, 영업이익, 영업이익률, 순이익을 최근 사업보고서로 답변'''

import re
from decimal import Decimal

from sqlalchemy.orm import Session

from app.chat.events import EventAnswer, amount_text
from app.chat.rights_burden import MIN_PEERS, peer_line
from app.chat.statements import ACCOUNTS, Statement, account_name, cards, percent, state
from app.models import RawFinancial, StockSector
from app.peers import FINANCIAL_SECTOR, OPERATING_INCOME, REVENUE, find_account, ordered_sector
from app.stock_profile import financial_comparison

THAN_LAST_YEAR = re.compile(r'전년\s*도?\s*(?:대비|보다|에\s*비해)')  # 같은 사업보고서에 있는 전년 값으로 답할 수 있는 말
PROFITS = ('매출', '영업이익', '영업이익률', '순이익')  # 답변에 쓰는 순서


def change_line(now: Decimal, before: Decimal, year: int, currency: str | None) -> str:
    '''같은 사업보고서에 적힌 전년 값과의 비교'''
    past = f'전년({year - 1}년)에는 {amount_text(before, currency)} {"흑자" if before > 0 else "적자"}'
    if now > 0 > before:
        return f'{past}였고, 흑자로 바뀌었어요.'
    if now < 0 < before:
        return f'{past}였고, 적자로 바뀌었어요.'
    if not now or not before:
        return f'전년({year - 1}년)에는 {amount_text(before, currency)}이었어요.' if not before else f'{past}였어요.'
    if now == before:
        return f'{past}로 같았어요.'
    grew = abs(now) > abs(before)
    if now < 0:
        return f'{past}였고, 적자가 {"늘었어요" if grew else "줄었어요"}.'
    return f'{past}였고, {abs(float(now / before) - 1) * 100:,.1f}% {"늘었어요" if grew else "줄었어요"}.'


def revenue_line(now: Decimal, before: Decimal, year: int, currency: str | None) -> str:
    past = f'전년({year - 1}년) {amount_text(before, currency)}'
    if now == before:
        return f'{past}과 같았어요.'
    if before <= 0:
        return f'{past}보다 {"늘었어요" if now > before else "줄었어요"}.'
    return f'{past}보다 {abs(float(now / before) - 1) * 100:,.1f}% {"늘었어요" if now > before else "줄었어요"}.'


def amount_lines(metric: str, row: RawFinancial, year: int) -> list[str]:
    '''금액과 전년 값과의 비교'''
    now, before = row.thstrm_amount, row.frmtrm_amount
    text = state(metric, now, row.currency)
    text += '이에요' if text.endswith('원') else '예요'
    lines = [f'{account_name(metric, row)}은 {year}년 사업보고서({"연결" if row.fs_div == "CFS" else "별도"}) 기준 {text}.']
    if before is not None:
        lines.append((revenue_line if metric == '매출' else change_line)(now, before, year, row.currency))
    return lines


def margin_lines(db: Session, stock: StockSector, rows: list[RawFinancial], operating: RawFinancial, year: int, cutoff: str) -> list[str]:
    '''영업이익률, 전년과의 차이, 같은 시장·산업군 회사의 중앙값'''
    revenue = find_account(rows, REVENUE)
    now = percent(operating.thstrm_amount, revenue and revenue.thstrm_amount)
    if now is None:
        return [f'영업이익률은 {year}년 사업보고서에서 매출액을 확인할 수 없어 계산할 수 없어요.']
    lines = [f'영업이익률은 {year}년 사업보고서({"연결" if operating.fs_div == "CFS" else "별도"}) 기준 {now:,.1f}%예요.']
    before = percent(operating.frmtrm_amount, revenue.frmtrm_amount)
    if before is not None:
        gap = round(now - before, 1)  # 화면에 표시한 두 값의 차이
        lines.append(f'전년({year - 1}년) {before:,.1f}%보다 {abs(gap):,.1f}%p {"높아졌어요" if gap > 0 else "낮아졌어요"}.' if gap else
                     f'전년({year - 1}년)과 같아요.')
    if stock.sector_name == FINANCIAL_SECTOR:
        return lines  # 종목 리포트처럼 금융업은 산업군과 비교하지 않음
    group = ordered_sector(db, stock.base_date, [stock.sector_name])[(stock.market, stock.sector_name)]
    found = financial_comparison(db, stock.stock_code, [s.stock_code for s in group if s.stock_code != stock.stock_code], cutoff)
    if found['metrics']['op_margin']['sample_count'] >= MIN_PEERS:
        lines.append(peer_line(stock, found['metrics']['op_margin']))
    return lines


def answer_company_profit(db: Session, item: Statement, metrics: list[str], cutoff: str) -> EventAnswer | None:
    '''회사 하나의 매출, 영업이익, 영업이익률, 순이익. 이익 자료가 없으면 None

    문서 검색은 예전 감사보고서나 분기 값, 자회사의 값을 찾는 경우가 많아 표에서 조회'''
    lines = []
    for metric in PROFITS:
        if metric not in metrics:
            continue
        row = item.row(ACCOUNTS.get(metric, OPERATING_INCOME))
        if row is not None:
            lines += margin_lines(db, item.stock, item.rows, row, item.year, cutoff) if metric == '영업이익률' else amount_lines(metric, row, item.year)
        elif metric == '매출':
            lines.append(f'매출은 확인할 수 없어요. {item.year}년 {item.no_revenue}.')
        else:
            return None
    lines[0] = f'{item.stock.stock_name}의 {lines[0]}'
    return EventAnswer('\n'.join(lines), *cards([item]))
