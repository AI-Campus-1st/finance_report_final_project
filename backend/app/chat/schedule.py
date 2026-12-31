'''다음 금융 일정을 묻는 질문에 금융 캘린더(CAL-01)의 날짜로 답변. 일정 종류는 분류 LLM이 고름(schedule_filter)'''

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.activity import today_kst
from app.chat.events import EventAnswer
from app.models import CalendarEvent

KINDS = {'한국 기준금리': 'rate_kr', '미국 기준금리': 'rate_us', '일본 기준금리': 'rate_jp', '한국 소비자물가': 'cpi_kr', '미국 소비자물가': 'cpi_us',
         '선물·옵션 만기': 'expiry', '한국 증시 휴장': 'holiday_kr', '미국 증시 휴장': 'holiday_us'}
SHOWN = 3  # 한 종류만 물었을 때 표시할 일정 수. 여러 종류면 종류마다 가장 가까운 1건


def parse_schedule_filter(raw) -> tuple[str, ...]:
    '''아는 일정 종류만 있을 때 사용'''
    if not isinstance(raw, list) or not all(isinstance(name, str) and name in KINDS for name in raw):
        return ()
    return tuple(dict.fromkeys(raw))


def answer_schedule(db: Session, names: tuple[str, ...]) -> EventAnswer | None:
    '''오늘부터 가까운 순서의 일정. 캘린더에 없는 종류가 있으면 None'''
    rows = []
    for name in names:
        found = db.scalars(select(CalendarEvent).where(CalendarEvent.kind == KINDS[name], CalendarEvent.event_date >= today_kst())
                           .order_by(CalendarEvent.event_date).limit(SHOWN if len(names) == 1 else 1)).all()
        if not found:
            return None
        rows += found
    rows.sort(key=lambda row: row.event_date)
    return EventAnswer('\n'.join(['금융 캘린더에 있는 가까운 일정이에요.', *(f'- {row.event_date} · {row.title}' for row in rows)]), [], [],
                       links=[{'label': '금융 캘린더', 'path': '/calendar'}])
