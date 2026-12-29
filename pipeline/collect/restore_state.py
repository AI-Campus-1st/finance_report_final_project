'''DB에 있는 자료를 기준으로 수집 이어받기 기록을 만듦 (새 서버에서 첫 수집 전에 한 번 실행)

- 수집 스크립트는 DB가 아니라 `data/raw/`의 파일로 이어받을 위치를 정함
  - DB만 옮긴 서버에서 바로 실행하면 공시는 2021년, 재무제표는 2015년부터 다시 받아 DART 하루 한도를 넘김
- 만드는 기록 (이미 있는 기록과 파일은 바꾸지 않음)
  - 공시 목록: DB의 마지막 접수월보다 앞선 달을 `list_done.jsonl`에 완료로 기록. 마지막 달은 다시 조회
  - 금감원 보도자료: DB의 마지막 달보다 앞선 달을 `months_done.jsonl`에 완료로 기록
  - 시세: 최근 PRICE_DAYS 거래일의 `krx/daily/<날짜>.csv`. 업종 트렌드(최대 120거래일) 계산에 사용
    - DB에 없는 종목명과 전일 대비 값은 빈칸
  - 지수: 마지막 거래일 1행 (`fsc/index/*_ohlcv.csv`). 다음 날부터 이어서 수집
  - 재무제표·감사의견: DB에 있는 보고서와 지난 연도의 보고서를 상태 `in_db`로 기록
    - 다시 확인하는 보고서(직전 사업보고서, 올해 분기·반기) 중 DB에 없는 것은 기록하지 않아 수집 대상으로 남음
- 고유번호(`corp_codes.csv`)가 없으면 DB의 `raw_corp_codes`로 만듦
- 금리, 기업기본정보, 애널리스트 의견, 보도자료 크롤링은 매번 필요한 기간을 스스로 정하므로 제외
- 실행: 저장소 루트에서 `.venv/Scripts/python pipeline/collect/restore_state.py`
'''
import csv
import json
from datetime import datetime

import dart_disclosures_collect as disclosures
import dart_full_collect as financials
import fsc_index
import fss_press
import krx_daily_prices as prices
from load_raw import connect, log

PRICE_DAYS = 130  # 업종 트렌드 6개월(120거래일)보다 길게


def append_new(path, records, known):
    '''known에 없는 기록만 파일 끝에 추가하고 추가한 수를 반환'''
    new = [r for r in records if tuple(r.values()) not in known]
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a', encoding='utf-8') as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + '\n' for r in new)
    return len(new)


def list_done_records(last):
    '''마지막 접수일 last의 앞 달까지 끝난 (시장, 유형, 월) 기록'''
    month = last.strftime('%Y%m01')
    return [{'cls': cls, 'ty': ty, 'bgn': bgn} for cls, ty, bgn, _ in disclosures.list_tasks(set(), last, last)
            if bgn < month]


def report_records(targets, reports, in_db, known_corps, recheck):
    '''완료로 볼 (회사, 사업연도, 보고서) 기록

    - in_db에 있으면 완료
    - DB에 없으면 이미 확인해 본 회사(known_corps)의 recheck가 아닌 보고서만 완료 ("데이터 없음"으로 확인된 것)
    '''
    for corp_code, stock_code, _ in targets:
        for year, code in reports:
            if (corp_code, year, code) in in_db or (corp_code in known_corps and (year, code) not in recheck):
                yield {'corp_code': corp_code, 'stock_code': stock_code, 'bsns_year': year, 'reprt_code': code,
                       'status': 'in_db', 'list': []}


def restore_corp_codes(conn):
    if disclosures.CORP_PATH.exists():
        return
    disclosures.CORP_PATH.parent.mkdir(parents=True, exist_ok=True)
    rows = conn.execute("SELECT corp_code, corp_name, coalesce(stock_code, ''), to_char(modify_date, 'YYYYMMDD') "
                        'FROM raw_corp_codes ORDER BY corp_code').fetchall()
    with open(disclosures.CORP_PATH, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['corp_code', 'corp_name', 'stock_code', 'modify_date'])
        writer.writerows(rows)
    log(f'고유번호 {len(rows):,}개 회사')


def restore_disclosures(conn):
    last = conn.execute('SELECT max(rcept_dt) FROM raw_disclosures').fetchone()[0]
    if last is None:
        return
    known = {tuple(r.values()) for r in disclosures.read_jsonl(disclosures.LIST_DONE_PATH)}
    log(f'공시 목록 완료 기록 {append_new(disclosures.LIST_DONE_PATH, list_done_records(last), known):,}건 추가 (마지막 접수일 {last})')


def restore_fss(conn, today):
    last = conn.execute("SELECT max(published_at) FROM raw_press_releases WHERE source = 'fss'").fetchone()[0]
    if last is None:
        return
    done = {r['month'] for r in fss_press.read_jsonl(fss_press.DONE_PATH)}
    months = [f'{m:%Y-%m}' for m in fss_press.month_starts(today) if f'{m:%Y-%m}' < f'{last:%Y-%m}']
    records = [{'month': m, 'count': None} for m in months if m not in done]
    log(f'금감원 보도자료 완료 기록 {append_new(fss_press.DONE_PATH, records, set())}개월 추가')


def restore_prices(conn):
    days = [r[0] for r in conn.execute(
        "SELECT DISTINCT trade_date FROM raw_prices WHERE source = 'krx' AND trade_date > "
        "(SELECT max(trade_date) FROM raw_prices WHERE source = 'krx') - %s ORDER BY 1 DESC LIMIT %s",
        (PRICE_DAYS * 2, PRICE_DAYS))]
    prices.OUT_DIR.mkdir(parents=True, exist_ok=True)
    added = 0
    for day in days:
        path = prices.OUT_DIR / f'{day:%Y%m%d}.csv'
        if path.exists():
            continue
        rows = conn.execute(
            "SELECT stock_code, market, close, open, high, low, volume, trading_value, market_cap, listed_shares "
            "FROM raw_prices WHERE source = 'krx' AND trade_date = %s ORDER BY stock_code", (day,)).fetchall()
        with open(path, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.DictWriter(f, prices.COLUMNS, restval='')
            writer.writeheader()
            for code, market, close, open_, high, low, volume, value, cap, shares in rows:
                writer.writerow({'BAS_DD': f'{day:%Y%m%d}', 'ISU_CD': code, 'MKT_NM': market, 'TDD_CLSPRC': close,
                                 'TDD_OPNPRC': open_, 'TDD_HGPRC': high, 'TDD_LWPRC': low, 'ACC_TRDVOL': volume,
                                 'ACC_TRDVAL': value, 'MKTCAP': cap, 'LIST_SHRS': shares})
        added += 1
    log(f'시세 파일 {added}일 추가')


def restore_index(conn):
    for name, code in (('kospi', 'KS11'), ('kosdaq', 'KQ11')):
        path = fsc_index.OUT_DIR / f'{name}_ohlcv.csv'
        row = conn.execute("SELECT obs_date, value FROM raw_indicators WHERE indicator_code = %s AND source = 'fsc' "
                           'ORDER BY obs_date DESC LIMIT 1', (code,)).fetchone()
        if path.exists() or row is None:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'w', encoding=fsc_index.ENCODING, newline='') as f:
            writer = csv.DictWriter(f, fsc_index.COLUMNS, restval='')
            writer.writeheader()
            writer.writerow({'trade_date': row[0].isoformat(), 'close': row[1]})
        log(f'지수 {name} 마지막 거래일 {row[0]}')


def restore_financials(conn, now):
    years, quarters = financials.target_years(now), financials.target_quarters(now)
    reports = [(year, financials.REPRT_CODE) for year in years] + quarters
    recheck = {(years[-1], financials.REPRT_CODE)} | set(quarters)
    targets = financials.load_targets()
    known_corps = {r[0] for r in conn.execute('SELECT corp_code FROM raw_corp_codes WHERE stock_code IS NOT NULL')}
    for label, path, table in (('감사의견', financials.AUDIT_PATH, 'raw_audit_opinions'),
                               ('재무제표', financials.FS_PATH, 'raw_financials')):
        in_db = {tuple(r) for r in conn.execute(f'SELECT DISTINCT corp_code, bsns_year, reprt_code FROM {table}')}
        wanted = [r for r in reports if r[1] == financials.REPRT_CODE] if table == 'raw_audit_opinions' else reports
        done = financials.load_done(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        added = 0
        for record in report_records(targets, wanted, in_db, known_corps, recheck):
            if (record['corp_code'], record['bsns_year'], record['reprt_code']) not in done:
                financials.append(path, record)
                added += 1
        log(f'{label} 완료 기록 {added:,}건 추가')


def run():
    now = datetime.now(financials.KST)
    with connect() as conn:
        restore_corp_codes(conn)
        restore_disclosures(conn)
        restore_fss(conn, now.date())
        restore_prices(conn)
        restore_index(conn)
        restore_financials(conn, now)


if __name__ == '__main__':
    run()
