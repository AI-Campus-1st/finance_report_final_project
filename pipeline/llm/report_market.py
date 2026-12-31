'''오늘의 리포트(시장)의 내용 선정 (LLM 없음)

- 지수·금리, 24개 산업군의 값(최근 1개월 시장 대비 차이가 큰 순서), 큰 회사의 주요 공시, 새 업계 의견
- 분석 문장: 24개 산업군의 하루 움직임, 사건 집중, 의견과 흐름 비교
- 투자자별 순매수는 값만 저장. LLM 입력과 챗봇 근거(`facts`)에는 넣지 않아 등락의 원인으로 쓰이지 않게 함
- 시세와 규칙은 시세 기준일까지, 새 공시와 의견은 시세 기준일 다음 날부터 공시 기준일까지 사용
- 직전 리포트와 달라진 회사는 24개 산업군 전체
- 다가온 일정은 시장 전체 일정과 시가총액이 큰 회사 5개의 일정
- `issues`는 `report.py`가 `report_issues.collect`로 채움
'''
from datetime import date
from financial_calendar import report_events
from report_changes import select
from report_common import fill_titles, group_claims, stock_table

INDICES = {'KS11': 'KOSPI', 'KQ11': 'KOSDAQ'}
RATES = {'KTB3Y': '국고채 3년', 'KTB10Y': '국고채 10년'}
FOREIGN_DAILY = {'KOSPI_NET_FOREIGN': 'KOSPI', 'KOSDAQ_NET_FOREIGN': 'KOSDAQ'}
INVESTORS_MONTHLY = {'KOSPI_NET_INDIVIDUAL_M': 'individual', 'KOSPI_NET_INSTITUTION_M': 'institution', 'KOSPI_NET_FOREIGN_M': 'foreign'}
INVESTOR_MONTHS = 6
MARKET_RULES = {'sector_move', 'stock_move', 'event_surge', 'opinion_gap'}
MAJOR_LIMIT = 200  # 주요 공시를 보여 줄 회사의 시가총액 순위
SECTOR_KEYS = ('median_1d', *(f'{name}_{label}' for label in ('1m', '3m', '6m') for name in ('return', 'excess')))


def indicators(conn, base_date, codes):
    '''지표별 마지막 값과 직전 값 {코드: [(날짜, 값), (날짜, 값)]}. 기준일 14일 이내'''
    found = {}
    for code, day, value in conn.execute(
            '''SELECT indicator_code, obs_date, value::float8 FROM raw_indicators
               WHERE indicator_code = ANY(%s) AND obs_date BETWEEN %s::date - 14 AND %s ORDER BY obs_date DESC''',
            (list(codes), base_date, base_date)):
        if len(found.setdefault(code, [])) < 2:
            found[code].append((day, value))
    return {code: rows for code, rows in found.items() if len(rows) == 2}


def investor_flow(conn, base_date):
    '''투자자별 순매수(억원, 음수는 순매도). 일별은 시세 기준일의 값만, 월별은 기준일까지 끝난 최근 6개월(KOSPI)을 오래된 달부터'''
    daily, monthly = {}, {}
    for code, day, value in conn.execute(
            '''SELECT indicator_code, obs_date, value::float8 FROM raw_indicators
               WHERE (indicator_code = ANY(%s) AND obs_date = %s)
                  OR (indicator_code = ANY(%s) AND obs_date BETWEEN %s::date - 220 AND %s)''',
            (list(FOREIGN_DAILY), base_date, list(INVESTORS_MONTHLY), base_date, base_date)):
        if code in FOREIGN_DAILY:
            daily[code] = value
        else:
            monthly.setdefault(f'{day:%Y-%m}', {})[INVESTORS_MONTHLY[code]] = value
    full = [{'month': month, **values} for month, values in sorted(monthly.items()) if len(values) == len(INVESTORS_MONTHLY)]
    return {'foreign_daily': [{'code': c, 'name': name, 'value': daily[c], 'date': base_date} for c, name in FOREIGN_DAILY.items() if c in daily],
            'monthly': full[-INVESTOR_MONTHS:]}


def market_values(conn, result):
    base_date = result['base_date']
    index, rate = indicators(conn, base_date, INDICES), indicators(conn, base_date, RATES)
    return {
        'indices': [{'code': c, 'name': name, 'value': index[c][0][1], 'change': round((index[c][0][1] / index[c][1][1] - 1) * 100, 2),
                     'date': f'{index[c][0][0]}'} for c, name in INDICES.items() if c in index and f'{index[c][0][0]}' == base_date],
        'rates': [{'code': c, 'name': name, 'value': rate[c][0][1], 'change': round(rate[c][0][1] - rate[c][1][1], 3),
                   'date': f'{rate[c][0][0]}'} for c, name in RATES.items() if c in rate],
        'investors': investor_flow(conn, base_date),
        **{k: result['market'].get(k) for k in ('median_1d', 'return_1m', 'return_3m', 'return_6m')},
    }


def filing_date(conn, report_date):
    '''리포트 날짜보다 앞선 마지막 공시 접수일'''
    return conn.execute('SELECT max(rcept_dt) FROM raw_disclosures WHERE rcept_dt < %s',
                        (report_date,)).fetchone()[0]


def major_events(conn, base_date, until, stocks):
    '''시가총액 상위 회사가 시세 기준일 이후 낸 주요사항보고서'''
    order = sorted(stocks, key=lambda code: -stocks[code]['market_cap'])[:MAJOR_LIMIT]
    rows = conn.execute(
        '''SELECT stock_code, rcept_no, report_nm, rcept_dt FROM raw_disclosures
           WHERE stock_code = ANY(%s) AND report_nm LIKE '%%주요사항보고서%%' AND rcept_dt > %s AND rcept_dt <= %s''',
        (order, base_date, until)).fetchall()
    priority = {code: n for n, code in enumerate(order)}
    rows.sort(key=lambda row: (priority[row[0]], row[1]))
    return [{'stock_code': code, 'stock_name': stocks[code]['stock_name'], 'sector_name': stocks[code]['sector_name'],
             'rcept_no': rcept_no, 'title': title.strip(), 'date': f'{day}'} for code, rcept_no, title, day in rows]


def new_opinions(conn, base_date, until):
    '''새로 나온 업계 의견'''
    return [{'broker': broker, 'published_at': day.isoformat(), 'target': sector, 'opinion': opinion, 'post_id': post_id}
            for broker, post_id, day, sector, opinion in conn.execute(
                '''SELECT broker, post_id, published_at, sector, opinion FROM raw_analyst_opinions
                   WHERE target_type = 'sector' AND published_at > %s AND published_at <= %s
                   ORDER BY published_at DESC, post_id DESC''', (base_date, until))]


def opinion_headline(conn, latest_opinion, until, report_date):
    '''최신 의견을 포함하고 공시 기준일 뒤의 의견은 포함하지 않는 최신 요약'''
    row = conn.execute(
        '''SELECT headline FROM mart_analyst_summaries s
           WHERE summary_date BETWEEN %s AND %s AND source_start <= %s AND headline IS NOT NULL
             AND NOT EXISTS (
                 SELECT 1 FROM raw_analyst_opinions
                 WHERE target_type = 'sector' AND published_at > %s AND published_at <= s.summary_date)
           ORDER BY summary_date DESC LIMIT 1''',
        (latest_opinion, report_date, latest_opinion, until)).fetchone()
    return row[0] if row else None


def build(conn, result, sector=None):
    '''시장 리포트 초안. result는 `sector_rules.compute()` 결과'''
    base_date, until = result['base_date'], result['filing_date']
    stocks = stock_table(conn, base_date)
    opinions = new_opinions(conn, base_date, until) if until else []
    analyst_headline = (opinion_headline(conn, date.fromisoformat(opinions[0]['published_at']), until, result['report_date'])
                        if opinions else None)
    claims = group_claims([{**f, 'sector_name': name} for name, v in result['sectors'].items() for f in v['findings']
                           if f['rule'] in MARKET_RULES], stocks)
    fill_titles(conn, claims)
    sectors = [{'sector_name': name, **{k: v[k] for k in SECTOR_KEYS}} for name, v in result['sectors'].items()]
    sectors.sort(key=lambda s: (s['excess_1m'] is None, -(s['excess_1m'] or 0)))
    return {
        'kind': 'market', 'sector_name': None, 'base_date': result['base_date'], 'claims': claims,
        'names': sorted({*result['sectors'], *(s['stock_name'] for s in stocks.values())}),
        'body': {'market': market_values(conn, result), 'sectors': sectors, 'filing_date': until.isoformat() if until else None,
                 'events': major_events(conn, base_date, until, stocks) if until else [],
                 'issues': [], 'analyst': opinions, 'analyst_headline': analyst_headline,
                 'calendar': report_events(result['calendar']), 'changes': select(result.get('changes'), stocks)},
    }
