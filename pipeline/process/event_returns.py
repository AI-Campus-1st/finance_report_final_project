'''DART 사건 뒤 KRX 수익률 계산과 적재'''

import argparse
import sys
from bisect import bisect_left, bisect_right
from datetime import date, time
from itertools import groupby
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'collect'))

from load_raw import connect, log
from sector_rules import PRICE_LIMIT, daily_returns

HORIZONS = (1, 5, 20, 60)
CLOSE_TIME = time(15, 30)
MARKETS = ('KOSPI', 'KOSDAQ')


def anchor_pos(calendar, event_date, rcept_time):
    '''장 마감 이전·시각 미상 공시는 직전 종가. 마감 이후는 당일 종가'''
    search = bisect_right if rcept_time is not None and rcept_time >= CLOSE_TIME else bisect_left
    return search(calendar, event_date) - 1


def forward_returns(daily, listed, base, days):
    '''시세 공백과 비정상 변동이 없는 기간의 복리 수익률'''
    window = daily.iloc[base + 1:base + days + 1]
    valid = listed.iloc[base] & listed.iloc[base + days] & window.notna().all()
    return ((1 + window / 100).prod() - 1).mul(100).where(valid).dropna()


def load_prices(conn, dates):
    rows = conn.execute('''
        SELECT stock_code, trade_date, close::float, volume, listed_shares, market_cap::float
        FROM raw_prices
        WHERE source = 'krx' AND market = ANY(%s) AND trade_date BETWEEN %s AND %s
    ''', (list(MARKETS), dates[0], dates[-1])).fetchall()
    prices = pd.DataFrame(rows, columns=['stock_code', 'trade_date', 'close', 'volume', 'listed_shares', 'market_cap'])
    if prices.empty:
        return None
    active = prices['close'].gt(0) & prices['volume'].fillna(0).gt(0)
    prices.loc[~active, 'close'] = np.nan
    _, daily = daily_returns(prices)
    listed = prices.assign(active=active).pivot(index='trade_date', columns='stock_code', values='active')
    listed = listed.reindex(index=dates, columns=daily.columns).eq(True)
    daily = daily.reindex(dates).where(listed & listed.shift(1, fill_value=False))
    daily = daily.where(daily.abs() <= PRICE_LIMIT)
    for code, day in conn.execute('''
        SELECT stock_code, event_date FROM mart_price_adjust_events
        WHERE event_date BETWEEN %s AND %s AND kind IN ('split', 'merge', 'rights')
    ''', (dates[0], dates[-1])):
        if code in daily.columns and day in daily.index:
            daily.at[day, code] = np.nan
    weights = prices.pivot(index='trade_date', columns='stock_code', values='market_cap').reindex(dates)
    return daily, listed, weights


def snapshot(conn, snapshot_date):
    if snapshot_date is None:
        return {}
    return dict(conn.execute(
        'SELECT stock_code, sector_name FROM stock_sectors WHERE base_date = %s', (snapshot_date,),
    ).fetchall())


def comparisons(returns, weights, sectors, code):
    peers = returns.drop(code)
    control = float(peers.median()) if not peers.empty else None
    sector = sectors.get(code)
    members = [(c, r) for c, r in returns.items() if sector is not None and sectors.get(c) == sector
               and pd.notna(weights.get(c)) and weights[c] > 0]
    sector_return = None
    if len(members) >= 2:
        codes, values = zip(*members)
        sector_return = float(np.average(values, weights=[weights[c] for c in codes]))
    return sector_return, control


def calculate(conn, calendar, events, snapshot_dates):
    '''기준일 한 달씩 시세를 읽고 기준일·기간이 같은 사건의 비교값 재사용'''
    positioned = []
    for receipt, code, day, rcept_time in events:
        base = anchor_pos(calendar, day, rcept_time)
        if 0 <= base < len(calendar) - 1:
            positioned.append((base, receipt, code))
    positioned.sort()
    for _, group in groupby(positioned, key=lambda x: (calendar[x[0]].year, calendar[x[0]].month)):
        batch = list(group)
        first, last = batch[0][0], batch[-1][0]
        dates = calendar[first:min(last + max(HORIZONS) + 1, len(calendar))]
        frames = load_prices(conn, dates)
        if frames is None:
            continue
        daily, listed, weights = frames
        loaded_index, sectors = None, {}
        for base, records in groupby(batch, key=lambda x: x[0]):
            day = calendar[base]
            index = bisect_right(snapshot_dates, day) - 1
            if index != loaded_index:
                sectors = snapshot(conn, snapshot_dates[index] if index >= 0 else None)
                loaded_index = index
            subjects = [(receipt, code) for _, receipt, code in records]
            for days in HORIZONS:
                if base + days >= len(calendar):
                    break
                returns = forward_returns(daily, listed, base - first, days)
                for receipt, code in subjects:
                    if code in returns:
                        sector, control = comparisons(returns, weights.loc[day], sectors, code)
                        yield (receipt, days, day, calendar[base + days], float(returns[code]), sector, control)


def run(start=None, end=None, *, backfill=False):
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('event-returns', 0))")
        calendar = [row[0] for row in conn.execute('''
            SELECT DISTINCT trade_date FROM raw_prices
            WHERE source = 'krx' AND market = ANY(%s) ORDER BY trade_date
        ''', (list(MARKETS),))]
        if len(calendar) < 2:
            log('DAT-07 계산할 시세 없음')
            return
        end = end or calendar[-1]
        start = start or (calendar[0] if backfill else calendar[max(0, bisect_right(calendar, end) - max(HORIZONS) - 5)])
        if start > end or end > calendar[-1]:
            raise ValueError('사건 기간은 적재된 시세 범위에서 지정 가능')
        events = conn.execute('''
            SELECT e.rcept_no, e.stock_code, e.event_date, d.rcept_time
            FROM events e JOIN raw_disclosures d USING (rcept_no)
            WHERE e.stock_code IS NOT NULL AND e.withdrawn_on IS NULL AND e.event_date BETWEEN %s AND %s
        ''', (start, end)).fetchall()
        snapshots = [row[0] for row in conn.execute('SELECT DISTINCT base_date FROM stock_sectors ORDER BY 1')]
        conn.execute('''
            DELETE FROM event_returns r USING events e WHERE r.rcept_no = e.rcept_no
            AND (e.event_date BETWEEN %s AND %s OR e.withdrawn_on IS NOT NULL)
        ''', (start, end))
        values = list(calculate(conn, calendar, events, snapshots))
        with conn.cursor() as cur:
            cur.executemany('''
                INSERT INTO event_returns
                    (rcept_no, days, base_date, end_date, stock_return, sector_return, control_return)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            ''', values)
            count = cur.rowcount
    log(f'DAT-07 {start}~{end}: 사건 {len(events)}건, 수익률 {count}행')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='사건 뒤 거래일별 KRX 수익률 적재')
    parser.add_argument('--start', type=date.fromisoformat)
    parser.add_argument('--end', type=date.fromisoformat)
    parser.add_argument('--backfill', action='store_true')
    args = parser.parse_args()
    run(args.start, args.end, backfill=args.backfill)
