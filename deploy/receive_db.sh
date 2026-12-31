#!/usr/bin/env bash
# PC의 DB를 파일째 받아 서버 DB를 통째로 바꿈 (표준 입력: pg_basebackup tar.gz). 벡터 인덱스를 다시 만들지 않아도 됨
# - 서버의 회원 정보(MEMBER_TABLES)는 저장했다가 바꾼 뒤 되돌림. 회원 수가 다르면 오류로 끝남
# - 바꾸기 전 DB는 볼륨 <db 볼륨>_before에 보관. 확인 뒤 직접 삭제 (docs/ops/data_collection.md 1장)
# - 도중에 실패하면 바꾸기 전 DB로 되돌리고 서비스를 다시 켬. 보관본은 남김
# - PC와 서버의 DB 이미지 버전이 같아야 함 (docker-compose.prod.yml의 db.image)
# 실행: docs/ops/data_collection.md 1장
set -euo pipefail
cd "$(dirname "$0")/.."
MEMBER_TABLES='users sessions login_attempts user_activity_days user_sector_prefs user_sector_signals user_sector_folder user_watchlist user_watchlist_reports llm_usage'
MEMBERS=data/db_backup/members.dump
sql() { docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At'; }
db_ready() { docker compose up -d --wait db </dev/null; }

stage=none  # 실패했을 때 되돌릴 범위: none(없음), stopped(서비스만 멈춤), replacing(DB 파일을 바꾸는 중)
rollback() {
  local code=$?
  [ "$stage" = none ] && exit "$code"
  trap '' HUP PIPE  # SSH 접속이 끊겨서 실패해도 끝까지 되돌림
  set +e
  if [ "$stage" = replacing ]; then
    echo "실패. 바꾸기 전 DB로 되돌림" >&2
    if ! { docker compose --profile app stop </dev/null \
        && docker run --rm -v "$volume:/v" -v "${volume}_before:/b" "$image" bash -c 'set -e; find /v -mindepth 1 -delete; cp -a /b/. /v/' </dev/null; }; then
      echo "되돌리지 못함. 바꾸기 전 DB는 볼륨 ${volume}_before에만 있으므로 지우지 않음" >&2
      exit 1
    fi
    echo "되돌림. 서비스를 확인한 뒤 docker volume rm ${volume}_before 실행 후 다시 시도" >&2
  else
    docker volume rm -f "${volume}_before" >/dev/null  # 복사가 끝나지 않은 보관본. 원래 DB는 바뀌지 않음
  fi
  rm -f "$MEMBERS"
  docker compose --profile app up -d </dev/null
  exit 1
}
trap rollback EXIT

db_ready
project=$(docker compose config --format json </dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')
image=$(docker compose config --images db </dev/null | head -1)
volume=${project}_db_data
docker volume inspect "$volume" >/dev/null
if docker volume inspect "${volume}_before" >/dev/null 2>&1; then
  echo "이전 보관본 ${volume}_before가 남아 있어 중단" >&2
  exit 1
fi

stage=stopped
docker compose --profile app stop frontend backend </dev/null  # 저장하는 동안 가입하지 못하게 먼저 중지
members=0
if [ "$(echo "select to_regclass('public.users') is not null" | sql)" = t ]; then
  members=$(echo 'select count(*) from users' | sql)
  umask 077
  docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --data-only '"$(printf -- '-t public.%s ' $MEMBER_TABLES)" </dev/null > "$MEMBERS"
  echo "회원 ${members}명 저장"
fi
docker compose --profile app stop </dev/null

docker volume create "${volume}_before" >/dev/null
docker run --rm -v "$volume:/v" -v "${volume}_before:/b" "$image" cp -a /v/. /b/ </dev/null
stage=replacing
docker run --rm -i -v "$volume:/v" "$image" bash -c 'set -e; find /v -mindepth 1 -delete; tar xzf - -C /v; chown -R postgres:postgres /v; chmod 700 /v'

db_ready
# 비밀번호는 서버 .env 값으로 바꿈 (값을 출력하지 않음)
docker compose exec -T db sh -c 'printf "ALTER ROLE \"%s\" PASSWORD '"'%s'"';\n" "$POSTGRES_USER" "$POSTGRES_PASSWORD" | psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"' </dev/null
docker compose --profile app run --rm --no-deps -T backend sh -c 'cd /app && alembic upgrade head' </dev/null

if [ -s "$MEMBERS" ]; then
  # 받은 DB에 시험용 회원이 있으면 섞이지 않도록 비우고 서버 회원만 넣음
  echo "TRUNCATE $(echo $MEMBER_TABLES | tr ' ' ',')" | sql
  docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --data-only --single-transaction --exit-on-error' < "$MEMBERS"
  restored=$(echo 'select count(*) from users' | sql)
  [ "$restored" = "$members" ] || { echo "회원 수가 다름: 저장 $members, 복원 $restored" >&2; exit 1; }
  rm "$MEMBERS"
  echo "회원 ${restored}명 복원"
fi
stage=none
docker compose --profile app up -d </dev/null
