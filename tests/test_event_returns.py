'''DAT-07 거래일 경계와 수익률 적재 검증'''

import os
import sys
from datetime import date, time, timedelta
from pathlib import Path

import pandas as pd
import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline' / 'process'))

import event_returns


def test_close_and_weekend_choose_the_correct_start():
    friday, monday = date(2026, 1, 9), date(2026, 1, 12)
    calendar = [date(2026, 1, 8), friday, monday]
    assert event_returns.anchor_pos(calendar, friday, time(15, 29)) == 0
    assert event_returns.anchor_pos(calendar, friday, None) == 0
    assert event_returns.anchor_pos(calendar, friday, time(15, 30)) == 1
    assert event_returns.anchor_pos(calendar, friday + timedelta(days=1), time(12)) == 1
    assert event_returns.anchor_pos(calendar, monday, None) == 1


def test_period_excludes_missing_or_invalid_price_days():
    daily = pd.DataFrame({'A': [None, 10, 10], 'B': [None, 10, None], 'C': [None, 10, 10]})
    listed = pd.DataFrame({'A': [True, True, True], 'B': [True, True, True], 'C': [False, True, True]})
    assert event_returns.forward_returns(daily, listed, 0, 2).to_dict() == {'A': pytest.approx(21)}


def test_event_returns_postgres(monkeypatch):
    dsn = os.getenv('EVENT_RETURNS_TEST_DSN')
    if not dsn:
        pytest.skip('임시 PostgreSQL 연결 필요')
    start = date(2026, 1, 5)
    calendar = [start + timedelta(days=i) for i in range(90) if (start + timedelta(days=i)).weekday() < 5]
    release_day = calendar[0] + timedelta(days=1)
    codes = ('005930', '000660', '035420', '011070')
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.executemany("""
                INSERT INTO raw_prices (stock_code, trade_date, close, volume, listed_shares, market, market_cap, source)
                VALUES (%s, %s, %s, %s, 10000, 'KOSPI', %s, 'krx')
            """, [(code, day, 100 + count * step, 0 if code == '011070' and count == 3 else 100, cap)
                  for count, day in enumerate(calendar)
                  for code, step, cap in zip(codes, (10, 2, 4, 7), (100, 300, 400, 500))])
            cur.executemany("""
                INSERT INTO stock_sectors (stock_code, base_date, stock_name, sector_name, market)
                VALUES (%s, %s, %s, %s, 'KOSPI')
            """, [(code, start, code, '반도체' if i < 2 else '다른 산업')
                  for i, code in enumerate(codes)])
            cur.execute("""
                INSERT INTO mart_price_adjust_events (stock_code, event_date, kind, factor)
                VALUES ('035420', %s, 'rights', 1.1)
            """, (calendar[4],))
            events = [
                ('20260106000001', '005930', release_day, None),
                ('20260106000002', '000660', release_day, time(16)),
                ('20260106000003', '035420', release_day, None),
                ('20260106000004', '011070', release_day, None),
                ('20260106000005', '005930', release_day, None),
            ]
            cur.executemany("""
                INSERT INTO raw_disclosures (rcept_no, stock_code, rcept_dt, rcept_time, corp_code, corp_name, report_nm)
                VALUES (%s, %s, %s, %s, '00126380', '표본 기업', '표본 공시')
            """, events)
            cur.executemany("""
                INSERT INTO events
                   (rcept_no, latest_rcept_no, stock_code, event_date, corp_code, event_type, rule_version, withdrawn_on)
                VALUES (%s, %s, %s, %s, '00126380', '유상증자', 'test', %s)
            """, [(receipt, receipt, code, day, day if receipt.endswith('05') else None)
                  for receipt, code, day, _ in events])
    monkeypatch.setattr(event_returns, 'connect', lambda: psycopg.connect(dsn))
    event_returns.run(backfill=True)
    event_returns.run(backfill=True)
    with psycopg.connect(dsn) as conn:
        rows = conn.execute('''
            SELECT rcept_no, days, base_date, end_date, stock_return::float, sector_return::float, control_return::float
            FROM event_returns ORDER BY rcept_no, days
        ''').fetchall()
    first = [row for row in rows if row[0] == events[0][0]]
    assert [row[1] for row in first] == [1, 5, 20, 60]
    assert first[0][2:] == (calendar[0], calendar[1], 10.0, 4.0, 4.0)
    assert first[1][2:] == (calendar[0], calendar[5], 50.0, 20.0, 10.0)
    assert [row[2] for row in rows if row[0] == events[1][0]] == [calendar[1]] * 4
    for event in events[2:4]:
        assert [row[1] for row in rows if row[0] == event[0]] == [1]
    assert len(rows) == 10

    monkeypatch.syspath_prepend(str(ROOT / 'backend'))
    from app.event_returns import event_returns_summary, stock_similar_cases
    from sqlalchemy import create_engine
    from app.models import Report
    from sqlalchemy.orm import Session

    engine = create_engine(dsn.replace('postgresql://', 'postgresql+psycopg://', 1))
    try:
        with Session(engine) as db:
            before = event_returns_summary('유상증자', calendar[0], db)
            assert before.periods == []
            summary = event_returns_summary('유상증자', calendar[1], db)
            period, = summary.periods
            assert (period.days, period.sample_count, period.sector_sample_count) == (1, 3, 3)
            assert (period.stock_median, period.control_median) == (7, 4)

            report = Report(kind='stock', stock_code='005930', report_date=calendar[1],
                            base_date=calendar[1], headline='표본 종목', summary=[], body={},
                            status='data_only', rule_version='test')
            db.add(report)
            db.flush()
            similar = stock_similar_cases(report.report_id, db)
            case, = similar.cases
            assert similar.as_of == calendar[1]
            assert case.rcept_no == '20260106000001'
            period, = case.periods
            assert (period.days, period.sample_count) == (1, 2)
            assert (period.stock_median, period.control_median) == (5.5, 5.5)
    finally:
        engine.dispose()
