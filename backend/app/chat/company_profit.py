'''회사 하나의 영업이익과 영업이익률을 묻는 질문을 최근 사업보고서로 답변'''

import re
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.chat.events import EventAnswer, disclosure_source, report_filing_date, sector_day
from app.chat.findings import TITLES
from app.chat.rights_burden import MIN_PEERS, asks_other_period, named_companies, peer_line, receipt_date
from app.models import RawCorpCode, RawFinancial, Report, StockSector
from app.peers import ANNUAL_REPORT, FINANCIAL_SECTOR, OPERATING_INCOME, REVENUE, find_account, main_statements, ordered_sector
from app.stock_profile import financial_comparison

# 최근 사업보고서의 영업이익으로 답할 수 없는 말: 이유와 뜻, 여러 해, 예상값, 회사 일부의 값, 다른 재무 항목, 다른 회사와의 비교
NOT_ONE_PROFIT = re.compile(r'때문|이유|왜|원인|영향|의미|뜻|계산|공식|어떻게(?!돼|되|됐)|높으면|낮으면|처럼|추이|추세|변동|이후|전후'
                            r'|예상|전망|목표|추정|컨센서스|가이던스|잠정|언제|발표|공시|부문|사업부|사업별|지역|해외|국내|제품|별도|누적|분기|반기|월별'
                            r'|유상증자|무상증자|전환사채|부채|순이익|매출|이익률|유동비율|당좌|이자|차입|현금|배당|주가|시가총액|감사|자본|자산|PER|PBR|ROE'
                            r'|연도별|매년|해마다|역대|과거|예전|연속|개년|(?<!\d)\d{1,2}년|경쟁사|계열사|자회사|모회사|다른|비교|상위|순위|가장',
                            re.IGNORECASE)
SECTOR_LEVEL = re.compile('평균|중앙값|업종|업계|산업')  # 비율은 산업군 중앙값과 비교하지만 금액은 비교하지 않음
THAN_LAST_YEAR = re.compile(r'전년\s*도?\s*(?:대비|보다|에\s*비해)')  # 같은 사업보고서에 있는 전년 값으로 답할 수 있는 말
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


def answer_company_profit(db: Session, report: Report, code: str, question: str) -> EventAnswer | None:
    '''회사 하나의 영업이익이나 영업이익률을 묻는 질문을 최근 사업보고서로 답변. 표현할 수 없는 조건이 있으면 None

    문서 검색은 예전 감사보고서나 분기 값, 자회사의 값을 찾는 경우가 많아 표에서 조회'''
    compact = ''.join(question.split())
    asks_margin, asks_amount = '영업이익률' in compact, re.search('영업이익(?!률)', compact)
    if not asks_margin and not asks_amount:
        return None
    day, last = sector_day(db, report.base_date), report_filing_date(report)
    stock = db.get(StockSector, (day, code)) if day else None
    if stock is None or last is None or set(named_companies(db, report, question)) - {stock.stock_name}:
        return None
    rest = ''.join(question.replace(stock.stock_name, ' ').split()).replace('영업이익률', '')  # '미래산업'처럼 이름에 든 말은 제외
    if NOT_ONE_PROFIT.search(rest) or (asks_amount and SECTOR_LEVEL.search(rest)):
        return None

    cutoff = last.strftime('%Y%m%d')
    year, rows = annual_rows(db, code, cutoff)
    if year is None or asks_other_period(THAN_LAST_YEAR.sub('', question), year):
        return None
    row = find_account(rows, OPERATING_INCOME)
    if row is None:
        return None

    lines = []
    if asks_amount:
        now, before = row.thstrm_amount, row.frmtrm_amount
        result = f'{amount_text(now, row.currency)} {"흑자" if now > 0 else "적자"}예요' if now else '0원이에요'
        lines.append(f'영업이익은 {year}년 사업보고서({"연결" if row.fs_div == "CFS" else "별도"}) 기준 {result}.')
        if before is not None:
            lines.append(change_line(now, before, year, row.currency))
    if asks_margin:
        lines += margin_lines(db, stock, rows, row, year, cutoff)
    lines[0] = f'{stock.stock_name}의 {lines[0]}'

    sources, keys = [], []
    if receipt_date(row.rcept_no):
        title = dict(db.execute(TITLES, {'keys': [row.rcept_no]}).all()).get(row.rcept_no) or '사업보고서'
        sources.append(disclosure_source(1, row.rcept_no, title.strip(), receipt_date(row.rcept_no).isoformat()))
        keys.append(row.rcept_no)
    return EventAnswer('\n'.join(lines), sources, keys, None)
