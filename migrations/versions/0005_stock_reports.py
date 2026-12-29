'''종목 리포트와 기준 거래일별 공유 저장 제약 추가'''
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE reports
            ADD COLUMN stock_code VARCHAR(12),
            DROP CONSTRAINT reports_kind_check,
            DROP CONSTRAINT uq_reports_day,
            ADD CONSTRAINT reports_kind_check CHECK (kind IN ('market', 'sector', 'stock')),
            ADD CONSTRAINT ck_reports_stock CHECK ((kind = 'stock') = (stock_code IS NOT NULL)),
            ADD CONSTRAINT uq_reports_day UNIQUE NULLS NOT DISTINCT (report_date, kind, sector_name, stock_code),
            ADD CONSTRAINT uq_reports_stock_day UNIQUE (stock_code, base_date)
    """)


def downgrade():
    op.execute("""
        ALTER TABLE reports
            DROP CONSTRAINT uq_reports_stock_day,
            DROP CONSTRAINT uq_reports_day,
            DROP CONSTRAINT ck_reports_stock,
            DROP CONSTRAINT reports_kind_check,
            ADD CONSTRAINT reports_kind_check CHECK (kind IN ('market', 'sector')),
            ADD CONSTRAINT uq_reports_day UNIQUE NULLS NOT DISTINCT (report_date, kind, sector_name),
            DROP COLUMN stock_code
    """)
