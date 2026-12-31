'''회원마다 가장 최근의 관심 종목 종합 리포트 1건'''
from alembic import op

revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
        CREATE TABLE user_watchlist_reports (
            user_id BIGINT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
            report_date DATE NOT NULL,
            base_date DATE NOT NULL,
            filing_date DATE NOT NULL,
            headline VARCHAR(60) NOT NULL,
            summary JSONB NOT NULL,
            body JSONB NOT NULL,
            status VARCHAR(10) NOT NULL,
            llm_model VARCHAR(50),
            generated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_user_watchlist_reports_status CHECK (status IN ('generated', 'data_only'))
        );
        COMMENT ON TABLE user_watchlist_reports IS '관심 종목 종합 리포트. 회원마다 가장 최근 1건만 저장하고 본인만 조회';
        COMMENT ON COLUMN user_watchlist_reports.report_date IS '함께 사용한 오늘의 리포트의 날짜. base_date, filing_date도 같음';
    ''')


def downgrade():
    op.execute('DROP TABLE user_watchlist_reports')
