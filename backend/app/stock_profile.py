'''종목 리포트 기준 거래일의 업종 비교와 공개 자료 조회'''

from collections import defaultdict
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analyst import stock_opinions
from app.models import RawAuditOpinion, RawCorpCode, RawFinancial, RawPrice, StockSector
from app.peers import ANNUAL_REPORT, FINANCIAL_SECTOR, PRICE_SOURCE, ordered_sector, ratios_from_rows

METRICS = ('revenue_growth', 'op_margin', 'debt_ratio')
# 의견을 5단계(level)로 저장한 이전 리포트를 지금 표기로 바꾸는 표
OLD_LEVELS = {'매우긍정': '바이', '긍정': '바이', '중립': '홀드', '부정': '셀', '매우부정': '셀'}


def with_current_opinions(profile):
    '''저장된 행은 바꾸지 않고 조회할 때 의견 표기만 통일'''
    return {**profile, 'opinions': [
        {'broker': o['broker'], 'opinion': OLD_LEVELS[o['level']], 'published_at': o['published_at']} if 'level' in o else o
        for o in profile['opinions']]}


def financial_comparison(db, code, peers, cutoff):
    eligible = (
        RawFinancial.reprt_code == ANNUAL_REPORT,
        func.substr(RawFinancial.rcept_no, 1, 8) <= cutoff,
    )
    year = db.scalar(select(func.max(RawFinancial.bsns_year)).join(
        RawCorpCode, RawCorpCode.corp_code == RawFinancial.corp_code,
    ).where(RawCorpCode.stock_code == code, *eligible))
    if year is None:
        return None

    by_stock = defaultdict(list)
    rows = db.execute(select(RawCorpCode.stock_code, RawFinancial).join(
        RawCorpCode, RawCorpCode.corp_code == RawFinancial.corp_code,
    ).where(RawCorpCode.stock_code.in_([code, *peers]), RawFinancial.bsns_year == year, *eligible)
        .order_by(RawFinancial.sj_div, RawFinancial.row_no, RawFinancial.corp_code))
    for stock_code, row in rows:
        by_stock[stock_code].append(row)

    target = ratios_from_rows(by_stock.pop(code), year)
    comparison = [ratios_from_rows(rows, year) for rows in by_stock.values()]
    metrics = {}
    for key in METRICS:
        value = target[key]
        sample = [r[key] for r in comparison if r[key] is not None]
        center = round(median(sample), 2) if sample else None
        metrics[key] = {'value': value, 'peer_median': center, 'sample_count': len(sample),
                        'gap': round(value - center, 2) if value is not None and center is not None else None}
    return {'year': year, 'metrics': metrics,
            'rcept_no': target['rcept_no']}


def audit_opinions(db, code, cutoff):
    rows = db.scalars(select(RawAuditOpinion).join(
        RawCorpCode, RawCorpCode.corp_code == RawAuditOpinion.corp_code,
    ).where(RawCorpCode.stock_code == code, RawAuditOpinion.reprt_code == ANNUAL_REPORT,
            (RawAuditOpinion.term == '당기') | RawAuditOpinion.term.is_(None),
            func.substr(RawAuditOpinion.rcept_no, 1, 8) <= cutoff)
        .order_by(RawAuditOpinion.bsns_year.desc(), RawAuditOpinion.rcept_no.desc(), RawAuditOpinion.row_no)).all()
    if not rows:
        return None
    latest = rows[0]
    current = (r for r in rows if r.bsns_year == latest.bsns_year and r.rcept_no == latest.rcept_no)
    return {'year': latest.bsns_year, 'rcept_no': latest.rcept_no, 'opinions': [
        {'auditor': r.auditor, 'opinion': r.opinion_group or '확인 불가', 'emphasis': r.emphasis}
        for r in current
    ]}


def stock_profile(db: Session, code, base_date):
    snapshot = db.scalar(select(func.max(StockSector.base_date)).where(StockSector.base_date <= base_date))
    item = db.get(StockSector, (snapshot, code)) if snapshot is not None else None
    position, peers = None, []
    if item:
        group = ordered_sector(db, snapshot, [item.sector_name])[(item.market, item.sector_name)]
        # stock_sectors.market_cap은 KRICS 파일을 받은 날의 값이라 기준일 시세로 순위 계산
        ranked = db.scalars(select(RawPrice.stock_code).where(
            RawPrice.source == PRICE_SOURCE, RawPrice.trade_date == base_date, RawPrice.market_cap > 0,
            RawPrice.stock_code.in_([r.stock_code for r in group]),
        ).order_by(RawPrice.market_cap.desc(), RawPrice.stock_code)).all()
        position = {'sector': item.sector_name, 'market': item.market, 'date': base_date.isoformat(),
                    'rank': ranked.index(code) + 1 if code in ranked else None, 'ranked_count': len(ranked)}
        peers = [r.stock_code for r in group if r.stock_code != code]

    cutoff = base_date.strftime('%Y%m%d')
    finance_excluded = item is not None and item.sector_name == FINANCIAL_SECTOR
    return {
        'position': position,
        'financial': None if finance_excluded else financial_comparison(db, code, peers, cutoff),
        'financial_excluded': finance_excluded,
        'audit': audit_opinions(db, code, cutoff),
        'opinions': stock_opinions(db, code, base_date, all_brokers=True).model_dump(mode='json')['opinions'],
    }
