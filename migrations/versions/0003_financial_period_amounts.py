'''재무제표에 분기·반기보고서의 누적·전년 동기 금액 열 추가

- 손익계산서는 3개월 값(`thstrm_amount`)과 연초부터 누적 값을 따로 제공
- 사업보고서와 재무상태표는 해당 값이 없어 NULL. 기존 행을 다시 적재할 필요 없음
- 채우는 코드: `pipeline/collect/load_raw.py`의 `load_financials`
'''
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
ALTER TABLE raw_financials
    ADD COLUMN thstrm_add_amount NUMERIC(24, 4),
    ADD COLUMN frmtrm_q_amount   NUMERIC(24, 4),
    ADD COLUMN frmtrm_add_amount NUMERIC(24, 4);
COMMENT ON COLUMN raw_financials.thstrm_add_amount IS '당기 연초부터 누적 (분기·반기 손익계산서)';
COMMENT ON COLUMN raw_financials.frmtrm_q_amount IS '전년 같은 기간. 손익계산서는 3개월, 현금흐름표는 누적 (분기·반기)';
COMMENT ON COLUMN raw_financials.frmtrm_add_amount IS '전년 같은 기간 연초부터 누적 (분기·반기 손익계산서)';
''')


def downgrade():
    op.execute('''
ALTER TABLE raw_financials
    DROP COLUMN thstrm_add_amount,
    DROP COLUMN frmtrm_q_amount,
    DROP COLUMN frmtrm_add_amount
''')
