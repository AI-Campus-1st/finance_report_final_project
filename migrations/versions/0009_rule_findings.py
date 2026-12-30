'''분석 규칙의 판단 전체 저장'''
from alembic import op

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
        CREATE TABLE rule_findings (
            base_date DATE NOT NULL,
            filing_date DATE NOT NULL,
            seq INTEGER NOT NULL,
            rule VARCHAR(30) NOT NULL,
            sector_name TEXT NOT NULL,
            stock_code VARCHAR(12),
            stock_name TEXT,
            values JSONB NOT NULL,
            evidence JSONB NOT NULL,
            criteria TEXT NOT NULL,
            rule_version VARCHAR(20) NOT NULL,
            calculated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (base_date, filing_date, seq),
            CONSTRAINT ck_rule_findings_stock CHECK ((stock_code IS NULL) = (stock_name IS NULL))
        );
        CREATE INDEX ix_rule_findings_stock ON rule_findings (stock_code, base_date) WHERE stock_code IS NOT NULL;
        COMMENT ON TABLE rule_findings IS '분석 규칙의 판단. 리포트 문장에 실리지 않은 대상도 모두 저장';
        COMMENT ON COLUMN rule_findings.base_date IS '계산에 쓴 마지막 거래일';
        COMMENT ON COLUMN rule_findings.filing_date IS '사건과 의견을 조회한 마지막 날 (공시 기준일)';
        COMMENT ON COLUMN rule_findings.seq IS '같은 기준일 안의 순서';
        COMMENT ON COLUMN rule_findings.stock_code IS '판단 대상 종목. 대상이 산업군이면 NULL';
        COMMENT ON COLUMN rule_findings.criteria IS '판단할 때의 기준 문장';
    ''')


def downgrade():
    op.execute('DROP TABLE rule_findings')
