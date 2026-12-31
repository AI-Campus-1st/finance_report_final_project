'''챗봇 상태: 세션 대화 맥락(CHT-01·CHT-02), 하루 요청 수

- 대화는 요청 쿠키의 로그인 세션(sessions.data)에 보관. 로그아웃하거나 세션이 만료되면 함께 사라짐
  - 기기(브라우저)마다 로그인 세션이 따로라 대화도 기기별
  - 로그인 세션의 만료 시각 연장은 app/auth.py가 처리
- 로그인 세션이 없는 요청(개발 모드 X-Dev-User 헤더, 테스트)은 회원별 고정 개발용 세션 사용
'''

import hashlib
from datetime import datetime, timedelta, timezone

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import current_session
from app.models import LlmUsage, ServerSession

KST = timezone(timedelta(hours=9))
HISTORY_TURNS = 20          # 세션에 보관하는 최근 대화 수 (화면 표시용)
CONTEXT_TURNS = 3           # LLM에 함께 보내는 최근 대화 수 (맥락 유지용)
DEV_SESSION_HOURS = 12
LAST_TURN_ONLY = ('more', 'stocks', 'period')  # 바로 앞 답변의 목록을 이어서 묻는 데만 쓰는 항목


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    '''SQLite는 시간대 정보를 버리므로 UTC로 간주'''
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def session_key_for(user_id: int) -> str:
    '''개발용 세션 ID (회원별 고정값의 SHA-256). 로그인 세션이 없는 요청에서만 사용'''
    return hashlib.sha256(f'dev-user-session:{user_id}'.encode()).hexdigest()


def load_session(db: Session, request: Request | None, user_id: int) -> ServerSession:
    '''이 회원의 로그인 세션. 없으면 개발용 세션을 찾거나 만들고 만료 시각 연장 (만료됐으면 대화를 비우고 다시 시작)
    - 로그인 세션의 유효성(만료·정지)은 같은 요청의 인증 의존성이 이미 확인
    '''
    row = current_session(request, db) if request is not None else None
    if row is not None and row.user_id == user_id:
        return row
    key = session_key_for(user_id)
    now = now_utc()
    row = db.get(ServerSession, key)
    if row is None:
        row = ServerSession(session_id=key, user_id=user_id, data={}, expires_at=now + timedelta(hours=DEV_SESSION_HOURS))
        db.add(row)
        try:
            db.flush()
        except IntegrityError:  # 같은 회원의 동시 요청이 먼저 만든 경우
            db.rollback()
            row = db.get(ServerSession, key)
    elif _aware(row.expires_at) <= now:
        row.data = {}
    row.last_seen_at = now
    row.expires_at = now + timedelta(hours=DEV_SESSION_HOURS)
    return row


def history(row: ServerSession) -> list[dict]:
    return list(row.data.get('chat', []))


def append_turn(row: ServerSession, turn: dict) -> None:
    # JSON 열은 내부 값만 바꾸면 변경으로 감지되지 않으므로 새 dict를 할당
    earlier = [{k: v for k, v in old.items() if k not in LAST_TURN_ONLY} for old in history(row)]
    row.data = {**row.data, 'chat': (earlier + [turn])[-HISTORY_TURNS:]}


def clear_history(row: ServerSession) -> None:
    '''세션의 대화를 모두 삭제. 하루 요청 수는 그대로'''
    row.data = {k: v for k, v in row.data.items() if k != 'chat'}


def context_messages(row: ServerSession) -> list[dict]:
    '''최근 대화를 LLM 메시지 형식으로 (질문·답변 문장만, 출처 카드·회원 정보 제외)'''
    messages = []
    for turn in history(row)[-CONTEXT_TURNS:]:
        messages.append({'role': 'user', 'content': turn['question']})
        messages.append({'role': 'assistant', 'content': turn['answer']})
    return messages


def take_daily_quota(db: Session, user_id: int, limit: int) -> int | None:
    '''오늘 요청 수를 1 늘리고 남은 횟수 반환. 이미 한도면 늘리지 않고 None'''
    key, today = f'user:{user_id}', datetime.now(KST).date()
    usage = db.scalar(select(LlmUsage).where(LlmUsage.usage_key == key, LlmUsage.usage_date == today).with_for_update())
    if usage is None:
        usage = LlmUsage(usage_key=key, usage_date=today, request_count=0)
        db.add(usage)
    if usage.request_count >= limit:
        return None
    usage.request_count += 1
    return limit - usage.request_count
