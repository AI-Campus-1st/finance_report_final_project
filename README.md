# 산업·종목 분석 리포트 서비스

- 공시, 주가, 뉴스, 재무, 애널리스트 의견을 온톨로지로 연결해 산업·종목 분석 리포트를 보여 주는 서비스
- 기획안: [docs/기획안.md](docs/기획안.md)
- 기반 코드: [스톡냥이(stock_nyange)](https://github.com/AI-Campus-1st/stock_nyange)의 수집·생성 파이프라인, 챗봇, 뉴스, 애널리스트 의견, 관심 종목 기능

## 구현 상태

| 구분 | 내용 | 상태 |
| --- | --- | --- |
| 수집 | DART 공시·재무제표·감사의견, 시세·지수, 금리, 보도자료, 애널리스트 의견, 관리종목 | 구현 |
| 가공 | 급변일 탐지, 공시 유형 판정, 분할·병합 판정, 업종 대장주·트렌드 | 구현 |
| 생성 | 오늘의 뉴스 카드, 애널리스트 의견 요약, 챗봇 검색 자료 임베딩 | 구현 |
| 화면 | 홈(오늘의 뉴스, 관심 업종 뉴스), 애널리스트 의견, 관심 종목, 업종 대장주 비교, 챗봇, 계정 | 구현 |
| 온톨로지 | 사건 5종 추출(유상증자, 전환사채, 최대주주 변경, 감자, 회사분할) | 구현 |
| 온톨로지 | 주가 움직임과 공시·이슈 연결, 근거 경로 | 예정 |
| 리포트 | 오늘의 리포트, 산업군·종목 리포트 생성과 화면 | 예정 |
| 분석 규칙 | 24개 산업군의 수익률·사건·재무 계산과 규칙 7종 (`pipeline/process/sector_rules.py`) | 구현 |

## 폴더 구조

```text
backend/      FastAPI API 서버와 테스트
frontend/     React + Vite 화면 (PWA)
pipeline/     수집(collect), 가공(process), LLM 생성(llm), 실행 진입점(run_all.py)
migrations/   Alembic DB 마이그레이션
shared/       용어 사전 CSV
tests/        파이프라인 테스트
docs/         기획안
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
   docker compose up -d
   .venv\Scripts\python -m alembic upgrade head
   .venv\Scripts\python pipeline/collect/load_raw.py glossary
   ```

   - DB 포트는 5432. 스톡냥이 DB 컨테이너가 켜져 있으면 포트가 겹치므로 먼저 중지
   - `migrations/`는 빈 DB 기준. 스톡냥이 DB에는 실행하지 않음

4. 데이터 수집 (주기별 단계는 `pipeline/run_all.py`의 `STEPS` 참고)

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

## 테스트

```powershell
.venv\Scripts\python -m pytest tests -q
.venv\Scripts\python -m pytest backend -c backend/pytest.ini -q
npm --prefix frontend run build
```

## 참고

- 코드 주석의 `F-`, `SCR-`, `POP-`, `CMP-` 번호와 `docs/tech_spec.md`, `docs/data_spec.md`, `screen_spec` 표기는 스톡냥이 저장소 문서 기준
- API 키는 `.env`에만 저장. 수집 데이터는 커밋 금지
- 미래에셋증권 리서치 게시판, 시세, 뉴스 등 외부 자료는 공개 배포 전 이용 조건 확인 필요
