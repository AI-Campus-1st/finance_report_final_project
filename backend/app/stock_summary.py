'''종목 리포트의 3줄 요약: 업종과 비교한 종목의 등락, 종목의 주요 공시나 실적, 업종 흐름'''

import re

from sqlalchemy import Date, bindparam, or_, select, text
from sqlalchemy.orm import Session

from app.analyst import months_before
from app.financial_calendar import event_fact, stock_events
from app.models import Report, ReportClaim, StockSector

# 주주명부폐쇄, 임원 소유상황처럼 대부분의 회사가 내는 공시는 제외
MAJOR = re.compile('주요사항보고서|판매ㆍ공급계약|배당결정|주식소각|자기주식|잠정|손익구조|신규시설투자|타법인주식|소송|최대주주변경|합병|분할|'
                   '조회공시|투자판단|상장폐지|상장적격성|관리종목|회생절차|횡령|배임|부도|불성실공시')
MAX_EVIDENCE = 5
FILINGS = text('''
    SELECT rcept_no, rcept_dt, report_nm FROM raw_disclosures
    WHERE stock_code = :code AND rcept_dt > :start AND rcept_dt <= :end
    ORDER BY rcept_dt DESC, rcept_no DESC
''').bindparams(bindparam('start', type_=Date), bindparam('end', type_=Date)).columns(rcept_dt=Date)


def versus(value, gap):
    return f'{value}로 업종 중앙값' + (f'보다 {abs(gap):.2f}%p {"높" if gap > 0 else "낮"}아요.' if gap else '과 같아요.')


def highlight(db: Session, code, base_date, financial):
    '''최근 1개월 주요 공시, 없으면 최근 사업연도 실적의 (문장, 이름, [(접수번호, 제목)]). 둘 다 없으면 None'''
    rows = db.execute(FILINGS, {'code': code, 'start': months_before(base_date, 1), 'end': base_date}).all()
    filings = [(r.rcept_no, re.sub(r'주요사항보고서\((.+?)\)', r'\1', ' '.join(r.report_nm.split())), r.rcept_dt)
               for r in rows if MAJOR.search(r.report_nm)]
    if filings:
        _, title, day = filings[0]
        return (f"최근 1개월 주요 공시는 {len(filings)}건이에요. {day.month}월 {day.day}일 '{title}' 공시가 가장 최근이에요.",
                '최근 1개월 주요 공시', [filing[:2] for filing in filings[:MAX_EVIDENCE]])
    if not financial:
        return None
    growth, margin = financial['metrics']['revenue_growth']['value'], financial['metrics']['op_margin']
    parts = [f'매출 성장률은 {growth:.2f}%'] if growth is not None else []
    if margin['value'] is not None:
        value = f'영업이익률은 {margin["value"]:.2f}%'
        parts.append(versus(value, margin['gap']) if margin['gap'] is not None else f'{value}예요.')
    elif parts:
        parts[0] += '예요.'
    if not parts:
        return None
    year = financial['year']
    return f'{year}년 {", ".join(parts)}', '최근 사업연도 실적', [(financial['rcept_no'], f'{year}년 사업보고서')]


def stock_summary(db: Session, code, name, base_date, facts, claims, prices, report_date, financial):
    '''요약과 `body`에 저장할 값. 주요 공시나 실적 문장은 근거와 함께 claims에 추가'''
    stock = db.scalar(select(StockSector).where(
        StockSector.stock_code == code, StockSector.base_date <= base_date,
    ).order_by(StockSector.base_date.desc()).limit(1))
    sector = stock.sector_name if stock else None
    calendar = stock_events(db, code, name, stock.market if stock else None, prices, base_date, report_date)
    reports = db.scalars(select(Report).where(
        Report.base_date == base_date,
        or_(Report.kind == 'market', (Report.kind == 'sector') & (Report.sector_name == sector)),
    ).order_by(Report.report_date.desc())).all()
    market = next((r for r in reports if r.kind == 'market'), None)
    sector_report = next((r for r in reports if r.kind == 'sector'), None)
    values = next((s for s in market.body.get('sectors', []) if s['sector_name'] == sector), {}) if market else {}
    median, excess = values.get('median_1d'), values.get('excess_1m')

    # 원 종가 비교는 가격 조정이 빠져 있어 업종과 비교하지 않음
    change = {c.evidence[0]['method']: c.values['change'] for c in claims}
    first, rest = facts[:2][-1], facts
    if median is not None and 'krx_reference' in change:
        today = change['krx_reference']
        first, rest = f'{name} 등락률은 {versus(f"{today:+.2f}%", round(today - median, 2))}', facts[:1]
        if 'krx_chain' in change:
            first += f' 최근 20거래일은 {change["krx_chain"]:+.2f}%예요.'
    lines, issues = [first], []

    found = highlight(db, code, base_date, financial)
    if found:
        line, rule_name, sources = found
        lines.append(line)
        claims.append(ReportClaim(
            seq=len(claims) + 1, text=line, tone='neutral', rule='stock_highlight', values={'rule_name': rule_name},
            evidence=[{'type': 'disclosure', 'rcept_no': rcept_no, 'title': title, 'stock_code': code, 'stock_name': name}
                      for rcept_no, title in sources],
        ))

    summary = [*lines]
    parts = [f'하루 등락률 중앙값은 {median:+.2f}%'] if median is not None else []
    if excess is not None:
        parts.append(f'최근 1개월 수익률은 시장 대비 {excess:+.2f}%p')
    if parts:
        line = f'{sector} 업종의 {", ".join(parts)}예요.'
        lines.append(line)
        news = sector_report.body.get('issues') if sector_report else None
        if news:
            issues = [next((i for i in news if name in i['companies']), news[0])]
            # 시세 기준일의 등락 원인으로 읽히지 않도록 이슈를 찾은 날짜를 표시
            day = sector_report.report_date
            line += f' {day.month}월 {day.day}일 주요 이슈: {issues[0]["text"]}'
        summary.append(line)
    return [*dict.fromkeys([*summary, *rest])][:3], {
        # 이슈는 출처와 함께 `issues`로 챗봇에 전달
        'facts': [*dict.fromkeys([*lines, *facts]), *map(event_fact, calendar)], 'issues': issues, 'calendar': calendar,
        'market_basis_complete': bool(market and (sector_report or sector is None)),
    }
