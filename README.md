# 산업·종목 분석 리포트 서비스

- 공시, 주가, 뉴스, 재무, 애널리스트 의견을 온톨로지로 연결해 산업·종목 분석 리포트를 보여 주는 서비스
- 명세서: [docs/masterplan.md](docs/masterplan.md)에서 필요한 문서 확인
- 서비스 주소: https://3-35-201-175.sslip.io
- 기반 코드: [스톡냥이(stock_nyange)](https://github.com/AI-Campus-1st/stock_nyange)의 수집·생성 파이프라인, 챗봇, 뉴스, 애널리스트 의견, 관심 종목 기능

## 구현 상태

`develop`에 병합된 코드 기준. 서버 운영 검증과 선택 기능은 별도 표시

| 구분 | 내용 | 상태 |
| --- | --- | --- |
| 수집 | DART 공시·재무제표·감사의견, 시세·지수, 금리, 보도자료, 애널리스트 의견, 관리종목 | 구현 |
| 가공 | 급변일 탐지, 공시 유형 판정, 분할·병합 판정, 업종 대장주·트렌드 | 구현 |
| 생성 | 애널리스트 의견 요약, 챗봇 검색 자료 임베딩 | 구현 |
| 온톨로지 | 개체·관계·규칙 정의와 사건 5종 추출(유상증자, 전환사채, 최대주주 변경, 감자, 회사분할) | 구현 |
| 분석 규칙 | 24개 산업군의 수익률·사건·재무 계산과 분석 규칙 8종 | 구현 |
| 리포트 생성 | 시장 1건과 산업군 24건의 내용 선정, 이슈 수집, 문장 작성·검사 및 기본 문장 대체 저장 | 구현 |
| 자동 생성 | `news` 주기로 리포트 생성·저장, 같은 기준일의 중복 생성 방지 | 구현. 서버 수집·생성 실행과 운영 검증은 [이슈 59](https://github.com/AI-Campus-1st/finance_report_final_project/issues/59) |
| 화면 | 홈의 오늘의 리포트와 관심 업종, 시장 본문과 산업군 본문, 당일·최근 1개월 분석과 문장별 근거, 산업군 24개 흐름과 지난 리포트, 관심 종목과 계정 | 구현 |
| 산업군 리포트 | 요약·분석·근거와 산업 흐름 차트, 사건, 이슈, 대표 기업 재무비율, 감사의견, 애널리스트 의견, 확인할 점 표시 | 구현 |
| 챗봇 | 리포트 상세 API와 공용 근거 조회, 리포트 기준 질문·추천 질문, 공시 조건 검색 및 출처 표시 | 구현 |

### 선택 기능

| 기능 | 상태 | 담당 |
| --- | --- | --- |
| RPT-06 종목 리포트 | 종목 리포트 공유, 업종 내 순위·재무 비교, 감사·증권사 의견, 주가 차트와 비슷한 사례 구현 | 안현우 |
| RPT-07 관계 보기 | 오늘의 리포트와 산업군 리포트의 산업군·회사·사건·근거 연결 그림 구현 | 한도윤 |
| DAT-06 주가 움직임과 공시·이슈 연결 | 급변일 연결 적재와 종목 리포트 차트 구현 | 안현우 |
| CAL-01 금융 캘린더, DAT-08 일정 수집 | 기준금리, 소비자물가지수, 휴장, 만기일, 실적발표, 배당락의 월별 달력 구현 | 미정 |
| GEN-07 일정 전 움직임 | 다가온 일정의 10거래일 전부터 시세 기준일까지의 변화를 시장·산업군·종목 리포트에 반영 | 미정 |
| DAT-07 사건 이후 주가 변화 계산 | 1·5·20·60거래일 계산, 중앙값 조회와 종목 리포트 비슷한 사례 표시 구현 | 안현우 |

기능별 동작은 기능 명세서, 담당은 작업분담 참고 ([명세서 안내](docs/masterplan.md))

## 폴더 구조

```text
backend/      FastAPI API 서버와 테스트
frontend/     React + Vite 화면 (PWA)
pipeline/     수집(collect), 가공(process), LLM 생성(llm), 실행 진입점(run_all.py)
deploy/       EC2 배포 스크립트와 HTTPS 설정
migrations/   Alembic DB 마이그레이션
shared/       용어 사전 CSV, 금융 일정 CSV, 온톨로지 정의(ontology.json)
tests/        파이프라인 테스트
docs/         명세서. masterplan.md부터 읽음
data/         수집 원본과 로그 (git 제외)
```

## 실행 방법

준비물: Python 3.12, Node.js 22, Docker Desktop. 명령은 저장소 루트에서 PowerShell로 실행

1. 환경 변수 파일 생성 후 `POSTGRES_USER`, `POSTGRES_PASSWORD`, API 키 입력

   ```powershell
   Copy-Item .env.example .env
   ```

2. 패키지 설치

   ```powershell
   python -m venv .venv
   .venv\Scripts\python -m pip install -r backend/requirements.txt -r pipeline/requirements.txt
   .venv\Scripts\python -m pip install --no-deps -r pipeline/requirements-nodeps.txt
   npm --prefix frontend ci
   ```

3. DB 시작, 테이블 생성, 용어 사전 적재

   ```powershell
   docker compose up -d --wait
   .venv\Scripts\python -m alembic upgrade head
   .venv\Scripts\python pipeline/collect/load_raw.py glossary
   ```

   - DB 포트는 5432. 스톡냥이 DB 컨테이너가 켜져 있으면 포트가 겹치므로 먼저 중지
   - `migrations/`는 빈 DB 기준. 스톡냥이 DB에는 실행하지 않음

4. 데이터 준비. 둘 중 하나 선택

   - 개발·화면 확인: 팀원에게 덤프 파일을 받아 복원 (아래 "로컬 데이터 준비"). API 키 없이 가능
   - 새로 수집: API 키 필요. 주기별 단계는 `pipeline/run_all.py`의 `STEPS` 참고
     - 첫 시세 수집은 시작일을 지정해 먼저 실행 (`krx_daily_prices.py` 첫머리 설명 참고)
     - 공시는 2021-12부터 받으므로 DART 하루 호출 한도 때문에 여러 날 걸림

   ```powershell
   .venv\Scripts\python pipeline/run_all.py --schedule weekly
   .venv\Scripts\python pipeline/run_all.py --schedule daily
   .venv\Scripts\python pipeline/run_all.py --schedule news
   ```

5. 서버와 화면 실행 (터미널 2개). 접속 주소는 http://localhost:5173

   ```powershell
   .venv\Scripts\python -m uvicorn app.main:app --app-dir backend --env-file .env --port 8000
   ```

   ```powershell
   npm --prefix frontend run dev
   ```

## 로컬 데이터 준비

수집을 마친 팀원의 DB를 덤프 파일로 받아 새 DB에 복원하는 방법. 위 실행 방법의 3번까지 마친 뒤 진행

- 필요한 공간: 덤프 파일 약 0.9GB, 복원한 DB 약 4.5GB (2026-12-28 기준)
- 덤프에는 뉴스 본문 등 외부 자료가 있으므로 팀 안에서만 전달. 저장소가 공개이므로 커밋, Issue·PR 첨부, 공개 링크 금지
- 회원 정보(`users`, `sessions` 등)와 `glossary`는 덤프에 넣지 않음. 용어 사전은 3번에서 CSV로 적재

받는 사람: `data/db_backup` 폴더를 만들어 덤프를 `finance.dump` 이름으로 두고 실행. 표가 비어 있는 새 DB에서 한 번만 실행

```powershell
docker compose cp data/db_backup/finance.dump db:/tmp/finance.dump
docker compose exec db sh -c 'pg_restore -U $POSTGRES_USER -d $POSTGRES_DB --data-only --no-owner --single-transaction --exit-on-error /tmp/finance.dump'
docker compose exec db rm /tmp/finance.dump
```

- 중간에 실패하면 전체가 취소되므로 원인을 고친 뒤 처음부터 다시 실행

주는 사람: 덤프 생성

```powershell
New-Item -ItemType Directory -Force data/db_backup
docker compose exec db sh -c 'pg_dump -U $POSTGRES_USER -d $POSTGRES_DB -Fc -Z 1 --data-only --no-owner --no-privileges -t public.raw_* -t public.mart_* -t public.stock_sectors -f /tmp/finance.dump'
docker compose cp db:/tmp/finance.dump data/db_backup/finance.dump
docker compose exec db rm /tmp/finance.dump
```

복원 확인: 표별 행 수와 기간을 기획안 5-1과 비교

```powershell
'select count(*), min(rcept_dt), max(rcept_dt) from raw_disclosures' | docker compose exec -T db sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB'
```

덤프만으로 되지 않는 것

- 매일 수집을 이어서 실행: 수집 단계는 DB가 아니라 `data/raw/`의 원본 파일로 이어 받을 위치를 정함. `pipeline/collect/restore_state.py`를 먼저 실행하면 DB 기준으로 이어받기 기록을 만듦. 서버 수집 방법은 데이터 수집 문서 2장
- 업종 대장주·트렌드 재계산(`sector_trend.py`): KRICS 업종 파일 필요. 시세 파일은 `restore_state.py`가 DB에서 만듦
  - KRICS 파일은 담당자가 한국거래소 정보데이터시스템에서 중분류별 `.xls` 24개를 직접 내려받아 `data/raw/krx/krics/`에 저장 (자동 수집 금지)
- 사건, 리포트, 챗봇 검색 자료(`events`, `reports`, `public_docs` 등): 덤프에 없음. 받은 뒤 채우는 방법은 데이터 명세서 11장. 문장 작성과 임베딩에는 `OPENAI_API_KEY` 필요 (비용 발생)

## 테스트

```powershell
.venv\Scripts\python -m pytest tests -q
.venv\Scripts\python -m pytest backend -c backend/pytest.ini -q
npm --prefix frontend run build
```

## 참고

- 코드 주석의 기능 번호(`HOM-01` 등)는 기능 명세서 2장 기준 ([명세서 안내](docs/masterplan.md))
- API 키는 `.env`에만 저장. 수집 데이터는 커밋 금지
- 미래에셋증권 리서치 게시판, 시세, 뉴스 등 외부 자료는 공개 배포 전 이용 조건 확인 필요
