'''리포트 기준으로 공시 사건을 조회하고 답변 작성'''

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import Date, String, bindparam, func, select, text
from sqlalchemy.orm import Session

from app.analyst import months_before
from app.models import Report, StockSector

EVENT_TYPES = ('유상증자', '전환사채', '최대주주변경', '감자', '회사분할')
EVENT_ALIASES = {'최대주주 변경': ('최대주주변경',), '자금 조달': ('유상증자', '전환사채')}
EVENT_LABELS = {'최대주주변경': '최대주주 변경', '회사분할': '회사 분할'}
EVENT_START = date(2021, 12, 1)  # 공시 수집 시작일. 그 전의 건수는 셀 수 없음
FIRST_PAGE, NEXT_PAGE = 10, 20  # 처음 답변과 "나머지 보여 줘"에 표시할 개수
# 조회할 종목을 좁혔을 때 답변에 적는 이름
WATCHED, LISTED = '관심 종목 {}개', '앞 답변의 회사 {}곳'
LISTED_WATCHED = '앞 답변의 회사 중 관심 종목 {}개'
# 특정한 달, 날짜, 기간을 적은 말. '3개월'과 '20일 동안'의 숫자는 제외
DATED = re.compile(r'\d{4}\s*년|(?<!\d)\d{1,2}\s*월|(?<!\d)\d{1,2}\s*일(?!\s*(?:동안|간|전|뒤|후|이내))|\d{4}[-./]\d'
                   r'|지난\s*(?:달|주|해)|이번\s*(?:달|주)|올해|금년|작년|전년|재작년|어제|그제|상반기|하반기|분기|연초')
# 기간을 적은 말. 없으면 "그중" 질문에 앞 답변의 기간을 이어서 사용
OWN_PERIOD = re.compile(DATED.pattern + r'|최근|요즘|요새|근래|오늘|이번|그동안|지금까지|이후|이전|전체\s*기간|\d+\s*(?:개월|달|주|일|년)'
                        r'|(?:한|두|세|석|넉)\s*달|반\s*년|일\s*년|일주일|보름')
AMOUNT_TYPES = ('유상증자', '전환사채')  # 공시에 금액이 있는 사건
# 산업군 이름에 없지만 뜻이 하나로 정해지는 말
BATTERY = re.compile(r'(?:2|이)\s*차\s*전지')


@dataclass(frozen=True)
class EventFilter:
    sector: str | None
    event_types: tuple[str, ...]
    months: int
    start: date | None = None  # 질문이 날짜를 지정하면 months 대신 사용
    end: date | None = None    # None이면 리포트의 기준일
    by_amount: bool = False    # 금액이 큰 순서. False면 최근 공시 순서

    def period(self) -> dict:
        return {'months': self.months, 'start_date': self.start and self.start.isoformat(), 'end_date': self.end and self.end.isoformat()}

    def raw(self) -> dict:
        '''이어 보기에 쓰도록 parse_event_filter가 읽는 형식으로 변환'''
        return {'sector': self.sector, 'event_types': list(self.event_types), 'order': 'amount' if self.by_amount else None, **self.period()}

    def window(self, last: date) -> tuple[date, date]:
        '''조회할 첫날과 마지막 날. 기준일보다 뒤는 잘라냄'''
        if self.start is None:
            return months_before(last, self.months) + timedelta(days=1), last
        return self.start, min(self.end or last, last)


@dataclass(frozen=True)
class EventAnswer:
    text: str
    sources: list[dict]
    keys: list[str]
    more: dict | None = None  # 표시하지 못한 항목을 이어서 조회할 조건. 모두 표시했으면 None
    stocks: list[str] | None = None  # 조건에 맞는 회사 전체의 종목코드. 회사 목록이 아니면 None
    period: dict | None = None  # 회사 목록을 찾은 기간(EventFilter.period)
    links: list[dict] = field(default_factory=list)  # 앱 화면 링크 {label, path}


_RECENT_FILINGS_QUESTION = re.compile(
    r'(?:(?:이|해당)(?:종목|회사)(?:의)?)?(?:최근|최신)공시(?:를|가|는|은)?'
    r'(?:알려(?:줘|주세요)?|보여(?:줘|주세요)?|뭐야|뭐예요|뭐가있어|있어|있나요|목록)?[?.!]*'
)
_RECENT_FILINGS = text('''
    SELECT rcept_no, rcept_dt, report_nm, count(*) OVER () AS total
    FROM raw_disclosures
    WHERE stock_code = :stock_code AND rcept_dt > :start AND rcept_dt <= :end
    ORDER BY rcept_dt DESC, rcept_no DESC
    LIMIT :limit OFFSET :offset
''').bindparams(bindparam('start', type_=Date), bindparam('end', type_=Date))


def asks_recent_stock_disclosures(question: str) -> bool:
    return _RECENT_FILINGS_QUESTION.fullmatch(''.join(question.split())) is not None


CURRENCIES = {None: '원', 'KRW': '원', 'USD': '달러'}


def rounded(amount: Decimal | int) -> int:
    '''화면에 표시할 단위로 반올림. 1조 이상은 억, 1만 이상은 만 단위'''
    n = abs(int(amount))
    step = 10 ** 8 if n >= 10 ** 12 else 10 ** 4 if n >= 10 ** 4 else 1
    n = (n + step // 2) // step * step
    return n if amount >= 0 else -n


def amount_text(amount: Decimal | int, currency: str | None) -> str:
    '''금액의 크기'''
    n, unit, parts = abs(rounded(amount)), CURRENCIES.get(currency, currency), []
    if n < 10 ** 4:
        return f'{n:,}{unit}'
    for name, size in (('조', 10 ** 12), ('억', 10 ** 8), ('만', 10 ** 4)):
        if n >= size:
            parts.append(f'{n // size:,}{name}')
            n %= size
    return f'{" ".join(parts)} {unit}'


def page_size(offset: int) -> int:
    return NEXT_PAGE if offset else FIRST_PAGE


def rest_line(rest: int, unit: str) -> str:
    return f'나머지 {rest}{unit}은 "나머지 보여 줘"라고 물으면 이어서 볼 수 있어요.'


def join_answers(answers: list[EventAnswer | None]) -> EventAnswer | None:
    '''여러 조회의 답변을 이어 붙임. 하나라도 답할 수 없으면 None. 같은 공시의 출처 카드는 하나'''
    if not answers or None in answers:
        return None
    cards = {card['url']: card for answer in answers for card in answer.sources}
    links = {link['path']: link for answer in answers for link in answer.links}
    return EventAnswer('\n'.join(answer.text for answer in answers), [{**card, 'n': n} for n, card in enumerate(cards.values(), start=1)],
                       list(dict.fromkeys(key for answer in answers for key in answer.keys)), links=list(links.values()))


def disclosure_source(number: int, receipt: str, title: str, filed: str) -> dict:
    return {
        'n': number, 'source_type': 'disclosure', 'label': '공시', 'title': title,
        'publisher': 'DART', 'published_at': filed,
        'url': f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}',
    }


def recent_stock_disclosures(db: Session, report: Report, offset: int = 0) -> EventAnswer:
    '''리포트의 종목코드와 기준 거래일로 최근 1개월 공시 조회'''
    end = report.base_date
    start = months_before(end, 1)
    rows = db.execute(_RECENT_FILINGS, {
        'stock_code': report.stock_code, 'start': start, 'end': end, 'limit': page_size(offset), 'offset': offset,
    }).mappings().all()

    name = report.body.get('stock_name') or report.stock_code
    window = f'{start + timedelta(days=1)}~{end}'
    if not rows:
        return EventAnswer(f'{name}의 최근 1개월({window})에 수집된 공시는 0건이에요.', [], [])

    total = rows[0]['total']
    lines = [f'{name}의 최근 1개월({window})에 수집된 공시는 총 {total}건이에요.']
    shown = offset + len(rows)
    if offset:
        lines.append(f'이 중 최근 순서로 {offset + 1}~{shown}번째예요.')
    elif total > shown:
        lines.append(f'최신 공시 {shown}건을 표시했어요.')
    sources, keys = [], []
    for n, row in enumerate(rows, start=1):
        receipt, title, filed = row['rcept_no'], row['report_nm'], str(row['rcept_dt'])
        lines.append(f'- {filed} · {title}')
        sources.append(disclosure_source(n, receipt, title, filed))
        keys.append(receipt)
    more = None
    if total > shown:
        lines.append(rest_line(total - shown, '건'))
        more = {'kind': 'recent', 'offset': shown}
    return EventAnswer('\n'.join(lines), sources, keys, more)


def parse_event_filter(raw) -> EventFilter | None:
    '''허용한 항목만 읽고 형식이 맞지 않으면 검색으로 전환'''
    if not isinstance(raw, dict) or not raw or raw.keys() - {'sector', 'event_types', 'months', 'start_date', 'end_date', 'order'}:
        return None
    sector = raw.get('sector')
    months = raw.get('months')
    if months is None:
        months = 1
    if (sector is not None and not isinstance(sector, str)) or type(months) is not int or not 1 <= months <= 12:
        return None
    try:
        start, end = (value and date.fromisoformat(value) for value in (raw.get('start_date'), raw.get('end_date')))
    except (TypeError, ValueError):
        return None
    if (end and not start) or (start and (start < EVENT_START or (end and end < start))):
        return None
    by_amount = raw.get('order') == 'amount'
    period = (start or None, end or None, by_amount)
    types = raw.get('event_types')
    if types is None and by_amount:
        types = list(AMOUNT_TYPES)
    if types is None:
        return EventFilter((sector or '').strip() or None, EVENT_TYPES, months, *period)
    if not isinstance(types, list) or not types or len(types) > len(EVENT_TYPES):
        return None
    resolved = []
    for name in types:
        if not isinstance(name, str):
            return None
        mapped = EVENT_ALIASES.get(name.strip(), (name.strip(),))
        if any(kind not in EVENT_TYPES for kind in mapped):
            return None
        resolved.extend(mapped)
    if by_amount and set(resolved) - set(AMOUNT_TYPES):
        return None
    return EventFilter((sector or '').strip() or None, tuple(dict.fromkeys(resolved)), months, *period)


# 집계와 최신 공시 목록을 한 번의 조회로 계산
EVENTS = text('''
    WITH found AS (
        SELECT rcept_no, corp_code, event_date, event_type, stock_code, withdrawn_on,
               CASE WHEN :by_amount THEN CAST(COALESCE(details->>'amount', details->>'face_amount') AS NUMERIC) END AS amount
        FROM events
    ), ranked AS (
        SELECT e.rcept_no, e.event_date, e.event_type, e.stock_code, s.stock_name, d.report_nm, e.amount,
               count(*) OVER (PARTITION BY e.corp_code) AS events_per_company,
               row_number() OVER (PARTITION BY e.corp_code ORDER BY e.amount DESC NULLS LAST, e.event_date DESC, e.rcept_no DESC) AS rank
        FROM found e
        JOIN stock_sectors s ON s.stock_code = e.stock_code AND s.base_date = :sector_date
        JOIN raw_disclosures d ON d.rcept_no = e.rcept_no
        WHERE e.event_date >= :start AND e.event_date <= :end
          AND (e.withdrawn_on IS NULL OR e.withdrawn_on > :as_of)
          AND e.event_type IN :event_types
          AND (:all_sectors OR s.sector_name = :sector)
          AND (:all_stocks OR e.stock_code IN :codes)
    )
    SELECT rcept_no, event_date, event_type, stock_code, stock_name, report_nm, amount, events_per_company
    FROM ranked
    WHERE rank = 1
    ORDER BY amount DESC NULLS LAST, event_date DESC, rcept_no DESC
''').bindparams(
    bindparam('event_types', expanding=True),
    bindparam('codes', expanding=True, type_=String),
    bindparam('sector_date', type_=Date),
    bindparam('start', type_=Date),
    bindparam('end', type_=Date),
    bindparam('as_of', type_=Date),
)


STOCK_EVENTS = text('''
    SELECT e.rcept_no, e.event_date, e.event_type, d.report_nm, count(*) OVER () AS event_count
    FROM events e
    JOIN raw_disclosures d ON d.rcept_no = e.rcept_no
    WHERE e.stock_code = :code AND e.event_date >= :start AND e.event_date <= :end
      AND (e.withdrawn_on IS NULL OR e.withdrawn_on > :as_of)
      AND e.event_type IN :event_types
    ORDER BY e.event_date DESC, e.rcept_no DESC
    LIMIT :limit OFFSET :offset
''').bindparams(
    bindparam('event_types', expanding=True),
    bindparam('start', type_=Date),
    bindparam('end', type_=Date),
    bindparam('as_of', type_=Date),
)


def event_labels(event_types: tuple[str, ...]) -> str:
    return ', '.join(EVENT_LABELS.get(kind, kind) for kind in event_types)


def not_yet(last: date) -> EventAnswer:
    return EventAnswer(f'지금은 {last}까지의 공시만 확인할 수 있어요. 그 뒤의 공시는 아직 셀 수 없어요.', [], [])


def answer_stock_events(db: Session, code: str, name: str, last: date, filters: EventFilter, offset: int = 0) -> EventAnswer:
    '''종목 1개의 공시. last는 확인할 수 있는 마지막 날'''
    start, end = filters.window(last)
    if start > last:
        return not_yet(last)
    rows = db.execute(STOCK_EVENTS, {
        'code': code, 'start': start, 'end': end, 'as_of': last, 'event_types': filters.event_types,
        'limit': page_size(offset), 'offset': offset,
    }).mappings().all()
    scope = f'{name}의 {start}~{end} {event_labels(filters.event_types)} 공시는'
    if not rows:
        return EventAnswer(f'{scope} 0건이에요.', [], [])
    total = int(rows[0]['event_count'])
    shown = offset + len(rows)
    note = f' 이 중 최근 순서로 {offset + 1}~{shown}번째예요.' if offset else (
        f' 최근 순서로 {shown}건만 표시했어요.' if total > shown else '')
    lines = [f'{scope} 총 {total}건이에요.{note}']
    lines += [f'- {EVENT_LABELS.get(row["event_type"], row["event_type"])} · {row["event_date"]}' for row in rows]
    sources = [disclosure_source(n, row['rcept_no'], row['report_nm'], str(row['event_date']))
               for n, row in enumerate(rows, start=1)]
    more = None
    if total > shown:
        lines.append(rest_line(total - shown, '건'))
        more = {'kind': 'stock_events', 'offset': shown, 'code': code, 'name': name, 'last': last.isoformat(), 'filter': filters.raw()}
    return EventAnswer('\n'.join(lines), sources, [row['rcept_no'] for row in rows], more)


def sector_day(db: Session, base_date: date) -> date | None:
    '''기준일에 사용할 업종 분류의 날짜. 기존 계산과 동일하게 이전 분류가 없으면 가장 이른 분류'''
    return (db.scalar(select(func.max(StockSector.base_date)).where(StockSector.base_date <= base_date))
            or db.scalar(select(func.min(StockSector.base_date))))


def match_sector(db: Session, base_date: date, asked: str) -> str | None:
    '''기준일의 산업군 이름'''
    day = sector_day(db, base_date)
    return pick_sector(db.scalars(select(StockSector.sector_name).where(StockSector.base_date == day).distinct()).all(), asked)


def known_words(asked: str) -> str:
    '''산업군 이름에 없는 말을 이름에 있는 말로 바꿈 ('2차전지 산업' → '배터리 산업')'''
    return BATTERY.sub('배터리', asked)


def named_sectors(names: list[str], asked: str) -> list[str]:
    '''물은 이름이 들어 있는 산업군. 'IT'처럼 여러 개일 수 있음'''
    if asked in names:
        return [asked]
    asked = known_words(asked)
    short = asked.removesuffix('산업군').removesuffix('산업').removesuffix('업종').strip()
    return [name for name in names if short and short in name]


def pick_sector(names: list[str], asked: str) -> str | None:
    '''줄여 쓴 이름('반도체')과 2차전지는 하나로 정해질 때만 인정'''
    found = named_sectors(names, asked)
    return found[0] if len(found) == 1 else None


def scope_name(sector: str | None, codes: list[str] | None, group: str = WATCHED) -> str:
    if codes is None:
        return sector or '전체 산업군'
    return group.format(len(codes)) + (f' 중 {sector}' if sector else '')


def report_filing_date(report: Report) -> date | None:
    '''리포트의 공시 기준일. 저장하지 않은 리포트는 시세 기준일, 형식이 틀리면 None'''
    if 'filing_date' not in report.body:
        return report.base_date
    try:
        return date.fromisoformat(report.body['filing_date'])
    except (TypeError, ValueError):
        return None


def answer_events(db: Session, report: Report, filters: EventFilter, offset: int = 0,
                  codes: list[str] | None = None, group: str = WATCHED) -> EventAnswer | None:
    '''현재 업종 대신 리포트 계산에 사용한 업종 분류로 조회. codes는 관심 종목이나 앞 답변의 회사로 좁힐 때만 사용'''
    sector = filters.sector or (report.sector_name if codes is None else None)
    sector_date = sector_day(db, report.base_date)
    if sector_date is None:
        return None
    if sector is not None and (sector := match_sector(db, sector_date, sector)) is None:
        return None

    last = report_filing_date(report)
    if last is None:
        return None
    start, end = filters.window(last)
    if start > last:
        return not_yet(last)
    rows = db.execute(EVENTS, {
        'sector_date': sector_date, 'start': start, 'end': end, 'sector': sector or '',
        'all_sectors': sector is None, 'event_types': filters.event_types, 'as_of': last,
        'all_stocks': codes is None, 'codes': codes or [], 'by_amount': filters.by_amount,
    }).mappings().all()

    labels = event_labels(filters.event_types)
    window = f'{start}~{end}'
    scope = scope_name(sector, codes, group)
    if not rows:
        return EventAnswer(f'{scope}에서 {window}에 해당하는 {labels} 공시는 0건이에요.', [], [], stocks=[], period=filters.period())

    stocks = [row['stock_code'] for row in rows]
    event_count, company_count = sum(row['events_per_company'] for row in rows), len(rows)
    rows = rows[offset:offset + page_size(offset)]
    lines = [f'{scope}에서 {window}에 해당하는 {labels} 공시는 총 {event_count}건, {company_count}개 회사예요.']
    shown = offset + len(rows)
    if filters.by_amount:
        lines.append(f'이 중 금액이 큰 순서로 {offset + 1}~{shown}번째 회사예요.' if offset
                     else f'회사별로 금액이 가장 큰 공시를 금액이 큰 순서로 {len(rows)}개 표시했어요.')
    else:
        lines.append(f'이 중 최근 순서로 {offset + 1}~{shown}번째 회사예요.' if offset
                     else f'회사별 최신 공시를 최근 순서로 {len(rows)}개 표시했어요.')
    sources, keys = [], []
    for n, row in enumerate(rows, start=1):
        receipt = row['rcept_no']
        filed = str(row['event_date'])
        label = EVENT_LABELS.get(row['event_type'], row['event_type'])
        money = f' · {amount_text(row["amount"], None) if row["amount"] else "금액 확인 불가"}' if filters.by_amount else ''
        lines.append(f'- {row["stock_name"]} · {label} · {filed}{money}')
        keys.append(receipt)
        sources.append(disclosure_source(n, receipt, f'{row["stock_name"]} · {row["report_nm"]}', filed))
    more = None
    if company_count > shown:
        lines.append(rest_line(company_count - shown, '곳'))
        more = {'kind': 'events', 'offset': shown, 'filter': filters.raw(), 'codes': codes, 'group': group}
    return EventAnswer('\n'.join(lines), sources, keys, more, stocks, filters.period())
