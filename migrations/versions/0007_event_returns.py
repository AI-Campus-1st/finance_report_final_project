'''사건 후 거래일별 수익률 저장'''
from alembic import op

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
        CREATE TABLE event_returns (
            rcept_no CHAR(14) NOT NULL REFERENCES events(rcept_no) ON DELETE CASCADE,
            days SMALLINT NOT NULL CHECK (days IN (1, 5, 20, 60)),
            base_date DATE NOT NULL,
            end_date DATE NOT NULL CHECK (end_date > base_date),
            stock_return NUMERIC(18, 6) NOT NULL,
            sector_return NUMERIC(18, 6),
            control_return NUMERIC(18, 6),
            PRIMARY KEY (rcept_no, days)
        );
        CREATE INDEX ix_event_returns_end_date ON event_returns (end_date);
        CREATE INDEX ix_events_type_date ON events (event_type, event_date);
    ''')


def downgrade():
    op.execute('DROP INDEX ix_events_type_date; DROP TABLE event_returns')
