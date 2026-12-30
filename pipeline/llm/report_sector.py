'''산업군 리포트의 내용 선정 (LLM 없음). 판단을 규칙별로 묶어 분석 문장 최대 6개로 만듦

- 흐름, 최근 1개월 사건, 대표 기업은 새 판단이 없는 날도 `body`에 항상 포함
- 새 사건은 시세 기준일 다음 날부터 공시 기준일까지, 의견은 공시 기준일까지 최근 1개월
- `issues`는 `report.py`가 `report_issues.collect`로 채움
'''
from report_common import fill_titles, group_claims, stock_table
from sector_rules import ANALYST_SECTOR_MAP, BURDEN_MONTHS, BURDEN_QUANTILE, NO_DEBT_RULE, ONTOLOGY, RULE_VERSION

TREND = ('median_1d', *(f'{name}_{label}' for label in ('1m', '3m', '6m') for name in ('return', 'median', 'excess')))
LEADER = ('stock_code', 'stock_name', 'market_cap', 'revenue_growth', 'op_margin', 'debt_ratio')
WATCH = {key: rule['watch'] for key, rule in ONTOLOGY['rules'].items() if 'watch' in rule}  # 확인할 점. 앞의 규칙부터 표시


def analyst_opinions(conn, until, sector, stocks):
    '''공시 기준일까지 최근 1개월 동안 산업군과 소속 종목에 나온 의견, 최신순'''
    names = [name for name, sectors in ANALYST_SECTOR_MAP.items() if sector in sectors]
    codes = [code for code, s in stocks.items() if s['sector_name'] == sector]
    return [{'broker': broker, 'published_at': f'{day:%Y-%m-%d}', 'target': name or stocks[code]['stock_name'], 'opinion': opinion,
             'post_id': post_id}
            for broker, post_id, day, code, name, opinion in conn.execute(
                """SELECT broker, post_id, published_at, stock_code, sector, opinion FROM raw_analyst_opinions
                   WHERE published_at > %s::date - INTERVAL '1 month' AND published_at <= %s
                     AND ((target_type = 'sector' AND sector = ANY(%s)) OR (target_type = 'stock' AND stock_code = ANY(%s)))
                   ORDER BY published_at DESC, post_id DESC""", (until, until, names, codes))]


def new_events(conn, base_date, until, sector, stocks):
    '''시세 기준일 이후 산업군에 새로 나온 사건 공시, 시가총액이 큰 순서. 철회한 사건 제외'''
    codes = [code for code, s in stocks.items() if s['sector_name'] == sector]
    rows = conn.execute(
        """SELECT e.stock_code, e.event_type, e.rcept_no, d.report_nm, e.event_date
           FROM events e JOIN raw_disclosures d ON d.rcept_no = e.rcept_no
           WHERE e.stock_code = ANY(%s) AND e.event_date > %s AND e.event_date <= %s
             AND (e.withdrawn_on IS NULL OR e.withdrawn_on > %s)""", (codes, base_date, until, until)).fetchall()
    rows.sort(key=lambda row: (-stocks[row[0]]['market_cap'], row[2]))
    return [{'stock_code': code, 'stock_name': stocks[code]['stock_name'], 'event_type': kind, 'rcept_no': rcept_no,
             'title': title.strip(), 'event_date': f'{day}'} for code, kind, rcept_no, title, day in rows]


def rights_burden(values, sector, stocks, until):
    '''재무 부담 판정에서 유상증자와 실제 부채비율 입력 공시를 같은 회사로 연결'''
    matches, incomplete = [], 0
    for finding in values['findings']:
        if finding['rule'] != 'financial_burden':
            continue
        rights = [e for e in finding['evidence'] if e.get('event_type') == '유상증자']
        if not rights:
            continue
        financial = [e for e in finding['evidence'] if e.get('role') == 'financial']
        inputs = finding['debt_inputs']
        if any(not item['rcept_no'] for item in inputs.values()):
            incomplete += 1
            continue
        # 동일 회사의 여러 공시 중 기준일에 가장 가까운 대표 유상증자 1건 사용
        funding = max(rights, key=lambda e: (e['event_date'], e['rcept_no']))
        matches.append({'stock_code': finding['stock_code'], 'stock_name': finding['stock_name'],
                        **finding['values'], 'debt_inputs': inputs, 'evidence': [funding, *financial]})
    matches.sort(key=lambda m: (-stocks[m['stock_code']]['market_cap'], m['stock_code']))
    return {'rule_version': RULE_VERSION, 'filing_date': str(until), 'months': BURDEN_MONTHS,
            'top_pct': round(100 * (1 - BURDEN_QUANTILE)), 'eligible': sector not in NO_DEBT_RULE,
            'debt_sample_count': values['debt_sample_count'], 'incomplete_count': incomplete, 'matches': matches}


def build(conn, result, sector):
    '''산업군 리포트 초안. result는 `sector_rules.compute()` 결과'''
    base_date, until = result['base_date'], result['filing_date']
    values, stocks = result['sectors'][sector], stock_table(conn, base_date)
    claims = group_claims([{**f, 'sector_name': sector} for f in values['findings']], stocks)
    burden = rights_burden(values, sector, stocks, until or base_date)
    fill_titles(conn, [*claims, {'evidence': [e for m in burden['matches'] for e in m['evidence']]}])
    rules = {c['rule'] for c in claims}
    return {
        'kind': 'sector', 'sector_name': sector, 'base_date': base_date, 'claims': claims,
        'names': sorted({*result['sectors'], *(s['stock_name'] for s in stocks.values())}),
        'body': {'filing_date': until.isoformat() if until else None, 'trend': {k: values[k] for k in TREND},
                 'events': values['events'], 'new_events': new_events(conn, base_date, until, sector, stocks) if until else [],
                 'fiscal_year': values['fiscal_year'], 'audit_unknown': values['audit_unknown'],
                 'audit_unknown_companies': values['audit_unknown_companies'], 'rights_burden': burden,
                 'leaders': [{k: leader[k] for k in LEADER} for leader in values['leaders']], 'issues': [],
                 'analyst': analyst_opinions(conn, until or base_date, sector, stocks),
                 'watch': [text for rule, text in WATCH.items() if rule in rules][:3]},
    }
