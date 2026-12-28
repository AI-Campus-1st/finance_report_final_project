'''초기 스키마 (테이블 33개)

- 같은 폴더의 `0001_initial_schema.sql`을 그대로 실행
  - 이후 스키마 변경은 이 파일을 고치지 않고 새 마이그레이션 파일(0002~)로 추가
- 되돌리기(downgrade)는 테이블 33개를 삭제. pgvector 확장은 다른 DB 객체가 쓸 수 있어 남겨 둠
'''
from pathlib import Path

from alembic import context, op

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).with_suffix('.sql')

# 외래 키로 참조되는 테이블이 뒤에 오도록 생성 역순으로 나열
TABLES = [
    'pipeline_runs', 'public_docs', 'user_activity_days', 'user_sector_signals', 'user_sector_prefs',
    'user_watchlist', 'llm_usage', 'sessions', 'login_attempts', 'users', 'glossary', 'news_briefs',
    'mart_analyst_summaries', 'mart_price_jumps', 'mart_price_adjust_events', 'mart_disclosure_labels',
    'mart_sector_trend', 'stock_sectors', 'mart_sector_leaders', 'corp_master', 'raw_analyst_opinions', 'raw_news',
    'raw_press_releases', 'raw_indicators', 'raw_prices', 'raw_delisting', 'raw_market_actions', 'raw_kind_managed',
    'raw_disclosures', 'raw_audit_opinions', 'raw_financials', 'raw_corp_info', 'raw_corp_codes',
]


def run_sql(sql):
    '''여러 문장이 든 SQL을 psycopg로 직접 실행

    - SQLAlchemy text()는 `:이름`을 바인드 변수로 해석하므로 주석·문자열의 콜론과 충돌할 수 있어 사용하지 않음
    - 파라미터 없이 실행하면 psycopg가 세미콜론으로 나뉜 여러 문장을 한 번에 처리
    '''
    if context.is_offline_mode():  # `--sql`: DB 없이 SQL만 출력
        op.execute(sql)
        return
    cursor = op.get_bind().connection.driver_connection.cursor()
    cursor.execute(sql)


def upgrade():
    run_sql(SQL_PATH.read_text(encoding='utf-8'))


def downgrade():
    run_sql(''.join(f'DROP TABLE IF EXISTS {name} CASCADE;\n' for name in TABLES))
