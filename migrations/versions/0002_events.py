'''사건 테이블 추가 (온톨로지의 공시 -> 사건 관계)

- 공시에서 뽑은 사건 1건을 1행으로 저장. 정정 공시는 최초 공시의 사건에 묶음
- 채우는 코드: `pipeline/process/disclosure_events.py`
'''
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
CREATE TABLE events (
    rcept_no        CHAR(14)     PRIMARY KEY REFERENCES raw_disclosures (rcept_no), -- 최초 공시 (수집 범위에 없으면 가장 이른 정정 공시)
    latest_rcept_no CHAR(14)     NOT NULL REFERENCES raw_disclosures (rcept_no),    -- 마지막 정정 공시 (정정이 없으면 rcept_no와 같음)
    corp_code       CHAR(8)      NOT NULL,
    stock_code      VARCHAR(12),
    sector_name     TEXT,                             -- 최근 기준일의 KRICS 업종. 업종 자료에 없는 회사(상장폐지 등)는 NULL
    event_type      VARCHAR(20)  NOT NULL,
    event_date      DATE         NOT NULL,            -- 최초 공시의 접수일
    withdrawn_on    DATE,                             -- 정정 공시로 철회한 날. 철회하지 않았으면 NULL
    details         JSONB        NOT NULL DEFAULT '{}', -- 종류별 세부 값 (증자 방식, 신주 비율 등)
    rule_version    VARCHAR(20)  NOT NULL,
    extracted_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT ck_events_event_type CHECK (event_type IN ('유상증자', '전환사채', '최대주주변경', '감자', '회사분할'))
);
CREATE INDEX ix_events_sector_date ON events (sector_name, event_date);
CREATE INDEX ix_events_stock_date ON events (stock_code, event_date);
''')


def downgrade():
    op.execute('DROP TABLE events')
