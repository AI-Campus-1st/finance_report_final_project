'''회사 하나의 매출, 영업이익, 영업이익률, 순이익을 최근 사업보고서로 답변'''

import re
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.chat.events import EventAnswer, disclosure_source
from app.chat.findings import TITLES
from app.chat.rights_burden import MIN_PEERS, peer_line, receipt_date
from app.models import RawCorpCode, RawFinancial, StockSector
from app.peers import ANNUAL_REPORT, FINANCIAL_SECTOR, OPERATING_INCOME, REVENUE, find_account, main_statements, ordered_sector
from app.stock_profile import financial_comparison

THAN_LAST_YEAR = re.compile(r'전년\s*도?\s*(?:대비|보다|에\s*비해)')  # 같은 사업보고서에 있는 전년 값으로 답할 수 있는 말
NET_INCOME = (['ifrs-full_ProfitLoss'], ['당기순이익', '당기순이익(손실)', '당기순손실', '연결당기순이익', '연결당기순이익(손실)'], ['IS', 'CIS'])
AMOUNTS = {'매출': REVENUE, '영업이익': OPERATING_INCOME, '순이익': NET_INCOME}  # 금액으로 답하는 항목과 계정
NO_REVENUE = '사업보고서에 매출액 항목이 없어요'  # 은행, 보험, 금융지주 등
CURRENCIES = {None: '원', 'KRW': '원', 'USD': '달러'}


def rounded(amount: Decimal | int) -> int:
    '''화면에 표시할 단위로 반올림. 1조 이상은 억, 1만 이상은 만 단위'''
    n = abs(int(amount))
    step = 10 ** 8 if n >= 10 ** 12 else 10 ** 4 if n >= 10 ** 4 else 1
    n = (n + step // 2) // step * step
    return n if amount >= 0 else -n


def amount_text(amount: Decimal | int, currency: str | None) -> str:
    '''금액의 크기'''
    n, unit, parts = abs(rounded(amount)), CURRENCIES.get(currency, currency), []
    if n < 10 ** 4:
        return f'{n:,}{unit}'
    for name, size in (('조', 10 ** 12), ('억', 10 ** 8), ('만', 10 ** 4)):
        if n >= size:
            parts.append(f'{n // size:,}{name}')
            n %= size
    return f'{" ".join(parts)} {unit}'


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
    name = '매출(영업수익)' if metric == '매출' and '영업수익' in row.account_nm else metric
    text = amount_text(now, row.currency)
    if metric == '매출' or not now:
        text += '이에요' if not text.endswith('달러') else '예요'
    else:
        text += f' {"흑자" if now > 0 else "적자"}예요'
    lines = [f'{name}은 {year}년 사업보고서({"연결" if row.fs_div == "CFS" else "별도"}) 기준 {text}.']
    if before is not None:
        lines.append((revenue_line if metric == '매출' else change_line)(now, before, year, row.currency))
    return lines


def percent(part: Decimal | None, whole: Decimal | None) -> float | None:
    return None if part is None or not whole else round(float(part / whole) * 100, 1)


def annual_rows(db: Session, code: str, cutoff: str) -> tuple[int | None, list[RawFinancial]]:
    '''cutoff까지 접수된 가장 최근 사업보고서의 (사업연도, 재무제표 행)'''
    annual = (RawCorpCode.stock_code == code, RawFinancial.reprt_code == ANNUAL_REPORT,
              func.substr(RawFinancial.rcept_no, 1, 8) <= cutoff)
    year = db.scalar(select(func.max(RawFinancial.bsns_year))
                     .join(RawCorpCode, RawCorpCode.corp_code == RawFinancial.corp_code).where(*annual))
    if year is None:
        return None, []
    return year, main_statements(db.scalars(
        select(RawFinancial).join(RawCorpCode, RawCorpCode.corp_code == RawFinancial.corp_code)
        .where(*annual, RawFinancial.bsns_year == year).order_by(RawFinancial.sj_div, RawFinancial.row_no)).all())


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


def answer_company_profit(db: Session, stock: StockSector, metrics: list[str], cutoff: str) -> EventAnswer | None:
    '''회사 하나의 매출, 영업이익, 영업이익률, 순이익. 이익 자료가 없으면 None

    문서 검색은 예전 감사보고서나 분기 값, 자회사의 값을 찾는 경우가 많아 표에서 조회'''
    year, rows = annual_rows(db, stock.stock_code, cutoff)
    lines = []
    for metric in ('매출', '영업이익', '영업이익률', '순이익'):
        if metric not in metrics:
            continue
        row = find_account(rows, AMOUNTS.get(metric, OPERATING_INCOME))
        if row is not None:
            lines += margin_lines(db, stock, rows, row, year, cutoff) if metric == '영업이익률' else amount_lines(metric, row, year)
        elif metric == '매출':
            lines.append(f'매출은 확인할 수 없어요. {year}년 {NO_REVENUE}.')
        else:
            return None
    lines[0] = f'{stock.stock_name}의 {lines[0]}'

    sources, keys = [], []
    receipt = max(row.rcept_no for row in rows)
    if receipt_date(receipt):
        title = dict(db.execute(TITLES, {'keys': [receipt]}).all()).get(receipt) or '사업보고서'
        sources.append(disclosure_source(1, receipt, title.strip(), receipt_date(receipt).isoformat()))
        keys.append(receipt)
    return EventAnswer('\n'.join(lines), sources, keys, None)
