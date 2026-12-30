'''급변일과 같은 시기에 나온 자료 적재'''

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'collect'))

import price_adjust_events
import price_jumps
from load_raw import connect, log

LOOKBACK_DAYS = 60
WARMUP_DAYS = 280
PRICE_COLUMNS = ['stock_code', 'trade_date', 'close', 'volume', 'listed_shares', 'market', 'market_cap']
ADJUST_COLUMNS = ['stock_code', 'trade_date', 'raw_open', 'adj_open', 'raw_close', 'listed_shares']

DISCLOSURES = '''
    INSERT INTO event_links (stock_code, trade_date, change, rcept_no, evidence)
    SELECT m.stock_code, m.trade_date, m.change, d.rcept_no,
           jsonb_build_object('title', d.report_nm, 'date', d.rcept_dt, 'time', d.rcept_time)
    FROM dat06_moves m
    JOIN raw_disclosures d ON d.stock_code = m.stock_code AND d.rcept_dt BETWEEN m.prev_date AND m.trade_date
    WHERE d.rcept_time IS NULL OR (
        (d.rcept_dt > m.prev_date OR d.rcept_time > TIME '15:30')
        AND (d.rcept_dt < m.trade_date OR d.rcept_time <= TIME '15:30')
    )
'''

ISSUES = '''
    WITH stored_issues AS MATERIALIZED (
        SELECT r.report_id, r.report_date, src.issue, src.idx
        FROM reports r
        CROSS JOIN LATERAL jsonb_array_elements(
            CASE WHEN jsonb_typeof(r.body->'issues') = 'array' THEN r.body->'issues' ELSE '[]'::jsonb END
        ) WITH ORDINALITY AS src(issue, idx)
        WHERE r.kind IN ('market', 'sector') AND r.report_date BETWEEN %s AND %s
          AND jsonb_typeof(src.issue->'sources') = 'array'
          AND src.issue->'sources' <> '[]'::jsonb
          AND NULLIF(src.issue->>'text', '') IS NOT NULL
    )
    INSERT INTO event_links (stock_code, trade_date, change, report_id, issue_idx, evidence)
    SELECT DISTINCT ON (m.stock_code, m.trade_date, i.issue->>'text')
           m.stock_code, m.trade_date, m.change, i.report_id, i.idx,
           jsonb_build_object('text', i.issue->>'text', 'date', i.report_date, 'sources', i.issue->'sources')
    FROM dat06_moves m
    JOIN LATERAL (
        SELECT stock_name FROM stock_sectors s
        WHERE s.stock_code = m.stock_code AND s.base_date <= m.trade_date
        ORDER BY s.base_date DESC LIMIT 1
    ) s ON true
    JOIN stored_issues i ON i.report_date > m.prev_date AND i.report_date <= m.trade_date
                        AND jsonb_typeof(i.issue->'companies') = 'array'
                        AND i.issue->'companies' ? s.stock_name
    ORDER BY m.stock_code, m.trade_date, i.issue->>'text', i.report_date DESC, i.report_id, i.idx
'''


def frame(conn, query, params, columns):
    return pd.DataFrame(conn.execute(query, params).fetchall(), columns=columns)


def detect(conn, start, end):
    warmup = start - timedelta(days=WARMUP_DAYS)
    prices = frame(conn, price_jumps.PRICE_QUERY.format(
        where='AND trade_date BETWEEN %s AND %s AND (close > 0 OR volume = 0)'), (warmup, end), PRICE_COLUMNS)
    if prices.empty:
        return []
    kospi = frame(conn, '''
        SELECT obs_date, value::float FROM raw_indicators
        WHERE indicator_code = 'KS11' AND obs_date BETWEEN %s AND %s ORDER BY obs_date
    ''', (warmup, end), ['trade_date', 'kospi_close'])
    adjusted = frame(conn, price_adjust_events.QUERY.format(
        where='AND k.trade_date BETWEEN %s AND %s'), (warmup, end + timedelta(days=15)), ADJUST_COLUMNS)
    known = set(conn.execute('''
        SELECT stock_code, event_date FROM mart_price_adjust_events WHERE event_date BETWEEN %s AND %s
    ''', (warmup, end)).fetchall())
    if not adjusted.empty:
        inferred = price_adjust_events.find_events(price_adjust_events.add_steps(adjusted))
        known.update(zip(inferred['stock_code'], inferred['event_date']))
    jumps = price_jumps.find_jumps(prices, kospi, known)
    matched = jumps[jumps['date_usable'] & jumps['jump_date'].between(start, end)]
    return [(r.stock_code, r.jump_date, r.prev_date, round(r.daily_return * 100, 4))
            for r in matched.itertuples(index=False)]


def save(conn, start, end, moves):
    conn.execute('''CREATE TEMP TABLE dat06_moves (
        stock_code VARCHAR(12), trade_date DATE, prev_date DATE, change NUMERIC(8, 4)
    ) ON COMMIT DROP''')
    if moves:
        with conn.cursor() as cur:
            cur.executemany('INSERT INTO dat06_moves VALUES (%s, %s, %s, %s)', moves)
    conn.execute('DELETE FROM event_links WHERE trade_date BETWEEN %s AND %s', (start, end))
    disclosures = conn.execute(DISCLOSURES).rowcount
    issues = conn.execute(ISSUES, (min((row[2] for row in moves), default=start), end)).rowcount
    return disclosures, issues


def run(start=None, end=None):
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('event-links', 0))")
        latest = conn.execute("SELECT max(trade_date) FROM raw_prices WHERE source = 'krx'").fetchone()[0]
        if latest is None:
            log('DAT-06 기준 시세 없음')
            return
        end = end or latest
        start = start or end - timedelta(days=LOOKBACK_DAYS - 1)
        if start > end or end > latest:
            raise ValueError('연결 기간은 적재된 최신 시세일까지 지정 가능')
        moves = detect(conn, start, end)
        disclosures, issues = save(conn, start, end, moves)
    log(f'DAT-06 {start}~{end}: 급변일 {len(moves)}건, 공시 연결 {disclosures}건, 이슈 연결 {issues}건')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='주가 급변일의 공시와 수집 이슈 연결')
    parser.add_argument('--start', type=date.fromisoformat)
    parser.add_argument('--end', type=date.fromisoformat)
    args = parser.parse_args()
    run(args.start, args.end)
