'''회사 하나의 영업이익을 묻는 질문을 최근 사업보고서로 답변'''

import re
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.chat.events import EventAnswer, disclosure_source, report_filing_date, sector_day
from app.chat.findings import TITLES
from app.chat.rights_burden import asks_other_period, named_companies, receipt_date
from app.models import RawCorpCode, RawFinancial, Report, StockSector
from app.peers import ANNUAL_REPORT, OPERATING_INCOME, find_account, main_statements

# 최근 사업보고서의 영업이익으로 답할 수 없는 말: 이유와 뜻, 여러 해, 예상값, 회사 일부의 값, 다른 재무 항목, 다른 회사와의 비교
NOT_ONE_PROFIT = re.compile(r'영업이익률|때문|이유|왜|원인|영향|의미|뜻|계산|공식|어떻게(?!돼|되|됐)|높으면|낮으면|처럼|추이|추세|변동|이후|전후'
                            r'|예상|전망|목표|추정|컨센서스|가이던스|잠정|언제|발표|공시|부문|사업부|사업별|지역|해외|국내|제품|별도|누적|분기|반기|월별'
                            r'|유상증자|무상증자|전환사채|부채|순이익|매출|이익률|유동비율|당좌|이자|차입|현금|배당|주가|시가총액|감사|자본|자산|PER|PBR|ROE'
                            r'|연도별|매년|해마다|역대|과거|예전|연속|(?<!\d)\d{1,2}년|평균|중앙값|업종|업계|산업|경쟁사|계열사|자회사|모회사|다른|비교|상위|순위|가장',
                            re.IGNORECASE)
THAN_LAST_YEAR = re.compile(r'전년\s*도?\s*(?:대비|보다|에\s*비해)')  # 같은 사업보고서에 있는 전년 값으로 답할 수 있는 말
CURRENCIES = {None: '원', 'KRW': '원', 'USD': '달러'}


def amount_text(amount: Decimal, currency: str | None) -> str:
    '''금액의 크기. 1조 이상은 억, 1만 이상은 만 단위로 반올림'''
    n, unit = abs(int(amount)), CURRENCIES.get(currency, currency)
    if n < 10 ** 4:
        return f'{n:,}{unit}'
    step = 10 ** 8 if n >= 10 ** 12 else 10 ** 4
    n, parts = (n + step // 2) // step * step, []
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


def answer_company_profit(db: Session, report: Report, code: str, question: str) -> EventAnswer | None:
    '''회사 하나의 영업이익만 묻는 질문을 최근 사업보고서로 답변. 표현할 수 없는 조건이 있으면 None

    문서 검색은 예전 감사보고서나 분기 값을 찾는 경우가 많아 표에서 조회'''
    if '영업이익' not in ''.join(question.split()):
        return None
    day, last = sector_day(db, report.base_date), report_filing_date(report)
    stock = db.get(StockSector, (day, code)) if day else None
    if stock is None or last is None or set(named_companies(db, report, question)) - {stock.stock_name}:
        return None
    if NOT_ONE_PROFIT.search(''.join(question.replace(stock.stock_name, ' ').split())):  # '미래산업'처럼 이름에 든 말은 제외
        return None

    annual = (RawCorpCode.stock_code == code, RawFinancial.reprt_code == ANNUAL_REPORT,
              func.substr(RawFinancial.rcept_no, 1, 8) <= last.strftime('%Y%m%d'))
    year = db.scalar(select(func.max(RawFinancial.bsns_year))
                     .join(RawCorpCode, RawCorpCode.corp_code == RawFinancial.corp_code).where(*annual))
    if year is None or asks_other_period(THAN_LAST_YEAR.sub('', question), year):
        return None
    rows = main_statements(db.scalars(
        select(RawFinancial).join(RawCorpCode, RawCorpCode.corp_code == RawFinancial.corp_code)
        .where(*annual, RawFinancial.bsns_year == year).order_by(RawFinancial.sj_div, RawFinancial.row_no)).all())
    row = find_account(rows, OPERATING_INCOME)
    if row is None:
        return None

    now, before = row.thstrm_amount, row.frmtrm_amount
    basis = '연결' if row.fs_div == 'CFS' else '별도'
    result = f'{amount_text(now, row.currency)} {"흑자" if now > 0 else "적자"}예요' if now else '0원이에요'
    lines = [f'{stock.stock_name}의 영업이익은 {year}년 사업보고서({basis}) 기준 {result}.']
    if before is not None:
        lines.append(change_line(now, before, year, row.currency))

    sources, keys = [], []
    if receipt_date(row.rcept_no):
        title = dict(db.execute(TITLES, {'keys': [row.rcept_no]}).all()).get(row.rcept_no) or '사업보고서'
        sources.append(disclosure_source(1, row.rcept_no, title.strip(), receipt_date(row.rcept_no).isoformat()))
        keys.append(row.rcept_no)
    return EventAnswer('\n'.join(lines), sources, keys, None)
