#!/usr/bin/env bash
# pipeline/crontab.example을 이 서버의 cron에 등록. 다시 실행하면 이 프로젝트의 줄만 바꿈
# - 새 내용을 끝까지 만든 뒤 등록. 도중에 실패하면 기존 등록을 그대로 둠
set -euo pipefail
cd "$(dirname "$0")/.."
BEGIN='# >>> finance_report'
END='# <<< finance_report'

jobs=$(sed "s|^APP_DIR=.*|APP_DIR=$PWD|" pipeline/crontab.example)
others=$({ crontab -l 2>/dev/null || true; } | sed "/^$BEGIN/,/^$END/d")
printf '%s\n' ${others:+"$others"} "$BEGIN" "$jobs" "$END" | crontab -
crontab -l
