'''회원이 산업군 화면에서 폴더에 담은 산업군'''
from alembic import op

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
        CREATE TABLE user_sector_folder (
            user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            sector_name TEXT NOT NULL,
            added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, sector_name)
        );
        COMMENT ON TABLE user_sector_folder IS '회원이 폴더에 담은 산업군. 홈 카드에 쓰는 관심 업종 1개는 user_sector_prefs';
    ''')


def downgrade():
    op.execute('DROP TABLE user_sector_folder')
