'''금융 캘린더의 일정 수집, 저장과 일정 전 움직임 계산 (DAT-08, GEN-07)

- 시장 일정: `shared/financial_calendar.csv` (기준금리, 소비자물가지수, 휴장일). 기관이 공개한 날짜를 사람이 옮긴 파일이며 줄마다 출처 주소가 있음
  - 날짜는 한국 시간. 미국 기준금리는 현지 발표 다음 날 새벽이라 하루 뒤로 적음. 미국 휴장일만 현지 날짜
  - 매년 12월에 다음 해 날짜 추가. 남은 휴장일이 30일 안에 끝나면 저장한 뒤 예외로 알림
- 만기일: 매월 둘째 목요일. 휴장일이면 직전 거래일. 3·6·9·12월은 선물과 옵션이 함께 만기
- 실적발표, 배당락: 최근 60일 공시 중 날짜를 알려 주는 종류의 원문을 DART에서 받아 날짜만 추출
  - 읽은 결과는 `data/raw/dart/calendar.jsonl`에 남겨 같은 공시를 다시 요청하지 않음 (git 미포함)
  - `raw_disclosures.body`에는 넣지 않음. 넣으면 챗봇 검색 자료로 임베딩됨
  - 기업설명회는 개최 목적이 실적 발표이고 정기보고서 제출 기한 안에 열리는 것만 실적발표로 봄
  - 배당락일: 결제에 2거래일이 걸리므로 배당기준일(휴장일이면 직전 거래일)의 1거래일 전
- 일정 전 움직임: 일정 10거래일 전 종가부터 시세 기준일까지의 변화. 값만 계산하고 원인이나 이후 흐름은 판단하지 않음
- 실행: 저장소 루트에서 `.venv/Scripts/python pipeline/process/financial_calendar.py`
'''
import csv
import io
import re
import sys
import zipfile
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'pipeline' / 'collect'), str(ROOT / 'pipeline' / 'process')]

import dart_disclosures_collect as dart  # noqa: E402
from disclosure_body import extract_zip  # noqa: E402
from load_raw import connect, log, read_jsonl  # noqa: E402
from sector_rules import daily_returns, number, period_return, reference_period_moves, weighted  # noqa: E402

OFFICIAL_PATH = ROOT / 'shared' / 'financial_calendar.csv'
CACHE_PATH = ROOT / 'data' / 'raw' / 'dart' / 'calendar.jsonl'
FILING_DAYS = 60
RUN_UP_DAYS = 10
MAX_COMPANIES = 5  # 리포트에 넣는 회사 일정 수
INDICES = {'KS11': 'KOSPI', 'KQ11': 'KOSDAQ'}
RATE = ('KTB3Y', '국고채 3년 금리')
RATE_KINDS = ('rate_kr', 'rate_us', 'rate_jp', 'cpi_kr', 'cpi_us')  # 금리 변화도 함께 보는 일정
COMPANY_TITLES = {'earnings': '실적발표', 'ex_dividend': '배당락'}

# 분기·반기보고서 제출 기한 (월, 일). 이 날이 지나면 실적이 이미 공개된 뒤
REPORT_DEADLINES = {4: (5, 15), 5: (5, 15), 7: (8, 14), 8: (8, 14), 10: (11, 14), 11: (11, 14)}

TITLE_SQL = r'결산실적공시예고|기업설명회\(IR\)개최|배당결정|배당을위한주주명부폐쇄'
DAY = r'(\d{4}-\d{2}-\d{2})'
EARNINGS_DAY = re.compile(rf'결산실적 공시예정일 \| {DAY}')
RECORD_DAY = re.compile(rf'^(?:\d+\. 배당기준일|기준일) \| {DAY}', re.M)
IR_DAY = re.compile(rf'(?:일시 및 장소 \| 일시 \| |^){DAY} \|', re.M)
IR_PURPOSE = re.compile(r'(?:개최|실시)목적 \| (.+)')
EARNINGS_PURPOSE = re.compile(r'실적\s*발표')
CORRECTED_DAY = re.compile(r'정정관련 공시서류제출일 \| (\d{4})\D+(\d{1,2})\D+(\d{1,2})')


def parse_filing(title, body):
    '''공시 1건 → (일정 종류, 날짜 'YYYY-MM-DD'). 날짜를 알 수 없으면 None

    정정 공시는 정정 전후 표 뒤에 고친 서식 전체가 있으므로 마지막 값 사용
    '''
    if '기업설명회' in title:
        purpose = IR_PURPOSE.findall(body)
        if not purpose or not EARNINGS_PURPOSE.search(purpose[-1]):
            return None
        kind, days = 'earnings', IR_DAY.findall(body)
    elif '실적공시예고' in title:
        kind, days = 'earnings', EARNINGS_DAY.findall(body)
    else:
        kind, days = 'record', RECORD_DAY.findall(body)
    return (kind, days[-1]) if days else None


def base_title(title):
    return re.sub(r'\s|^\[[^\]]*\]', '', title)


def read_filings(conn, today):
    '''최근 공시 중 아직 읽지 않은 원문을 받아 결과를 파일에 추가 → (읽은 전체 목록, 대상을 모두 요청했는지)

    원문이 없거나 열 수 없으면 기록하지 않아 다음 실행에 다시 요청
    '''
    dart.OUT_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.touch()
    known = {r['rcept_no'] for r in read_jsonl(CACHE_PATH)}
    targets = [r for r in conn.execute(
        '''SELECT rcept_no, stock_code, corp_name, report_nm FROM raw_disclosures
           WHERE rcept_dt >= %s AND stock_code IS NOT NULL AND report_nm ~ %s AND report_nm !~ '자회사|개최결과'
           ORDER BY rcept_no''', (today - timedelta(days=FILING_DAYS), TITLE_SQL)) if r[0] not in known]

    def read(counter, key, target, state):
        rcept_no, code, name, title = target
        status, content = dart.request(counter, key, 'document.xml', {'rcept_no': rcept_no}, raw=True)
        try:
            body = extract_zip(io.BytesIO(content)) if status == '000' else ''
        except zipfile.BadZipFile:
            body = ''
        if not body:
            log(f'원문 없음: {rcept_no}')
            return
        parsed, corrected = parse_filing(title, body), CORRECTED_DAY.search(body)
        dart.append(CACHE_PATH, {
            'rcept_no': rcept_no, 'stock_code': code, 'name': name, 'title': base_title(title),
            'kind': parsed and parsed[0], 'date': parsed and parsed[1],
            'corrects': '{}{:0>2}{:0>2}'.format(*corrected.groups()) if corrected else None})

    state = {}
    try:
        dart.run_stage('일정 공시', targets, read, dart.Counter(), state, wait_on_limit=False)
    except SystemExit as error:  # 사용할 수 있는 키가 없음. 이미 읽은 공시와 공식 일정은 그대로 저장
        log(f'{error}')
    return list(read_jsonl(CACHE_PATH)), state['done'] == len(targets)


def trading_days(past, closed, until):
    '''지난 거래일 뒤에 휴장일이 아닌 평일을 이어 붙인 거래일 목록'''
    days, day = list(past), past[-1] + timedelta(days=1)
    while day <= until:
        if day.weekday() < 5 and day not in closed:
            days.append(day)
        day += timedelta(days=1)
    return days


def expiry_days(days):
    '''선물·옵션 만기일 [(날짜, 이름)]'''
    found = []
    for year, month in sorted({(d.year, d.month) for d in days}):
        first = date(year, month, 1)
        thursday = first + timedelta(days=(3 - first.weekday()) % 7 + 7)
        pos = bisect_right(days, thursday) - 1
        if pos >= 0 and days[pos].month == month:
            found.append((days[pos], '선물·옵션 동시 만기' if month % 3 == 0 else '옵션 만기'))
    return found


def before_deadline(day, days):
    '''정기보고서 제출 기한까지의 날짜인지 확인. 기한이 휴장일이면 다음 거래일. 1~3월은 사업보고서 기한이 3월 말이라 모두 해당'''
    if day.month <= 3:
        return True
    deadline = REPORT_DEADLINES.get(day.month)
    return deadline is not None and day <= days[bisect_left(days, date(day.year, *deadline))]


def company_events(filings, days):
    '''공시에서 읽은 날짜 → 종목 일정 {(종류, 종목코드, 날짜): (제목, 접수번호)}. 정정 공시는 정정한 공시의 날짜를 대신함'''
    active = {}
    for f in sorted(filings, key=lambda f: f['rcept_no']):
        if f['corrects']:
            for no in [no for no, old in active.items() if old['stock_code'] == f['stock_code'] and old['title'] == f['title']
                       and (no.startswith(f['corrects']) or old['corrects'] == f['corrects'])]:
                del active[no]
        active[f['rcept_no']] = f
    events = {}
    for no, f in active.items():
        if not f['kind']:
            continue
        kind, day = f['kind'], date.fromisoformat(f['date'])
        if not days[1] <= day <= days[-1]:
            continue
        if kind == 'record':
            kind, day = 'ex_dividend', days[bisect_right(days, day) - 2]
        elif '기업설명회' in f['title'] and not before_deadline(day, days):
            continue  # 이미 공개된 실적을 다시 설명하는 자리
        events.setdefault((kind, f['stock_code'], day), (f'{f["name"]} {COMPANY_TITLES[kind]}', no))
    return events


def build_events(official, filings, past):
    '''저장할 행 (날짜, 종류, 제목, 종목코드, 접수번호, 10거래일 전 날짜). past는 지난 거래일 오름차순'''
    closed = {day for day, kind, _ in official if kind == 'holiday_kr'}
    days = trading_days(past, closed, max(closed))
    events = [(day, kind, title, None, None) for day, kind, title in official]
    events += [(day, 'expiry', title, None, None) for day, title in expiry_days(days)]
    events += [(day, kind, title, code, no) for (kind, code, day), (title, no) in company_events(filings, days).items()]
    return [(*e, days[pos]) for e in sorted(events, key=lambda e: (e[0], e[1], e[3] or ''))
            if (pos := bisect_left(days, e[0]) - RUN_UP_DAYS) >= 0]


def load_official(path=OFFICIAL_PATH):
    with open(path, encoding='utf-8', newline='') as f:
        return [(date.fromisoformat(r['event_date']), r['kind'], r['title']) for r in csv.DictReader(f)]


def run():
    today, official = datetime.now(dart.KST).date(), load_official()
    with connect() as conn:
        past = [r[0] for r in conn.execute(
            "SELECT obs_date FROM raw_indicators WHERE indicator_code = 'KS11' AND obs_date >= %s ORDER BY obs_date",
            (today - timedelta(days=FILING_DAYS + 30),))]
        filings, complete = read_filings(conn, today)
        rows = build_events(official, filings, past)
        with conn.cursor() as cur:
            cur.execute('DELETE FROM calendar_events')
            cur.executemany('INSERT INTO calendar_events (event_date, kind, title, stock_code, rcept_no, run_up_from) '
                            'VALUES (%s, %s, %s, %s, %s, %s)', rows)
    log(f'일정 {len(rows)}건 저장')
    if not complete:
        raise RuntimeError('일부 공시의 원문을 요청하지 못함. 다음 실행에 다시 요청')
    if max(day for day, kind, _ in official if kind == 'holiday_kr') < today + timedelta(days=30):
        raise RuntimeError(f'{OFFICIAL_PATH.name}의 휴장일이 30일 안에 끝남. 다음 해 공식 일정 추가 필요')


def upcoming(conn, data, report_date):
    '''10거래일 안으로 다가온 일정과 일정 전 움직임. data는 `sector_rules.load()` 결과

    리포트 날짜보다 먼저 접수된 공시의 일정만 사용. 회사 일정은 시가총액이 큰 순서
    '''
    base_date = data['base_date']
    rows = conn.execute(
        '''SELECT event_date, kind, title, stock_code, rcept_no, run_up_from FROM calendar_events
           WHERE event_date >= %s AND run_up_from < %s AND (rcept_no IS NULL OR left(rcept_no, 8) < %s)
           ORDER BY event_date, kind, stock_code''', (report_date, base_date, f'{report_date:%Y%m%d}')).fetchall()
    if not rows:
        return []
    closes = {}
    for code, day, value in conn.execute(
            '''SELECT indicator_code, obs_date, value::float8 FROM raw_indicators
               WHERE indicator_code = ANY(%s) AND obs_date BETWEEN %s::date - 40 AND %s''',
            ([*INDICES, RATE[0]], base_date, base_date)):
        closes.setdefault(code, {})[day] = value
    stocks = data['sectors'].set_index('stock_code')
    prices = data['prices'][data['prices']['stock_code'].isin(stocks.index)]
    returns = reference_period_moves(daily_returns(prices)[1], prices)
    caps = prices[prices['trade_date'] == base_date].set_index('stock_code')['market_cap'].dropna()
    periods = {since: period_return(returns, prices, int((returns.index > since).sum())) for since in {r[5] for r in rows}}

    def move(name, value, unit='%', digits=2):
        return {'name': name, 'change': number(value, digits), 'unit': unit}

    def index_move(code, since):
        start, end = closes.get(code, {}).get(since), closes.get(code, {}).get(base_date)
        return move(INDICES[code], (end / start - 1) * 100 if start and end else None)

    found = []
    for day, kind, title, code, rcept_no, since in rows:
        period = periods[since]
        event = {'date': f'{day}', 'kind': kind, 'title': title, 'stock_code': code, 'rcept_no': rcept_no, 'since': f'{since}'}
        if code:
            if code not in stocks.index:
                continue
            stock = stocks.loc[code]
            index = next(c for c, name in INDICES.items() if name == stock['market'])
            moves = [move(stock['stock_name'], period['change'].get(code)), index_move(index, since)]
            found.append({'event': {**event, 'moves': moves}, 'sector': stock['sector_name'], 'cap': caps.get(code, 0)})
            continue
        moves = [index_move(c, since) for c in INDICES]
        if kind in RATE_KINDS:
            start, end = closes.get(RATE[0], {}).get(since), closes.get(RATE[0], {}).get(base_date)
            moves.append(move(RATE[1], None if start is None or end is None else end - start, '%p', 3))
        sectors = {name: move(name, weighted(frame)) for name, frame in period.groupby(stocks['sector_name'])}
        found.append({'event': {**event, 'moves': moves}, 'sectors': sectors})
    return found


def report_events(found, sector=None):
    '''리포트 1건에 넣을 일정. 산업군 리포트는 시장 일정에 그 산업군의 움직임을 더하고 소속 회사의 일정만 사용'''
    companies = sorted((f for f in found if 'cap' in f and sector in (None, f['sector'])), key=lambda f: -f['cap'])[:MAX_COMPANIES]
    market = [{**f['event'], 'moves': [*([f['sectors'][sector]] if sector in f['sectors'] else []), *f['event']['moves']]}
              for f in found if 'sectors' in f]
    return sorted([*market, *(f['event'] for f in companies)], key=lambda e: e['date'])


if __name__ == '__main__':
    run()
