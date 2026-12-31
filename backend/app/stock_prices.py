'''종목 리포트의 원천 기준가격 등락률과 근거'''

from decimal import Decimal
from math import prod

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import RawPrice, Report, ReportClaim
from app.stock_summary import stock_summary

RULE_VERSION = 'stock-price-v4'
LONG_PERIOD = 20
PRICE_LIMIT = Decimal('30.10')


def price_query(code, cutoff):
    '''거래량이 0인 정지일 제외. 거래량 누락이 있는 기존 시세는 유지'''
    return select(RawPrice).where(
        RawPrice.stock_code == code, RawPrice.source == 'krx',
        RawPrice.trade_date <= cutoff, RawPrice.close > 0,
        or_(RawPrice.volume > 0, RawPrice.volume.is_(None)),
    ).order_by(RawPrice.trade_date.desc())


def price_facts(prices, name, code):
    '''종가, 하루 원천 등락률, 기준가격으로 연결한 20거래일 등락률'''
    if not prices:
        return [], [], False
    current = prices[0]
    facts = [f'{name} 종가는 {current.close:,.2f}원이에요.']
    claims = []

    def add(period, method, value, sentence, older=None):
        evidence = {
            'type': 'price', 'stock_code': code, 'stock_name': name, 'date': current.trade_date.isoformat(),
            'close': float(current.close), 'change': float(value), 'method': method,
        }
        if older is not None:
            evidence.update(previous_date=older.trade_date.isoformat(), previous_close=float(older.close))
        if method == 'krx_reference':
            evidence['reference_price'] = float(current.reference_price)
        facts.append(sentence)
        claims.append(ReportClaim(
            seq=len(claims) + 1, text=sentence, tone='neutral', rule='stock_price_change',
            values={'rule_name': period, 'change': float(value)}, evidence=[evidence],
        ))

    official = current.reference_price is not None and current.source_change_pct is not None
    if official:
        value = current.source_change_pct
        add('KRX 기준가격 등락률', 'krx_reference', value,
            f'{name} 기준 거래일 등락률은 KRX 기준가격 대비 {value:+.2f}%예요.')
    elif len(prices) > 1:
        prev = prices[1]
        raw = round((current.close / prev.close - 1) * 100, 2)
        if abs(raw) <= PRICE_LIMIT:
            add('원 종가 비교', 'raw_close', raw,
                f'{name} 직전 거래일 대비 원 종가 변화는 {raw:+.2f}%예요. 가격 조정은 반영하지 않았어요.', prev)
        else:
            facts.append('원천 기준가격을 확인할 수 없어 당일 등락률을 표시할 수 없어요.')

    complete = official
    if len(prices) > LONG_PERIOD:
        window = prices[:LONG_PERIOD]
        complete = all(p.reference_price is not None and p.source_change_pct is not None for p in window)
        if complete:
            change = round((prod(p.close / p.reference_price for p in window) - 1) * 100, 2)
            add('20거래일 KRX 기준가격 연결 등락률', 'krx_chain', change,
                f'{name} 최근 20거래일 기준가격 연결 등락률은 {change:+.2f}%예요.', prices[LONG_PERIOD])
        else:
            facts.append('원천 기준가격이 빠진 거래일이 있어 최근 20거래일 조정 등락률을 표시할 수 없어요.')
    return facts, claims, complete


def corrected_stock_view(db: Session, report: Report, claims: list[ReportClaim]):
    '''기존 캐시 ID 유지. 원천 시세나 시장·산업군 리포트가 늦게 저장돼도 상세와 챗봇에 같은 사실 제공'''
    if (report.rule_version == RULE_VERSION and report.body.get('price_basis_complete')
            and report.body.get('market_basis_complete')):
        return report, claims
    prices = db.scalars(price_query(report.stock_code, report.base_date).limit(LONG_PERIOD + 1)).all()
    if prices and prices[0].trade_date != report.base_date:
        prices = []
    name = report.body.get('stock_name') or report.stock_code
    facts, revised, complete = price_facts(prices, name, report.stock_code)
    if not facts:
        if report.body.get('close') is not None:
            facts = [f'{name} 종가는 {report.body["close"]:,.2f}원이에요.']
        facts.append('원천 시세가 없어 등락률을 확인할 수 없어요.')
    summary, basis = stock_summary(db, report.stock_code, name, report.base_date, facts, revised, prices, report.report_date,
                                   (report.body.get('profile') or {}).get('financial'))
    ids = {c.seq: c.claim_id for c in claims}
    for claim in revised:
        claim.claim_id = ids.get(claim.seq, -(report.report_id * 10 + claim.seq))
        claim.report_id = report.report_id
    view = Report(
        report_id=report.report_id, report_date=report.report_date, base_date=report.base_date,
        kind=report.kind, sector_name=report.sector_name, stock_code=report.stock_code, headline=report.headline,
        summary=summary, body={**report.body, **basis, 'price_basis_complete': complete},
        status='data_only', rule_version=RULE_VERSION,
    )
    return view, revised
