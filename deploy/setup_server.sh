#!/usr/bin/env bash
# 새 서버(Ubuntu)에서 한 번 실행: Docker 설치, 메모리 부족 대비 스왑 4GB
# 실행: bash deploy/setup_server.sh  (끝나면 다시 접속해야 docker 명령을 sudo 없이 사용)
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
fi
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"

if [ "$(swapon --show --noheadings | wc -l)" -eq 0 ]; then
  sudo fallocate -l 4G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
fi

free -h; df -h /; docker --version
