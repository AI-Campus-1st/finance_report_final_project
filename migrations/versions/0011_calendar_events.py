'''금융 캘린더의 일정'''
from alembic import op

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
        CREATE TABLE calendar_events (
            event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            event_date DATE NOT NULL,
            kind VARCHAR(20) NOT NULL,
            title TEXT NOT NULL,
            stock_code VARCHAR(12),
            rcept_no VARCHAR(14),
            run_up_from DATE NOT NULL,
            CONSTRAINT ck_calendar_events_stock CHECK ((stock_code IS NULL) = (rcept_no IS NULL))
        );
        CREATE INDEX ix_calendar_events_date ON calendar_events (event_date);
        COMMENT ON TABLE calendar_events IS '금융 캘린더의 일정. 매일 통째로 교체';
        COMMENT ON COLUMN calendar_events.event_date IS '한국 날짜. 미국 휴장일만 현지 날짜';
        COMMENT ON COLUMN calendar_events.stock_code IS '실적발표, 배당락의 종목. 시장 전체 일정이면 NULL';
        COMMENT ON COLUMN calendar_events.rcept_no IS '날짜를 확인한 공시의 접수번호';
        COMMENT ON COLUMN calendar_events.run_up_from IS '일정 10거래일 전 날짜. 일정 전 움직임을 이 날의 종가부터 계산';
    ''')


def downgrade():
    op.execute('DROP TABLE calendar_events')
