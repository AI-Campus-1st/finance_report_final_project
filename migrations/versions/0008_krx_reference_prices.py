'''원천 KRX 기준가격과 등락률 보존'''
from alembic import op

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
        ALTER TABLE raw_prices
            ADD COLUMN reference_price NUMERIC(14, 2),
            ADD COLUMN source_change_pct NUMERIC(10, 4),
            ADD CONSTRAINT ck_raw_prices_reference_positive CHECK (reference_price > 0)
    ''')


def downgrade():
    op.execute('''
        ALTER TABLE raw_prices
            DROP CONSTRAINT ck_raw_prices_reference_positive,
            DROP COLUMN source_change_pct,
            DROP COLUMN reference_price
    ''')
