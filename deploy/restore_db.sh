#!/usr/bin/env bash
# 빈 서버 DB에 전체 덤프 복원 후 마이그레이션 적용. 표가 이미 있으면 중단
# 방법: docs/ops/data_collection.md 1장
# 실행: bash deploy/restore_db.sh data/db_backup/server.dump
set -euo pipefail
cd "$(dirname "$0")/.."
DUMP=${1:?덤프 파일 경로 필요}

docker compose up -d --wait db
count=$(docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select count(*) from pg_tables where schemaname = '"'public'"'"')
if [ "$count" != 0 ]; then
  echo "DB에 이미 표 ${count}개가 있어 중단" >&2
  exit 1
fi

docker compose cp "$DUMP" db:/tmp/server.dump
# 벡터 인덱스는 메모리를 많이 쓰므로 빼고 복원한 뒤 하나만 따로 만듦
docker compose exec -T db sh -c '
  pg_restore -l /tmp/server.dump | grep -v " INDEX public idx_public_docs_embedding " > /tmp/restore.list
  PGOPTIONS="-c maintenance_work_mem=256MB" pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges --exit-on-error -j 2 -L /tmp/restore.list /tmp/server.dump'
echo "표 복원 완료. 벡터 인덱스 생성 시작"
docker compose exec -T db sh -c 'PGOPTIONS="-c maintenance_work_mem='"${VECTOR_MEM:-1800MB}"' -c max_parallel_maintenance_workers=1" psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE INDEX idx_public_docs_embedding ON public_docs USING hnsw (embedding vector_cosine_ops)"'
docker compose exec -T db rm /tmp/server.dump /tmp/restore.list
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "analyze"'
docker compose --profile app build backend
docker compose --profile app run --rm --no-deps backend sh -c 'cd /app && alembic upgrade head'
