'''공시에서 사건 5종을 뽑아 `events`에 저장 (온톨로지의 공시 -> 사건 관계)

- 사건: 유상증자(유무상증자 포함), 전환사채, 최대주주변경, 감자, 회사분할(분할합병 포함)
- 사건 종류는 보고서명으로 판정. 제출한 회사 자신의 결정·발생만 사건으로 셈
  - 제외: 자회사·종속회사의 결정, 최대주주 변경을 수반하는 계약(담보제공·양수도), 발행 결과·가액 확정 같은 후속 공시, 철회 공시
- 같은 사건의 정정 공시는 한 사건으로 묶음 (`rcept_no` 최초 공시, `latest_rcept_no` 마지막 정정)
  - 정정 공시 본문의 최초제출일(거래소 공시는 정정관련 공시서류제출일)과 제출일이 같은 사건에 연결
  - 늦은 시각에 제출한 공시는 접수일(`rcept_dt`)이 다음 영업일이라, 실제 제출일(접수번호 앞 8자리)과 접수일을 모두 비교
  - 같은 날 같은 종류의 공시가 여러 건이면 세부 값(회차, 주식 수 등)이 가장 많이 같은 사건을 선택
  - 최초 공시가 수집 범위에 없으면 가장 이른 정정 공시를 대표로 쓰고, 사건 날짜는 본문의 최초제출일 사용
- 정정 공시로 핵심 값(주식 수, 발행액 등)이 모두 지워지면 철회로 보고 `withdrawn_on`에 접수일 저장. 세부 값은 철회 전 값을 유지
  - 뒤에 본문 없는 정정 공시가 와도 철회일을 유지하고, 값이 다시 채워진 정정 공시가 오면 철회 해제
- 사건 날짜는 최초 공시의 접수일. 이사회 결의일·변경일은 세부 값에 저장
- 세부 값은 마지막 정정 공시 기준. 본문에 값이 없거나 '-'이면 항목을 넣지 않음
- 전체를 다시 계산해 접수번호 기준으로 갱신하고, 더 이상 나오지 않는 사건은 삭제하므로 재실행해도 중복되지 않음
- 실행: 저장소 루트에서 `.venv/Scripts/python pipeline/process/disclosure_events.py` (`--dry-run`은 저장 없이 건수만 출력)
'''
import argparse
import re
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'pipeline' / 'collect'))
sys.path.insert(0, str(ROOT / 'pipeline' / 'process'))

from disclosure_rule_labels import norm_title  # noqa: E402

RULE_VERSION = 'events-v2'  # v2: 철회 뒤 본문 없는 정정 공시가 와도 철회일 유지

SUBSIDIARY = re.compile(r'(종속|자)회사의주요경영사항')
EVENT_TITLES = [
    (re.compile(r'^(주요사항보고서\()?유(무)?상증자결정'), '유상증자'),
    (re.compile(r'^(주요사항보고서\()?전환사채권발행결정'), '전환사채'),
    (re.compile(r'^최대주주변경$'), '최대주주변경'),
    (re.compile(r'^(주요사항보고서\()?감자결정'), '감자'),
    (re.compile(r'^(주요사항보고서\()?회사분할(합병)?결정'), '회사분할'),
]

# 본문 양식의 첫 항목. 정정 공시는 앞에 정정 전·후 표가 있어 마지막으로 나온 위치부터 읽음
FORM_START = {
    '유상증자': r'^1\.\s*신주의\s*종류와\s*수(?=.{0,1500}?자금조달의\s*목적)',  # 유무상증자의 무상증자 양식 제외
    '전환사채': r'^1\.\s*사채의\s*종류',
    '최대주주변경': r'^1\.\s*변경\s*내용',
    '감자': r'^1\.\s*감자\s*주식의\s*종류와\s*수',
    '회사분할': r'^1\.\s*분할\s*(합병\s*)?방법',
}
REF_DATE = re.compile(r'(?:최초\s*제출일|공시서류\s*제출일)[^0-9\n]{0,10}(\d{4})\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})')
NUM = r'(-?[\d,]+(?:\.\d+)?)'
PURPOSES = {'시설자금': 'facility', '영업양수자금': 'business_acquisition', '운영자금': 'operating',
            '채무상환자금': 'debt_repayment', '타법인증권취득자금': 'securities_acquisition', '기타자금': 'other'}


def event_type(report_nm):
    '''보고서명 -> 사건 종류. 사건이 아니면 None'''
    title = norm_title(report_nm)
    if SUBSIDIARY.search(title):
        return None
    return next((name for pattern, name in EVENT_TITLES if pattern.search(title)), None)


def number(text):
    '''"1,234" -> 1234, "14.14" -> 14.14, 값이 없으면 None'''
    text = (text or '').replace(',', '').strip()
    if not re.fullmatch(r'-?\d+(\.\d+)?', text):
        return None
    return float(text) if '.' in text else int(text)


def to_iso(text):
    '''"2026년 12월 08일"·"2026-12-08" -> "2026-12-08". 날짜가 아니면 None'''
    found = re.search(r'(\d{4})\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})', text or '')
    try:
        return date(*map(int, found.groups())).isoformat() if found else None
    except ValueError:
        return None


def form_of(kind, body):
    '''본문에서 양식 부분만 남김. 양식을 찾지 못하면 빈 문자열'''
    starts = [m.start() for m in re.finditer(FORM_START[kind], body or '', flags=re.M | re.S)]
    return body[starts[-1]:] if starts else ''


def cell(form, label):
    '''`label`이 첫 칸이나 둘째 칸에 있는 줄에서 마지막 칸의 값'''
    found = re.search(rf'^(?:[^|\n]*\|)?[^|\n]*{label}[^|\n]*\|(.*)$', form, flags=re.M)
    value = found.group(1).split('|')[-1].strip() if found else ''
    return value if value not in ('', '-') else None


def share_sum(form, label):
    '''보통주와 기타주(우선주) 수의 합 (`label` 줄과 바로 다음 줄)'''
    found = re.search(rf'^[^|\n]*{label}[^|\n]*\|\s*보통주[^|\n]*\|\s*([^|\n]*)(?:\n(?:기타주|우선주)[^|\n]*\|\s*([^|\n]*))?',
                      form, flags=re.M)
    values = [v for v in map(number, found.groups()) if v] if found else []
    return sum(values) or None


def funding(form):
    '''자금조달 목적별 금액과 합계'''
    amounts = {}
    for name, amount in re.findall(rf'^(?:[^|\n]*자금조달의\s*목적\s*\|\s*)?([가-힣 ]+자금)\s*\(원\)\s*\|\s*{NUM}\s*$', form, flags=re.M):
        key = PURPOSES.get(name.replace(' ', ''))
        if key and key not in amounts:
            amounts[key] = number(amount)
    return {'purposes': amounts or None, 'amount': sum(amounts.values()) or None}


def rights_issue(form):
    new, before = share_sum(form, r'신주의\s*종류와\s*수'), share_sum(form, r'증자전\s*발행주식총수')
    return {
        'method': cell(form, r'증자방식'), 'new_shares': new, 'shares_before': before,
        'new_share_ratio': round(new / before * 100, 2) if new and before else None,
        **funding(form), 'payment_date': to_iso(cell(form, r'납입일')), 'decided_on': to_iso(cell(form, r'이사회결의일')),
    }


def convertible_bond(form):
    round_no = re.search(r'회차\s*\|\s*(\d+)', form)
    return {
        'round': int(round_no.group(1)) if round_no else None,
        'face_amount': number(cell(form, r'사채의\s*권면')), 'purposes': funding(form)['purposes'],
        'issue_method': cell(form, r'사채발행방법'), 'conversion_price': number(cell(form, r'전환가액\s*\(원/주\)')),
        'new_shares': number(cell(form, r'^주식수')), 'new_share_ratio': number(cell(form, r'주식총수\s*대비')),
        'maturity_date': to_iso(cell(form, r'사채만기일')), 'decided_on': to_iso(cell(form, r'이사회결의일')),
    }


def holder_change(form):
    holders = re.findall(r'최대주주등\s*\|\s*([^|\n]*)', form)[:2]
    ratios = re.findall(r'^소유비율\s*\(%\)\s*\|\s*([^|\n]*)', form, flags=re.M)[:2]
    holders += [''] * (2 - len(holders))
    ratios += [''] * (2 - len(ratios))
    return {
        'holder_before': holders[0].strip(' -') or None, 'ratio_before': number(ratios[0]),
        'holder_after': holders[1].strip(' -') or None, 'ratio_after': number(ratios[1]),
        'reason': cell(form, r'변경사유'), 'changed_on': to_iso(cell(form, r'변경일자')),
    }


def capital_reduction(form):
    return {
        'reduced_shares': share_sum(form, r'감자\s*주식의\s*종류와\s*수'),
        'reduction_ratio': number(cell(form, r'감자비율')), 'method': cell(form, r'감자방법'),
        'reason': cell(form, r'감자사유'), 'record_date': to_iso(cell(form, r'감자기준일')),
        'decided_on': to_iso(cell(form, r'이사회결의일')),
    }


def company_split(form):
    found = re.search(r'(인적|물적)\s*분할', form.split('\n3.')[0])  # 분할방법·분할목적 항목에서 먼저 나온 표현
    new_company = re.search(r'분할\s*설립\s*회사[^|\n]*\|\s*회사명\s*\|\s*([^|\n]*)', form)
    name = new_company.group(1).strip(' -') if new_company else ''
    return {
        'method': f'{found.group(1)}분할' if found else None,
        'new_company': None if re.search('참고|참조', name) else name or None,  # "아래 16번을 참고" 같은 안내 문구 제외
        'split_date': to_iso(cell(form, r'^(?:\d+\.\s*)?분할(?:합병)?기일')), 'decided_on': to_iso(cell(form, r'이사회결의일')),
    }


PARSERS = {'유상증자': rights_issue, '전환사채': convertible_bond, '최대주주변경': holder_change,
           '감자': capital_reduction, '회사분할': company_split}


def details_of(kind, body):
    '''본문 -> 세부 값 (찾지 못한 항목은 뺌)'''
    form = form_of(kind, body)
    return {k: v for k, v in PARSERS[kind](form).items() if v is not None} if form else {}


# 사건의 핵심 값. 정정 공시에서 모두 비면 철회, 제출일로 찾지 못한 정정 공시는 모두 같은 사건에 연결
CORE = {'유상증자': ('new_shares', 'amount'), '전환사채': ('face_amount', 'conversion_price'),
        '최대주주변경': ('holder_after', 'ratio_after'), '감자': ('reduced_shares', 'record_date'),
        '회사분할': ('new_company', 'decided_on')}


def is_withdrawn(kind, body, details):
    '''양식은 있는데 핵심 값이 모두 비었는지. 최대주주변경은 상속 절차 중에도 비어 있어 철회로 보지 않음'''
    return kind != '최대주주변경' and not any(k in details for k in CORE[kind]) and bool(form_of(kind, body))


def similarity(a, b):
    return sum(a[k] == b[k] for k in a.keys() & b.keys())


def filing_dates(rcept_no, rcept_dt):
    '''공시 제출일로 적힐 수 있는 날짜: 실제 제출일(접수번호 앞 8자리)과 접수일'''
    return {date(int(rcept_no[:4]), int(rcept_no[4:6]), int(rcept_no[6:8])), rcept_dt}


def find_event(events, ref, details):
    '''정정 공시가 가리키는 기존 사건. 없으면 None

    - 아래 순서로 찾고, 여러 건이면 세부 값이 가장 많이 같은 사건
      1. 최초 공시의 제출일이 같은 사건
      2. 그날 정정 공시를 낸 사건 (거래소 공시는 직전 정정의 제출일을 적기도 함)
      3. 5일 안에 최초 공시가 접수된 사건 (밤에 제출해 접수번호가 다음 영업일로 매겨진 경우)
      4. 핵심 값이 모두 같은 사건 (정정 공시에 제출일을 잘못 적은 경우)
    - 제출일 표기가 없으면 가장 최근 사건
    '''
    if ref is None:
        return events[-1] if events else None
    core = [details.get(k) for k in CORE[events[0]['event_type']]] if events else []
    same = (
        [e for e in events if ref in e['first_dates']]
        or [e for e in events if ref in e['all_dates']]
        or [e for e in events if timedelta(0) < min(e['first_dates']) - ref <= timedelta(days=5)]
        or [e for e in events if None not in core and core == [e['details'].get(k) for k in CORE[e['event_type']]]]
    )
    return max(same, key=lambda e: similarity(e['details'], details), default=None)


def build_events(rows):
    '''접수번호순 공시 -> 사건 목록. rows: rcept_no, corp_code, stock_code, report_nm, rcept_dt, body'''
    by_company = {}
    for rcept_no, corp_code, stock_code, report_nm, rcept_dt, body in rows:
        kind = event_type(report_nm)
        if kind is None:
            continue
        details = details_of(kind, body)
        events = by_company.setdefault((corp_code, kind), [])
        dates = filing_dates(rcept_no, rcept_dt)
        event, event_date, first_dates = None, rcept_dt, dates
        if report_nm.lstrip().startswith('['):  # [기재정정]·[첨부정정]·[첨부추가] 등
            found = REF_DATE.search(body or '')
            ref = to_iso('-'.join(found.groups())) if found else None
            ref = date.fromisoformat(ref) if ref else None
            event = find_event(events, ref, details)
            if ref and ref < rcept_dt:
                event_date, first_dates = ref, {ref}
        if event is None:
            event = {'rcept_no': rcept_no, 'corp_code': corp_code, 'stock_code': stock_code, 'event_type': kind,
                     'event_date': event_date, 'withdrawn_on': None, 'details': {}, 'first_dates': first_dates, 'all_dates': set()}
            events.append(event)
        event['latest_rcept_no'] = rcept_no
        event['all_dates'] |= dates
        withdrawn = event['rcept_no'] != rcept_no and is_withdrawn(kind, body, details)
        if details or withdrawn:
            event['withdrawn_on'] = rcept_dt if withdrawn else None
        if details and not (withdrawn and event['details']):  # 본문이 없거나 값이 지워진 정정 공시는 앞의 값을 유지
            event['details'] = details
    return [e for events in by_company.values() for e in events]


COLUMNS = ['rcept_no', 'latest_rcept_no', 'corp_code', 'stock_code', 'event_type', 'event_date', 'withdrawn_on', 'details']


def read_disclosures(conn):
    '''사건 후보 공시를 접수번호순으로 하나씩 읽음 (본문이 커서 서버 커서 사용)'''
    with conn.cursor(name='event_disclosures') as cur:
        cur.itersize = 500
        cur.execute(
            'SELECT rcept_no, corp_code, stock_code, report_nm, rcept_dt, body FROM raw_disclosures '
            "WHERE report_nm ~ '증자|전환사채|최대주주|감자|분할' ORDER BY rcept_no")
        yield from cur


def save(conn, events):
    '''사건 전체를 갱신하고, 이번 결과에 없는 사건은 삭제'''
    from psycopg.types.json import Jsonb
    with conn.cursor() as cur:
        cur.execute('CREATE TEMP TABLE tmp_events (LIKE events INCLUDING DEFAULTS) ON COMMIT DROP')
        with cur.copy(f"COPY tmp_events ({', '.join(COLUMNS)}, rule_version) FROM STDIN") as copy:
            for e in events:
                copy.write_row([Jsonb(e[c]) if c == 'details' else e[c] for c in COLUMNS] + [RULE_VERSION])
        cur.execute('''UPDATE tmp_events t SET sector_name = s.sector_name FROM stock_sectors s
            WHERE s.stock_code = t.stock_code AND s.base_date = (SELECT max(base_date) FROM stock_sectors)''')
        cur.execute('DELETE FROM events e WHERE NOT EXISTS (SELECT 1 FROM tmp_events t WHERE t.rcept_no = e.rcept_no)')
        columns = COLUMNS + ['sector_name', 'rule_version', 'extracted_at']
        updates = ', '.join(f'{c} = EXCLUDED.{c}' for c in columns[1:])
        cur.execute(f"INSERT INTO events ({', '.join(columns)}) SELECT {', '.join(columns)} FROM tmp_events "
                    f'ON CONFLICT (rcept_no) DO UPDATE SET {updates}')
    conn.commit()


def run(dry_run=False):
    from load_raw import connect, log
    with connect() as conn:
        events = build_events(read_disclosures(conn))
        if not dry_run:
            save(conn, events)
    counts = dict(Counter(e['event_type'] for e in events))
    empty = sum(not e['details'] for e in events)
    log(f'사건 추출 완료: {len(events):,}건 {counts}, 세부 값 없음 {empty:,}건{" (저장 안 함)" if dry_run else ""}')
    return events


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='공시에서 사건 5종 추출')
    parser.add_argument('--dry-run', action='store_true', help='DB에 저장하지 않고 건수만 출력')
    run(parser.parse_args().dry_run)
