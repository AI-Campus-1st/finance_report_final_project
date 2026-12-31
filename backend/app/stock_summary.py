'''종목 리포트의 3줄 요약: 같은 시세 기준일의 시장, 업종, 업종과 비교한 종목'''

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.financial_calendar import event_fact, stock_events
from app.models import Report, StockSector


def stock_summary(db: Session, code, name, base_date, facts, claims, prices, report_date):
    '''요약과 `body`에 저장할 값. 시장 리포트가 없으면 종가와 등락률 문장만 사용'''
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
    body = market.body if market else {}
    values = next((s for s in body.get('sectors', []) if s['sector_name'] == sector), {})
    median, excess = values.get('median_1d'), values.get('excess_1m')

    lines, summary, issues = [], [], []

    def add(line, report=None):
        lines.append(line)
        found = report.body.get('issues') if report else None
        if found:
            issue = next((i for i in found if name in i['companies']), found[0])
            issues.append(issue)
            # 시세 기준일의 등락 원인으로 읽히지 않도록 이슈를 찾은 날짜를 표시
            line += f' {report.report_date.month}월 {report.report_date.day}일 주요 이슈: {issue["text"]}'
        summary.append(line)

    indices = ', '.join(f'{i["name"]} {i["change"]:+.2f}%' for i in body.get('market', {}).get('indices', []))
    if indices:
        add(f'시장은 {indices}로 움직였어요.', market)
    parts = [f'하루 등락률 중앙값은 {median:+.2f}%'] if median is not None else []
    if excess is not None:
        parts.append(f'최근 1개월 수익률은 시장 대비 {excess:+.2f}%p')
    if parts:
        add(f'{sector} 업종의 {", ".join(parts)}예요.', sector_report)

    # 원 종가 비교는 가격 조정이 빠져 있어 업종과 비교하지 않음
    change = {c.evidence[0]['method']: c.values['change'] for c in claims}
    rest = (facts[1:] or facts) if lines else facts
    if median is not None and 'krx_reference' in change:
        gap = round(change['krx_reference'] - median, 2)
        line = f'{name} 등락률은 {change["krx_reference"]:+.2f}%로 업종 중앙값' + (
            f'보다 {abs(gap):.2f}%p {"높" if gap > 0 else "낮"}아요.' if gap else '과 같아요.')
        if 'krx_chain' in change:
            line += f' 최근 20거래일은 {change["krx_chain"]:+.2f}%예요.'
        add(line)
        rest = facts[:1]
    return [*summary, *rest][:3], {
        # 이슈는 출처와 함께 `issues`로 챗봇에 전달
        'facts': [*lines, *facts, *map(event_fact, calendar)], 'issues': issues, 'calendar': calendar,
        'market_basis_complete': bool(market and (sector_report or sector is None)),
    }
