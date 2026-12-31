'''산업군별 값 계산과 분석 규칙 8종 (기획안 3-3)

- 리포트에 쓰는 숫자와 판단을 LLM이 아닌 코드로 계산. 24개 산업군(KRICS 중분류) 전체 대상
- 산업군 값
  - 1·3·6개월(20·60·120거래일) 수익률: 시작일 시가총액으로 가중한 평균, 같은 방식의 시장 전체 수익률과 차이, 종목 중앙값
  - 사건 수: 종류별 최근 1개월 건수와 이전 12개월 월평균 (철회한 사건 제외). 공시 기준일(filing_date)까지 집계
  - 대표 기업: 시가총액 상위 5개의 매출 성장률, 영업이익률, 부채비율 (사업보고서, 연결 우선)
  - 감사의견을 확인할 수 없는 회사 수: 해당 사업연도의 의견이 없거나 모두 "확인 불가"
- 규칙: 이름과 기준값은 `shared/ontology.json`에서 읽고, 계산식은 이 파일에 둠. 판단(finding)마다 규칙, 계산 값(values), 근거 목록(evidence)을 함께 반환
  - 산업 동반 움직임: 산업군 중앙값이 크게 움직이고, 같은 방향으로 시장 중앙값보다 더 움직임
  - 종목 고유 움직임: 시가총액 상위 종목이 크게 움직이고 산업군 중앙값과 차이가 큼
  - 사건 집중: 사건 종류별 최근 1개월 건수가 최소 건수 이상이고 이전 12개월 월평균보다 크게 많음. 우연한 변동과 구분되지 않아 저장만 하고 리포트 문장에는 쓰지 않음
  - 재무 부담: 부채비율이 산업군 상위권이고 최근에 자금 조달 공시 있음. 금융은 부채비율이 원래 높아 제외
  - 감사 위험: 감사의견이 한정·부적정·의견거절이거나 강조사항에 계속기업 불확실성 있음
  - 상장 위험: 상장폐지, 회생절차, 횡령·배임, 불성실공시 공시로 본 회사의 지금 상태. 단계 판정은 `listing_risk.py`
    - 해당 회사는 대부분 거래가 정지돼 있어 시세 기준일에 거래가 없었는지 `not_traded`로 함께 저장
  - 의견과 흐름 비교: 최근 1개월 의견이 긍정인데 1개월 수익률이 시장보다 크게 낮음, 또는 반대
    - 종목은 KOSPI·KOSDAQ 지수, 산업군은 시장 전체 수익률과 비교
  - 실적 전환: 연초부터 누적한 영업이익이 전년 같은 기간과 부호가 바뀜. 손익 재분류의 영향이 있으면 `reclassified`로 표시
- 하루 수익률: KRX 종가의 전 거래일 대비 변화율
  - 하루 규칙은 거래정지 종목과 가격제한폭(30%)을 넘은 종목 제외
  - 기간 수익률은 검증해 적재한 KRX 기준가격이 있으면 종가/기준가격 사용. 없으면 기존 분할·병합 보정 적용
    - 새 주식이 상장된 날은 종가가 제한폭 안에서 움직이므로 종가 변화율 그대로 사용
  - 보정한 뒤에도 하루라도 가격제한폭을 넘은 종목은 기간 수익률에서 제외 (무상증자 권리락은 새 주식이 나중에 상장되어 급락으로 잡힘)
  - 한계: 기준가격을 적재하지 않은 과거 거래일은 가격제한폭 안의 권리락이 하락으로 잡힐 수 있음
- 재무 부담과 실적 전환은 기준일까지 대부분의 회사가 제출한 최근 정기보고서(사업·분기·반기) 사용. 3분기보고서면 1~3분기 누적 금액과 9월 말 잔액
- 대표 기업과 감사의견은 기준일까지 제출된 최근 사업연도 사업보고서만 사용
- 저장: `save_findings`가 판단 전체를 `rule_findings`에 저장. 리포트를 만들 때 `report.py`가 같은 계산 결과로 호출
- 실행: 저장소 루트에서 `.venv/Scripts/python pipeline/process/sector_rules.py [--base-date 2026-12-02] [--filing-date 2026-12-03]`
  - 결과: `data/processed/sector_rules.json` (git 미포함)
  - `--load-db`: `rule_findings`에도 저장
'''
import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'pipeline' / 'collect'), str(ROOT / 'pipeline' / 'process')]
from listing_risk import TITLES, listing_states, split_solved  # noqa: E402
from sector_trend import WINDOWS  # noqa: E402

OUT_PATH = ROOT / 'data' / 'processed' / 'sector_rules.json'
# v3: 기간 수익률에 검증한 KRX 기준가격 반영, v4: 재무 부담과 실적 전환에 최근 분기·반기보고서 사용, v5: 상장 위험 추가,
# v6: 상장 위험에 실질심사 결과와 오래 거래가 없는 회사의 이전 공시 반영
RULE_VERSION = 'sector-rules-v6'
ONTOLOGY = json.loads((ROOT / 'shared' / 'ontology.json').read_text(encoding='utf-8'))  # 개체, 관계, 규칙의 정의
RULES = {key: rule['name'] for key, rule in ONTOLOGY['rules'].items()}


def limits(rule, *names):
    '''온톨로지에 정의한 규칙의 기준값'''
    return [ONTOLOGY['rules'][rule]['thresholds'][name] for name in names]


SECTOR_MOVE, SECTOR_GAP = limits('sector_move', 'move_pct', 'market_gap_pp')
STOCK_MOVE, STOCK_GAP, STOCK_LIMIT = limits('stock_move', 'move_pct', 'sector_gap_pp', 'market_cap_rank')
SURGE_TIMES, SURGE_MIN = limits('event_surge', 'average_times', 'min_count')
BURDEN_QUANTILE, BURDEN_MONTHS, FUNDING_TYPES, NO_DEBT_RULE = limits(
    'financial_burden', 'debt_ratio_quantile', 'event_months', 'event_types', 'excluded_sectors')
BAD_AUDITS = set(*limits('audit_risk', 'opinions'))
UNKNOWN_AUDIT = '확인 불가'
LISTING_LIMITS = limits('listing_risk', 'months', 'halted_months', 'embezzlement_pct', 'penalty_points')
OPINION_GAP, = limits('opinion_gap', 'market_gap_pp')
BURDEN_TOP = f'상위 {round((1 - BURDEN_QUANTILE) * 100)}%'  # 재무 부담의 부채비율 조건
# [근거 보기]에 표시할 규칙별 기준 문장. 기준값은 온톨로지의 thresholds에서 채움
CRITERIA = {key: rule['criteria'].format(**{
    **{name: '·'.join(value) if isinstance(value, list) else value for name, value in rule['thresholds'].items()},
    'debt_ratio_quantile': BURDEN_TOP}) for key, rule in ONTOLOGY['rules'].items()}
POSITIVE, NEGATIVE = {'바이', '비중확대'}, {'셀', '비중축소'}
PRICE_LIMIT = 30.1  # 가격제한폭 30%. 정확히 30%인 날이 소수 오차로 빠지지 않도록 0.1 여유
SHARES_CHANGE_MIN = 0.01
LEADER_COUNT = 5

# 분기·반기보고서: (12월 결산 회사의 결산월, 연초부터 누적한 기간, 보고서 이름). 최신순
QUARTER_REPORTS = {'11014': (9, '1~3분기', '3분기보고서'), '11012': (6, '상반기', '반기보고서'), '11013': (3, '1분기', '1분기보고서')}
REPORT_COVERAGE = 0.9  # 이 비율 이상의 종목이 제출한 보고서만 사용. 제출 기한 전이거나 수집이 덜 된 보고서로 산업군 순위를 정하지 않기 위함

# backend/app/peers.py의 계정 기준과 같은 값 (계정 id, 계정 이름, 재무제표 종류)
ACCOUNTS = {
    'liabilities': (['ifrs-full_Liabilities'], ['부채총계'], ['BS']),
    'equity': (['ifrs-full_Equity'], ['자본총계'], ['BS']),
    'revenue': (['ifrs-full_Revenue'], ['매출액', '수익(매출액)', '영업수익'], ['IS', 'CIS']),
    'operating': (['dart_OperatingIncomeLoss', 'ifrs-full_ProfitLossFromOperatingActivities'],
                  ['영업이익', '영업이익(손실)'], ['IS', 'CIS']),
}
# backend/app/interest.py와 같은 값 (pipeline 이미지에 backend가 없어 따로 둠. 같은지는 테스트로 확인)
ANALYST_SECTOR_MAP = {
    '방산': ['자본재'],
    '반도체': ['반도체 및 디스플레이'],
    '항공업': ['모빌리티 서비스'],
    '화장품': ['필수소비재'],
    '기초소재': ['소재', '기초 화학'],
    '전기전자': ['IT 하드웨어'],
    '통신장비': ['IT 하드웨어'],
    '의료기기/디지털헬스': ['헬스케어 제품 및 서비스'],
    '자동차/모빌리티': ['자동차 및 부품'],
    '한국 태양광': ['에너지'],
    'AI인프라': ['배터리 및 전기 장비'],
}


def fiscal_year(base_date):
    '''기준일에 쓸 최근 사업연도. 사업보고서 제출 기한이 3월 말이라 4월부터 전년도 사용'''
    return base_date.year - (1 if base_date.month >= 4 else 2)


def report_period(year, code=None):
    '''판단에 쓴 보고서의 표시 이름. code가 없으면 사업보고서'''
    if code is None:
        return {'fiscal_year': year, 'period': f'{year}년', 'previous_period': f'{year - 1}년', 'balance_date': f'{year}년 말',
                'report_name': f'{year}년 사업보고서'}
    month, label, name = QUARTER_REPORTS[code]
    return {'fiscal_year': year, 'period': f'{year}년 {label}', 'previous_period': f'{year - 1}년 {label}',
            'balance_date': f'{year}년 {month}월 말', 'report_name': f'{year}년 {name}'}


def recent_report(quarters, stock_codes):
    '''재무 부담과 실적 전환에 쓸 분기·반기보고서의 종류. 쓸 수 있는 보고서가 없으면 None (사업보고서 사용)

    누적 영업이익이 있는 종목으로 셈. 누적 금액을 적재하지 않은 DB에서 판단이 모두 사라지지 않도록 하기 위함
    '''
    if quarters.empty:
        return None
    ids, names, statements = ACCOUNTS['operating']
    filed = quarters[(quarters['account_id'].isin(ids) | quarters['account_nm'].isin(names)) & quarters['sj_div'].isin(statements)
                     & quarters['amount'].notna() & quarters['stock_code'].isin(stock_codes)]
    counts = filed.groupby('reprt_code')['stock_code'].nunique()
    return next((code for code in QUARTER_REPORTS if counts.get(code, 0) >= REPORT_COVERAGE * len(stock_codes)), None)


def load(conn, base_date=None, filing_date=None):
    '''계산에 필요한 표를 DB에서 읽음 (읽기 전용). base_date가 없으면 시세의 마지막 거래일

    사건, 상장 위험 공시, 의견은 filing_date(공시 기준일)까지, 나머지는 base_date까지 조회. filing_date가 없으면 base_date 사용
    '''
    def frame(sql, *params):
        cur = conn.execute(sql, params)
        return pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])

    base_date = conn.execute("SELECT max(trade_date) FROM raw_prices WHERE source = 'krx' AND trade_date <= %s",
                             (base_date or date.today(),)).fetchone()[0]
    if base_date is None:
        raise SystemExit('기준일 이전의 KRX 시세가 없음')
    filing_date = filing_date or base_date
    year = fiscal_year(base_date)
    ids = [i for a in ACCOUNTS.values() for i in a[0]]
    names = [n for a in ACCOUNTS.values() for n in a[1]]
    same_period = ' OR '.join(f"(f.reprt_code = '{code}' AND strpos(d.report_nm, '({year + 1}.{month:02d})') > 0)"
                              for code, (month, *_) in QUARTER_REPORTS.items())
    return {
        'base_date': base_date,
        'filing_date': filing_date,
        'sectors': frame('''
            SELECT stock_code, stock_name, market, sector_name FROM stock_sectors WHERE base_date = (
                SELECT coalesce(max(base_date) FILTER (WHERE base_date <= %s), min(base_date)) FROM stock_sectors)''', base_date),
        'prices': frame('''
            SELECT stock_code, trade_date, close::float8 AS close, volume, market_cap::float8 AS market_cap,
                   listed_shares::float8 AS listed_shares, reference_price::float8 AS reference_price,
                   source_change_pct::float8 AS source_change_pct
            FROM raw_prices WHERE source = 'krx' AND trade_date BETWEEN %s::date - 220 AND %s''', base_date, base_date),
        'index': frame('''
            SELECT indicator_code, obs_date, value::float8 AS value FROM raw_indicators
            WHERE indicator_code IN ('KS11', 'KQ11') AND obs_date BETWEEN %s::date - 220 AND %s''', base_date, base_date),
        'events': frame('''
            SELECT rcept_no, stock_code, event_type, event_date FROM events
            WHERE event_date BETWEEN %s::date - INTERVAL '13 months' AND %s
              AND left(rcept_no, 8) <= %s
              AND (withdrawn_on IS NULL OR withdrawn_on > %s)''',
            filing_date, filing_date, f'{filing_date:%Y%m%d}', filing_date),
        'disclosures': frame('''
            SELECT rcept_no, stock_code, report_nm FROM raw_disclosures
            WHERE rcept_dt <= %s AND rcept_dt >= (
                SELECT max(trade_date) FROM raw_prices WHERE source = 'krx' AND trade_date < %s)
            ORDER BY rcept_no''', base_date, base_date),
        'listing_filings': frame('''
            SELECT rcept_no, rcept_dt, stock_code, report_nm, body FROM raw_disclosures
            WHERE rcept_dt > %s::date - make_interval(months => %s) AND rcept_dt <= %s AND stock_code IS NOT NULL AND report_nm ~ %s''',
            filing_date, max(LISTING_LIMITS[:2]), filing_date, TITLES),
        'opinions': frame('''
            SELECT broker, post_id, published_at, target_type, stock_code, sector, opinion FROM raw_analyst_opinions
            WHERE published_at > %s::date - INTERVAL '1 month' AND published_at <= %s
            ORDER BY published_at, post_id''', filing_date, filing_date),
        'financials': frame('''
            SELECT c.stock_code, f.fs_div, f.sj_div, f.row_no, f.account_id, f.account_nm, f.rcept_no,
                   f.thstrm_amount AS amount, f.frmtrm_amount AS previous, f.currency
            FROM raw_financials f JOIN raw_corp_codes c USING (corp_code)
            WHERE c.stock_code IS NOT NULL AND f.reprt_code = '11011' AND f.bsns_year = %s
              AND (f.account_id = ANY(%s) OR f.account_nm = ANY(%s)) AND left(f.rcept_no, 8) <= %s''',
                            year, ids, names, f'{base_date:%Y%m%d}'),
        # 사업보고서 뒤에 나온 분기·반기보고서. 손익은 3개월 금액이 아닌 연초부터의 누적 금액. 결산월이 달라 기간이 다른 회사는 제외
        'quarters': frame(f'''
            SELECT c.stock_code, f.reprt_code, f.fs_div, f.sj_div, f.row_no, f.account_id, f.account_nm, f.rcept_no,
                   CASE WHEN f.sj_div IN ('IS', 'CIS') THEN f.thstrm_add_amount ELSE f.thstrm_amount END AS amount,
                   CASE WHEN f.sj_div IN ('IS', 'CIS') THEN f.frmtrm_add_amount ELSE f.frmtrm_amount END AS previous,
                   f.thstrm_amount AS last_amount, f.frmtrm_q_amount AS last_previous, f.currency
            FROM raw_financials f JOIN raw_corp_codes c USING (corp_code) JOIN raw_disclosures d ON d.rcept_no = f.rcept_no
            WHERE c.stock_code IS NOT NULL AND f.bsns_year = %s
              AND (f.account_id = ANY(%s) OR f.account_nm = ANY(%s)) AND left(f.rcept_no, 8) <= %s
              AND ({same_period})''',
                          year + 1, ids, names, f'{base_date:%Y%m%d}'),
        'audits': frame('''
            SELECT c.stock_code, a.opinion_group, a.emphasis, a.rcept_no
            FROM raw_audit_opinions a JOIN raw_corp_codes c USING (corp_code)
            WHERE c.stock_code IS NOT NULL AND a.bsns_year = %s AND (a.term = '당기' OR a.term IS NULL)
              AND left(a.rcept_no, 8) <= %s ORDER BY a.row_no''', year, f'{base_date:%Y%m%d}'),
    }


def daily_returns(prices):
    '''거래일 x 종목의 하루 수익률(%): (종가 변화율, 분할·병합일을 시가총액 변화율로 바꾼 값)'''
    wide = prices.pivot(index='trade_date', columns='stock_code', values=['close', 'listed_shares']).sort_index().ffill()
    close, shares = wide['close'], wide['listed_shares']
    by_price = close / close.shift(1) - 1
    share_change = shares / shares.shift(1)
    by_cap = (1 + by_price) * share_change - 1
    split = ((share_change - 1).abs() >= SHARES_CHANGE_MIN) & (by_price.abs() * 100 > PRICE_LIMIT)
    return by_price * 100, by_price.mask(split, by_cap) * 100


def reference_period_moves(returns, prices):
    '''검증된 원천 기준가격이 있는 거래일만 기간 수익률에 사용'''
    if not {'reference_price', 'source_change_pct'} <= set(prices):
        return returns
    valid = prices['reference_price'].gt(0) & prices['source_change_pct'].notna() & prices['volume'].gt(0) & prices['close'].gt(0)
    if not valid.any():
        return returns
    source = prices.loc[valid, ['trade_date', 'stock_code', 'close', 'reference_price']].copy()
    source['change'] = (source['close'] / source['reference_price'] - 1) * 100
    official = source.pivot(index='trade_date', columns='stock_code', values='change')
    return official.reindex_like(returns).combine_first(returns)


def period_return(returns, prices, days):
    '''최근 days거래일 수익률(%)과 시작일 시가총액. 시작일과 기준일에 모두 시세가 있고 가격제한폭을 넘은 날이 없는 종목만'''
    if len(returns) <= days:
        return pd.DataFrame(columns=['change', 'weight'], dtype=float)
    caps = prices[prices['trade_date'] == returns.index[-1 - days]].set_index('stock_code')['market_cap']
    listed = prices.loc[prices['trade_date'] == returns.index[-1], 'stock_code']
    window = returns.iloc[-days:]
    change = ((1 + window / 100).prod() - 1)[~(window.abs() > PRICE_LIMIT).any()] * 100
    return pd.DataFrame({'change': change, 'weight': caps}).loc[lambda f: f.index.isin(listed)].dropna()


def weighted(frame):
    return float(np.average(frame['change'], weights=frame['weight'])) if frame['weight'].sum() > 0 else None


def pick_accounts(financials):
    '''종목별 재무 계정 값. 연결재무제표가 있으면 연결, 없으면 별도'''
    has_cfs = set(financials.loc[financials['fs_div'] == 'CFS', 'stock_code'])
    rows = financials[(financials['fs_div'] == 'CFS') | ~financials['stock_code'].isin(has_cfs)]
    rows = rows[rows['amount'].notna()].sort_values(['stock_code', 'sj_div', 'row_no'])
    rows = rows.assign(source_amount=rows['amount'].map(str)).astype({'amount': float, 'previous': float})  # 자료가 없을 때도 숫자 열로 유지
    out = pd.DataFrame(index=sorted(set(rows['stock_code'])))
    for key, (ids, names, statements) in ACCOUNTS.items():
        found = rows[(rows['account_id'].isin(ids) | rows['account_nm'].isin(names)) & rows['sj_div'].isin(statements)]
        first = found.drop_duplicates('stock_code').set_index('stock_code')
        out[key], out[f'{key}_previous'] = first['amount'], first['previous']
        if key in ('liabilities', 'equity'):
            out[f'{key}_rcept_no'] = first['rcept_no']
            out[f'{key}_source_amount'] = first['source_amount']
            out[f'{key}_currency'] = first.get('currency')
        out[f'{key}_fs_div'] = first['fs_div']
    out['rcept_no'] = rows.groupby('stock_code')['rcept_no'].max()
    # 자본이 0 이하(자본잠식)면 부채비율을 계산할 수 없어 가장 높은 값으로 처리
    out['debt_ratio'] = (out['liabilities'] / out['equity'] * 100).mask((out['equity'] <= 0) & out['liabilities'].notna(), np.inf)
    out['op_margin'] = out['operating'] / out['revenue'].replace(0, np.nan) * 100
    out['revenue_growth'] = (out['revenue'] / out['revenue_previous'].replace(0, np.nan) - 1) * 100
    return out


def reclassified_stocks(quarters, code):
    '''손익 재분류의 영향으로 흑자와 적자가 달라진 종목. 실적 전환 판단은 바꾸지 않고 안내에만 사용

    - 바로 앞 보고서의 누적 영업이익에 최근 3개월을 더한 값과 이번 누적의 부호를 올해와 전년에서 각각 비교
    - 앞 보고서가 없거나 연결과 별도가 서로 다르면 비교할 수 없어 제외
    '''
    codes = list(QUARTER_REPORTS)
    if code is None or code == codes[-1]:
        return set()
    latest = quarters[quarters['reprt_code'] == code]
    total = pick_accounts(latest)
    last = pick_accounts(latest.assign(amount=latest['last_amount'], previous=latest['last_previous']))
    before = pick_accounts(quarters[quarters['reprt_code'] == codes[codes.index(code) + 1]])
    both = total.index.intersection(last.index).intersection(before.index)
    total, last, before = total.loc[both], last.loc[both], before.loc[both]
    changed = (total['operating_fs_div'] == before['operating_fs_div']) & (total['operating_fs_div'] == last['operating_fs_div']) & (
        (total['operating'] * (before['operating'] + last['operating']) < 0)
        | (total['operating_previous'] * (before['operating_previous'] + last['operating_previous']) < 0))
    return set(both[changed])


def number(value, digits=2):
    '''JSON에 넣을 숫자. 값이 없거나 무한대면 None'''
    return None if value is None or not np.isfinite(value) else round(float(value), digits)


def optional_value(value):
    return value if pd.notna(value) else None


def disclosure(rcept_no, title=None):
    return {'type': 'disclosure', 'rcept_no': rcept_no, **({'title': title} if title else {})}


def compute(data):
    '''load() 결과로 산업군별 값과 판단 목록 계산'''
    base = pd.Timestamp(data['base_date'])
    filing = pd.Timestamp(data.get('filing_date') or data['base_date'])  # 사건 기간의 기준
    stocks = data['sectors'].set_index('stock_code')
    prices = data['prices'][data['prices']['stock_code'].isin(stocks.index)]
    daily, returns = daily_returns(prices)
    today = prices[prices['trade_date'] == data['base_date']].set_index('stock_code')
    stocks['market_cap'] = today['market_cap']
    stocks = stocks.sort_values('market_cap', ascending=False)
    sector_of, name_of = stocks['sector_name'], stocks['stock_name']
    rank = stocks['market_cap'].rank(ascending=False, method='first')
    findings = {sector: [] for sector in sorted(set(sector_of))}

    def add(rule, sector, values, evidence, stock_code=None):
        stock = {} if stock_code is None else {'stock_code': stock_code, 'stock_name': name_of[stock_code]}
        findings[sector].append({'rule': rule, 'rule_name': RULES[rule], **stock, 'values': values, 'evidence': evidence})

    # 하루 움직임
    day = daily.iloc[-1][today.index[today['volume'] > 0]]
    day = day[day.abs() <= PRICE_LIMIT]
    market_day = day.median()
    sector_day = day.groupby(sector_of).median()
    price_evidence = {'type': 'price', 'date': f'{base:%Y-%m-%d}', 'previous_date': f'{returns.index[-2]:%Y-%m-%d}'}
    for sector, move in sector_day.items():
        sign = np.sign(move)
        if abs(move) >= SECTOR_MOVE and sign * (move - market_day) >= SECTOR_GAP:
            members = day[sector_of.reindex(day.index) == sector]
            same = members[members * sign >= SECTOR_MOVE]
            top = [c for c in stocks.index if c in same.index][:LEADER_COUNT]
            add('sector_move', sector,
                {'sector_median': number(move), 'market_median': number(market_day),
                 'same_direction': len(same), 'stock_count': len(members)},
                [{**price_evidence, 'stock_code': c, 'stock_name': name_of[c], 'change': number(day[c])} for c in top])
    filings = data['disclosures'].groupby('stock_code')
    for code in [c for c in stocks.index if c in day.index and rank[c] <= STOCK_LIMIT]:
        move, sector = day[code], sector_of[code]
        if abs(move) >= STOCK_MOVE and abs(move - sector_day[sector]) >= STOCK_GAP:
            filed = filings.get_group(code) if code in filings.groups else data['disclosures'].iloc[:0]
            add('stock_move', sector, {'change': number(move), 'sector_median': number(sector_day[sector])},
                [price_evidence, *(disclosure(r.rcept_no, r.report_nm) for r in filed.itertuples())], code)

    # 기간 수익률. 당일 급변 규칙에 쓰는 daily는 유지
    returns = reference_period_moves(returns, prices)
    periods = {label: period_return(returns, prices, days) for label, days in WINDOWS.items()}
    market = {'median_1d': number(market_day),
              **{f'return_{k}': number(weighted(f)) for k, f in periods.items()}}

    # 사건
    events = data['events'].assign(sector=data['events']['stock_code'].map(sector_of)).dropna(subset=['sector'])
    events['event_date'] = pd.to_datetime(events['event_date'])
    month_ago = filing - pd.DateOffset(months=1)
    recent = events[events['event_date'] > month_ago]
    before = events[(events['event_date'] <= month_ago) & (events['event_date'] > month_ago - pd.DateOffset(months=12))]
    counts = {}
    for (sector, kind), group in events.groupby(['sector', 'event_type']):
        now = recent[recent.index.isin(group.index)].sort_values('rcept_no')
        average = before.index.isin(group.index).sum() / 12
        counts.setdefault(sector, {})[kind] = {'recent': len(now), 'monthly_average': number(average)}
        if len(now) >= SURGE_MIN and len(now) >= SURGE_TIMES * average:
            add('event_surge', sector, {'event_type': kind, 'recent': len(now), 'monthly_average': number(average)},
                [{**disclosure(r.rcept_no), 'stock_code': r.stock_code, 'stock_name': name_of[r.stock_code]}
                 for r in now.itertuples()])

    # 재무와 감사
    year = fiscal_year(data['base_date'])
    accounts = pick_accounts(data['financials'][data['financials']['stock_code'].isin(stocks.index)])  # 대표 기업
    # 재무 부담과 실적 전환은 최근 정기보고서 사용. 기간이 섞이지 않도록 그 보고서가 없는 회사는 판단하지 않음
    quarters = data.get('quarters', pd.DataFrame())
    quarter = recent_report(quarters, stocks.index)
    recent_accounts = accounts if quarter is None else pick_accounts(
        quarters[(quarters['reprt_code'] == quarter) & quarters['stock_code'].isin(stocks.index)])
    period = report_period(year) if quarter is None else report_period(year + 1, quarter)
    reclassified = reclassified_stocks(quarters, quarter)
    debt = recent_accounts['debt_ratio'].dropna()
    debt_rank = debt.groupby(sector_of).rank(pct=True)
    cutoff = debt.groupby(sector_of).quantile(BURDEN_QUANTILE, interpolation='lower')
    funding = events[events['event_type'].isin(FUNDING_TYPES)
                     & (events['event_date'] > filing - pd.DateOffset(months=BURDEN_MONTHS))].groupby('stock_code')
    audits = data['audits'][data['audits']['stock_code'].isin(stocks.index)]
    going_concern = audits['emphasis'].fillna('').str.replace(r'\s', '', regex=True).str.contains('계속기업')
    confirmed = set(audits.loc[audits['opinion_group'].notna() & (audits['opinion_group'] != UNKNOWN_AUDIT), 'stock_code'])
    risky = audits[audits['opinion_group'].isin(BAD_AUDITS) | going_concern].groupby('stock_code')
    halted = set(today.index) - set(prices.loc[prices['volume'] > 0, 'stock_code'])  # 조회한 시세(약 7개월) 동안 거래가 하루도 없던 종목
    listing, listing_solved = split_solved(listing_states(data.get('listing_filings', pd.DataFrame()), filing, *LISTING_LIMITS, halted))
    for code in stocks.index:
        sector = sector_of[code]
        if code in listing and code in today.index:  # 시세가 없는 회사는 상장폐지가 끝난 것으로 봄
            reasons = listing[code]
            add('listing_risk', sector,
                {'reasons': [{k: v for k, v in r.items() if k != 'title'} for r in reasons], 'not_traded': not today.at[code, 'volume'] > 0},
                [disclosure(r['rcept_no'], r['title']) for r in reasons], code)
        if sector not in NO_DEBT_RULE and debt_rank.get(code, 0) > BURDEN_QUANTILE and code in funding.groups:
            inputs = {
                name: {'amount': recent_accounts.at[code, f'{name}_source_amount'],
                       'rcept_no': optional_value(recent_accounts.at[code, f'{name}_rcept_no']),
                       'currency': optional_value(recent_accounts.at[code, f'{name}_currency']),
                       'fs_div': optional_value(recent_accounts.at[code, f'{name}_fs_div'])}
                for name in ('liabilities', 'equity')
            }
            add('financial_burden', sector,
                {**{k: period[k] for k in ('fiscal_year', 'balance_date', 'report_name')}, 'debt_ratio': number(debt[code]), 'capital_impaired': bool(np.isinf(debt[code])),
                 'sector_cutoff': number(cutoff[sector]), 'debt_inputs': inputs,
                 'rank_fraction': float(debt_rank[code]), 'funding_months': BURDEN_MONTHS,
                 'rank_threshold': BURDEN_QUANTILE},
                [*({**disclosure(receipt), 'role': 'financial', 'stock_code': code} for receipt in dict.fromkeys(
                    recent_accounts.loc[code, ['liabilities_rcept_no', 'equity_rcept_no']]) if pd.notna(receipt)),
                 *({**disclosure(r.rcept_no), 'role': 'funding', 'stock_code': code, 'event_type': r.event_type,
                    'event_date': r.event_date.strftime('%Y-%m-%d')} for r in funding.get_group(code).itertuples())], code)
        if code in risky.groups:
            rows = risky.get_group(code)
            bad = sorted(set(rows['opinion_group']) & BAD_AUDITS)
            add('audit_risk', sector, {'fiscal_year': year, 'opinions': bad, 'going_concern': bool(going_concern[rows.index].any())},
                [disclosure(r) for r in sorted(set(rows['rcept_no']))], code)
        if code in recent_accounts.index:
            now, previous = recent_accounts.at[code, 'operating'], recent_accounts.at[code, 'operating_previous']
            if now * previous < 0:
                add('earnings_turn', sector,
                    {**{k: period[k] for k in ('fiscal_year', 'period', 'previous_period', 'report_name')}, 'operating_income': number(now, 0), 'previous_operating_income': number(previous, 0),
                     'turn': '흑자 전환' if now > 0 else '적자 전환', 'reclassified': code in reclassified}, [disclosure(recent_accounts.at[code, 'rcept_no'])], code)

    # 애널리스트 의견: 대상별 마지막 의견만 비교
    month = periods['1m']
    index = data['index'].pivot(index='obs_date', columns='indicator_code', values='value').sort_index().ffill()
    index_return = {}
    if len(returns) > WINDOWS['1m']:
        start = index[index.index <= returns.index[-1 - WINDOWS['1m']]]
        if len(start) and len(index):
            change = (index.iloc[-1] / start.iloc[-1] - 1) * 100
            index_return = {'KOSPI': change.get('KS11'), 'KOSDAQ': change.get('KQ11')}
    market['index_1m'] = {k: number(v) for k, v in index_return.items()}
    sector_month = {s: weighted(f) for s, f in month.groupby(sector_of)}

    def compare(opinion, sector, own, other, code=None):
        if own is None or other is None:
            return
        gap = own - other
        if (opinion.opinion in POSITIVE and gap <= -OPINION_GAP) or (opinion.opinion in NEGATIVE and gap >= OPINION_GAP):
            add('opinion_gap', sector,
                {'opinion': opinion.opinion, 'return_1m': number(own), 'market_return_1m': number(other)},
                [{'type': 'analyst_opinion', 'broker': opinion.broker, 'post_id': opinion.post_id,
                  'published_at': f'{opinion.published_at:%Y-%m-%d}'}], code)

    latest = data['opinions'].drop_duplicates(['broker', 'target_type', 'stock_code', 'sector'], keep='last')
    for opinion in latest.itertuples():
        if opinion.target_type == 'sector':
            for sector in ANALYST_SECTOR_MAP.get(opinion.sector, []):
                compare(opinion, sector, sector_month.get(sector), weighted(month))
        elif opinion.stock_code in month.index:
            code = opinion.stock_code
            compare(opinion, sector_of[code], month.at[code, 'change'], index_return.get(stocks.at[code, 'market']), code)

    result = {}
    for sector, group in stocks.groupby('sector_name'):
        values = {'stock_count': len(group), 'market_cap': number(group['market_cap'].sum(), 0),
                  'median_1d': number(sector_day.get(sector))}
        for label, period in periods.items():
            own = period[sector_of.reindex(period.index) == sector]
            change, whole = weighted(own), weighted(period)
            values |= {f'return_{label}': number(change), f'median_{label}': number(own['change'].median()),
                       f'excess_{label}': None if change is None else number(change - whole)}
        leaders = [{'stock_code': c, 'stock_name': name_of[c], 'market_cap': number(group.at[c, 'market_cap'], 0),
                    **{k: number(accounts.at[c, k]) if c in accounts.index else None
                       for k in ('revenue_growth', 'op_margin', 'debt_ratio')}} for c in group.index[:LEADER_COUNT]]
        unknown_companies = [{'stock_code': code, 'stock_name': group.at[code, 'stock_name']}
                             for code in sorted(set(group.index) - confirmed)]
        result[sector] = {**values, 'events': counts.get(sector, {}), 'fiscal_year': year, 'leaders': leaders,
                          'audit_unknown': len(unknown_companies), 'audit_unknown_companies': unknown_companies,
                          'findings': findings[sector]}
    return {'base_date': f'{base:%Y-%m-%d}', 'rule_version': RULE_VERSION, 'market': market, 'sectors': result,
            'listing_solved': listing_solved}  # 직전 리포트와 비교할 때 사용 (report_changes.py)


def save_findings(conn, result, filing_date=None):
    '''compute() 결과의 판단 전체를 `rule_findings`에 저장 → 저장한 수. 시세와 공시 기준일이 같으면 통째로 교체'''
    key = (result['base_date'], filing_date or result['base_date'])
    rows = [(*key, seq, f['rule'], sector, f.get('stock_code'), f.get('stock_name'), Jsonb(f['values']), Jsonb(f['evidence']),
             CRITERIA[f['rule']], result['rule_version'])
            for seq, (sector, f) in enumerate(((s, f) for s, v in result['sectors'].items() for f in v['findings']), start=1)]
    with conn.cursor() as cur:
        cur.execute('DELETE FROM rule_findings WHERE base_date = %s AND filing_date = %s', key)
        cur.executemany(
            '''INSERT INTO rule_findings (base_date, filing_date, seq, rule, sector_name, stock_code, stock_name, values, evidence,
                                          criteria, rule_version)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)''', rows)
    conn.commit()
    return len(rows)


def main():
    from load_raw import connect
    parser = argparse.ArgumentParser(description='산업군별 값 계산과 분석 규칙 적용')
    parser.add_argument('--base-date', type=date.fromisoformat, help='기준일 YYYY-MM-DD (기본: 시세 마지막 거래일)')
    parser.add_argument('--filing-date', type=date.fromisoformat, help='공시 기준일 YYYY-MM-DD (기본: 기준일)')
    parser.add_argument('--load-db', action='store_true', help='판단 전체를 rule_findings에 저장')
    args = parser.parse_args()
    with connect() as conn:
        result = compute(load(conn, args.base_date, args.filing_date))
        if args.load_db:
            save_findings(conn, result, args.filing_date)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=1, allow_nan=False), encoding='utf-8')
    total = pd.Series([f['rule_name'] for s in result['sectors'].values() for f in s['findings']], dtype=str).value_counts()
    print(f'기준일 {result["base_date"]}, 산업군 {len(result["sectors"])}개, 판단 {total.sum()}건 {total.to_dict()}')


if __name__ == '__main__':
    main()
