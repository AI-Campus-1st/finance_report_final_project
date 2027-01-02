'''하루 횟수 제한 (llm_usage 표)

- usage_key: 회원의 질문 수 `user:<회원 번호>`, 서비스 전체의 질문 수 `all`, IP의 가입 수 `ip:<주소>`
- 날짜는 한국 시간이라 0시에 새로 셈
'''

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.activity import today_kst
from app.models import LlmUsage


def take_daily(db: Session, key: str, limit: int) -> int | None:
    '''오늘 횟수를 1 늘리고 남은 횟수 반환. 이미 한도면 늘리지 않고 None (커밋은 호출한 쪽에서)

    - 확인과 증가를 한 문장으로 처리해 동시에 온 요청도 한도를 넘지 않음
    '''
    if limit < 1:
        return None
    insert = pg_insert if db.get_bind().dialect.name == 'postgresql' else sqlite_insert
    stmt = insert(LlmUsage).values(usage_key=key, usage_date=today_kst(), request_count=1).on_conflict_do_update(
        index_elements=['usage_key', 'usage_date'], set_={'request_count': LlmUsage.request_count + 1},
        where=LlmUsage.request_count < limit).returning(LlmUsage.request_count)
    count = db.scalar(stmt)
    return None if count is None else limit - count
