'''리포트 실행 날짜, 재생성과 부분 실패 처리 검증'''

import sqlite3
from contextlib import nullcontext
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from test_report_common import FakeClient, make_draft, reply
from test_report_issues import Client, report

TODAY = date(2026, 12, 30)
BASE = date(2026, 12, 28)
FILING = date(2026, 12, 29)
PILOT_SECTORS = ('반도체 및 디스플레이', '배터리 및 전기 장비', '제약 및 바이오', '자본재')
SECTORS = tuple(sorted((*PILOT_SECTORS, *(f'표본 산업군 {n}' for n in range(20)))))
TARGETS = (None, *SECTORS)


@pytest.fixture
def batch(monkeypatch):
    queries, args, saved, rolled_back, findings = [], [], [], [], []
    existing = []

    def execute(sql, params):
        queries.append((sql, params))
        return existing

    conn = SimpleNamespace(execute=execute, rollback=lambda: rolled_back.append(1))

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return cls(2026, 12, 30, 8, tzinfo=tz)

    def load(conn, cutoff, filing_date):
        assert filing_date == FILING
        args.append(cutoff)
        return {'base_date': BASE, 'sectors': pd.DataFrame({
            'sector_name': [*reversed(SECTORS), SECTORS[0]],
            'stock_name': ['표본 회사'] * 25,
        })}

    def filing(conn, day):
        assert day <= TODAY
        return min(FILING, day)

    def draft(conn, result, sector):
        assert 'filing_date' in result
        draft = make_draft()
        draft['body']['issues'] = []
        return draft | {'target': sector}

    def save(conn, draft, written, *, report_date):
        saved.append((report_date, draft['target'], written, draft['body']['issues']))
        return len(saved)

    monkeypatch.setattr(report, 'datetime', Clock)
    monkeypatch.setitem(report.ENV, 'LLM_CHAT_MODEL', 'simulated')
    monkeypatch.setattr(report, 'connect', lambda: nullcontext(conn))
    monkeypatch.setattr(report, 'check_events', lambda conn: None)
    monkeypatch.setattr(report.sector_rules, 'load', load)
    monkeypatch.setattr(report.sector_rules, 'compute', lambda _: {'sectors': {}})
    monkeypatch.setattr(report.sector_rules, 'save_findings', lambda conn, result, day: findings.append((day, len(saved))) or 1)
    monkeypatch.setattr(report.financial_calendar, 'upcoming', lambda *args: [])
    monkeypatch.setattr(report.report_changes, 'load', lambda *args: None)
    monkeypatch.setattr(report.report_market, 'filing_date', filing)
    monkeypatch.setattr(report.report_market, 'build', draft)
    monkeypatch.setattr(report.report_sector, 'build', draft)
    monkeypatch.setattr(report, 'save', save)
    return SimpleNamespace(queries=queries, args=args, saved=saved, existing=existing, rolled_back=rolled_back,
                           findings=findings)


def test_latest_trading_day_and_targets(batch):
    report.run(data_only=True)
    assert batch.args == [FILING]
    assert [(day, target) for day, target, _, _ in batch.saved] == [
        (TODAY, sector) for sector in TARGETS]
    assert batch.queries[0][1] == (BASE, TODAY, 'generated')


def test_existing_market_and_pilot_sectors_only_fill_missing_sectors(batch):
    batch.existing.extend((sector,) for sector in (None, *PILOT_SECTORS))
    report.run(data_only=True)
    missing = tuple(sector for sector in SECTORS if sector not in PILOT_SECTORS)
    assert len(missing) == 20
    assert tuple(row[1] for row in batch.saved) == missing


def test_already_generated_skips_and_force_retries(batch, monkeypatch):
    batch.existing.extend((sector,) for sector in TARGETS)
    monkeypatch.setattr(report, 'make_client', lambda: pytest.fail('이미 생성한 리포트에서 LLM 호출'))
    report.run()
    assert batch.saved == []
    report.run(data_only=True, force=True)
    assert len(batch.saved) == len(TARGETS)


@pytest.mark.parametrize('loaded, extracted, stale', [
    ('2026-12-30 06:20', '2026-12-30 06:30', False),
    ('2026-12-30 06:20', '2026-12-29 06:30', True),   # 오늘 추출 실패
    ('2026-12-30 06:20', None, True),                 # 추출한 적 없음
    (None, None, False),
])
def test_events_must_be_extracted_after_loading(loaded, extracted, stale):
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE raw_disclosures (collected_at TEXT)')
    conn.execute('CREATE TABLE events (extracted_at TEXT)')
    conn.execute('INSERT INTO raw_disclosures VALUES (?)', (loaded,))
    conn.execute('INSERT INTO events VALUES (?)', (extracted,))
    with pytest.raises(RuntimeError, match='사건 추출') if stale else nullcontext():
        report.check_events(conn)


def test_stale_events_stop_before_saving_but_not_when_already_generated(batch, monkeypatch):
    def stale(conn):
        raise RuntimeError('사건 추출')

    monkeypatch.setattr(report, 'check_events', stale)
    with pytest.raises(RuntimeError, match='사건 추출'):
        report.run(data_only=True)
    batch.existing.extend((sector,) for sector in TARGETS)
    report.run(data_only=True)
    assert batch.saved == []


def test_past_report_keeps_its_date_and_omits_web(batch):
    earlier = date(2026, 12, 29)
    llm = FakeClient(*(reply() for _ in range(len(TARGETS))))
    report.run(base_date=BASE, report_date=earlier, client=llm)
    assert batch.args == [BASE] and batch.queries[0][1] == (BASE, earlier, 'generated')
    assert {row[0] for row in batch.saved} == {earlier}
    assert all(not row[3] for row in batch.saved)
    assert all(row[2]['status'] == 'generated' for row in batch.saved)


def test_findings_are_saved_once_before_reports(batch):
    report.run(data_only=True)
    assert batch.findings == [(FILING, 0)]
    batch.existing.extend((sector,) for sector in TARGETS)
    report.run(data_only=True)  # 만들 리포트가 없으면 판단도 그대로
    assert len(batch.findings) == 1


def test_findings_failure_keeps_reports_and_is_reported(batch, monkeypatch):
    def fail(*_):
        raise RuntimeError('relation does not exist')

    monkeypatch.setattr(report.sector_rules, 'save_findings', fail)
    with pytest.raises(RuntimeError, match='판단 저장'):
        report.run(data_only=True)
    assert len(batch.saved) == len(TARGETS) and batch.rolled_back == [1]


def test_calendar_failure_keeps_reports_and_is_reported(batch, monkeypatch):
    monkeypatch.setattr(report.financial_calendar, 'upcoming', lambda *args: 1 / 0)
    with pytest.raises(RuntimeError, match='일정'):
        report.run(data_only=True)
    assert len(batch.saved) == len(TARGETS) and batch.rolled_back == [1]


def test_comparison_failure_keeps_reports_and_is_reported(batch, monkeypatch):
    monkeypatch.setattr(report.report_changes, 'load', lambda *args: 1 / 0)
    with pytest.raises(RuntimeError, match='직전 비교'):
        report.run(data_only=True)
    assert len(batch.saved) == len(TARGETS) and batch.rolled_back == [1]


@pytest.mark.parametrize('kwargs', [
    {'base_date': BASE},
    {'report_date': BASE},
    {'base_date': BASE, 'report_date': BASE},
    {'base_date': BASE, 'report_date': date(2026, 12, 31)},
])
def test_conflicting_dates_stop_before_db(batch, kwargs):
    with pytest.raises(ValueError):
        report.run(data_only=True, **kwargs)
    assert batch.args == [] and batch.saved == []


def test_issue_failure_and_write_fallback_keep_remaining_reports(batch):
    web = Client(RuntimeError('timeout'), RuntimeError('timeout'), *([] for _ in SECTORS))
    llm = FakeClient(reply(headline='회사가 99999곳'), reply(headline='회사가 99999곳'),
                     *(reply() for _ in SECTORS))
    llm.responses = web
    with pytest.raises(RuntimeError, match='시장'):
        report.run(client=llm)
    assert web.calls == len(TARGETS) + 1 and len(llm.calls) == len(TARGETS) + 1
    assert len(batch.saved) == len(TARGETS) and batch.rolled_back == []
    assert batch.saved[0][2]['status'] == 'data_only' and batch.saved[0][3] == []
    assert [row[2]['status'] for row in batch.saved[1:]] == ['generated'] * len(SECTORS)
