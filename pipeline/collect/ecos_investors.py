'''한국은행 ECOS 투자자별 순매수 수집 (시장 전체. 종목별·산업군별 값은 없음)

- 외국인 일별: 통계표 `802Y001`(주식시장 일별), KOSPI와 KOSDAQ
- 개인·기관·외국인 월별: 통계표 `901Y055`(투자자별 주식거래)의 거래대금. KOSPI 값만 제공
- 단위: 모두 억원. 월별은 백만원으로 받아 억원으로 바꿈. 음수는 순매도
- 월별 `obs_date`는 그 달의 마지막 날. 기준일 이하로 조회할 때 끝나지 않은 달의 값이 섞이지 않게 함
- 기간: 최근 5년. 매번 전체 기간을 다시 받아 파일을 덮어씀 (5회 호출)
- 결과: `data/raw/ecos/investor_net_buying.csv` (git 미포함). 열: indicator_code, obs_date, value, unit, frequency, item_code, item_name
- 실행: 저장소 루트에서 `.venv/Scripts/python pipeline/collect/ecos_investors.py`
'''
import calendar
import csv
import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ecos_rates  # noqa: E402

OUT_PATH = ecos_rates.OUT_PATH.with_name('investor_net_buying.csv')
FIELDS = ['indicator_code', 'obs_date', 'value', 'unit', 'frequency', 'item_code', 'item_name']

# indicator_code -> (통계표, 주기, 항목 코드). 항목의 VA는 거래대금
ITEMS = {
    'KOSPI_NET_FOREIGN': ('802Y001', 'D', '0030000'),
    'KOSDAQ_NET_FOREIGN': ('802Y001', 'D', '0113000'),
    'KOSPI_NET_INDIVIDUAL_M': ('901Y055', 'M', 'S22CB/VA'),
    'KOSPI_NET_INSTITUTION_M': ('901Y055', 'M', 'S22CA/VA'),
    'KOSPI_NET_FOREIGN_M': ('901Y055', 'M', 'S22CC/VA'),
}
TO_EOK = {'억원': Decimal(1), '백만원': Decimal('0.01')}


def to_rows(code, rows):
    '''ECOS 응답 행을 CSV 행으로. 값이 비어 있는 날은 제외하고, 모르는 단위는 잘못 저장하지 않도록 오류'''
    _, cycle, item = ITEMS[code]
    for r in rows:
        value = (r.get('DATA_VALUE') or '').strip()
        if not value:
            continue
        day = r['TIME']
        if cycle == 'M':
            day += str(calendar.monthrange(int(day[:4]), int(day[4:]))[1])
        unit = (r.get('UNIT_NAME') or '').strip()
        if unit not in TO_EOK:
            raise RuntimeError(f'{code}: 모르는 단위 {unit!r}')
        yield {
            'indicator_code': code, 'obs_date': day, 'value': f'{Decimal(value) * TO_EOK[unit]:f}', 'unit': '억원',
            'frequency': cycle, 'item_code': item, 'item_name': r.get('ITEM_NAME1'),
        }


def run(today=None):
    key = ecos_rates.ENV.get('ECOS_API_KEY')
    if not key:
        raise SystemExit('.env에 ECOS_API_KEY가 없음')
    today = today or date.today()
    start = date(today.year - ecos_rates.YEARS, today.month, 1)
    rows = []
    for code, (stat, cycle, item) in ITEMS.items():
        got = list(to_rows(code, ecos_rates.fetch(item, start, today, key, stat, cycle)))
        print(f'{code}: {len(got):,}행', flush=True)
        rows += got
        time.sleep(0.3)
    ecos_rates.write_csv(OUT_PATH, FIELDS, rows)
    print(f'완료: {start} ~ {today}, {len(rows):,}행', flush=True)


if __name__ == '__main__':
    run()
