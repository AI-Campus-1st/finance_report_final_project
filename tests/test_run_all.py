'''run_all.py 단계 실행 테스트 (실제 수집 없이 가짜 단계로 확인)'''
import importlib.util
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / 'pipeline' / 'run_all.py'
spec = importlib.util.spec_from_file_location('run_all', MODULE_PATH)
run_all = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_all)


def test_failed_step_does_not_stop_next_steps():
    called = []

    def ok():
        called.append('ok')

    def broken():
        raise RuntimeError('API 오류')

    def exits():
        raise SystemExit('.env에 키가 없음')

    failed = run_all.run_steps([('first', ok), ('broken', broken), ('exits', exits), ('last', ok)])
    assert failed == ['broken', 'exits']
    assert called == ['ok', 'ok']


def test_api_key_is_hidden_in_log_and_record(tmp_path):
    def broken():
        raise RuntimeError('500 Server Error for url: https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key=SECRET1&page_no=1')

    recorded = []
    recorder = SimpleNamespace(start=lambda name: 1, finish=lambda run_id, error=None: recorded.append(error))
    log_path = tmp_path / 'run_all.log'
    run_all.setup_logging(log_path)
    try:
        run_all.run_steps([('broken', broken)], recorder)
    finally:
        for handler in run_all.logger.handlers:
            handler.close()
        run_all.logger.handlers.clear()
    for text in (log_path.read_text(encoding='utf-8'), recorded[0]):
        assert 'SECRET1' not in text and 'crtfc_key=***&page_no=1' in text


@pytest.mark.parametrize('text, hidden', [
    ('/api/list.json?crtfc_key=SECRET1 (Caused by NewConnectionError)', '/api/list.json?crtfc_key=*** (Caused by NewConnectionError)'),
    ("HTTPError('... for url: https://apis.data.go.kr/a?serviceKey=SE%2BC%2FRET%3D%3D')", "HTTPError('... for url: https://apis.data.go.kr/a?serviceKey=***')"),
    ('bodoInfo.jsp?apiType=json&authKey=SECRET1&startDate=2027-01-01', 'bodoInfo.jsp?apiType=json&authKey=***&startDate=2027-01-01'),
    ('https://ecos.bok.or.kr/api/StatisticSearch/SECRET1/json/kr/1/100', 'https://ecos.bok.or.kr/api/StatisticSearch/***/json/kr/1/100'),
    ('공시 12건 저장', '공시 12건 저장'),
])
def test_hide_keys(text, hidden):
    assert run_all.hide_keys(text) == hidden


def test_keyboard_interrupt_stops_run():
    def stop():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_all.run_steps([('stop', stop)])


ROOT = Path(__file__).resolve().parents[1]


def allowed_schedules(text):
    '''schedule CHECK 허용 목록 (schedule IN (...) 안의 값)'''
    found = re.search(r"schedule IN \(([^)]*)\)", text)
    assert found, '제약을 찾지 못함'
    return set(re.findall(r"'([a-z_]+)'", found.group(1)))


@pytest.mark.parametrize('path', ['migrations/versions/0001_initial_schema.sql', 'backend/app/models.py'])
def test_every_schedule_allowed_by_pipeline_runs_check(path):
    # 주기를 추가하면 pipeline_runs.schedule 제약도 함께 바꿔야 실행 기록이 남음 
    text = (ROOT / path).read_text(encoding='utf-8')
    if path.endswith('.sql'):
        text = text[text.index('CREATE TABLE pipeline_runs'):]
    assert set(run_all.STEPS) <= allowed_schedules(text)


def test_every_schedule_has_unique_step_names():
    for schedule, steps in run_all.STEPS.items():
        names = [name for name, _ in steps]
        assert len(names) == len(set(names)), schedule
        assert all(callable(step) for _, step in steps)


def test_daily_prepares_chatbot_sources_before_embedding():
    order = [name for name, _ in run_all.STEPS['daily']]
    assert order.index('load_disclosures') < order.index('label_disclosures') < order.index('embed_documents')
    assert order.index('collect_press_krx') < order.index('embed_documents')


def test_corrected_reports_are_refreshed_after_disclosures_are_loaded():
    order = [name for name, _ in run_all.STEPS['daily']]
    assert order.index('load_disclosures') < order.index('refresh_corrected_reports')


def test_only_rejects_step_from_other_schedule():
    with pytest.raises(SystemExit):
        run_all.main(['--schedule', 'daily', '--only', 'collect_kind'])


def test_schedule_lock_blocks_second_run(tmp_path):
    with run_all.schedule_lock('daily', tmp_path) as first:
        assert first
        with run_all.schedule_lock('daily', tmp_path) as second:
            assert not second
        with run_all.schedule_lock('weekly', tmp_path) as other:
            assert other  # 다른 schedule은 따로 잠금
    with run_all.schedule_lock('daily', tmp_path) as again:
        assert again  # 앞 실행이 끝나면 다시 잠글 수 있음


class FakeRecorder:
    def __init__(self):
        self.records = []

    def start(self, step):
        self.records.append([step, None])
        return len(self.records) - 1

    def finish(self, run_id, error=None):
        self.records[run_id][1] = error or 'success'


def test_run_steps_records_each_step():
    def broken():
        raise RuntimeError('API 오류')

    recorder = FakeRecorder()
    run_all.run_steps([('ok', lambda: None), ('broken', broken)], recorder)
    assert recorder.records == [['ok', 'success'], ['broken', "RuntimeError('API 오류')"]]
