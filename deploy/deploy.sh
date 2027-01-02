#!/usr/bin/env bash
# 최신 코드 반영: 내려받기, 이미지 빌드, 마이그레이션, 재시작, 상태 확인
# 실행: bash deploy/deploy.sh [브랜치]  (기본 main)
set -euo pipefail
cd "$(dirname "$0")/.."
BRANCH=${1:-main}

git fetch origin
git checkout "$BRANCH"
git pull --ff-only origin "$BRANCH"

# 메모리가 작은 서버에서 동시에 빌드하지 않도록 하나씩 진행
for service in backend frontend pipeline; do
  docker compose --profile app --profile batch build "$service"
done
docker compose up -d --wait db
docker compose --profile app run --rm --no-deps backend sh -c 'cd /app && alembic upgrade head'
docker compose --profile app up -d --remove-orphans
docker compose --profile app restart caddy  # Caddyfile만 바뀐 배포에서는 up이 caddy를 다시 시작하지 않음
docker image prune -f >/dev/null

SITE=$(grep -E '^SITE_ADDRESS=' .env | cut -d= -f2-)
for _ in $(seq 1 30); do
  if curl -fsS "https://$SITE/api/health"; then
    echo; echo "배포 완료: https://$SITE"
    exit 0
  fi
  sleep 4
done
echo "2분 안에 응답 없음. docker compose --profile app logs --tail 50 확인" >&2
exit 1
