'''주식시세·금감원 보도자료·국고채 금리·투자자별 순매수·기업기본정보 수집과 적재 변환 테스트 (API·DB 호출 없음)'''
import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

COLLECT = Path(__file__).resolve().parents[1] / 'pipeline' / 'collect'


def load(name):
    spec = importlib.util.spec_from_file_location(name, COLLECT / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ecos = load('ecos_rates')
investors = load('ecos_investors')
lr = load('load_raw')


def test_press_row_prefers_pdf_text():
    item = {'contentId': '250103', 'subject': '제목 &middot; 안내', 'regDate': '2026-11-30 15:00:32',
            'publishOrg': '금융감독원', 'contentKor': '요약nn둘째 줄', 'originUrl': 'https://fss/view',
            'atchfileNm': 'a.pdf', 'atchfileUrl': 'https://fss/a'}
    row = lr.press_row(item, '본문\n담당자 홍길동 (02-1234-5678)')
    assert row[:5] == ('fss', '250103', '제목 · 안내', date(2026, 11, 30), '금융감독원')
    assert row[5] == '본문'
    assert lr.press_row(item)[5] == '요약\n둘째 줄'


def test_ecos_rows_skip_empty_and_map_codes():
    rows = list(ecos.to_rows('010200000', [
        {'TIME': '20261130', 'DATA_VALUE': '3.674', 'UNIT_NAME': '연%', 'ITEM_NAME1': '국고채(3년)'},
        {'TIME': '20261201', 'DATA_VALUE': '', 'UNIT_NAME': '연%', 'ITEM_NAME1': '국고채(3년)'},
    ]))
    assert rows == [{'indicator_code': 'KTB3Y', 'obs_date': '20261130', 'value': '3.674', 'unit': '%',
                     'item_code': '010200000', 'item_name': '국고채(3년)'}]


def ecos_row(time, value, unit):
    return {'TIME': time, 'DATA_VALUE': value, 'UNIT_NAME': unit, 'ITEM_NAME1': '외국인'}


def test_investor_rows_use_eok_and_month_end():
    daily = list(investors.to_rows('KOSPI_NET_FOREIGN', [ecos_row('20261230', '-2482', '억원'), ecos_row('20261231', '', '억원')]))
    assert [(r['obs_date'], Decimal(r['value']), r['unit'], r['frequency']) for r in daily] == [
        ('20261230', Decimal('-2482'), '억원', 'D')]
    # 월별 값은 그 달이 끝난 뒤의 기준일부터 조회되도록 마지막 날에 저장
    monthly = list(investors.to_rows('KOSPI_NET_FOREIGN_M', [ecos_row('202402', '-11685441', '백만원')]))
    assert [(r['obs_date'], Decimal(r['value']), r['unit'], r['frequency']) for r in monthly] == [
        ('20240229', Decimal('-116854.41'), '억원', 'M')]


def test_investor_rows_reject_unknown_unit():
    with pytest.raises(RuntimeError, match='단위'):
        list(investors.to_rows('KOSPI_NET_FOREIGN_M', [ecos_row('202611', '1', '천주')]))


@pytest.mark.parametrize('args, path', [
    ((), '817Y002/D/20211201/20261231/ITEM'), (('901Y055', 'M'), '901Y055/M/202112/202612/ITEM'),
])
def test_ecos_fetch_uses_date_format_of_cycle(monkeypatch, args, path):
    urls = []

    class Response:
        def json(self):
            return {'StatisticSearch': {'row': []}}

    monkeypatch.setattr(ecos.requests, 'get', lambda url, timeout: urls.append(url) or Response())
    ecos.fetch('ITEM', date(2021, 12, 1), date(2026, 12, 31), 'KEY', *args)
    assert urls[0].endswith(path)


@pytest.mark.parametrize('failures, calls', [(1, 2), (3, 3)])
def test_ecos_fetch_retries_error_response(monkeypatch, failures, calls):
    # 자료가 있는 항목에도 가끔 INFO-200(자료 없음)이 돌아옴
    replies = [{'RESULT': {'CODE': 'INFO-200'}}] * failures + [{'StatisticSearch': {'row': ['행']}}]
    done = []

    class Response:
        def json(self):
            done.append(1)
            return replies[len(done) - 1]

    monkeypatch.setattr(ecos.requests, 'get', lambda url, timeout: Response())
    monkeypatch.setattr(ecos.time, 'sleep', lambda seconds: None)
    if failures < 3:
        assert ecos.fetch('ITEM', date(2026, 12, 1), date(2026, 12, 31), 'KEY') == ['행']
    else:
        with pytest.raises(RuntimeError, match='INFO-200'):
            ecos.fetch('ITEM', date(2026, 12, 1), date(2026, 12, 31), 'KEY')
    assert len(done) == calls


def test_ecos_csv_keeps_frequency_and_defaults_to_daily(tmp_path):
    row = {'indicator_code': 'A', 'obs_date': '20261130', 'value': '-1.5', 'unit': '억원', 'frequency': 'M'}
    ecos.write_csv(tmp_path / 'm.csv', list(row), [row])
    rate = {k: v for k, v in row.items() if k != 'frequency'}
    ecos.write_csv(tmp_path / 'd.csv', list(rate), [rate])
    assert list(lr.ecos_indicator_rows(tmp_path / 'm.csv')) == [
        ('A', date(2026, 11, 30), Decimal('-1.5'), '억원', 'M', 'ecos')]
    assert next(lr.ecos_indicator_rows(tmp_path / 'd.csv'))[4] == 'D'


def test_investor_load_skips_missing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(lr, 'INVESTOR_PATH', tmp_path / 'none.csv')
    lr.load_investor_flow(None)  # DB에 접근하지 않고 끝남


def test_corp_info_rows_use_latest_history():
    items = [
        {'fssCorpUnqNo': '00126380', 'lastOpegDt': '20250318', 'corpRegMrktDcdNm': '유가', 'sicNm': '', 'enpStacMm': '12'},
        {'fssCorpUnqNo': '00126380', 'lastOpegDt': '20261201', 'corpRegMrktDcdNm': '유가', 'sicNm': '전자부품', 'enpStacMm': '12'},
        {'fssCorpUnqNo': '00000001', 'lastOpegDt': '20261201', 'corpRegMrktDcdNm': '기타', 'sicNm': '', 'enpStacMm': ''},
    ]
    rows = list(lr.corp_info_rows(items, {'00126380': '005930'}))
    assert rows == [
        ('00000001', None, None, None, None, None),
        ('00126380', '005930', 'KOSPI', None, '전자부품', 12),
    ]
