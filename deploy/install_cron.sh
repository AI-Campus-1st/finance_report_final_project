#!/usr/bin/env bash
# pipeline/crontab.example을 이 서버의 cron에 등록. 다시 실행하면 이 프로젝트의 줄만 바꿈
set -euo pipefail
cd "$(dirname "$0")/.."
BEGIN='# >>> finance_report'
END='# <<< finance_report'

{
  { crontab -l 2>/dev/null || true; } | sed "/^$BEGIN/,/^$END/d"
  echo "$BEGIN"
  sed "s|^APP_DIR=.*|APP_DIR=$PWD|" pipeline/crontab.example
  echo "$END"
} | crontab -
crontab -l
