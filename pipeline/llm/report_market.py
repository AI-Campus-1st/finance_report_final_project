'''오늘의 리포트(시장)의 내용 선정 (LLM 없음)

- 지수·금리, 24개 산업군의 값(최근 1개월 시장 대비 차이가 큰 순서), 큰 회사의 주요 공시, 새 업계 의견
- 분석 문장: 24개 산업군의 하루 움직임, 사건 집중, 의견과 흐름 비교
- 시세와 규칙은 시세 기준일까지, 주요 공시와 업계 의견은 그다음 거래일(`news_date`)까지 사용
- `issues`는 `report.py`가 `report_issues.collect`로 채움
'''
from datetime import datetime

from news_brief import KST
from report_common import fill_titles, group_claims, stock_table

INDICES = {'KS11': 'KOSPI', 'KQ11': 'KOSDAQ'}
RATES = {'KTB3Y': '국고채 3년', 'KTB10Y': '국고채 10년'}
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


def market_values(conn, result):
    base_date = result['base_date']
    index, rate = indicators(conn, base_date, INDICES), indicators(conn, base_date, RATES)
    return {
        'indices': [{'code': c, 'name': name, 'value': index[c][0][1], 'change': round((index[c][0][1] / index[c][1][1] - 1) * 100, 2),
                     'date': f'{index[c][0][0]}'} for c, name in INDICES.items() if c in index and f'{index[c][0][0]}' == base_date],
        'rates': [{'code': c, 'name': name, 'value': rate[c][0][1], 'change': round(rate[c][0][1] - rate[c][1][1], 3),
                   'date': f'{rate[c][0][0]}'} for c, name in RATES.items() if c in rate],
        **{k: result['market'].get(k) for k in ('median_1d', 'return_1m', 'return_3m', 'return_6m')},
    }


def news_date(conn, base_date):
    '''공시와 의견을 읽을 마지막 날짜. 시세보다 하루 먼저 공개되므로 시세 기준일의 다음 거래일

    - 그날 시세가 아직 없으면(매일 생성) 어제까지 공시가 접수된 마지막 날짜
    '''
    return conn.execute(
        """SELECT greatest(%s::date, max(rcept_dt)) FROM raw_disclosures WHERE rcept_dt <= coalesce(
               (SELECT min(trade_date) FROM raw_prices WHERE source = 'krx' AND trade_date > %s), %s::date - 1)""",
        (base_date, base_date, datetime.now(KST).date())).fetchone()[0]


# 직전 거래일이 지난 뒤부터 news_date까지. 매일 생성하면 하루치
NEW_SINCE = "(SELECT max(trade_date) FROM raw_prices WHERE source = 'krx' AND trade_date < %s)"


def major_events(conn, until, stocks):
    '''시가총액 상위 회사가 새로 낸 주요사항보고서, 시가총액순'''
    order = sorted(stocks, key=lambda code: -stocks[code]['market_cap'])[:MAJOR_LIMIT]
    rows = conn.execute(
        f"""SELECT stock_code, rcept_no, report_nm, rcept_dt FROM raw_disclosures
            WHERE stock_code = ANY(%s) AND report_nm LIKE '%%주요사항보고서%%' AND rcept_dt <= %s AND rcept_dt > {NEW_SINCE}""",
        (order, until, until)).fetchall()
    rows.sort(key=lambda r: (order.index(r[0]), r[1]))
    return [{'stock_code': code, 'stock_name': stocks[code]['stock_name'], 'sector_name': stocks[code]['sector_name'],
             'rcept_no': rcept_no, 'title': title.strip(), 'date': f'{day}'} for code, rcept_no, title, day in rows]


def new_opinions(conn, until):
    '''새로 나온 업계 의견'''
    return [{'broker': broker, 'published_at': f'{day:%Y-%m-%d}', 'target': sector, 'opinion': opinion, 'post_id': post_id}
            for broker, post_id, day, sector, opinion in conn.execute(
                f"""SELECT broker, post_id, published_at, sector, opinion FROM raw_analyst_opinions
                    WHERE target_type = 'sector' AND published_at <= %s AND published_at > {NEW_SINCE}
                    ORDER BY published_at DESC, post_id DESC""", (until, until))]


def opinion_summary(conn, until):
    '''업계 의견 한 줄 요약. until까지의 의견만 읽은 요약이 없으면 None'''
    row = conn.execute(
        '''SELECT headline FROM mart_analyst_summaries s WHERE summary_date > %s AND NOT EXISTS (
               SELECT 1 FROM raw_analyst_opinions WHERE target_type = 'sector' AND published_at > %s AND published_at < s.summary_date)
           ORDER BY summary_date LIMIT 1''', (until, until)).fetchone()
    return row and row[0]


def build(conn, result, sector=None):
    '''시장 리포트 초안. result는 `sector_rules.compute()` 결과'''
    stocks, until = stock_table(conn, result['base_date']), news_date(conn, result['base_date'])
    opinions = new_opinions(conn, until)
    claims = group_claims([{**f, 'sector_name': name} for name, v in result['sectors'].items() for f in v['findings']
                           if f['rule'] in MARKET_RULES], stocks)
    fill_titles(conn, claims)
    sectors = [{'sector_name': name, **{k: v[k] for k in SECTOR_KEYS}} for name, v in result['sectors'].items()]
    sectors.sort(key=lambda s: (s['excess_1m'] is None, -(s['excess_1m'] or 0)))
    return {
        'kind': 'market', 'sector_name': None, 'base_date': result['base_date'], 'claims': claims,
        'names': sorted({*result['sectors'], *(s['stock_name'] for s in stocks.values())}),
        'body': {'market': market_values(conn, result), 'sectors': sectors, 'events': major_events(conn, until, stocks),
                 'issues': [], 'analyst': opinions, 'analyst_summary': opinion_summary(conn, until) if opinions else None},
    }
