'''restore_state.py: DB 기준 이어받기 기록 테스트 (DB·API 없이 확인)'''
import json
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline' / 'collect'))

import dart_disclosures_collect as disclosures  # noqa: E402
import dart_full_collect as financials  # noqa: E402
import restore_state  # noqa: E402


def test_disclosure_months_before_last_are_done():
    last = date(2026, 12, 29)
    records = restore_state.list_done_records(last)
    done = {tuple(r.values()) for r in records}
    left = disclosures.list_tasks(done, last, last)
    assert {bgn for _, _, bgn, _ in left} == {'20261201'}  # 마지막 달만 다시 조회


def test_append_new_skips_known(tmp_path):
    path = tmp_path / 'sub' / 'list_done.jsonl'
    records = [{'cls': 'Y', 'ty': 'A', 'bgn': '20261101'}, {'cls': 'K', 'ty': 'A', 'bgn': '20261101'}]
    assert restore_state.append_new(path, records, {('Y', 'A', '20261101')}) == 1
    assert json.loads(path.read_text(encoding='utf-8'))['cls'] == 'K'


def test_report_records_keep_unconfirmed_reports_as_targets(tmp_path):
    targets = [('1', '000001', 'DB에 있는 회사'), ('2', '000002', '새로 상장한 회사')]
    latest = (2025, '11011')
    reports = [(2024, '11011'), latest]
    records = list(restore_state.report_records(targets, reports, {('1', *latest)}, {'1'}, {latest}))
    path = tmp_path / 'financials.jsonl'
    path.write_text('\n'.join(json.dumps(r) for r in records), encoding='utf-8')
    # 회사 1: 직전 연도는 DB에 있고 2024년은 "없음"으로 확인됨. 회사 2: 확인한 적이 없어 모두 수집 대상
    assert financials.load_done(path, {latest}) == {('1', 2024, '11011'), ('1', *latest)}


def test_missing_latest_report_is_collected_again():
    latest = (2025, '11011')
    assert not list(restore_state.report_records([('1', '000001', '')], [latest], set(), {'1'}, {latest}))


class FakeConn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, *_):
        return self

    def fetchall(self):
        return self.rows


def test_corp_codes_file_can_be_loaded_again(tmp_path, monkeypatch):
    path = tmp_path / 'corp_codes.csv'
    monkeypatch.setattr(disclosures, 'CORP_PATH', path)
    monkeypatch.setattr(financials, 'CORP_PATH', path)
    restore_state.restore_corp_codes(FakeConn([('00000001', '가', '000001', '20260102'), ('00000002', '나', '', '20260103')]))
    assert financials.load_targets() == [('00000001', '000001', '가')]
    header, first = path.read_text(encoding='utf-8-sig').splitlines()[:2]
    assert datetime.strptime(dict(zip(header.split(','), first.split(',')))['modify_date'], '%Y%m%d')
