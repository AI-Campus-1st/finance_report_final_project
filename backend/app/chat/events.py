'''리포트 기준으로 공시 사건을 조회하고 답변 작성'''

import re
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import Date, bindparam, func, select, text
from sqlalchemy.orm import Session

from app.analyst import months_before
from app.models import Report, StockSector

EVENT_TYPES = ('유상증자', '전환사채', '최대주주변경', '감자', '회사분할')
EVENT_ALIASES = {'최대주주 변경': ('최대주주변경',), '자금 조달': ('유상증자', '전환사채')}
EVENT_LABELS = {'최대주주변경': '최대주주 변경', '회사분할': '회사 분할'}


@dataclass(frozen=True)
class EventFilter:
    sector: str | None
    event_types: tuple[str, ...]
    months: int


@dataclass(frozen=True)
class EventAnswer:
    text: str
    sources: list[dict]
    keys: list[str]


_RECENT_FILINGS_QUESTION = re.compile(
    r'(?:(?:이|해당)(?:종목|회사)(?:의)?)?(?:최근|최신)공시(?:를|가|는|은)?'
    r'(?:알려(?:줘|주세요)?|보여(?:줘|주세요)?|뭐야|뭐예요|뭐가있어|있어|있나요|목록)?[?.!]*'
)
_RECENT_FILINGS = text('''
    SELECT rcept_no, rcept_dt, report_nm, count(*) OVER () AS total
    FROM raw_disclosures
    WHERE stock_code = :stock_code AND rcept_dt > :start AND rcept_dt <= :end
    ORDER BY rcept_dt DESC, rcept_no DESC
    LIMIT 10
''').bindparams(bindparam('start', type_=Date), bindparam('end', type_=Date))


def asks_recent_stock_disclosures(question: str) -> bool:
    return _RECENT_FILINGS_QUESTION.fullmatch(''.join(question.split())) is not None


def disclosure_source(number: int, receipt: str, title: str, filed: str) -> dict:
    return {
        'n': number, 'source_type': 'disclosure', 'label': '공시', 'title': title,
        'publisher': 'DART', 'published_at': filed,
        'url': f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}',
    }


def recent_stock_disclosures(db: Session, report: Report) -> EventAnswer:
    '''리포트의 종목코드와 기준 거래일로 최근 1개월 공시 조회'''
    end = report.base_date
    start = months_before(end, 1)
    rows = db.execute(_RECENT_FILINGS, {
        'stock_code': report.stock_code, 'start': start, 'end': end,
    }).mappings().all()

    name = report.body.get('stock_name') or report.stock_code
    window = f'{start + timedelta(days=1)}~{end}'
    if not rows:
        return EventAnswer(f'{name}의 최근 1개월({window})에 수집된 공시는 0건이에요.', [], [])

    total = rows[0]['total']
    lines = [f'{name}의 최근 1개월({window})에 수집된 공시는 총 {total}건이에요.']
    if total > len(rows):
        lines.append(f'최신 공시 {len(rows)}건을 표시했어요.')
    sources, keys = [], []
    for n, row in enumerate(rows, start=1):
        receipt, title, filed = row['rcept_no'], row['report_nm'], str(row['rcept_dt'])
        lines.append(f'- {filed} · {title}')
        sources.append(disclosure_source(n, receipt, title, filed))
        keys.append(receipt)
    return EventAnswer('\n'.join(lines), sources, keys)


def parse_event_filter(raw) -> EventFilter | None:
    '''허용한 항목만 읽고 형식이 맞지 않으면 검색으로 전환'''
    if not isinstance(raw, dict) or not raw or raw.keys() - {'sector', 'event_types', 'months'}:
        return None
    sector = raw.get('sector')
    months = raw.get('months')
    if months is None:
        months = 1
    if (sector is not None and not isinstance(sector, str)) or type(months) is not int or not 1 <= months <= 12:
        return None
    types = raw.get('event_types')
    if types is None:
        return EventFilter((sector or '').strip() or None, EVENT_TYPES, months)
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
    return EventFilter((sector or '').strip() or None, tuple(dict.fromkeys(resolved)), months)


# 집계와 최신 공시 목록을 한 번의 조회로 계산
EVENTS = text('''
    WITH ranked AS (
        SELECT e.rcept_no, e.event_date, e.event_type, s.stock_name, d.report_nm,
               count(*) OVER (PARTITION BY e.corp_code) AS events_per_company,
               row_number() OVER (PARTITION BY e.corp_code ORDER BY e.event_date DESC, e.rcept_no DESC) AS rank
        FROM events e
        JOIN stock_sectors s ON s.stock_code = e.stock_code AND s.base_date = :sector_date
        JOIN raw_disclosures d ON d.rcept_no = e.rcept_no
        WHERE e.event_date > :start AND e.event_date <= :end
          AND (e.withdrawn_on IS NULL OR e.withdrawn_on > :end)
          AND e.event_type IN :event_types
          AND (:all_sectors OR s.sector_name = :sector)
    )
    SELECT rcept_no, event_date, event_type, stock_name, report_nm,
           sum(events_per_company) OVER () AS event_count, count(*) OVER () AS company_count
    FROM ranked
    WHERE rank = 1
    ORDER BY event_date DESC, rcept_no DESC
    LIMIT 10
''').bindparams(
    bindparam('event_types', expanding=True),
    bindparam('sector_date', type_=Date),
    bindparam('start', type_=Date),
    bindparam('end', type_=Date),
)


STOCK_EVENTS = text('''
    SELECT e.rcept_no, e.event_date, e.event_type, d.report_nm, count(*) OVER () AS event_count
    FROM events e
    JOIN raw_disclosures d ON d.rcept_no = e.rcept_no
    WHERE e.stock_code = :code AND e.event_date > :start AND e.event_date <= :end
      AND (e.withdrawn_on IS NULL OR e.withdrawn_on > :end)
      AND e.event_type IN :event_types
    ORDER BY e.event_date DESC, e.rcept_no DESC
    LIMIT 10
''').bindparams(
    bindparam('event_types', expanding=True),
    bindparam('start', type_=Date),
    bindparam('end', type_=Date),
)


def event_labels(event_types: tuple[str, ...]) -> str:
    return ', '.join(EVENT_LABELS.get(kind, kind) for kind in event_types)


def answer_stock_events(db: Session, report: Report, name: str, filters: EventFilter) -> EventAnswer:
    '''종목 리포트를 열고 물은 그 종목의 공시. 기간의 끝은 리포트의 시세 기준일'''
    end = report.base_date
    start = months_before(end, filters.months)
    rows = db.execute(STOCK_EVENTS, {
        'code': report.stock_code, 'start': start, 'end': end, 'event_types': filters.event_types,
    }).mappings().all()
    scope = f'{name}의 {start + timedelta(days=1)}~{end} {event_labels(filters.event_types)} 공시는'
    if not rows:
        return EventAnswer(f'{scope} 0건이에요.', [], [])
    total = int(rows[0]['event_count'])
    lines = [f'{scope} 총 {total}건이에요.' + (f' 최근 순서로 {len(rows)}건만 표시했어요.' if total > len(rows) else '')]
    lines += [f'- {EVENT_LABELS.get(row["event_type"], row["event_type"])} · {row["event_date"]}' for row in rows]
    sources = [disclosure_source(n, row['rcept_no'], row['report_nm'], str(row['event_date']))
               for n, row in enumerate(rows, start=1)]
    return EventAnswer('\n'.join(lines), sources, [row['rcept_no'] for row in rows])


def sector_day(db: Session, base_date: date) -> date | None:
    '''기준일에 사용할 업종 분류의 날짜. 기존 계산과 동일하게 이전 분류가 없으면 가장 이른 분류'''
    return (db.scalar(select(func.max(StockSector.base_date)).where(StockSector.base_date <= base_date))
            or db.scalar(select(func.min(StockSector.base_date))))


def match_sector(db: Session, base_date: date, asked: str) -> str | None:
    '''기준일의 산업군 이름'''
    day = sector_day(db, base_date)
    return pick_sector(db.scalars(select(StockSector.sector_name).where(StockSector.base_date == day).distinct()).all(), asked)


def pick_sector(names: list[str], asked: str) -> str | None:
    '''줄여 쓴 이름('반도체')은 하나로 정해질 때만 인정'''
    if asked in names:
        return asked
    short = asked.removesuffix('산업군').removesuffix('산업').removesuffix('업종').strip()
    found = [name for name in names if short and short in name]
    return found[0] if len(found) == 1 else None


def answer_events(db: Session, report: Report, filters: EventFilter) -> EventAnswer | None:
    '''현재 업종 대신 리포트 계산에 사용한 업종 분류로 조회'''
    sector = filters.sector or report.sector_name
    sector_date = sector_day(db, report.base_date)
    if sector_date is None:
        return None
    if sector is not None and (sector := match_sector(db, sector_date, sector)) is None:
        return None

    end = report.base_date
    if 'filing_date' in report.body:
        try:
            end = date.fromisoformat(report.body['filing_date'])
        except (TypeError, ValueError):
            return None
    start = months_before(end, filters.months)
    rows = db.execute(EVENTS, {
        'sector_date': sector_date, 'start': start, 'end': end, 'sector': sector or '',
        'all_sectors': sector is None, 'event_types': filters.event_types,
    }).mappings().all()

    labels = event_labels(filters.event_types)
    window = f'{start + timedelta(days=1)}~{end}'
    scope = sector or '전체 산업군'
    if not rows:
        return EventAnswer(f'{scope}에서 {window}에 해당하는 {labels} 공시는 0건이에요.', [], [])

    event_count, company_count = int(rows[0]['event_count']), rows[0]['company_count']
    lines = [f'{scope}에서 {window}에 해당하는 {labels} 공시는 총 {event_count}건, {company_count}개 회사예요.']
    lines.append(f'회사별 최신 공시를 최근 순서로 {len(rows)}개 표시했어요.')
    sources, keys = [], []
    for n, row in enumerate(rows, start=1):
        receipt = row['rcept_no']
        filed = str(row['event_date'])
        label = EVENT_LABELS.get(row['event_type'], row['event_type'])
        lines.append(f'- {row["stock_name"]} · {label} · {filed}')
        keys.append(receipt)
        sources.append(disclosure_source(n, receipt, f'{row["stock_name"]} · {row["report_nm"]}', filed))
    return EventAnswer('\n'.join(lines), sources, keys)
