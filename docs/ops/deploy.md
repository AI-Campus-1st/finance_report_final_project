# 서버(EC2) 배포

- 실행 파일: `docker-compose.yml`, `docker-compose.prod.yml`, `deploy/`. 구성은 [기술 명세서](../spec/technical_spec.md) 2장
- 서버 명령은 저장소 폴더에서 실행. `<IP>`는 서버의 고정 IP, `<키.pem>`은 접속 키 파일
- 2026-12-29에 EC2(Ubuntu 26.04, 2코어, 메모리 4GB, 디스크 48GB)에 처음 배포
- 범위는 서비스 실행까지. 데이터를 옮기고 수집하는 방법은 [데이터 수집](data_collection.md)

## 1. 서버 준비 (AWS 콘솔)

| 항목 | 값 | 이유 |
|---|---|---|
| 운영체제 | Ubuntu 24.04 이상 (x86_64) | 스크립트가 Ubuntu 기준 |
| 메모리 | 4GB 이상, 권장 8GB | DB, 벡터 인덱스, 매일 수집을 함께 실행 |
| 디스크 | 40GB 이상 | DB 약 11GB, 이미지, 수집 원본 |
| 고정 IP | Elastic IP 연결 | 재시작해도 주소와 인증서 유지 |
| 보안 그룹 | 80, 443은 전체 허용. 22는 팀 IP만 | DB 포트(5432)는 열지 않음 |

- 로그인 쿠키가 HTTPS에서만 저장되므로 `http://<IP>` 접속으로는 로그인할 수 없음
- 도메인이 없으면 IP의 점을 `-`로 바꾼 `sslip.io` 주소 사용. 예: `1.2.3.4` → `1-2-3-4.sslip.io`

## 2. 코드와 환경 변수

서버에서 실행

```bash
git clone https://github.com/AI-Campus-1st/finance_report_final_project.git
cd finance_report_final_project
git checkout develop
bash deploy/setup_server.sh
```

끝나면 접속을 끊었다가 다시 연결. `.env`는 PC에서 직접 전송하고 저장소, 메신저에 올리지 않음

```powershell
scp -i <키.pem> .env ubuntu@<IP>:finance_report_final_project/.env
```

서버에서 `.env`를 열어 아래 값을 바꾸고 `chmod 600 .env` 실행. `COMPOSE_FILE` 줄은 앞의 `#`을 지움

| 이름 | 값 |
|---|---|
| `POSTGRES_PASSWORD` | 서버용으로 새로 만든 긴 값 |
| `SITE_ADDRESS` | 접속 도메인 (`https://` 제외) |
| `COMPOSE_FILE` | `docker-compose.yml:docker-compose.prod.yml` |

- `APP_ENV`, `AUTH_MODE`, `ALLOWED_ORIGINS`, `TRUSTED_PROXIES`, `DATABASE_URL`, `CREATE_TABLES`는 서버용 compose 파일이 정하므로 바꾸지 않아도 됨
- `POSTGRES_USER`, `POSTGRES_DB`는 DB를 옮겨 올 PC와 같은 값으로 둠. 다르면 DB를 옮기는 도중에 실패

## 3. 서비스 시작

```bash
bash deploy/deploy.sh develop
```

- 이후 코드 반영도 같은 명령. 내려받기, 빌드, 마이그레이션, 재시작, 상태 확인을 차례로 실행. 브랜치 이름을 빼면 `main`을 배포
- cron 등록은 바꾸지 않음. `pipeline/crontab.example`이 바뀐 배포 뒤에는 `bash deploy/install_cron.sh`를 다시 실행 ([데이터 수집](data_collection.md) 2장)
- 재부팅이나 SSH 종료 뒤에도 서비스가 유지됨 (`restart: unless-stopped`)

## 4. 문제가 생겼을 때

| 증상 | 확인 |
|---|---|
| 인증서 오류 | `docker compose --profile app logs caddy`. 80, 443 개방과 `SITE_ADDRESS`의 IP 확인 |
| 로그인이 유지되지 않음 | `https://`로 접속했는지, 주소가 `SITE_ADDRESS`와 같은지 확인 |
| 메모리 부족 | `free -h`, `docker stats --no-stream` |
