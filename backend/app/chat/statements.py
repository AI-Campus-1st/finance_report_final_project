'''회사의 정기보고서 1건에서 읽은 금액과 비율. 사업보고서는 연간, 분기·반기보고서는 3개월이나 연초부터 누적한 금액'''

import re
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.chat.events import EventAnswer, amount_text, disclosure_source
from app.chat.findings import TITLES
from app.chat.rights_burden import receipt_date
from app.models import RawCorpCode, RawFinancial, StockSector
from app.peers import (ANNUAL_REPORT, EQUITY, FINANCIAL_SECTOR, LIABILITIES, NET_INCOME, OPERATING_INCOME, REVENUE, find_account,
                       main_statements)

ACCOUNTS = {'매출': REVENUE, '영업이익': OPERATING_INCOME, '순이익': NET_INCOME, '부채총계': LIABILITIES}
RATIOS = {'영업이익률': (OPERATING_INCOME, REVENUE), '부채비율': (LIABILITIES, EQUITY)}
SIGNED = ('영업이익', '순이익')  # 흑자·적자를 함께 표시하는 항목
LATEST, HALF = '최근 분기', '상반기'
REPORTS = {'1분기': '11013', '2분기': '11012', HALF: '11012', '3분기': '11014'}
MONTHS = {'11013': 3, '11012': 6, '11014': 9}  # 12월 결산 회사의 분기 말
CUMULATIVE = {'11012': HALF, '11014': '1~3분기'}
CLOSED = re.compile(r'\((\d{4})\.(\d{2})\)')  # 보고서 이름의 결산월. 예: 분기보고서 (2026.09)


def percent(part: Decimal | None, whole: Decimal | None) -> float | None:
    return None if part is None or not whole else round(float(part / whole) * 100, 1)


@dataclass(frozen=True)
class Statement:
    stock: StockSector
    year: int
    rows: list[RawFinancial]
    title: str                # 보고서 이름
    period: str | None = None  # 1분기, 2분기, 상반기, 3분기. None이면 사업보고서

    @property
    def basis(self) -> str:
        return '연결' if self.rows[0].fs_div == 'CFS' else '별도'

    @property
    def receipt(self) -> str:
        return max(row.rcept_no for row in self.rows)

    @property
    def report(self) -> str:
        return self.rows[0].reprt_code

    @property
    def label(self) -> str:
        if self.period is None:
            return f'{self.year}년 사업보고서({self.basis})'
        closed = CLOSED.search(self.title)
        month = MONTHS[self.report]
        # 12월 결산이 아닌 회사의 3분기는 7~9월이 아니므로 기간의 끝을 함께 표시
        ends = f', {closed[1]}년 {int(closed[2])}월까지' if closed and (int(closed[1]), int(closed[2])) != (self.year, month) else ''
        return f'{self.year}년 {self.period}({self.basis}{ends})'

    @property
    def no_revenue(self) -> str:
        '''은행, 보험, 금융지주 등'''
        return f'{"사업보고서" if self.period is None else "보고서"}에 매출액 항목이 없어요'

    def before(self, account) -> str:
        '''전년 값의 이름. 재무상태표는 기말 잔액끼리 비교'''
        return '전년 말' if account is LIABILITIES else '전년' if self.period is None else '전년 같은 기간'

    def row(self, account) -> RawFinancial | None:
        return find_account(self.rows, account)

    def amount(self, account, before: bool = False, cumulative: bool = False) -> Decimal | None:
        row = self.row(account)
        if row is None:
            return None
        if self.period is None or row.sj_div == 'BS':
            return row.frmtrm_amount if before else row.thstrm_amount
        if cumulative or self.period == HALF:
            return row.frmtrm_add_amount if before else row.thstrm_add_amount
        if self.report != '11013' and row.thstrm_amount and row.thstrm_amount == row.thstrm_add_amount:
            return None  # 3개월 금액 자리에 누적 금액을 적은 보고서
        return row.frmtrm_q_amount if before else row.thstrm_amount

    def ratio(self, metric: str, before: bool = False) -> float | None:
        part, whole = RATIOS[metric]
        return percent(self.amount(part, before), self.amount(whole, before))


def _reports(code: str, cutoff: str, *reports: str):
    return (RawCorpCode.stock_code == code, RawCorpCode.corp_code == RawFinancial.corp_code, RawFinancial.reprt_code.in_(reports),
            func.substr(RawFinancial.rcept_no, 1, 8) <= cutoff)


def _rows(db: Session, code: str, cutoff: str, year: int, report: str) -> list[RawFinancial]:
    return main_statements(db.scalars(select(RawFinancial).where(*_reports(code, cutoff, report), RawFinancial.bsns_year == year)
                                      .order_by(RawFinancial.sj_div, RawFinancial.row_no)).all())


def annual_rows(db: Session, code: str, cutoff: str) -> tuple[int | None, list[RawFinancial]]:
    '''cutoff까지 접수된 가장 최근 사업보고서의 (사업연도, 재무제표 행)'''
    year = db.scalar(select(func.max(RawFinancial.bsns_year)).where(*_reports(code, cutoff, ANNUAL_REPORT)))
    return (None, []) if year is None else (year, _rows(db, code, cutoff, year, ANNUAL_REPORT))


def load_statement(db: Session, stock: StockSector, cutoff: str, period: str | None = None) -> Statement | None:
    '''cutoff까지 접수된 보고서 1건. 최근 분기를 물었는데 분기보고서보다 새 사업보고서가 있으면 사업보고서'''
    if period in (None, LATEST):
        year, rows = annual_rows(db, stock.stock_code, cutoff)
    if period is not None:
        codes = MONTHS if period == LATEST else (REPORTS[period],)
        found = db.execute(select(RawFinancial.bsns_year, RawFinancial.reprt_code)
                           .where(*_reports(stock.stock_code, cutoff, *codes)).distinct()).all()
        newest = max(found, key=lambda r: (r[0], MONTHS[r[1]]), default=None)
        if period == LATEST and (newest is None or (year or 0) >= newest[0]):
            period = None
        elif newest is None:
            return None
        else:
            year, rows = newest[0], _rows(db, stock.stock_code, cutoff, *newest)
            period = period if period != LATEST else next(name for name, code in REPORTS.items() if code == newest[1])
    if not rows:
        return None
    receipt = max(row.rcept_no for row in rows)
    title = dict(db.execute(TITLES, {'keys': [receipt]}).all()).get(receipt)
    return Statement(stock, year, rows, (title or ('사업보고서' if period is None else '분기·반기보고서')).strip(), period)


def cards(statements: list[Statement], named: bool = False) -> tuple[list[dict], list[str]]:
    '''(출처 카드, 접수번호). named이면 제목 앞에 회사 이름 표시'''
    sources, keys = [], []
    for item in statements:
        if filed := receipt_date(item.receipt):
            title = f'{item.stock.stock_name} · {item.title}' if named else item.title
            sources.append(disclosure_source(len(sources) + 1, item.receipt, title, filed.isoformat()))
            keys.append(item.receipt)
    return sources, keys


def account_name(metric: str, row: RawFinancial) -> str:
    return '매출(영업수익)' if metric == '매출' and '영업수익' in row.account_nm else metric


def state(metric: str, amount: Decimal, currency: str | None) -> str:
    '''금액. 이익은 흑자·적자를 함께 표시'''
    if not amount:
        return '0원'
    return amount_text(amount, currency) + (f' {"흑자" if amount > 0 else "적자"}' if metric in SIGNED else '')


def change(metric: str, now: Decimal, before: Decimal) -> str:
    '''전년 값과 견준 변화. 두 해가 모두 양수일 때만 증감률 표시'''
    if now > 0 and before > 0:
        rate = abs(float(now / before) - 1) * 100
        return f'{rate:,.1f}% {"증가" if now > before else "감소"}' if now != before else '변화 없음'
    if metric not in SIGNED or not now or not before:
        return ''
    if (now > 0) != (before > 0):
        return '흑자로 전환' if now > 0 else '적자로 전환'
    return '적자 확대' if now < before else '적자 축소' if now > before else '변화 없음'


def metric_line(item: Statement, metric: str) -> str:
    if metric in RATIOS:
        now, before = item.ratio(metric), item.ratio(metric, before=True)
        if metric == '부채비율' and now is not None and now < 0:
            return '- 부채비율: 자본총계가 0보다 작아 계산하지 않아요(자본잠식)'
        if now is None:
            return f'- {metric}: 계산할 자료가 없어요'
        name = item.before(RATIOS[metric][0])
        return f'- {metric}: {now:,.1f}%' + (f' ({name} {before:,.1f}%)' if before is not None and before >= 0 else '')
    account = ACCOUNTS[metric]
    row, now, before = item.row(account), item.amount(account), item.amount(account, before=True)
    if now is None:
        return f'- {metric}: {item.no_revenue if metric == "매출" and row is None else "보고서에서 확인할 수 없어요"}'
    currency = row.currency
    line = f'- {account_name(metric, row)}: {state(metric, now, currency)}'
    if before is None:
        return line
    moved = change(metric, now, before)
    return f'{line} ({item.before(account)} {state(metric, before, currency)}{", " + moved if moved else ""})'


def answer_amounts(item: Statement, metrics: list[str]) -> EventAnswer | None:
    '''보고서 1건의 항목을 한 줄씩 표시. 확인할 수 있는 항목이 없으면 None. 매출액 항목이 없는 회사는 없다고 답변'''
    if (all((item.ratio(m) if m in RATIOS else item.amount(ACCOUNTS[m])) is None for m in metrics)
            and not ('매출' in metrics and item.row(REVENUE) is None)):
        return None
    lines = [f'{item.stock.stock_name}의 {item.label} 기준 값이에요.', *(metric_line(item, metric) for metric in metrics)]
    if item.period not in (None, HALF) and item.report in CUMULATIVE:
        totals = [f'{m} {state(m, total, item.row(ACCOUNTS[m]).currency)}' for m in metrics
                  if m in ACCOUNTS and m != '부채총계' and (total := item.amount(ACCOUNTS[m], cumulative=True)) is not None]
        if totals:
            lines.append(f'- {CUMULATIVE[item.report]} 누적: {", ".join(totals)}')
    if '부채비율' in metrics and item.stock.sector_name == FINANCIAL_SECTOR:
        lines.append('금융업은 부채비율로 재무 부담을 판단하지 않아요.')
    return EventAnswer('\n'.join(lines), *cards([item]))
