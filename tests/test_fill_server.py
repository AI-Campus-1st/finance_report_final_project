'''EC2 자료 채우기: 다시 필요한 단계 선택'''
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))

import fill_server  # noqa: E402
import run_all  # noqa: E402

UTC = timezone.utc
CRON = '0 5 * * * x { --schedule daily >> log; --schedule news >> log; }\n0 18 * * 6 x --schedule weekly\n'
SINCE = datetime(2026, 12, 29, 5, tzinfo=UTC)
DAILY = [name for name, _ in run_all.STEPS['daily']]


def names(steps):
    return [name for name, _ in steps]


def latest(**changes):
    return {name: ('success', SINCE + timedelta(minutes=1)) for name in DAILY} | changes


def test_last_scheduled_before_and_after_cron_time():
    assert fill_server.last_scheduled(CRON, datetime(2026, 12, 29, 6, tzinfo=UTC)) == SINCE
    assert fill_server.last_scheduled(CRON, datetime(2026, 12, 30, 4, 59, tzinfo=UTC)) == SINCE
    now = datetime(2026, 12, 29, 6, tzinfo=UTC)
    assert fill_server.last_scheduled('', now) == now - timedelta(days=1)


def test_nothing_to_run_when_all_succeeded():
    missed = fill_server.missed_steps(latest(), SINCE)
    assert missed == [] and fill_server.steps_to_run(missed) == []


def test_failed_running_old_and_missing_steps_are_missed():
    runs = latest(load_index=('failed', SINCE + timedelta(minutes=1)), collect_rates=('running', SINCE + timedelta(minutes=1)),
                  collect_analyst=('success', SINCE - timedelta(minutes=1)))
    del runs['embed_documents']
    assert fill_server.missed_steps(runs, SINCE) == ['load_index', 'collect_rates', 'collect_analyst', 'embed_documents']


def test_runs_whole_group_in_daily_order_without_llm():
    assert names(fill_server.steps_to_run(['load_press', 'load_prices', 'embed_documents'])) == [
        'collect_prices', 'load_prices', 'sector_trend', 'collect_press_fss', 'load_press', 'calculate_event_returns']


@pytest.mark.parametrize('missed, expected', [
    ('collect_prices', True), ('collect_disclosures', True), ('calculate_event_returns', True), ('collect_rates', False),
])
def test_recalculates_event_returns_when_its_inputs_are_collected_again(missed, expected):
    assert ('calculate_event_returns' in names(fill_server.steps_to_run([missed]))) is expected


def test_groups_cover_every_daily_step_except_llm():
    grouped = [step for group in fill_server.GROUPS for step in group]
    assert len(grouped) == len(set(grouped))
    assert set(grouped) | fill_server.LLM_STEPS == set(DAILY)
    assert names(fill_server.steps_to_run([], include_all=True)) == [n for n in DAILY if n not in fill_server.LLM_STEPS]


def test_full_does_not_run_without_input(monkeypatch):
    def no_input(_):
        raise EOFError
    monkeypatch.setattr('builtins.input', no_input)
    assert fill_server.confirmed() is False
    monkeypatch.setattr('builtins.input', lambda _: ' Y ')
    assert fill_server.confirmed() is True
