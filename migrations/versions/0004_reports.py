'''리포트와 분석 문장 테이블 추가

- `reports`: 날짜마다 시장 1건과 산업군별 1건. `report_claims`: 리포트의 분석 문장 1개를 1행으로 저장
- 형식: `docs/spec/data_specification.md` 7장. 예시 자료: `tests/fixtures/report_market.json`, `report_sector.json`
'''
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
CREATE TABLE reports (
    report_id       BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    report_date     DATE         NOT NULL,            -- 만든 날 (한국 시간)
    base_date       DATE         NOT NULL,            -- 계산에 쓴 마지막 거래일
    kind            VARCHAR(10)  NOT NULL CHECK (kind IN ('market', 'sector')),
    sector_name     TEXT,                             -- KRICS 중분류 (kind = 'sector'만)
    headline        VARCHAR(60)  NOT NULL,
    summary         JSONB        NOT NULL,            -- 요약 문장 목록 (3개 이하)
    body            JSONB        NOT NULL,            -- 항목별 계산 값
    status          VARCHAR(10)  NOT NULL CHECK (status IN ('generated', 'data_only')),
    rule_version    VARCHAR(20)  NOT NULL,
    prompt_version  VARCHAR(20),                      -- LLM을 쓰지 않은 리포트는 NULL
    llm_model       VARCHAR(50),
    usage           JSONB        NOT NULL DEFAULT '{}', -- 토큰 수. 다시 작성한 호출까지 합한 값
    generated_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT ck_reports_sector CHECK ((kind = 'sector') = (sector_name IS NOT NULL)),
    CONSTRAINT uq_reports_day UNIQUE NULLS NOT DISTINCT (report_date, kind, sector_name)
);
CREATE TABLE report_claims (
    claim_id        BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    report_id       BIGINT       NOT NULL REFERENCES reports (report_id) ON DELETE CASCADE,
    seq             INTEGER      NOT NULL,            -- 리포트 안의 순서 (1부터)
    text            TEXT         NOT NULL,
    tone            VARCHAR(10)  NOT NULL CHECK (tone IN ('positive', 'negative', 'neutral')),
    rule            VARCHAR(30)  NOT NULL,            -- sector_rules.py의 규칙 이름
    values          JSONB        NOT NULL,            -- {count, items: [대상별 계산 값]}
    evidence        JSONB        NOT NULL,            -- 근거 목록 (공시 접수번호, 시세 날짜, 의견)
    CONSTRAINT uq_report_claims_seq UNIQUE (report_id, seq)
);
''')


def downgrade():
    op.execute('DROP TABLE report_claims; DROP TABLE reports')
