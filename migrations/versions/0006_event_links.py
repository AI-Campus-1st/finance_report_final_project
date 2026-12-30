'''주가 급변일에 나온 종목 공시·이슈 연결 저장'''
from alembic import op

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
        CREATE TABLE event_links (
            link_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            stock_code VARCHAR(12) NOT NULL,
            trade_date DATE NOT NULL,
            change NUMERIC(8, 4) NOT NULL,
            rcept_no CHAR(14) REFERENCES raw_disclosures(rcept_no) ON DELETE CASCADE,
            report_id BIGINT REFERENCES reports(report_id) ON DELETE CASCADE,
            issue_idx INTEGER,
            evidence JSONB NOT NULL,
            CONSTRAINT ck_event_links_source CHECK (
                (rcept_no IS NOT NULL AND report_id IS NULL AND issue_idx IS NULL) OR
                (rcept_no IS NULL AND report_id IS NOT NULL AND issue_idx IS NOT NULL AND issue_idx >= 1)
            ),
            CONSTRAINT uq_event_links_source UNIQUE NULLS NOT DISTINCT
                (stock_code, trade_date, rcept_no, report_id, issue_idx)
        );
        CREATE INDEX ix_event_links_date ON event_links (trade_date);
        CREATE INDEX ix_event_links_receipt ON event_links (rcept_no) WHERE rcept_no IS NOT NULL;
        CREATE INDEX ix_event_links_report ON event_links (report_id) WHERE report_id IS NOT NULL;
    ''')


def downgrade():
    op.execute('DROP TABLE event_links')
