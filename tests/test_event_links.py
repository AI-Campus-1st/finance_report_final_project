'''급변일과 같은 기간의 공시·이슈 적재 검증'''

import os
import sys
from datetime import date, timedelta
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline' / 'process'))

import event_links


def test_event_links_postgres():
    dsn = os.getenv('EVENT_LINKS_TEST_DSN')
    if not dsn:
        pytest.skip('임시 PostgreSQL 연결 필요')
    end = date(2026, 6, 8)
    prev = date(2026, 6, 5)
    weekend = date(2026, 6, 6)
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            days = [end - timedelta(days=i) for i in range(250, -1, -1)
                    if (end - timedelta(days=i)).weekday() < 5]
            price = 100.0
            rows = []
            for i, day in enumerate(days):
                price *= 1.15 if day == end else (1.003 if i % 2 else 0.997)
                rows.extend((code, day, round(price, 2)) for code in ('005930', '000660', '035420'))
            cur.executemany('''
                INSERT INTO raw_prices (stock_code, trade_date, close, volume, listed_shares, source)
                VALUES (%s, %s, %s, 100, 100000, 'krx')
            ''', rows)
            cur.execute("""
                UPDATE raw_prices SET close = 0, volume = 0
                WHERE stock_code = '035420' AND trade_date = %s
            """, (prev,))
            cur.execute("""
                INSERT INTO mart_price_adjust_events (stock_code, event_date, kind, factor)
                VALUES ('000660', %s, 'rights', 1.15)
            """, (end,))
            cur.execute("""
                INSERT INTO stock_sectors (stock_code, stock_name, base_date, sector_name, market)
                VALUES ('005930', '삼성전자', %s, '반도체', 'KOSPI')
            """, (prev,))
            filings = [
                ('20260605000001', '005930', prev, '15:31'),
                ('20260605000002', '005930', prev, '15:30'),
                ('20260606000001', '005930', weekend, None),
                ('20260608000001', '005930', end, '15:30'),
                ('20260608000002', '005930', end, '15:31'),
                ('20260608000003', '000660', end, None),
                ('20260609000001', '005930', end + timedelta(days=1), None),
            ]
            cur.executemany("""
                INSERT INTO raw_disclosures (rcept_no, stock_code, rcept_dt, rcept_time, corp_code, corp_name, report_nm)
                VALUES (%s, %s, %s, %s, '00126380', '표본 기업', '표본 공시')
            """, filings)
            source = {'title': '표본 기사', 'url': 'https://example.com/article'}
            item = {'text': '표본 이슈', 'companies': ['삼성전자'], 'sources': [source]}
            for day, items in [
                (prev, [{'text': '직전 거래일 이슈', 'companies': ['삼성전자'], 'sources': [source]}]),
                (weekend, [item]),
                (end, [item, {'text': '같은 업종의 다른 기업', 'companies': ['삼성전자우'], 'sources': [source]}]),
                (end + timedelta(days=1), [item]),
            ]:
                cur.execute("""
                    INSERT INTO reports (kind, report_date, base_date, headline, summary, body, status, rule_version)
                    VALUES ('market', %s, %s, '표본 보고서', '[]', %s, 'data_only', 'test')
                """, (day, prev, Jsonb({'issues': items})))
        conn.commit()

        moves = event_links.detect(conn, end, end)
        assert len(moves) == 1
        assert moves[0][:3] == ('005930', end, prev)
        assert 14.9 <= moves[0][3] <= 15.1
        assert event_links.save(conn, end, end, moves) == (3, 1)
        conn.commit()
        assert event_links.save(conn, end, end, moves) == (3, 1)
        links = conn.execute('SELECT rcept_no, evidence FROM event_links ORDER BY rcept_no NULLS LAST').fetchall()
        assert [row[0] for row in links] == ['20260605000001', '20260606000001', '20260608000001', None]
        assert links[-1][1] == {'text': '표본 이슈', 'date': end.isoformat(), 'sources': [source]}
        conn.commit()
        conn.execute("UPDATE raw_disclosures SET rcept_time = '15:32' WHERE rcept_no = '20260608000001'")
        assert event_links.save(conn, end, end, moves) == (2, 1)
        assert conn.execute('SELECT count(*) FROM event_links').fetchone()[0] == 3
