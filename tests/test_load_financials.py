'''재무제표 적재: 분기·반기보고서의 누적·전년 동기 금액'''
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline' / 'collect'))
import load_raw  # noqa: E402


def test_load_financials_period_amounts(tmp_path, monkeypatch):
    '''분기 손익은 3개월·누적 값을 각각의 열에, 값이 없는 사업보고서는 NULL로 적재'''
    item = {'sj_div': 'IS', 'account_nm': '매출액', 'rcept_no': '20260814003699'}
    records = [
        {'corp_code': 'A', 'bsns_year': 2026, 'fs_div': 'CFS', 'status': '000', 'list': [
            {**item, 'reprt_code': '11012', 'thstrm_amount': '171', 'thstrm_add_amount': '305',
             'frmtrm_q_amount': '74', 'frmtrm_add_amount': '153'}]},
        {'corp_code': 'A', 'bsns_year': 2025, 'fs_div': 'CFS', 'status': '000', 'list': [
            {**item, 'reprt_code': '11011', 'thstrm_amount': '333', 'thstrm_add_amount': '', 'frmtrm_amount': '300'}]},
        {'corp_code': 'B', 'bsns_year': 2026, 'fs_div': 'OFS', 'status': '013', 'list': []},
    ]
    (tmp_path / 'full').mkdir()
    (tmp_path / 'full' / 'financials.jsonl').write_text('\n'.join(map(json.dumps, records)), encoding='utf-8')
    monkeypatch.setattr(load_raw, 'DART_DIR', tmp_path)
    loaded = []
    monkeypatch.setattr(load_raw, 'load_batches',
                        lambda conn, table, columns, key, rows, **_: loaded.extend(dict(zip(columns, r, strict=True)) for r in rows))
    load_raw.load_financials(None)
    names = ('reprt_code', 'thstrm_amount', 'frmtrm_amount', 'thstrm_add_amount', 'frmtrm_q_amount', 'frmtrm_add_amount')
    assert [tuple(row[n] for n in names) for row in loaded] == [
        ('11012', Decimal(171), None, Decimal(305), Decimal(74), Decimal(153)),
        ('11011', Decimal(333), Decimal(300), None, None, None)]
