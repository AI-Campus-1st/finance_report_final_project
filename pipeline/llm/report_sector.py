'''산업군 리포트의 내용 선정 (LLM 없음). 판단을 규칙별로 묶어 분석 문장 최대 6개로 만듦

- 흐름, 최근 1개월 사건, 대표 기업은 새 판단이 없는 날도 `body`에 항상 포함
- `issues`는 이슈 수집 함수를 만들기 전이라 빈 목록
'''
from report_common import fill_titles, group_claims, stock_table
from sector_rules import ANALYST_SECTOR_MAP

REPORT_SECTORS = ('반도체 및 디스플레이', '배터리 및 전기 장비', '제약 및 바이오', '자본재')
TREND = ('median_1d', *(f'{name}_{label}' for label in ('1m', '3m', '6m') for name in ('return', 'median', 'excess')))
LEADER = ('stock_code', 'stock_name', 'market_cap', 'revenue_growth', 'op_margin', 'debt_ratio')
WATCH = {
    'event_surge': '새로 나온 공시의 정정 여부와 실제 진행 결과',
    'stock_move': '크게 움직인 종목의 후속 공시',
    'opinion_gap': '증권사 의견의 변경 여부',
    'financial_burden': '자금 조달 공시의 납입 결과와 다음 정기보고서의 부채비율',
    'earnings_turn': '다음 정기보고서의 영업이익',
    'audit_risk': '다음 감사보고서의 의견과 계속기업 관련 기재',
}


def analyst_opinions(conn, base_date, sector, stocks):
    '''최근 1개월 동안 산업군과 소속 종목에 나온 의견, 최신순'''
    names = [name for name, sectors in ANALYST_SECTOR_MAP.items() if sector in sectors]
    codes = [code for code, s in stocks.items() if s['sector_name'] == sector]
    return [{'broker': broker, 'published_at': f'{day:%Y-%m-%d}', 'target': name or stocks[code]['stock_name'], 'opinion': opinion,
             'post_id': post_id}
            for broker, post_id, day, code, name, opinion in conn.execute(
                """SELECT broker, post_id, published_at, stock_code, sector, opinion FROM raw_analyst_opinions
                   WHERE published_at > %s::date - INTERVAL '1 month' AND published_at <= %s
                     AND ((target_type = 'sector' AND sector = ANY(%s)) OR (target_type = 'stock' AND stock_code = ANY(%s)))
                   ORDER BY published_at DESC, post_id DESC""", (base_date, base_date, names, codes))]


def build(conn, result, sector):
    '''산업군 리포트 초안. result는 `sector_rules.compute()` 결과'''
    values, stocks = result['sectors'][sector], stock_table(conn, result['base_date'])
    claims = group_claims([{**f, 'sector_name': sector} for f in values['findings']], stocks)
    fill_titles(conn, claims)
    rules = {c['rule'] for c in claims}
    return {
        'kind': 'sector', 'sector_name': sector, 'base_date': result['base_date'], 'claims': claims,
        'names': sorted({*result['sectors'], *(s['stock_name'] for s in stocks.values())}),
        'body': {'trend': {k: values[k] for k in TREND}, 'events': values['events'], 'fiscal_year': values['fiscal_year'],
                 'leaders': [{k: leader[k] for k in LEADER} for leader in values['leaders']], 'issues': [],
                 'analyst': analyst_opinions(conn, result['base_date'], sector, stocks),
                 'watch': [text for rule, text in WATCH.items() if rule in rules][:3]},
    }
