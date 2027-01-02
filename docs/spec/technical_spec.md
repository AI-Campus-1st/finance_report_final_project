# 기술 명세서

- 작성일: 2026-12-30
- 근거: [기능 명세서](functions.md), [기획안](../plan/proposal.md), 이 저장소 develop `f196d8f`, [스톡냥이](https://github.com/AI-Campus-1st/stock_nyange) develop `d0c3e57`
- "(제안)" 표시 항목은 팀 확정 전

## 1. 설계 방향

스톡냥이의 구조를 그대로 사용: 배치가 계산과 문장 작성을 끝내 DB에 저장하고, 백엔드는 저장된 값을 조회하고, 화면은 API 응답을 표시. 종목 리포트(RPT-06)와 관심 종목 종합 리포트(WAT-03)만 백엔드가 요청을 받을 때 생성하고, 종목 리포트의 현재가와 핵심 지표, 관심 종목의 현재가는 저장하지 않고 외부에서 조회

### 1-1. 스톡냥이 구조에 추가한 것

| 구분 | 추가 | 재사용 |
|---|---|---|
| 서버, 컨테이너 | EC2용 `docker-compose.prod.yml`의 `caddy` (HTTPS 인증서) | 기존 `docker-compose.yml`의 4개 서비스 |
| DB 표, 열 | 표 9개, 열 6개. 목록은 [데이터 명세서](data_specification.md) 1-1 | 항목별 값은 `reports.body`와 `report_claims.values`(JSONB)에 저장 |
| 외부 패키지 | 없음 | `openai`, `httpx`, `pandas`, `recharts`, `react-router-dom` |
| 환경 변수 | EC2용 `SITE_ADDRESS`, `COMPOSE_FILE`. 하루 한도 `LLM_TOTAL_DAILY_REQUEST_LIMIT`, `SIGNUP_DAILY_LIMIT` | 문장 작성은 `LLM_CHAT_MODEL`, 이슈 수집은 `LLM_NEWS_MODEL` |
| 실행 주기 | 없음 | `news` 주기가 리포트 생성과 급변일 연결을 맡고, `daily`에 이어서 실행 |

### 1-2. 구현 상태

| 구분 | 상태 | 기능 |
|---|---|---|
| 필수 32개 | 구현됨 | 전체. GEN-06의 서버 운영 검증은 14장 |
| 선택 7개 | 구현됨 | RPT-06, RPT-07, CAL-01, GEN-07, DAT-06, DAT-07, DAT-08 |
| 선택 1개 | 구현됨. 기준은 팀 확정 필요 | WAT-03 |

- 남은 작업의 위치와 영향은 14장

## 2. 시스템 구성

```text
외부 API ─> pipeline (cron) ─────────────> PostgreSQL + pgvector
            collect: 수집·적재                     │
            process: 사건, 수익률, 규칙             │ 조회
            llm:     이슈, 문장, 검사, 임베딩        v
                                          backend (FastAPI) ─> frontend (React, nginx)
                                                 │
                                                 ├─> OpenAI API (챗봇 질문)
                                                 └─> 네이버페이 증권 (실시간 시세)
```

| 계층 | 책임 | 하지 않는 일 |
|---|---|---|
| `pipeline/` | 숫자 계산, 규칙 적용, 문장 작성과 검사, 저장 | 사용자 정보 사용 |
| `backend/` | 저장된 리포트 조회, 로그인 확인, 챗봇 답변, 사건 건수와 사건 뒤 수익률의 중앙값 조회, 종목 리포트 생성과 업종 비교, 관심 종목 종합 리포트 생성, 실시간 시세 조회와 핵심 지표 계산 | 시장·산업군 리포트의 수익률·재무 재계산과 문장 생성 |
| `frontend/` | API 응답 표시, 화면 이동 | 투자 판단에 쓰이는 값 계산 |
| `shared/ontology.json` | 개체, 관계, 규칙 이름과 기준 문장, 기준값 | - |

- `backend` 이미지에는 `pipeline/`과 `shared/`가 없음. 재무 계정(`peers.py`)과 증권사 업종명 대응표(`interest.py`)는 양쪽에 같은 값을 두고 `tests/test_sector_rules.py`로 확인
- 서버의 실행 구성은 `Caddy -> nginx -> FastAPI -> PostgreSQL`. Caddy는 HTTPS 인증서를 발급하고 갱신하며, nginx는 화면 파일을 제공하고 `/api`를 백엔드로 전달
- nginx는 `/api` 응답을 120초까지 기다림(`frontend/nginx.conf`의 `proxy_read_timeout`). 챗봇은 질문 1개에 LLM을 최대 5회(8-1) 호출하고 호출마다 30초(`LLM_TIMEOUT_SECONDS`)까지 기다림. 시간을 넘긴 호출은 SDK가 한 번 더 시도하므로 여러 호출이 잇달아 늦으면 120초를 넘을 수 있음
- 구성도와 기술을 선택한 이유는 [아키텍처](architecture.md), 배포 방법은 [배포](../ops/deploy.md)

| 구분 | 사용 기술 |
|---|---|
| 배치 | Python 3.12, pandas 3.1.1, psycopg 3.3.9, openai 3.62.2 |
| 백엔드 | Python 3.12, FastAPI 0.165.0, SQLAlchemy 2.1.9, Pydantic 2.14.4, openai 3.62.2 |
| 화면 | React 18.3.1, react-router-dom 6.30.6, Recharts 3.11.3. 빌드는 Node.js 22, Vite 6.0.7, vite-plugin-pwa 0.21.1 |
| DB | PostgreSQL 16, pgvector. 서버 이미지는 `0.8.7-pg16-bookworm`, 로컬은 `pg16` 태그. 마이그레이션은 Alembic 1.20.1 |
| LLM | `.env.example` 기준 문장과 답변은 `gpt-6-luna`, 임베딩은 `text-embedding-3-small`(1,536차원) |
| 실행 환경 | Docker Compose, Caddy 2, nginx 1.30 |
| 자동 검사 | GitHub Actions, pytest 9.2.0 |

- 배치, 백엔드, 화면의 버전은 스톡냥이와 같음

## 3. 스톡냥이 코드의 재사용

기능별 구현 파일은 기능 명세서 4장의 "관련 코드"를 따름

| 스톡냥이 코드 | 사용하는 곳 |
|---|---|
| `news.py`의 카드 조회, 로그인 확인 구조 | `backend/app/reports.py`, `backend/app/report_detail.py` |
| `sectors.py`의 `personal_sector`, `chosen_sector` | HOM-02. 수정 없이 사용 |
| `NewsCards.jsx`의 조회, 로그인·업종 변경 때 재조회, 오류·빈 상태 | `frontend/src/reports/ReportCards.jsx` |
| `PeersPage.jsx`의 재무비율 표, 기간 버튼, 차트 축·툴팁 | `SectorSections.jsx`, `SectorsPage.jsx`, `TrendChart.jsx` |
| `chat/retrieval.py`의 `Chunk`, `context_block`, `valid_citations`, `source_cards`, `prompts.py`의 `ANSWER_SYSTEM`, `ADVICE_SYSTEM` | CHT-04. `chat/service.py`, `chat/report.py` |
| `analyst.py`의 `months_before` | CHT-05. `chat/events.py` |
| `peers.py`의 재무비율 계산과 업종별 종목 목록, `analyst.py`의 증권사별 최신 의견 | RPT-06. `backend/app/stock_profile.py` |
| `news_brief.py`의 웹 검색 응답 해석, 인용 주소, JSON 해석, 금지 표현, 클라이언트 | GEN-03 ~ GEN-05. `report_issues.py`, `report_common.py`, `report.py` |
| `run_all.py`의 실행 기록, 중복 실행 방지, 실패 시 계속 진행 | GEN-06. `STEPS['news']`에 `build_reports`, `link_price_events` 등록 |

- 계정, 관심 종목, 애널리스트 의견, 용어 사전, 데이터 기준 시점, 자료 수집은 스톡냥이 코드 유지

## 4. 날짜 기준

시세와 공시는 공개 시각이 달라 날짜 3개를 구분

| 이름 | 뜻 | 정하는 방법 | 저장 위치 |
|---|---|---|---|
| `report_date` | 리포트 날짜 | 실행일 (한국 시간) | `reports.report_date` |
| `base_date` | 시세 기준일 | `raw_prices`(출처 `krx`)에서 `report_date`보다 앞선 마지막 거래일 | `reports.base_date` |
| `filing_date` | 공시 기준일 | `raw_disclosures`에서 `report_date`보다 앞선 마지막 접수일 | `reports.body.filing_date` |

휴장일이 없는 주의 실행 결과

| 실행 | `base_date` | `filing_date` | 처리 |
|---|---|---|---|
| 화 | 지난 금 | 월 | 생성 |
| 수 | 월 | 화 | 생성 |
| 목 | 화 | 수 | 생성 |
| 금 | 수 | 목 | 생성 |
| 토 | 목 | 금 | 생성 |
| 일, 월 | 목 | 금 | `base_date`가 직전 리포트와 같아 건너뜀 |

| 자료 | 기준 |
|---|---|
| 하루 움직임, 기간 수익률, 지수, 금리, 재무, 감사의견 | `base_date`까지 |
| 종목 고유 움직임의 같은 시기 공시 | 직전 거래일 ~ `base_date` |
| 사건 건수, 재무 부담의 자금 조달 공시, 상장 위험 공시, 최근 1개월 의견 | `filing_date`까지 |
| 새 공시, 새 사건, 새 업계 의견 | `base_date` 다음 날 ~ `filing_date`. 휴장일이 없으면 직전 거래일 하루 |
| 예정된 일정 | `report_date` 당일부터. 근거 공시는 `report_date` 전날까지 접수된 것만 |
| 일정 전 움직임 | 일정 10거래일 전 ~ `base_date` |

- 최근 1개월: `filing_date`의 1개월 전 날짜보다 뒤이고 `filing_date`까지. 1개월 전 같은 날짜가 없으면 그 달의 마지막 날
- 종목 리포트의 `base_date`는 그 종목의 마지막 KRX 거래일. 거래량이 0인 날은 제외. `filing_date`는 없음

## 5. 파이프라인

### 5-1. 실행 순서 (GEN-06)

| 주기 | 시각 (한국) | 단계 |
|---|---|---|
| `daily` | 매일 06:00 | 시세 → 지수 → 업종 → 보도자료 → 금리 → 투자자별 순매수 → 공시 → 정정된 정기보고서 → 공시 본문 → 사건 → 사건 뒤 수익률 → 금융 일정 → 공시 유형 판정 → 의견 → 업계 의견 요약 → 임베딩. 모두 25단계 |
| `news` | `daily`가 끝난 직후 | 리포트 생성 `build_reports` → 급변일 연결 `link_price_events` |
| `weekly` | 일요일 00:30 | 고유번호, 기업 정보, 재무, 감사의견 |
| `local` | 수동 | KIND 관리종목과 지정 사유를 확인할 감사의견. EC2에서 KIND 접속이 막혀 팀원 PC에서 실행 |

- 단계 목록의 기준은 `pipeline/run_all.py`의 `STEPS`, 시각의 기준은 `pipeline/crontab.example`(UTC)
- `daily`에서 실패한 단계가 있어도 `news` 실행. 다른 `daily`가 실행 중이라 건너뛴 경우(종료 코드 2)에는 실행하지 않음
- 단계마다 시작·종료 시각과 오류를 `pipeline_runs`에 기록. `--only`로 지정한 단계만 다시 실행 가능
- 요청 주소에 든 인증키는 로그와 `pipeline_runs`의 오류에서 `***`로 가림 (`pipeline/collect/safe_log.py`)
- 주기 이름 `news`는 `pipeline_runs.schedule`의 허용 값이라 이름을 바꾸면 마이그레이션이 필요
- 생성 순서: 판단 전체 저장(`rule_findings`), 시장 1건, 기준일 산업군 전체. `sector_rules.load`와 `compute`는 최대 한 번 실행하고, 판단과 리포트가 같은 계산 결과를 사용. 만들 리포트가 없으면 판단도 저장하지 않음
- `report.py`의 날짜 지정 (평가용)
  - 지난 `--report-date`에는 `--base-date`가 필요하고, `--base-date`만 지정할 수 없음. `--base-date`는 `--report-date`보다 앞서야 함
  - 지난 날짜이거나 `--base-date`를 지정하면 이슈를 수집하지 않음

| 상황 | 처리 |
|---|---|
| 같은 `base_date`의 `generated` 리포트가 있음 | 건너뜀. `--force`면 다시 생성 |
| 같은 날 다시 생성 | 같은 `report_id`의 내용을 교체 (`uq_reports_day`) |
| 판단 저장 실패 | 리포트는 계속 생성. 단계는 실패로 기록 |
| LLM 오류 또는 검사 2회 실패 | 기본 문장으로 저장(`data_only`)하고 다음 리포트 진행. 단계는 실패로 기록 |
| 이슈 수집 실패 | 이슈를 빈 목록으로 두고 계속 진행. 로그에 기록 |
| 일정 조회 실패 | 일정을 빈 목록으로 두고 계속 진행. 단계는 실패로 기록 |
| 마지막 공시 적재 뒤 사건 추출이 끝나지 않음 | 추출하지 못한 사건을 0건으로 저장하지 않도록 리포트를 생성하지 않고 중단. 단계는 실패로 기록. `extract_events`를 실행한 뒤 다시 생성 |

### 5-2. 산업군 값과 규칙 (GEN-01, GEN-02)

`pipeline/process/sector_rules.py`. 규칙 버전 `sector-rules-v6`

- 시장·산업군 기간 수익률은 검증된 KRX 기준가격 대비 등락률을 거래일별로 연결. 기준가격이 없는 거래일은 기존 보정 규칙 적용

| 위치 | 내용 |
|---|---|
| `load(conn, base_date, filing_date)` | 사건, 상장 위험 공시, 의견은 `filing_date`까지, 나머지는 `base_date`까지 조회. `filing_date`가 없으면 `base_date` 사용 |
| `compute` | 최근 1개월, 이전 12개월, 최근 6개월 사건 기간을 `filing_date` 기준으로 계산 |
| `recent_report` | 재무 부담과 실적 전환에 쓸 보고서 선택. 3분기, 반기, 1분기 순서로 확인해 산업군 종목의 90%(`REPORT_COVERAGE`) 이상이 제출한 첫 보고서를 사용하고, 없으면 최근 사업연도 사업보고서 사용 |
| `reclassified_stocks` | 손익 재분류의 영향이 있는 회사. 바로 앞 보고서의 누적 영업이익에 최근 3개월을 더한 값과 이번 누적의 부호가 올해나 전년에서 다르면 해당. 1분기보고서와 사업보고서를 쓸 때, 앞 보고서가 없을 때, 두 보고서의 연결·별도 기준이 다를 때는 확인하지 않음. 실적 전환 판단에는 사용하지 않음 |
| `report_period` | 보고서의 표시 이름. 문장, 표, 챗봇이 같은 이름 사용 |
| `listing_risk.py`의 `listing_states`, `split_solved` | 상장 위험 공시의 단계 판정과, 남은 사유와 해소된 사유의 구분. 아래 참고. 해소된 사유는 `compute` 결과의 `listing_solved`에 담아 직전 리포트와 비교할 때만 사용 |
| `audit_unknown` | 해당 사업연도 감사의견이 없거나 "확인 불가"인 회사 수 |
| 규칙의 이름과 기준 | `shared/ontology.json`의 `name`, `criteria`, `thresholds`. 계산식은 `sector_rules.py` |

- 규칙의 기준을 화면에 표시할 문장은 `criteria`. 기준값은 `report_common.py`의 `CRITERIA`가 `thresholds`에서 채움. 문장 작성 LLM에는 전달하지 않음
- 분기·반기보고서의 손익은 연초부터의 누적 금액, 부채와 자본은 그 분기 말 잔액 사용
- 90%는 누적 영업이익이 있는 종목으로 셈. 제출 기한 전이거나, 수집이 덜 됐거나, 누적 금액을 적재하지 않은 DB에서는 이전 보고서로 판단
- 고른 보고서가 없는 회사와 결산월이 달라 기간이 다른 회사는 두 규칙에서 제외

**상장 위험의 단계 판정** (`pipeline/process/listing_risk.py`)

최근 12개월 공시를 접수번호 순서로 읽어 종류마다 마지막 단계만 사용. 조회한 시세(최근 220일) 동안 거래가 하루도 없던 회사의 상장폐지와 회생절차는 36개월(`halted_months`)까지 사용

| 종류 | 단계 | 제외 |
|---|---|---|
| 상장폐지 | 사유 발생, 심사 대상 결정, 상장폐지 기준 해당 결정, 이의신청, 개선기간 부여, 상장폐지 결정, 결정에 대한 가처분 신청 | 심사 대상 제외, 상장 유지, 사유 해소 |
| 회생절차 | 개시 신청, 개시 결정, 회생계획 인가, 폐지 | 종결, 신청 기각, 취하 |
| 횡령·배임 | 본문의 "자기자본대비(%)"가 5% 이상. 뒤의 공시에 비율이 없으면 앞 공시의 값 사용 | 무혐의, 무죄, 불송치. 일부만 해당하거나 재판이 이어지면 유지 |
| 불성실공시 | 지정 공시 본문의 누계 벌점이 10점 이상 | 지정 예고, 유예 |

- "상장적격성 실질심사 결과 안내"는 제목에 결과가 없어 본문에서 "상장폐지기준에 해당한다고 결정"을 확인. 이의신청이 남은 단계라 상장폐지 결정과 구분
- 사유 추가나 절차 안내만 나온 공시는 더 진행된 단계를 되돌리지 않음
- 사용하지 않는 공시: 주가·시가총액 미달 우려 안내, 신주인수권·우선주의 상장폐지, 자진 상장폐지와 시장 이전, 자회사의 공시. 정정 공시는 제목에 자회사 표시가 빠지는 경우가 있어 본문의 "자회사인", "종속회사인"도 확인
- `base_date`의 시세가 없는 회사는 상장폐지가 끝난 것으로 보고 제외. 시세가 있고 거래량이 0이면 `not_traded`가 참
- 한계: 횡령·배임 금액을 적지 않은 공시는 판단하지 못함. 거래가 없던 기간이 220일보다 짧은 회사는 앞 단계의 공시가 12개월을 넘으면 그 뒤 공시만으로 판정. 제목과 본문의 정해진 표현으로 판정하므로 거래소가 표현을 바꾸면 놓칠 수 있음

### 5-3. 내용 선정 (RPT-01, RPT-02)

| 파일 | 내용 |
|---|---|
| `report_market.py` | `major_events`, `new_opinions`: `base_date` 다음 날 ~ `filing_date`의 공시와 업계 의견 |
| `report_market.py` | `opinion_headline`: 새 업계 의견이 있으면 `mart_analyst_summaries`의 `headline`. 그 의견을 포함하고 `filing_date` 뒤의 의견은 포함하지 않은 최신 요약만 사용 |
| `report_sector.py` | `new_events`: 새 사건 공시. `events`와 `raw_disclosures`를 접수번호로 연결 |
| `report_sector.py` | `analyst_opinions`: `filing_date`까지 최근 1개월의 의견 |
| `report_market.py`, `report_sector.py` | `report_events`: 다가온 시장 일정과 시가총액이 큰 회사 5개의 일정 (5-10) |
| `report_changes.py` | `load`: 저장된 직전 판단과 이번 판단의 비교. `select`: 리포트에 넣을 회사 선택. 아래 참고 |
| `report_common.py` | `group_claims`: 판단을 규칙별로 묶어 최대 7개. 사건 집중은 제외 |
| `report_common.py` | `report_facts`: 챗봇이 읽을 사실 목록 `facts` |

- `facts`: 문장 작성에 쓴 값과 기본 분석 문장에 다음을 추가한 문자열 목록. 백엔드에 같은 계산을 다시 만들지 않기 위해 저장
  - 시장: 24개 산업군의 하루 중앙값 순위, 최근 1개월 시장 대비 순위
  - 산업군: 사건 종류별 이전 12개월 월평균, 최근 1개월 사건 공시 합계, 새 사건 공시, 감사의견 확인 불가 회사 수, 확인할 점
  - 공통: 직전 리포트와 달라진 회사와 비교하지 않은 규칙 (`change_lines`)
- 문장 작성 LLM에는 `facts` 전체가 아니라 `body_lines`와 `claim_lines`만 전달. 사건 공시의 월평균은 전달하지 않음

**직전 리포트와 비교** (`pipeline/llm/report_changes.py`)

- 비교 대상: `rule_findings`에서 `base_date`와 `filing_date`가 모두 앞선 마지막 판단. 휴장일과 생성하지 못한 날은 그 전 판단과 비교
- 산업군이 아니라 종목코드로 비교. 산업군은 이번 판단의 값 사용
- 새 공시인지는 직전 `filing_date` 뒤에 접수됐는지로 확인. 재무 부담의 정기보고서는 직전 `base_date` 뒤에 접수된 것
- `rule_version`이 다르면 전체를 비교하지 않음. `report_name`이 다르면 재무 부담과 실적 전환을, `fiscal_year`가 다르면 감사 위험을 비교하지 않음
- 조회나 비교에 실패하면 `changes`를 `null`로 저장하고 리포트는 그대로 생성. 실행 결과에 실패 항목으로 표시

### 5-4. 이슈 수집 (GEN-03)

`pipeline/llm/report_issues.py`. 호출 방식과 응답 해석은 `news_brief.py`의 공통 함수 사용

```json
{"text": "이슈 1문장", "sectors": ["반도체 및 디스플레이"], "companies": ["가상전자"],
 "sources": [{"title": "기사 제목", "url": "https://...", "publisher": "매체"}]}
```

| 항목 | 기준 |
|---|---|
| 개수 | 이슈 최대 3개, 이슈마다 출처 최대 3개 |
| 문장 | 100자 이하, 금지 표현 없음, 주가·지수의 등락률 없음 |
| 출처 | 웹 검색이 찾은 주소 목록(`url_citation`, `web_search_call.action.sources`)에 있는 `http(s)` 주소만. `utm_*` 값은 빼고 비교 |
| `sectors`, `companies` | `stock_sectors`에 있는 이름만 |
| 실패 | 1회 다시 시도하고, 다시 실패하면 빈 목록 |

- 이슈는 분석 문장과 `facts`에 넣지 않고 `body.issues`에만 저장
- 모델은 `LLM_NEWS_MODEL`, 없으면 `LLM_CHAT_MODEL`

### 5-5. 문장 작성과 검사 (GEN-04, GEN-05)

`report_common.py`의 `write`, `check`, `save`. 프롬프트 버전 `report-v6`

```text
build (코드) -> draft -> write (LLM) -> check (코드) -> save
                            ^               │ 실패: 이유를 붙여 1회 재작성
                            └───────────────┘ 다시 실패: default_written (data_only)
```

- 여러 산업군을 묶은 문장(산업 동반 움직임)은 저장할 때 문장에 나온 산업군의 근거만 고름 (`match_evidence`)
- 공시가 늘었다거나 평소와 비교한 문장은 거부 (`SURGE_WORD`). "많다"처럼 정해진 표현이 아니면 놓칠 수 있음
- 분기·반기보고서로 판단한 실적 전환을 기간 없이 쓰면 거부 (`check_profit_period`)
- 상장 위험 회사를 저장된 사유와 다르게 쓰거나, 결정 전인데 상장폐지가 결정됐다고 쓰거나, 횡령·배임 혐의를 혐의 표시 없이 쓰면 거부 (`check_listing`)
- 예정된 일정은 `body_lines`의 "예정된 일정" 줄로 전달. 이 줄이 있으면 요약 1개에 가장 가까운 주요 일정과 움직임을 쓰게 하고, "선반영"은 금지 표현으로 거부. 기본 문장으로 저장한 리포트의 요약에는 일정이 없음
- 실행당 LLM 호출: 문장 작성 5~10회, 웹 검색 5~10회. 토큰 수는 문장 작성만 `reports.usage`에 저장
- 한계: 2자 이하 회사 이름은 "항목에 없는 이름" 검사에서 제외됨. 해석이 타당한지는 판정하지 못하므로 사람 평가 필요

### 5-6. 사건 추출 (DAT-03)

`pipeline/process/disclosure_events.py`. 규칙 버전 `events-v2`, 저장 형식은 데이터 명세서 6-3

- 전체 공시에서 다시 계산해 접수번호 기준으로 갱신하고, 더 이상 나오지 않는 사건은 삭제
- 정정 공시는 같은 회사·종류의 기존 사건에 연결. 최초제출일, 직전 정정일, 5일 안에 접수된 최초 공시, 핵심 값의 순서로 찾음
- 정정 공시에서 핵심 값이 모두 비면 철회로 보고 `withdrawn_on`에 접수일 저장
- 철회 뒤에 본문 없는 정정 공시가 오면 `withdrawn_on`을 유지하고, 값이 다시 채워진 정정 공시가 오면 `NULL`로 되돌림

### 5-7. 종목 리포트 (RPT-06)

`backend/app/stock_reports.py`. 배치가 아니라 `POST /api/reports/stocks/{code}`를 받을 때 생성. 규칙 버전 `stock-price-v4`. LLM을 호출하지 않으며 `status`는 항상 `data_only`

1. 종목코드와 그 종목의 마지막 KRX 거래일로 저장된 리포트를 찾아 있으면 번호 응답
2. 없으면 PostgreSQL 트랜잭션 잠금을 얻은 요청 한 건만 생성. 나머지 요청에는 202와 `Retry-After: 2` 응답
3. 종가와 등락률은 `backend/app/stock_prices.py`의 `price_facts`가 계산
4. `backend/app/stock_profile.py`의 `stock_profile`이 계산한 업종 비교와 공개 자료를 `body.profile`에 저장
5. `backend/app/stock_summary.py`의 `stock_summary`가 최근 공시, `profile`의 재무 비교, 같은 `base_date`의 시장 리포트와 종목이 속한 산업군 리포트를 읽어 요약 최대 3줄 작성. 날짜가 다른 리포트가 여러 건이면 `report_date`가 가장 늦은 1건 사용

| 요약 줄 | 사용하는 값 | 값이 없을 때 |
|---|---|---|
| 종목 등락 | KRX 기준가격 등락률과 `median_1d`의 차이, 최근 20거래일 등락률 | 기준가격이나 `median_1d`가 없으면 `price_facts`의 등락률 문장 |
| 종목 공시 | `raw_disclosures`에서 `base_date`까지 최근 1개월의 공시 중 제목이 `MAJOR`에 맞는 공시 | 실적 줄 사용 |
| 종목 실적 | `profile.financial`의 매출 성장률, 영업이익률과 업종 중앙값의 차이 | 있는 값만 사용. 둘 다 없으면 줄을 만들지 않음 |
| 업종 | 시장 리포트의 `body.sectors`에서 그 업종의 `median_1d`, `excess_1m`, 산업군 리포트의 이슈 1개 | 있는 값만 사용. 둘 다 없으면 줄을 만들지 않음 |

- 3줄이 되지 않으면 `price_facts`의 문장으로 채움
- 시장 리포트는 업종의 값을 읽는 데만 사용하고, 지수와 시장 이슈는 요약, `facts`, `issues`에 넣지 않음
- 공시나 실적 줄은 `report_claims`에도 저장 (6-3)
- 예정된 일정은 요약에 넣지 않고 `body.calendar`와 `facts`에 저장 (5-10)
- 이슈는 `companies`에 종목 이름이 있는 이슈를 먼저 고르고, 없으면 첫 번째 이슈 사용. 고른 이슈는 출처와 함께 `body.issues`에 저장

| 등락률 | 계산 방법 | 기준가격이 없을 때 |
|---|---|---|
| 기준 거래일 | `raw_prices.source_change_pct`. 전날 종가가 아니라 KRX 기준가격 대비 | 직전 거래일 종가와 비교하고 "가격 조정은 반영하지 않았어요" 표시. 변화가 30.10%를 넘으면 등락률 대신 확인할 수 없다는 문장 |
| 최근 20거래일 | 거래일마다 종가를 `reference_price`로 나눈 값을 20일치 곱함 | 하루라도 없으면 등락률 대신 확인할 수 없다는 문장 |

- 기준가격은 분할·병합·권리락을 반영해 거래소가 정한 그날의 비교 가격. 저장 조건은 데이터 명세서 12장
- 시세가 21거래일보다 적으면 최근 20거래일 문장을 만들지 않음

| `profile` 항목 | 계산 방법 |
|---|---|
| 시가총액 순위 | `base_date`까지의 가장 늦은 `stock_sectors`에서 같은 시장·업종의 종목을 찾고, `base_date`의 `raw_prices.market_cap`(`source = 'krx'`)이 큰 순서로 계산. 시가총액이 같으면 종목코드 순서. 그날 시가총액이 없는 종목은 순위와 `ranked_count`에서 제외 |
| 재무 비교 | `base_date`까지 제출된 이 종목의 가장 늦은 사업보고서와 같은 사업연도의 매출 성장률, 영업이익률, 부채비율. 같은 시장·업종의 다른 종목 중앙값과 차이, 표본 수를 계산. 금융은 제외 |
| 감사의견 | `base_date`까지 제출된 가장 늦은 사업보고서의 당기 의견, 감사인, 강조사항 |
| 애널리스트 의견 | `base_date`까지 나온 증권사별 최신 의견. 저장 값 `바이`, `홀드`, `셀` 그대로 사용 |

- 중복 방지: `uq_reports_stock_day`(종목코드, 시세 기준일)
- `body.profile`이 없는 이전 리포트는 상세를 조회할 때 같은 함수로 계산. 저장된 `body.profile`은 다시 계산하지 않음
- 규칙 버전이 다르거나 `body.price_basis_complete`, `body.market_basis_complete` 중 하나가 참이 아닌 리포트는 상세와 챗봇이 조회할 때 `corrected_stock_view`가 등락률과 요약을 다시 계산. 리포트 번호는 같고 저장된 행은 바꾸지 않음
- 상세 화면의 차트(5-8)와 비슷한 사례(5-9)는 리포트에 저장하지 않고 열 때마다 조회
- 재무비율 계산은 `peers.py`의 `ratios_from_rows`, 의견 분류는 `analyst.py`의 `stock_opinions` 사용

현재가와 핵심 지표 (`backend/app/stock_quote.py`)

- `GET /api/reports/{report_id}/quote`를 받을 때 네이버페이 증권에서 조회해 계산. 주소, 유효 시간, 계산식은 데이터 명세서 3-6
- 받은 값은 백엔드 프로세스의 메모리에 두고 유효 시간 동안 다시 요청하지 않음. 외부 요청은 한 번에 1건만 보내고 5초까지 기다림. 받지 못하면 10초 뒤의 요청부터 다시 시도
- 외부 응답을 기다리기 전에 DB 연결을 반환
- 응답 형식이 바뀌어 읽지 못한 경우도 받지 못한 것으로 처리하고 로그에 기록
- `reports`에 저장하지 않고 챗봇에 전달하지 않음
- 관심 종목 목록의 현재가는 `watchlist.py`가 같은 파일의 `live_quotes`로 조회. 유효 시간 안의 재사용은 등록한 종목 구성이 같은 요청끼리만 적용

### 5-8. 급변일과 같은 시기의 자료 연결 (DAT-06)

`pipeline/process/event_links.py`. 이슈를 그날 저장한 리포트에서 읽으므로 `news` 주기에서 리포트 생성 다음에 실행

| 항목 | 기준 |
|---|---|
| 대상 기간 | 마지막 KRX 거래일까지 60일. `--start`, `--end`로 다른 기간 지정 |
| 급변일 | `price_jumps.py`의 `find_jumps`. 판정 조건은 기능 명세서 DAT-06. 직전 120거래일 중 수익률이 100개 이상 있어야 판정 |
| 분할·병합·권리락 | `mart_price_adjust_events`, pykrx 수정주가로 다시 찾은 조정일(`price_adjust_events.py`), 주식 수와 주가가 반대 비율(±10%)로 바뀐 날 |
| 공시 | 접수 시각이 직전 거래일 15:30 뒤 ~ 급변일 15:30. 접수 시각이 없으면 직전 거래일 ~ 급변일에 접수된 공시 모두 |
| 이슈 | 직전 거래일 다음 날 ~ 급변일의 시장·산업군 리포트에서 `companies`에 그 종목 이름이 있고 출처가 있는 이슈. 같은 문장은 가장 늦은 리포트의 1건 |

- 대상 기간의 기존 행을 지우고 다시 저장하므로 반복 실행해도 중복되지 않음
- 연결된 자료가 없는 급변일은 저장하지 않으며 화면에도 표시되지 않음
- 조회는 `backend/app/stock_timeline.py`의 `stock_timeline`. 리포트의 `base_date`까지 730일의 시세와 이동평균, 60일의 연결 자료를 상세 응답의 `timeline`(7-2)에 추가

차트의 이동평균 (`chart_prices`)

- 5·20·60·120·200거래일의 원 종가 평균. 표시 기간보다 앞선 시세까지 최대 700거래일을 읽어 계산. 거래량이 0인 날은 제외
- 분할·병합·권리락일부터 거래일 수를 다시 셈. 거래일 수가 부족한 이동평균은 `null`
- 조정일은 `mart_price_adjust_events`에서 조회. 이 표는 수동으로 적재하므로 표에 없는 날은 `price_adjustment`가 시세로 판정

| 시세의 상태 | 조정으로 보는 조건 |
|---|---|
| 기준가격 있음 | 기준가격이 직전 거래일 종가와 0.3% 넘게 다름. 그 이하는 호가 단위로 맞춘 차이로 판단. 상장주식수가 1% 넘게 반대 방향으로 바뀌었으면 분할이나 병합, 아니면 `other` |
| 기준가격 없음 | 종가가 직전 거래일보다 30.10% 넘게 바뀌고 상장주식수가 1% 넘게 반대 방향으로 바뀐 날만 분할이나 병합 |

### 5-9. 사건 뒤 수익률 (DAT-07)

`pipeline/process/event_returns.py`. `daily` 주기에서 사건 추출 다음에 실행

| 항목 | 기준 |
|---|---|
| 대상 | 철회하지 않았고 종목코드가 있는 사건 |
| 기준일 | 거래일 15:30 이후에 접수된 공시는 그날, 그 전에 접수됐거나 접수 시각이 없는 공시와 휴일 공시는 직전 거래일. 기준일의 KRX 종가에서 시작 |
| 기간 | 기준일 뒤 1·5·20·60거래일. 종료일의 시세가 아직 없는 기간은 저장하지 않음 |
| 종목 수익률 | `sector_rules.py`의 `daily_returns`로 구한 하루 수익률의 복리 |
| 제외 | 기간 안에 시세 공백, 거래정지, 가격제한폭 초과, `mart_price_adjust_events`의 분할·병합·권리락이 있는 종목 |
| 산업군 수익률 | 기준일 이전의 가장 늦은 `stock_sectors`로 정한 산업군의 가중 평균. 가중치는 기준일의 시가총액이고 공시 종목도 포함. 산업군 자료가 없거나 유효한 종목이 2개보다 적으면 `NULL` |
| 비교 종목 | 같은 기간에 유효한 KOSPI·KOSDAQ 종목 중 공시 종목을 뺀 전체의 중앙값 |

- `daily`는 최근 65거래일의 사건을 지우고 다시 계산. 새 DB는 `python pipeline/process/event_returns.py --backfill`로 전체 이력을 한 번 계산
- 표본 수와 중앙값은 저장하지 않고 `backend/app/event_returns.py`가 조회할 때 계산. 비교 종목 값이 있고 종료일이 기준 날짜 이하인 사건만 사용
- 비슷한 사례: 리포트의 `base_date`까지 이 종목이 낸 사건을 종류별로 가장 최근 1건씩 고르고, 고른 공시는 모든 표본에서 제외

### 5-10. 금융 캘린더 (CAL-01, GEN-07, DAT-08)

`pipeline/process/financial_calendar.py`. `daily` 주기의 `update_calendar` 단계가 `calendar_events`를 통째로 교체

1. `shared/financial_calendar.csv`에서 시장 일정을 읽음
2. 거래일 목록을 만듦. 지난 거래일은 `raw_indicators`의 `KS11` 날짜, 그 뒤는 한국 휴장일이 아닌 평일
3. 최근 60일 공시 중 제목이 아래에 해당하고 아직 읽지 않은 원문을 DART에서 받아 날짜 추출. 자회사의 공시는 제외
4. 배당락일, 만기일, 일정 10거래일 전 날짜(`run_up_from`)를 거래일 목록으로 계산해 저장

| 공시 | 읽는 항목 | 조건 |
|---|---|---|
| 결산실적공시예고 | 결산실적 공시예정일 | - |
| 기업설명회(IR)개최 | 일시 | 개최 목적에 "실적 발표"가 있고, 날짜가 정기보고서 제출 기한(5월 15일, 8월 14일, 11월 14일. 휴장일이면 다음 거래일) 안. 1~3월은 모두 |
| 현금·현물배당결정, 주식배당결정, 배당을 위한 주주명부폐쇄(기준일)결정 | 배당기준일 | - |

- 정정 공시는 원문의 "정정관련 공시서류제출일"로 같은 회사, 같은 제목의 이전 공시를 찾아 날짜를 대신함
- 읽은 결과는 `data/raw/dart/calendar.jsonl`에 저장하고 다시 요청하지 않음. 원문이 없던 공시만 다음 실행에 다시 요청
- 원문 요청은 공시 수집과 같은 코드(`dart_disclosures_collect.py`의 `run_stage`)를 사용하므로 인증키 2개와 하루 한도를 함께 씀
- 원문을 `raw_disclosures.body`에 넣지 않음. 넣으면 챗봇 검색 자료로 임베딩됨

| 상황 | 처리 |
|---|---|
| 일부 공시를 요청하지 못함 | 공식 일정과 읽은 공시까지 저장하고 단계는 실패로 기록. 다음 실행에 이어서 요청 |
| 파일의 한국 휴장일이 30일 안에 끝남 | 저장한 뒤 단계를 실패로 기록해 다음 해 일정이 필요하다고 알림 |

일정 전 움직임 (GEN-07)

- 대상: `event_date`가 `report_date` 이후이고 `run_up_from`이 `base_date`보다 앞선 일정
- 지수와 국고채 3년 금리: `run_up_from`과 `base_date`의 값 비교. 한 날이라도 값이 없으면 `null`
- 시장·산업군 리포트의 회사와 산업군: `sector_rules.py`의 `period_return`과 `weighted`. 산업군 기간 수익률과 같은 방법
- 종목 리포트: 거래일마다 종가를 `reference_price`로 나눈 값을 곱함. 하루라도 `reference_price`가 없으면 `null`

알려진 한계

- 잠정실적을 먼저 공시하고 며칠 뒤 여는 기업설명회도 목적이 실적 발표이면 실적발표로 표시
- 실적발표와 배당락은 공시가 나온 뒤에 표시되므로 먼 날짜의 일정은 적음
- 만기일은 코스피200 선물·옵션의 월물 기준. 위클리 옵션은 제외

### 5-11. 관심 종목 종합 리포트 (WAT-03)

`backend/app/watchlist_report.py`. `POST /api/me/watchlist/report`를 받을 때 생성. 고르는 기준과 화면 순서는 기능 명세서 WAT-03

1. 가장 최근 시장 리포트의 `report_date`, `base_date`, `filing_date`가 저장된 종합 리포트와 모두 같으면 저장된 리포트 응답
2. 다르면 회원별 PostgreSQL 트랜잭션 잠금을 얻어 생성. 동시에 온 요청은 앞 요청이 끝날 때까지 기다린 뒤 같은 리포트 응답
3. 회원의 행을 새 리포트로 교체. 이전 행의 `filing_date`로 새 공시의 첫날을 정함

| 값 | 자료 |
|---|---|
| 등락률 | 종목 리포트와 같은 `price_facts`. 마지막 거래일이 `base_date`가 아니면 거래 없음 |
| 지수, 산업군 중앙값, 이슈 | 시장 리포트와 같은 날의 산업군 리포트의 `body`. 다시 계산하지 않음 |
| 새 공시 | `raw_corp_codes`의 고유번호로 찾은 `raw_disclosures`. 사건 여부는 `events`이고 철회된 사건은 제외 |
| 상장 위험, 감사 위험, 재무 부담, 실적 전환 | `base_date`와 `filing_date`가 같은 `rule_findings`. 그날 판단이 하나도 없으면 "이 날짜의 판단 자료가 아직 없어요" 표시 |

- 제목과 요약 3줄은 코드가 작성. LLM을 호출하지 않음
- 같은 보도자료인지는 기호, 공백, 부제를 뺀 제목으로 비교. 표현이 다르면 2건으로 표시됨

## 6. 데이터

### 6-1. 사용하는 표

| 용도 | 표 | 쓰는 곳 |
|---|---|---|
| 리포트 | `reports`, `report_claims` | 배치가 저장, 백엔드가 조회. 종목 리포트는 백엔드가 저장 |
| 사건 | `events` | 배치가 저장, 백엔드가 조회(CHT-05, RPT-06, WAT-03) |
| 판단 | `rule_findings` | 배치가 저장, 백엔드가 조회(CHT-05, WAT-03) |
| 금융 일정 | `calendar_events` | 배치가 저장, 양쪽에서 조회(CAL-01, GEN-07) |
| 급변일 연결, 사건 뒤 수익률 | `event_links`, `event_returns` | 배치가 저장, 백엔드가 조회(RPT-06) |
| 산업군 구성 | `stock_sectors` | 배치가 저장, 양쪽에서 조회 |
| 회원 | `users`, `sessions`, `login_attempts`, `user_sector_prefs`, `user_sector_signals`, `user_sector_folder`, `user_watchlist`, `user_watchlist_reports`, `user_activity_days`, `llm_usage` | 백엔드 |
| 챗봇 검색 | `public_docs`, `glossary` | 배치가 저장, 백엔드가 조회 |
| 실행 기록 | `pipeline_runs` | 배치가 저장, 백엔드가 조회(COM-03) |
| 원본과 계산 자료 | `raw_*`, `mart_*` | 배치. `raw_prices`, `raw_disclosures`, `raw_corp_codes`, `raw_financials`, `raw_audit_opinions`, `raw_analyst_opinions`, `raw_press_releases`, `raw_indicators`, `mart_sector_trend`, `mart_price_adjust_events`는 백엔드도 조회 |

- `events`, `event_returns`, `raw_disclosures`, `raw_press_releases`, `public_docs`는 백엔드에 ORM 모델을 두지 않고 SQL로 조회
- `raw_news`는 산업군별 뉴스 수(7-3)에 사용
- 10장의 API가 추가로 조회하는 표: `news_briefs`, `mart_analyst_summaries`

### 6-2. `reports.body`

| 항목 | 시장 | 산업군 | 내용 |
|---|---|---|---|
| `market` | O | - | 지수, 금리, 투자자별 순매수, 시장 수익률. 투자자별 순매수는 LLM 입력과 `facts`에 넣지 않음 |
| `sectors` | O | - | 24개 산업군의 하루 중앙값, 1·3·6개월 수익률과 시장 대비 차이 |
| `trend` | - | O | 산업군의 하루 중앙값, 1·3·6개월 수익률, 시장 대비 차이, 종목 중앙값 |
| `events` | O | O | 시장: 큰 회사의 주요사항보고서 목록. 산업군: 사건 종류별 최근 1개월 건수와 월평균 |
| `new_events` | - | O | 새 사건 공시의 회사, 사건 종류, 접수번호, 제목, 날짜 |
| `leaders`, `fiscal_year` | - | O | 시가총액 상위 5개의 재무 값과 기준 사업연도 |
| `audit_unknown` | - | O | 감사의견을 확인할 수 없는 회사 수 |
| `audit_unknown_companies` | - | O | 확인할 수 없는 회사의 종목코드와 회사명 목록 |
| `analyst` | O | O | 증권사, 발표일, 대상, 의견 |
| `analyst_headline` | O | - | 업계 의견 한 줄 요약 또는 `null` |
| `watch` | - | O | 확인할 점 최대 3개 |
| `issues` | O | O | 5-4의 형식 |
| `changes` | O | O | 직전 리포트와 달라진 회사 (5-3). 직전 판단이 없으면 `null`. 이 항목을 추가하기 전에 만든 리포트에는 없음 |
| `calendar` | O | O | 예정된 일정과 일정 전 움직임 (5-10). 이 항목을 추가하기 전에 만든 리포트에는 없음 |
| `filing_date` | O | O | 공시 기준일 |
| `facts` | O | O | 챗봇이 읽는 사실 목록. 조회 API 응답에서는 제외 |

- 값이 없으면 항목을 빼지 않고 `null` 또는 빈 목록 저장
- 종목 리포트의 항목은 `stock_name`, `close`, `facts`, `issues`, `calendar`, `profile`, `price_basis_complete`, `market_basis_complete`. `profile`의 값은 `facts`에 없어 챗봇이 읽지 않음. 차트와 비슷한 사례는 `body`에 없음
- 화면 개발용 예시(`tests/fixtures/report_market.json`, `report_sector.json`)에는 저장할 때 추가하는 `facts`가 없음. 예시 리포트에서 챗봇을 열면 리포트 근거 대신 조건 조회와 검색으로 답함

### 6-3. `report_claims`

| 열 | 내용 |
|---|---|
| `text`, `tone`, `rule`, `seq` | 분석 문장, 긍정·부정·중립, 규칙 키, 순서 |
| `values` | `{rule_name, criteria, count, items}`. `rule_name`과 `criteria`는 리포트를 만들 때의 규칙 이름과 기준 문장. `items`는 시가총액이 큰 순서로 최대 5개. 실적 전환은 `to_profit`, `to_loss`, `reclassified`(손익 재분류 영향이 있는 회사 이름 전체), 감사 위험은 `reasons`, 상장 위험은 `reasons`와 `not_traded` 추가 |
| `evidence` | 최대 5개. 아래 형식 |

| `evidence.type` | 항목 |
|---|---|
| `disclosure` | `rcept_no`, `title`, `stock_code`, `stock_name`, `sector_name`. 재무 부담의 자금 조달 공시는 `event_type` 추가 |
| `price` | `date`, `previous_date`, `stock_code`, `stock_name`, `sector_name`. 산업 동반 움직임은 `change` 추가. 종목 고유 움직임의 등락률은 `values.items`의 `change` 사용 |
| `analyst_opinion` | `broker`, `post_id`, `published_at`, `sector_name`. 종목 의견은 `stock_code`, `stock_name` 추가 |

- `sector_name`은 관계 보기(RPT-07)에서 회사를 산업군에 연결할 때 사용. 이 항목을 추가하기 전에 만든 리포트와 종목 리포트에는 없음
- 종목 리포트의 등락률 문장은 규칙 키 `stock_price_change`, `values`는 `{rule_name, change}`, 근거는 문장마다 `price` 1건. 공시나 실적 문장은 `stock_highlight`, `values`는 `{rule_name}`, 근거는 `disclosure` 최대 5건
- 종목 리포트의 `price` 근거는 `date`, `stock_code`, `stock_name`, `close`, `change`, `method`와 아래 항목. 화면은 `method`에 따라 비교 대상을 다르게 표시

| `method` | 계산 | 추가 항목 |
|---|---|---|
| `krx_reference` | 기준 거래일, KRX 기준가격 대비 | `reference_price` |
| `raw_close` | 기준 거래일, 직전 거래일 종가 대비 | `previous_date`, `previous_close` |
| `krx_chain` | 최근 20거래일, 기준가격 등락률 연결 | `previous_date`, `previous_close` |

## 7. API

오류 형식은 `{"error": {"code", "message"}}`

- DB에 연결하지 못하면 모든 API가 5초 안팎에 503 `DB_UNAVAILABLE` 응답. `GET /api/health`도 DB 연결을 확인

| 주소 | 로그인 | 응답 |
|---|---|---|
| `GET /api/reports/today` | 선택 | 홈 카드 2개 |
| `GET /api/reports/{report_id}` | 산업군·종목만 필요 | 리포트 상세 |
| `GET /api/reports?sector_name=&limit=30` | 필요 | 지난 리포트 목록, 최신순. `limit`은 1~30. 항목은 홈 카드(7-1)와 같음 |
| `POST /api/reports/stocks/{code}` | 필요 | 종목 리포트 번호. 같은 종목을 생성 중이면 202와 `{"report_id": null}` |
| `GET /api/reports/{report_id}/similar-cases` | 필요 | 종목 리포트의 비슷한 사례 (7-5) |
| `GET /api/reports/{report_id}/quote` | 필요 | 종목 리포트의 현재가와 핵심 지표 (7-7) |
| `GET /api/me/watchlist/quotes` | 필요 | 등록한 종목의 현재가와 등락률 (7-7) |
| `GET /api/stocks/search?q=&offset=` | 불필요 | 최신 업종표의 종목 중 이름이나 코드가 일치하는 종목을 시가총액 순으로 50개씩, 일치하는 전체 수는 `total`. `q`가 없으면 전체 종목 |
| `GET /api/reports/event-returns?event_type=&as_of=` | 필요 | 사건 종류 1개의 기간별 수익률 (7-5). 화면에서는 호출하지 않음 |
| `GET /api/market/indices` | 불필요 | 코스피·코스닥의 종가, 변화율, 최근 20거래일 종가 |
| `GET /api/calendar?month=YYYY-MM` | 불필요 | 그 달의 금융 일정 (7-6) |
| `GET /api/sectors/overview` | 불필요 | 24개 산업군의 흐름 |
| `GET /api/sectors/news-counts` | 불필요 | 산업군별 최근 1개월 뉴스 수 |
| `GET /api/me/sector-folder` | 필요 | 즐겨찾기에 추가한 산업군 이름 목록, 추가한 순서 |
| `PUT·DELETE /api/me/sector-folder/{sector_name}` | 필요 | 즐겨찾기에 추가, 삭제. 이미 같은 상태여도 204. 목록에 없는 산업군을 추가하면 404 `SECTOR_NOT_FOUND` |
| `POST /api/me/watchlist/report` | 필요 | 본인의 관심 종목 종합 리포트(5-11)와 `changed`(만든 뒤 관심 종목이 바뀌었는지). 등록한 종목이 없으면 `report`가 `null`, 시장 리포트가 없으면 404 `REPORT_NOT_READY` |
| `POST /api/chat` | 필요 | 답변. 요청은 `question`, `report_id`, `web_search`. 응답의 `links`는 화면을 띄워 달라는 질문, 주가와 금융 일정 답변에만 값이 있음(8-3) |
| `DELETE /api/chat/history` | 필요 | 이 로그인 세션의 대화 삭제. 대화가 없어도 204. 하루 질문 수는 줄이지 않음 |

스톡냥이에서 가져온 API. 응답 형식은 같고, 수료한 회원만 쓰던 관심 종목 API를 로그인한 회원이 모두 사용

| 구분 | 주소 |
|---|---|
| 계정 | `POST /api/auth/signup`, `login`, `logout`, `GET /api/me/account`, `PUT /api/me/password`, `DELETE /api/me` |
| 관심 업종 | `GET /api/sectors`, `GET·PUT /api/me/sector` |
| 관심 종목 | `GET·POST /api/me/watchlist`, `DELETE /api/me/watchlist/{code}`, `GET /api/me/watchlist/sector-trends`, `GET /api/analyst/stocks/{code}` |
| 그 밖 | `GET /api/chat/history`, `GET /api/glossary`, `GET /api/data-status` |

### 7-1. 홈 카드

```json
{
  "market": {"report_id": 11, "kind": "market", "sector_name": null, "report_date": "2026-12-30", "base_date": "2026-12-28",
             "headline": "...", "summary": ["..."], "suggested_questions": ["...", "...", "..."]},
  "sector": null,
  "sector_trend": {"sector_name": "통신 서비스", "return_1m": 1.2, "excess_1m": -0.4, "return_3m": 2.0, "excess_3m": 0.1,
                   "return_6m": 3.1, "excess_6m": -1.0}
}
```

- `market`: `report_date`가 오늘 이하인 가장 최근 시장 리포트. 없으면 `null`
- `sector`: `personal_sector`, `chosen_sector` 순서로 찾아 리포트가 있는 첫 산업군의 최신 리포트. 시장 리포트와 날짜가 같지 않아도 표시. 산업군 1건의 생성이 실패한 날에 직전 리포트를 보여 주기 위함
- `sector_trend`: 둘 다 리포트가 없을 때만 값이 있음. `chosen_sector`의 값을 최신 시장 리포트의 `body.sectors`에서 조회
- 비로그인이면 `sector`와 `sector_trend` 모두 `null`
- 리포트 제공 산업군 목록은 백엔드에 두지 않고 `reports`에 리포트가 있는지로 판단. 산업군 목록은 기준일 분류에서 조회

### 7-2. 리포트 상세

- 홈 카드의 항목에 `status`, `body`(`facts` 제외), `claims`, `timeline` 추가
- 종목 리포트의 `body.profile` 형식은 데이터 명세서 7-3
- `timeline`: 종목 리포트만 값이 있고 나머지는 `null`. `prices`는 `{date, open, high, low, close, ma5, ma20, ma60, ma120, ma200, adjustment}` 목록이며 `adjustment`는 `split`, `merge`, `rights`, `other` 또는 `null`. `open`, `high`, `low`는 원천 값이 없거나 0이면 `null`. `moves`는 `{date, change, links}` 목록이며 최근 급변일부터 정렬
- `links`: 데이터 명세서 12장의 `evidence`에 `link_id`, `rcept_no`, `report_id`를 추가한 값. 공시를 이슈보다 먼저 정렬
- `claims`: `claim_id`, `seq`, `text`, `tone`, `rule`, `rule_name`, `criteria`, `values`, `evidence`
- `rule_name`과 `criteria`는 `values`에 저장된 값. 두 값이 없는 이전 시장·산업군 리포트는 `null`이고, 화면은 `ClaimList.jsx`의 `RULE_NAMES`로 규칙 이름만 표시. 종목 리포트는 `criteria`가 항상 `null`
- 종목 리포트의 등락률을 다시 계산하면(5-7) `claim_id`는 같은 순서의 저장된 번호를 쓰고, 저장된 문장이 없으면 음수
- 공시 원문 주소와 접수일은 화면에서 접수번호로 만듦: `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=<접수번호>`, 접수일은 앞 8자리

### 7-3. 산업군 흐름

- 응답: `report_date`, `base_date`, `sectors`. 산업군마다 `sector_trend`와 같은 값에 최신 리포트 번호 `report_id`(없으면 `null`) 추가
- 최신 시장 리포트의 `body.sectors`를 사용하고 다시 계산하지 않음
- `GET /api/market/indices`: `[{code, name, date, value, change, closes}]`. `raw_indicators`의 `KS11`, `KQ11` 종가. `change`는 전 거래일 대비 변화율(%), `closes`는 오래된 날부터. 종가가 2일보다 적은 지수는 제외
- `GET /api/sectors/news-counts`: `{news_from, news_to, counts: {산업군 이름: 기사 수}}`. `raw_news`의 최신 날짜부터 1개월 안의 기사 중 기관명에 그 산업군 종목 이름이 있는 기사 수. 한 기사에 같은 산업군 종목이 여러 개 나와도 1건. 화면에서 최근 관심순을 골랐을 때만 호출

### 7-4. 오류

| 상황 | 응답 |
|---|---|
| 없는 리포트 (상세, 챗봇) | `404 REPORT_NOT_FOUND` |
| 비로그인으로 산업군·종목 리포트나 지난 리포트 조회 | `401 UNAUTHORIZED` |
| 리포트가 없는 산업군의 지난 리포트 | 빈 목록 |
| KRX 시세가 없는 종목의 종목 리포트 | `404 STOCK_PRICE_NOT_FOUND` |
| 종목 리포트가 아닌 번호로 비슷한 사례, 현재가 조회 | `404 REPORT_NOT_FOUND` |
| 실시간 시세를 받지 못함 | `502 QUOTE_UNAVAILABLE` |
| 사건 5종이 아닌 `event_type` | `422 INVALID_EVENT_TYPE` |
| 하루 질문 수를 넘음 | 회원의 한도는 `429 RATE_LIMITED`, 서비스 전체의 한도는 `429 SERVICE_LIMIT_REACHED` |
| 한 IP의 하루 가입 수를 넘음 | `429 RATE_LIMITED` |

### 7-5. 비슷한 사례

```json
{
  "as_of": "2026-12-28",
  "cases": [{"event_type": "유상증자", "event_date": "2026-12-01", "rcept_no": "20261201000001",
             "periods": [{"days": 1, "sample_count": 120, "sector_sample_count": 0,
                          "stock_median": -0.5, "sector_median": null, "control_median": 0.1}]}],
  "notice": "지난 기록이며 앞으로의 주가를 뜻하지 않아요"
}
```

- 값은 형식을 보여 주는 가상 값. 수익률 단위는 %
- `as_of`: 리포트의 `base_date`. `cases`는 최근 사건부터 정렬
- `sector_sample_count`: 산업군 수익률이 있는 표본 수. 표본이 없는 기간은 `periods`에서 빠짐
- `GET /api/reports/event-returns`의 응답은 `event_type`, `as_of`, `periods`, `notice`. `as_of`를 비우거나 미래 날짜를 넣으면 오늘 날짜 사용

### 7-6. 금융 캘린더

```json
[{"event_date": "2027-01-14", "kind": "rate_kr", "title": "한국 기준금리 결정", "stock_code": null, "rcept_no": null}]
```

- 날짜, 시장 일정, 회사 일정 순서. `kind`는 데이터 명세서 12장. 회사 일정만 `stock_code`와 `rcept_no`가 있음
- `month`의 형식이 다르거나 없으면 422
- 응답은 로그인과 관계없이 같음. 관심 종목은 화면이 `GET /api/me/watchlist`의 `code`와 `stock_code`를 비교해 강조

### 7-7. 현재가와 핵심 지표

```json
{
  "price": 176500, "change": -4600, "change_pct": -2.54, "status": "closed", "as_of": "2026-12-30T20:00:00+09:00",
  "market_cap": 1031868174312000, "source_url": "https://m.stock.naver.com/domestic/stock/005930/total",
  "metrics": {"per": 5.55, "pbr": 1.9, "roe": 34.24, "dividend_yield": 3.35, "eps": 31809, "bps": 92903, "dividend": 5913,
              "earnings_basis": "2026.09", "dividend_basis": "2025.12"}
}
```

- 금액 단위는 원, `change_pct`, `roe`, `dividend_yield`는 %, `per`, `pbr`는 배
- `status`: `open`(장 중), `closed`(장 마감), `halted`(거래정지)
- `metrics`: 실적을 받지 못하면 `null`. 계산할 수 없는 지표와 출처에 없는 값도 `null`
- `GET /api/me/watchlist/quotes`: 회원이 등록한 종목의 `{종목코드: {price, change, change_pct, status, as_of}}`. 값의 뜻은 위와 같음. 시세가 없는 종목은 빠지고, 등록한 종목이 없으면 빈 객체

## 8. 챗봇

### 8-1. 처리 순서

`report_id`가 없으면 최신 시장 리포트를 기본으로 사용. 굵은 부분은 사용할 리포트가 있을 때만 실행하며, 시장 리포트가 1건도 없으면 모두 건너뜀

바로 앞 답변의 목록에 남은 항목이 있고 "나머지 보여 줘"처럼 이어 보기만 요청하면 1번 뒤에 바로 목록의 다음 부분으로 답변(8-3)

1. 질문 길이 확인, **`report_id`가 있으면 그 리포트 조회(없으면 404, 질문 수 차감 전), 없으면 최신 시장 리포트 조회**, 하루 질문 수 차감
2. 뜻만 묻는 질문이면 용어 사전으로 답변
3. 질문 분류(LLM). **분류 지시문 뒤에 `event_filter`, `finding_filter`, `financial_filter`, `price_filter`, `schedule_filter`, `open_pages` 항목을 추가. `report_id`가 있으면 리포트 이름, 없으면 24개 산업군 이름과 `sectors` 항목(최대 2개)도 추가**
4. **`open_pages`가 유효하고 매매 권유가 아니면 화면 링크(8-3)로 답변.** 금융과 무관한 질문과 앱 사용법은 고정 문구로 답변
   - **금융 일정, 회사의 주가, 회사 하나나 두 곳의 재무 값, 공시 뒤 주가를 묻는 질문은 여기서 표를 조회해 답변(8-3)**
5. **`finding_filter`가 유효하고 매매 권유나 특정 회사 질문이 아니면 저장된 판단(8-3)으로 답변**
6. **리포트 근거로 답변(8-2). 인용한 근거가 없거나 숫자가 근거와 다르면 다음 단계로 진행**
7. **`event_filter`가 유효하고 매매 권유가 아니면 공시 조건 조회(8-3)로 답변. `event_types`에 공시 종류가 있으면 6번보다 먼저 실행**
8. 기존 공시·보도자료 검색과 답변

`report_id`가 없을 때 다른 점

- `sectors`에 있는 산업군의 최신 리포트를 시장 리포트 앞에 근거로 추가. 리포트가 없는 산업군은 시장 리포트의 순위로 답변
- 산업군이 없는 개념 질문과 특정 회사의 공시·매매 질문은 6번을 건너뜀
- 매매 권유 질문에 리포트로 답하지 못하면 8번의 검색으로 진행
- 5번과 7번의 `sector`가 비어 있고 `sectors`가 1개면 그 산업군으로 조회, 2개면 그 단계를 건너뜀. 7번은 `sector`가 `sectors`에 없는 이름일 때도 같음

종목 리포트를 열었을 때 다른 점

- "이 종목의 최근 공시"처럼 최근 공시만 묻는 질문은 2번보다 먼저 확인하고, LLM 없이 그 종목의 최근 1개월 공시를 종류와 관계없이 조회(`events.py`의 `recent_stock_disclosures`)
- 분류 지시문에 종목명과 종목코드, 그 종목의 산업군(`body.profile.position`)을 추가. "이 종목", "이 회사"와 회사를 적지 않은 주가·공시·재무 질문은 그 종목, "이 산업"은 그 산업군을 가리킴
- 분류 결과에 회사가 없어도 질문에 "이 종목", "이 회사"가 있으면 그 종목으로 처리
- 분류 결과의 회사가 질문에는 없고 앞 대화에만 있으면 앞 대화를 빼고 한 번 더 분류(`service.py`의 `_carried_over`). 질문에 "이 회사"나 주가·공시·재무를 뜻하는 말(`STOCK_TOPIC`)이 있을 때만 적용하고, "그 회사"처럼 앞 대화를 가리키는 말(`EARLIER_STOCK`)이 있으면 제외
- 7번은 그 종목의 공시만 조회(8-3), 8번은 리포트의 종목코드로 회사를 찾아 그 회사의 공시로 좁혀 검색
- 다른 회사를 물으면 7번을 건너뛰고 8번에서 그 회사를 검색. 산업군이나 시장 전체를 물으면 5번과 7번에서 그 범위로 조회

공통

- 리포트에는 사건별 회사가 일부만 있으므로, 공시 종류를 지정해 회사 목록이나 건수를 물으면 7번에서 먼저 답함. 종류를 지정하지 않은 건수는 6번에서 답하고, 리포트에 없으면 7번에서 답함
- 평소와의 비교, 산업군 순위, 공시가 늘어난 이유, 공시를 낸 회사의 재무 수치는 `event_filter` 없이 6번에서 답함
- 매매 권유 질문은 6번에서 `ADVICE_SYSTEM`을 사용해 거절 문구를 먼저 표시. `report_id`가 있는데 근거로 답하지 못하면 거절 문구만 표시하고 끝냄
- [일반 정보 찾아보기]의 웹 검색 요청은 리포트를 사용하지 않음
- 분류 결과의 `topic`과 `kind`가 허용 값이 아니면 문자열이 아닌 경우까지 포함해 `finance`와 `fact`로 처리(`guard.py`의 `parse_route`). 질문과 LLM 응답의 NUL 문자는 PostgreSQL에 저장할 수 없어 지움
- 대화 저장, 최근 대화 3개 반영, 업종 관심 신호 적립은 기존 코드 사용. 하루 질문 수를 세는 방법은 12장
- 스톡냥이와 다른 점: 답변은 "~요"체이고, 학습 문항 검색, 회원 점수별 설명 깊이, 문제 풀이 중 잠금이 없음. 정정이 여러 번인 공시는 가장 늦은 정정 공시를 근거에 추가(`retrieval.py`의 `latest_corrections`)

| 질문 | LLM 호출 | 임베딩 |
|---|---|---|
| 용어 뜻 | 0회 | 0회 |
| 앞 목록의 이어 보기 | 0회 | 0회 |
| 화면 링크, 저장된 판단, 금융 일정, 회사의 주가, 회사 하나나 두 곳의 재무 값, 공시 뒤 주가로 답한 질문 | 1회 (분류) | 0회 |
| 리포트로 답한 질문 | 2회 (분류, 답변) | 0회 |
| 리포트에 답이 없어 공시 조건 조회로 답한 질문 | 2회 (분류, 답변 시도) | 0회 |
| 리포트에 답이 없어 검색한 질문 | 3회. 근거 없는 개념 질문은 4회 | 1회 |
| 리포트를 건너뛰고 검색한 질문 | 2회 (분류, 답변). 근거 없는 개념 질문은 3회 | 1회 |

종목 리포트에서 앞 대화의 회사를 빼고 다시 분류하면(8-1) 분류 1회 추가

### 8-2. 리포트 기준 답변 (CHT-04)

`backend/app/chat/report.py`가 리포트를 검색 결과와 같은 `Chunk` 목록으로 바꾸고, `service.py`의 `_report_answer`가 답변 생성

| `source_type` | `content` | 출처 카드 |
|---|---|---|
| `report` | 대상(시장 전체, 산업군 이름, 종목 이름), 시세 기준일, `body.facts`, 하루 중앙값이 가장 높은 산업군과 낮은 산업군, 분석 항목별 목록 범위(전체 개수와 표시한 개수), 증권사 의견 목록. 산업군 리포트는 회사의 소속 산업군도 표시. `body.facts` 중 산업군 수익률에는 산업군 이름을 붙이고, 금리는 직전 값과 현재 값으로 바꿔 표시 | "리포트", 리포트 제목과 날짜. 원문 링크 없음 |
| `disclosure` | 분석 문장과 해당 공시 제목 | "공시", DART 원문 링크. 날짜는 접수번호 앞 8자리 |
| `web` | 이슈 문장 | "웹 검색", 기사 링크. 날짜 없음 |
| `glossary` | 질문에 든 용어의 사전 풀이. 개념 질문일 때만 추가 | "용어 사전" |

- `answer_type`은 `report`. 화면은 기존 답변과 같은 모양으로 표시
- 리포트로 답할 때만 `ANSWER_SYSTEM` 뒤에 `REPORT_RULES` 추가: 기준일과 부호·단위 유지, 일부 회사만 있는 근거로 전체 목록을 답하지 않음, 이슈와 주가의 인과관계를 추측하지 않음
- `numbers_supported`: 답변의 숫자가 인용한 근거에 모두 있는지 확인. "0.007%p 내렸고"처럼 말로 적은 하락은 음수로 바꿔 비교
- 공시의 `source_key`는 접수번호. `public_docs`의 키와 같아 업종 관심 신호 적립(`record_chat_signals`)을 수정 없이 사용
- 예정된 일정은 `body.facts`에 들어 있어 세 종류의 리포트 모두 일정 이름, 날짜, 일정 전 움직임으로 답변 가능
- 종목 리포트는 상세 화면과 같은 `load_report`로 읽으므로 다시 계산한 등락률과 요약에 쓴 값(5-7)을 사용
- `body.facts`가 없는 리포트는 6번을 건너뛰고 다음 단계로 진행

### 8-3. 조건으로 찾는 질문 (CHT-05)

**공시 조건 조회** (`backend/app/chat/events.py`)

```json
"event_filter": {"sector": "배터리 및 전기 장비", "event_types": ["유상증자", "전환사채"], "months": 1}
```

| 값 | 검증 |
|---|---|
| `sector` | 리포트의 `base_date`에 맞는 `stock_sectors`에 있는 이름. 줄여 쓴 이름은 하나로 정해질 때만 인정 (예: "반도체 산업"은 "반도체 및 디스플레이", "IT 산업"은 인정하지 않음). "2차전지", "이차전지"는 "배터리"로 바꿔 비교. 비어 있으면 산업군 리포트는 그 산업군, 시장 리포트는 24개 전체. 종목 리포트는 그 종목을 물으면 그 종목만, 시장 전체를 물으면 24개 전체. 리포트를 열지 않은 질문은 8-1의 `sectors`를 먼저 사용 |
| `event_types` | 사건 5종만 허용. 비어 있으면 5종 전체. 종목 리포트에서 그 종목을 물었는데 비어 있으면 5종 밖의 공시도 뜻하므로 검색으로 진행. DB 값은 `최대주주변경`이고 화면에는 "최대주주 변경"으로 표시. "자금 조달"은 유상증자와 전환사채 |
| `months` | 1~12 (제안). 비어 있으면 1. 종목 리포트에서 그 종목을 묻고 기간을 적지 않으면 분류 지시문에 따라 12 |
| `order` | `amount`이면 금액이 큰 순서. 유상증자(`details.amount`)와 전환사채(`details.face_amount`)만 가능하고, 다른 사건이 있으면 조건 전체를 버림. 종류가 비어 있으면 두 사건 모두 조회 |
| `start_date`, `end_date` | `YYYY-MM-DD`. 있으면 `months` 대신 사용. `end_date`가 없거나 기준일보다 뒤면 기준일까지. 공시 수집 시작일(2021-12-01)보다 앞이거나 순서가 틀리면 조건 전체를 버림 |

- `start_date`, `end_date`의 지시문(`EVENT_DATE_RULES`)은 질문에 달, 날짜, "지난달", "올해" 같은 말이 있을 때만 추가. 날짜가 없는 질문의 지시문은 `chat-v22`와 같음
- 형식이 맞지 않거나 허용 값이 아니면 `event_filter`를 버리고 검색으로 진행
- 조회 조건: 산업군, 사건 종류, 기간(4장의 최근 1개월과 같은 방식), `withdrawn_on`이 없거나 기준일보다 뒤. 지난 달을 물어도 철회 여부는 기준일로 판단
- 기준일은 리포트의 `body.filing_date`. 리포트를 열지 않았으면 최신 시장 리포트의 값, 이 값이 없는 종목 리포트는 `base_date` 사용. 같은 조건의 건수가 산업군 리포트의 `body.events`와 일치
- 답변 문장은 LLM 없이 코드로 작성: 조건과 기간, 전체 건수, 회사 수, 최근 공시 순서의 회사 최대 10개. 종목 리포트의 그 종목 질문은 종목명, 기간, 전체 건수, 최근 공시 최대 10건
- 출처 카드는 회사마다 가장 최근 공시 1건이고 제목 앞에 회사 이름 표시. 종목 질문은 표시한 공시마다 1건. `answer_type`은 `events`
- 금액 순서로 물으면 회사마다 금액이 가장 큰 공시 1건과 금액을 표시. 금액을 읽지 못한 공시는 "금액 확인 불가"로 맨 뒤에 표시
- 0건이면 사용한 조건과 함께 0건으로 답변

**저장된 판단 조회** (`backend/app/chat/findings.py`)

```json
"finding_filter": {"sector": null, "conditions": ["감사 위험", "재무 부담"]}
```

| 조건 이름 | 규칙 | 해당하는 회사 |
|---|---|---|
| 재무 부담 | `financial_burden` | 전체 |
| 감사 위험 | `audit_risk` | 전체 |
| 의견거절, 부적정, 한정 | `audit_risk` | `opinions`에 그 의견이 있음 |
| 계속기업 불확실성 | `audit_risk` | `going_concern`이 참 |
| 상장 위험 | `listing_risk` | 전체 |
| 상장폐지, 회생절차, 횡령·배임, 불성실공시 | `listing_risk` | `reasons`에 그 `kind`가 있음 |
| 실적 전환 | `earnings_turn` | 전체 |
| 흑자 전환, 적자 전환 | `earnings_turn` | `turn`이 같음 |

- 같은 규칙의 조건은 하나라도 맞으면, 다른 규칙의 조건은 모두 맞아야 포함
- `sector`가 비어 있으면 산업군 리포트는 그 산업군, 그 밖에는 전체. "전체"는 산업군 리포트에서도 24개 전체. 줄여 쓴 이름은 공시 조건 조회와 같은 방법으로 인정
- 리포트의 `base_date`와 `body.filing_date`가 같은 판단만 사용. `filing_date`가 없는 리포트는 `base_date`가 같은 마지막 판단 사용. 저장된 판단이 없거나 조건이 맞지 않으면 다음 단계로 진행
- 답변 문장은 LLM 없이 코드로 작성: 회사 수, 조건과 저장된 기준 문장, 기준일, 회사별 값. 값과 출처는 10곳까지(재무 부담이 있으면 5곳) 표시하고, 나머지는 이름만 표시. 전체 산업군에서 60곳을 넘으면 이름 대신 산업군별 회사 수 표시
- 출처 카드는 판단에 쓴 정기보고서와 재무 부담의 가장 늦은 자금 조달 공시. 상장 위험은 사유마다 공시 1건. 제목 앞에 회사 이름 표시. `answer_type`은 `events`

**관심 종목으로 좁히기**

- 질문에 "관심 종목"이 있거나, 앞 질문이 관심 종목을 묻고 이번 질문에 "그중", "거기서", "그 회사"가 있으면 위의 두 조회를 `user_watchlist`의 종목으로 제한
- 관심 종목 목록은 서버에서만 조회하고 LLM에 보내지 않음(답변에 나온 회사 이름은 12장). 지시문(`WATCHLIST_RULES`)에는 관심 종목 조건을 무시하라는 내용만 추가
- 산업군은 질문에 적힌 이름만 사용. `sectors`는 분류 LLM이 짐작한 값일 수 있어 사용하지 않음

**앞 답변의 회사로 좁히기**

- 회사 목록을 답하면 조건에 맞는 회사 전체의 종목코드를 세션 대화의 `stocks`에 저장. 표시하지 못한 회사도 포함하고, API 응답에는 포함하지 않음
- 바로 앞 답변에 `stocks`가 있고 질문에 "그중", "이 회사들", "거기서" 같은 말(`service.py`의 `PREVIOUS_LIST`)이 있으면 위의 두 조회를 그 종목으로 제한. 질문에 "관심 종목"도 있으면 두 목록에 모두 있는 종목만 사용
- 이때만 지시문(`PREVIOUS_LIST_RULES`)을 추가해 새로 나온 조건만 받음. 앞 질문에 날짜가 있으면 `EVENT_DATE_RULES`도 추가
- 공시 목록의 기간은 `period`에 저장. 질문에 기간을 적은 말(`events.py`의 `OWN_PERIOD`)이 없으면 분류 결과의 기간 대신 `period`로 조회. 저장된 판단으로 좁힌 답변과 이어 보기에서도 `period` 유지
- `event_filter`와 `finding_filter`가 모두 없으면(예: "그중 부채비율이 가장 높은 곳은?") 좁히지 않고 기존 순서로 진행
- `stocks`, `period`, `more`는 바로 앞 답변에서만 사용하므로 새 대화를 저장할 때 이전 대화에서 지움

**이어 보기**

- 목록을 다 표시하지 못한 답변은 조회 조건, 다음 위치, 리포트 번호를 세션 대화의 `more`에 저장. API 응답에는 포함하지 않음
- 질문이 이어 보기 표현만으로 되어 있으면(`service.py`의 `MORE`) 저장한 조건과 리포트로 다음 20개를 조회. 새 조건이 섞이면 처음부터 분류
- 공시 조건 조회, 종목의 공시, 저장된 판단, 유상증자와 재무 부담의 목록에 적용

**재무 질문의 회사와 항목** (`backend/app/chat/company_financials.py`)

회사 하나나 두 곳의 매출, 영업이익, 영업이익률, 순이익, 부채총계, 부채비율을 묻는 질문은 분류 LLM이 `financial_filter`에 회사, 항목, 기간을 적음(`prompts.py`의 `FINANCIAL_FILTER_RULES`). 질문의 낱말을 정규식으로 구분하지 않음

```json
"financial_filter": {"companies": [{"name": "포스코홀딩스", "official": "POSCO홀딩스", "code": "005490"}], "metrics": ["영업이익률"], "period": null}
```

| `period` | 사용하는 보고서 |
|---|---|
| `null` | 가장 최근 사업보고서 |
| `1분기`, `2분기`, `3분기` | 그 분기의 보고서에 적힌 3개월 금액. 2분기는 반기보고서 |
| `상반기` | 반기보고서의 누적 금액 |
| `최근 분기` | 가장 최근 분기·반기보고서. 더 새로운 사업보고서가 있거나 분기보고서가 없으면 사업보고서 |

- "실적"처럼 넓게 물으면 매출, 영업이익, 순이익을, 두 회사 중 빚이 많은 곳을 물으면 부채총계와 부채비율을 함께 조회
- 4분기, 하반기, 다른 연도, 여러 분기의 흐름, 이유, 전망, 부문, 다른 재무 항목, 3곳 이상의 회사를 묻는 질문은 `null`이며 다음 단계로 진행
- 회사는 리포트 기준일의 상장 종목에서 `find_listed`로 다시 확인. `name`과 `official`을 종목명, 별칭 표(`guard.py`), 예전 회사명 순으로 찾고, `code`는 그 종목명과 글자 순서가 맞을 때만 사용("삼전" → 삼성전자)
- 한 곳이라도 찾지 못하면 남은 회사만으로 답하지 않고 다음 단계로 진행. 사업보고서 자료가 없을 때도 같음
- 보고서에 없는 기간은 분류 결과와 관계없이 코드에서 한 번 더 제외. `period`가 없으면 `asks_other_period`(분기, 반기, 최근 사업연도가 아닌 연도), 있으면 `asks_other_quarter`(다른 분기나 연도). "작년 3분기보다"처럼 같은 보고서의 전년 값으로 답할 수 있는 말은 허용
- 작년 사업보고서가 접수되기 전에는 그 앞 해의 사업보고서로 "작년"에 답하고(`asks_other_period`), 답변 첫 줄에 작년 사업보고서가 아직 없다고 표시(`awaits_annual_report`). 두 회사 중 한 곳만 작년 사업보고서를 냈으면 이 안내 대신 회사마다 사업연도를 표시
- 종목 리포트를 열고 그 종목을 물으면 "이 회사"를 열어 본 종목으로 바꾸고, `companies`에 빠졌으면 추가(`with_open_stock`)
- 유상증자와 부채비율을 함께 묻는 질문은 `financial_filter`보다 먼저 확인(`rights_burden.py`의 `asks_rights_and_debt`)
- 질문에 상장사 이름과 같은 말이 있으면 산업군 질문으로 답하기 전에 분류 결과를 확인. "대상 회사"처럼 분류 결과에 회사가 없으면 산업군 질문으로 처리

**정기보고서의 금액** (`backend/app/chat/statements.py`)

- 리포트의 공시 기준일까지 접수된 보고서 1건을 `load_statement`로 읽고, 항목의 계정은 `ACCOUNTS`에 정의하고 `peers.py`의 `find_account`로 찾음. 연결재무제표가 없으면 별도재무제표 사용
- 분기의 손익은 `thstrm_amount`(3개월), 전년 같은 기간은 `frmtrm_q_amount`, 누적은 `thstrm_add_amount`. 부채와 자본은 분기 말 잔액이고 전년 말과 비교. 전년 값이나 누적 값이 비어 있으면 그 부분을 표시하지 않음
- 반기·3분기보고서의 3개월 금액이 누적 금액과 같으면 누적을 잘못 적은 것으로 보고 사용하지 않음. 2026년 반기보고서의 연결 매출액은 18개 회사가 해당
- 12월 결산이 아닌 회사는 보고서 이름의 결산월로 기간의 끝을 함께 표시. 예: "2026년 3분기(연결, 2026년 3월까지)"
- 항목마다 금액, 전년 값, 증감률을 한 줄로 표시하고 분기는 연초부터의 누적을 덧붙임. 증감률은 두 값이 모두 양수일 때만 표시. 찾지 못한 항목은 확인할 수 없다고 표시하고, 모두 없으면 다음 단계로 진행. 매출액 항목이 없는 회사의 매출은 항목이 없다고 답변
- 위의 한 줄 형식은 분기·반기의 값과 부채총계에 사용. 사업보고서의 매출, 영업이익, 영업이익률, 순이익, 부채비율은 아래의 답변 사용

**회사 하나의 부채비율** (`rights_burden.py`의 `answer_company_burden`)

- 값과 중앙값은 종목 리포트와 같은 계산(`stock_profile.py`의 `financial_comparison`). 리포트의 공시 기준일까지 접수된 가장 최근 사업보고서를 사용하고, 비교할 회사가 3곳보다 적으면 중앙값을 표시하지 않음
- 중앙값과의 차이는 화면에 표시한 소수 첫째 자리 값끼리 계산. 출처 카드는 그 회사의 사업보고서
- 유상증자를 함께 물으면 최근 12개월 유상증자 공시도 표시

**회사 하나의 매출, 영업이익, 영업이익률, 순이익** (`backend/app/chat/company_profit.py`)

- 리포트의 공시 기준일까지 접수된 가장 최근 사업보고서의 영업이익(`thstrm_amount`)과 같은 행의 전년 값(`frmtrm_amount`) 사용. 계정은 종목 리포트의 영업이익률과 같은 기준(`peers.py`의 `find_account`)으로 찾고, 연결재무제표가 없으면 별도재무제표 사용
- 금액은 1조 이상이면 억, 1만 이상이면 만 단위로 반올림. 단위는 `currency` 값으로 표시. 증감률은 두 해 모두 흑자일 때만 표시
- 매출과 순이익도 같은 보고서와 전년 값 사용. 매출 계정은 `peers.py`의 `REVENUE`, 순이익은 표준 계정 `ifrs-full_ProfitLoss`(`NET_INCOME`). 순이익은 지배주주 몫이 아닌 전체 당기순이익
- 매출액 항목이 없으면 문서를 찾지 않고 항목이 없다고 답변. 영업이익이나 순이익을 찾지 못하면 다음 단계로 진행
- 영업이익률은 같은 보고서의 매출액(`peers.py`의 `REVENUE`)으로 계산하고 소수 첫째 자리로 표시. 전년 값은 두 행의 `frmtrm_amount`로 계산. 매출액이 없거나 0이면 문서를 찾지 않고 계산할 수 없다고 답변
- 영업이익률의 중앙값은 부채비율과 같은 방식(`financial_comparison`, `rights_burden.py`의 `peer_line`)으로 비교. 금융업은 제외. 금액은 회사 규모에 따라 달라 산업군과 비교하지 않음

**회사 두 곳의 비교** (`backend/app/chat/company_compare.py`)

- 두 회사 모두 `load_statement`로 같은 기간의 보고서를 조회하고 같은 계정 사용. 차이는 화면에 표시한 값끼리 계산. 매출액 항목이 없는 회사는 없다고 표시하고, 다른 금액을 한쪽이라도 확인할 수 없으면 다음 단계로 진행
- 통화가 다르면 금액의 크기를, 자본잠식이거나 매출액이 없으면 비율의 차이를 표시하지 않음. 사업연도나 연결·별도 기준이 다르면 값 옆에 표시

**회사의 주가** (`backend/app/chat/price.py`)

```json
"price_filter": {"companies": [{"name": "포스코홀딩스", "official": "POSCO홀딩스", "code": "005490"}], "date": null}
```

- 회사 1~5곳의 종가, 전 거래일 대비 등락률, 최근 20거래일 등락률을 `raw_prices`에서 조회. 계산은 종목 리포트와 같은 `stock_prices.py`의 `price_facts`. 회사는 `find_listed`로 확인하고, 한 곳이라도 찾지 못하면 다음 단계로 진행
- 날짜가 없으면 리포트의 시세 기준일, 있으면 그날 사용. 휴장일이면 바로 앞 거래일의 값을 그 날짜와 함께 표시. 시세 기준일보다 뒤의 날짜는 사용하지 않음
- 현재가를 조회하지 않으므로 종가의 날짜와 종목 리포트 화면의 링크 표시. 출처 카드는 없음
- "요즘 어때?"처럼 회사 하나를 넓게 물으면 분류 LLM이 `financial_filter`(최근 분기의 매출, 영업이익, 순이익)도 함께 적고, 두 답변을 이어서 표시(`service.py`의 `_company_values`). 한쪽이라도 답할 수 없으면 둘 다 사용하지 않고 다음 단계로 진행
- 이유, 전망, 목표 주가, 한 달보다 긴 기간, 최고가, 거래량, 시가총액, 매매를 묻는 질문에는 사용하지 않음

**금융 일정** (`backend/app/chat/schedule.py`)

- 분류 LLM이 `schedule_filter`에 일정 이름을 배열로 적음. 한국·미국·일본 기준금리, 한국·미국 소비자물가, 선물·옵션 만기, 한국·미국 증시 휴장의 8종만 허용. 나라를 적지 않은 금리 질문은 기준금리 3종 모두
- `calendar_events`에서 오늘부터 가까운 일정 표시. 한 종류면 3건, 여러 종류면 종류마다 1건. 금융 캘린더 화면의 링크를 표시하고 출처 카드는 없음
- 지난 일정, 금리나 물가의 값과 전망, 회사의 실적 발표일과 배당락일에는 사용하지 않음

**화면 링크** (`backend/app/chat/page_links.py`)

- 종목 리포트나 산업군 화면을 띄워 달라는 질문이면 분류 LLM이 `open_pages`에 대상을 적음(`{"stocks": [회사], "sectors": [{"name": 질문에 적힌 이름, "companies": [대표 상장사 이름]}]}`, 회사의 형식은 `financial_filter`와 같음)
- 종목은 `find_listed`로 확인하고, 찾지 못한 이름은 답변에 표시
- 산업군은 `industry_sectors`로 정함. 분류 LLM이 산업군을 직접 고르지 않음(게임은 콘텐츠, 화장품은 필수소비재처럼 거래소 분류가 상식과 다를 수 있음)
  1. 질문에 적힌 이름이 최신 기준일의 산업군 이름 1~3개에 들어 있으면 그 산업군(`events.py`의 `named_sectors`)
  2. 아니면 `companies` 중 상장사로 확인한 회사의 산업군을 `stock_sectors`에서 조회. 2곳 이상이면서 절반 이상이 속한 산업군만 인정하고, 반씩 나뉘면 2개 표시
- 응답과 대화 기록의 `links`에 `{label, path}`를 최대 5개 저장. `path`는 `/reports/stocks/{종목코드}`나 `/sectors/{산업군 이름}`. `answer_type`은 `links`이고 출처 카드는 없음

**공시 뒤 주가** (`backend/app/chat/returns.py`)

- 사건 종류, "뒤·이후" 같은 말, "주가·수익률"이 모두 있는 질문에 `event_returns`의 중앙값(5-9)으로 답변. 리포트의 `base_date`까지 끝난 기간만 사용
- 특정 회사, 이유, 계산 방법, 회사 목록, 특정 기간, 매매를 묻는 질문에는 사용하지 않음
- 산업군별로 나누지 않은 값이라 답변에 전체 산업군이라고 표시. 출처 카드 없음

### 8-4. 추천 질문 (CHT-06)

`backend/app/report_detail.py`의 `suggested_questions`가 조건에 맞는 질문을 위에서부터 최대 3개 선택

| 리포트 | 질문 | 조건 |
|---|---|---|
| 시장 | 오늘 가장 약했던 산업군은 어디야? | 산업군의 하루 중앙값 있음 |
| 시장 | 산업군과 다르게 움직인 종목은 어디야? | 종목 고유 움직임 문장 있음 |
| 시장 | 최근 1개월 가장 강했던 산업군은 어디야? | 1개월 시장 대비 값 있음 |
| 시장 | 국고채 금리는 어떻게 변했어? | 금리 값 있음 |
| 산업군 | 이 산업에서 자금 조달 공시를 낸 회사는 어디야? | 유상증자·전환사채 최근 1건 이상 |
| 산업군 | 영업이익이 흑자나 적자로 바뀐 회사는 몇 개야? | 실적 전환 문장 있음 |
| 산업군 | 감사의견을 확인해야 하는 회사가 있어? | 감사 위험 문장 있음 |
| 산업군 | 상장폐지 사유나 회생절차가 있는 회사는 어디야? | 상장 위험 문장 있음 |
| 산업군 | 이 산업은 시장보다 강했어? | 1개월 시장 대비 값 있음 |
| 산업군 | 대표 기업의 부채비율을 비교해 줘 | 부채비율이 있는 대표 기업 2개 이상 |
| 산업군 | 최근 1개월 사건 공시는 몇 건이야? | 최근 13개월 사건 있음 |
| 종목 | 기준 거래일의 종가와 등락률을 알려 줘 | 항상 |

- 오른쪽 아래 버튼으로 열면 `ChatPanel.jsx`의 `SUGGESTIONS` 3개 사용. 시장·산업군 리포트로 답할 수 있는 질문만 넣음

## 9. 화면

### 9-1. 주소

| 주소 | 화면 | 파일 (`frontend/src/`) |
|---|---|---|
| `/home` | 홈 | `pages/HomePage.jsx`, `reports/ReportCards.jsx` |
| `/reports/:id` | 리포트 상세 | `reports/ReportPage.jsx` |
| `/reports/:id/relations` | 관계 보기 | `reports/RelationPage.jsx`, `reports/relations.js` |
| `/reports/stocks/:code` | 종목 리포트 열기. 생성이 끝나면 리포트 상세로 이동 | `reports/StockReportEntry.jsx` |
| `/sectors` | 산업군 목록 | `sectors/SectorsPage.jsx` |
| `/sectors/:name` | 산업군 1개 | `sectors/SectorPage.jsx` |
| `/calendar` | 금융 캘린더. 달과 날짜는 `?month=&day=` | `calendar/CalendarPage.jsx` |
| `/watchlist` | 관심 종목 | `watchlist/WatchlistPage.jsx`, `watchlist/StockSearch.jsx` |
| `/watchlist/report` | 관심 종목 종합 리포트 | `watchlist/WatchlistReportPage.jsx` |
| `/account` | 계정 | `pages/AccountPage.jsx` |

- 그 밖의 주소는 홈으로 이동
- `/reports/`로 시작하는 주소, `/sectors/:name`, `/watchlist/report`는 `layout/BackLayout.jsx`가 본문 위에 [뒤로가기] 표시. 앱 안의 이전 화면으로 이동하고, 이전 화면이 없으면 아래 주소로 이동
  - `/reports/:id` → `/home`, `/reports/:id/relations` → `/reports/:id`, `/reports/stocks/:code`와 `/watchlist/report` → `/watchlist`, `/sectors/:name` → `/sectors`

### 9-2. 구성 요소

| 파일 | 내용 |
|---|---|
| `appUpdate.js` | 서비스 워커 등록과 새 버전 확인. 처리 순서는 9-5 |
| `hooks/useAppUpdate.js` | 새 버전이 준비된 뒤 주소의 경로가 바뀌면 새로고침 |
| `layout/UpdateNotice.jsx` | "새 버전이 있어요"와 [새로고침] |
| `layout/SettingsMenu.jsx` | 헤더의 설정 메뉴. 마우스는 올리면, 터치와 키보드는 누르면 열림 |
| `account/useAccountActions.jsx` | 비밀번호·관심 업종 변경, 로그아웃, 탈퇴와 그 모달. 설정 메뉴와 계정 화면이 함께 사용 |
| `layout/IndexTicker.jsx` | 헤더의 코스피·코스닥. 선 그래프는 SVG로 직접 그림 |
| `reports/ReportCards.jsx` | 홈 카드 2개와 산업군 흐름 카드 |
| `reports/ReportPage.jsx` | 날짜, 제목, 요약, 리포트 종류별 항목, 분석, 확인할 점, 근거 목록. 401이면 로그인 안내, 404면 홈으로 가는 안내 |
| `reports/ClaimList.jsx` | 분석 문장과 [근거 보기]. HTML `<details>` 사용. 문장 속 비율의 색은 `common.jsx`의 `SignedText` |
| `reports/ClaimChart.jsx` | 분석 문장의 막대와 표. `report_claims.values`의 `items`만 사용하고 차트 라이브러리 없이 HTML과 CSS로 표시 |
| `reports/MarketSections.jsx` | 지수·금리, 산업군 순위, 주요 공시, 이슈, 의견 |
| `reports/SectorSections.jsx` | 흐름, 사건, 이슈, 대표 기업, 감사의견, 의견, 확인할 점. 대표 기업과 새 사건 공시의 종목명은 `/reports/stocks/:code`로 연결 |
| `reports/TrendChart.jsx` | 1·3·6개월 산업군과 시장 수익률 막대 차트. 필요할 때만 내려받음 |
| `reports/StockTimeline.jsx` | 종목 리포트의 주가 차트 자리와 급변일별 공시·이슈 목록 |
| `reports/PriceChart.jsx` | 종목 시세의 선·캔들 차트. 기간, 이동평균선 선택과 툴팁. 필요할 때만 내려받음 |
| `reports/StockProfile.jsx` | 종목 리포트의 업종 내 위치와 재무 비교, 감사의견, 애널리스트 의견 |
| `reports/StockQuote.jsx` | 종목 리포트의 현재가와 핵심 지표. 응답 1건을 두 자리에서 함께 사용 |
| `hooks/useQuote.js` | 실시간 시세의 조회와 자동 갱신. 종목 리포트와 관심 종목 목록에서 사용 |
| `reports/SimilarCases.jsx` | 종목 리포트의 비슷한 사례 표. 상세와 따로 조회하고, 실패하면 이 자리에만 [다시 시도] 표시 |
| `reports/Changes.jsx` | 직전 리포트와 달라진 회사. 시장·산업군 리포트에서 사용 |
| `reports/UpcomingEvents.jsx` | 예정된 일정과 일정 전 움직임. 세 종류의 리포트에서 사용 |
| `reports/EvidenceList.jsx` | 리포트에 사용한 근거 목록 |
| `reports/AskButton.jsx` | [챗봇에게 질문하기] |
| `reports/common.jsx` | 날짜와 값 표시, 등락 색(`Change`), 원문 링크, 요약, 흐름 표 |
| `calendar/CalendarPage.jsx` | 월별 달력과 고른 날의 일정. 회사 일정은 DART 원문으로 연결. 관심 종목은 일정과 따로 조회하므로 늦거나 실패해도 달력을 표시 |
| `sectors/SectorsPage.jsx` | 24개 산업군 목록, 전체와 즐겨찾기 전환, 기간 버튼, 정렬, "리포트 있음" 표시 |
| `sectors/SectorFolder.jsx` | 즐겨찾기의 조회와 추가·삭제 버튼. 목록과 산업군 1개 화면에서 사용 |
| `sectors/SectorPage.jsx` | 흐름, 최신 리포트([자세히 보기], [챗봇에게 질문하기]), 지난 리포트. 리포트는 `RequireLogin`으로 보호 |
| `watchlist/WatchlistReportPage.jsx` | 종합 리포트의 제목과 요약, 먼저 확인할 종목, 움직임 표, 공시, 보도자료와 뉴스, 주의할 점. `RequireLogin`으로 보호 |
| `chat/chatContext.jsx` | 챗봇 창의 열림 상태와 질문 중인 리포트 |

- 산업군 차트의 시장 수익률은 `return - excess`로 표시. 일별 시세를 추가로 저장하지 않음
- 산업군 순위는 `body.sectors`의 `excess_1m`이 큰 3개와 작은 3개
- 감사의견 항목은 감사 위험 분석 문장의 `values`(회사 수, 상위 5개)와 `body.audit_unknown` 사용
- 근거 목록은 `claims`의 공시, `issues`의 기사, `analyst`의 의견을 화면에서 모아 중복 제거

### 9-3. 챗봇 창 연결

- 공유 상태: `{open, report: {report_id, title, suggested_questions}}`
- [챗봇에게 질문하기]: `report`를 바꾸고 창을 엶. 이전 대화는 유지
- `title`: "오늘의 리포트", "<산업군 이름> 리포트", 종목 리포트는 "<종목 이름> 리포트"
- 오른쪽 아래 버튼: `report`를 비우고 창을 엶. 서버가 최신 리포트를 먼저 사용(8-1). 비로그인이면 잠금 안내
- `REPORT_NOT_FOUND` 응답: 오류 문구를 표시하고 `report`를 비움
- 로그인 사용자가 바뀌거나 새로고침하면 `report`를 비움. 대화는 세션에서 복원
- 대화 지우기: `DELETE /api/chat/history`가 성공한 뒤 화면의 대화를 비움. `report`는 유지
- 답변을 저장하기 직전에 세션을 다시 조회. 답변을 만드는 사이 지운 대화가 다시 저장되지 않음

### 9-4. 메뉴와 화면 폭

- `TabBar.jsx`: [홈], [산업군], [캘린더], [관심 종목]. 비로그인 잠금은 [관심 종목]에만 표시
- 기준 폭과 폭별 배치는 [디자인 명세서](design_spec.md) 6-1, 폭이 넓은 표는 7-6
- 확인 폭: 390px, 768px, 1440px

### 9-5. 새 버전 반영

- 서비스 워커(`vite.config.js`의 `vite-plugin-pwa`)가 `index.html`과 빌드 파일을 브라우저에 저장. 배포한 뒤 처음 연 화면은 저장해 둔 이전 버전
- 확인 시점: 화면을 연 때, 그 뒤 5분마다, 다른 탭에서 돌아올 때, 화면을 옮길 때. 앞의 확인에서 1분이 지나야 다시 확인
- 새 파일을 모두 저장하면 `skipWaiting`과 `clientsClaim`으로 바로 교체되고, 화면은 `controllerchange`를 받아 새 버전이 준비된 것으로 표시. 처음 방문해 설치된 때는 제외
- `injectRegister: false`이면 플러그인이 두 설정을 자동으로 켜지 않으므로 `workbox`에 직접 지정. 빠지면 새로고침해도 이전 버전이 계속 나옴
- 경로가 바뀔 때 새로고침하며, `?month=` 같은 쿼리만 바뀔 때는 하지 않음. 옮긴 화면은 새로고침한 뒤에 그려 같은 요청을 두 번 보내지 않음
- 미루는 조건은 기능 명세서 COM-01. 미룬 동안에도 [새로고침]은 누를 수 있음

## 10. 화면에서 쓰지 않는 스톡냥이 코드

화면에서 호출하지 않지만 코드에 남아 있음. 제거할 때는 "유지" 항목과 테스트를 함께 수정

| 대상 | 제거할 부분 | 유지할 부분 | 함께 고칠 테스트 |
|---|---|---|---|
| `backend/app/news.py` | 파일 전체 (`GET /api/news/today`, `/api/news/{brief_id}`) | - | `test_news.py`. 업종 선택과 관심 신호 테스트는 유지 |
| `backend/app/interest.py` | `GET /api/sectors/interest`, `sector_interest`, `market_caps`, `cap_change`, `analyst_counts` | `GET /api/sectors/news-counts`와 그 계산 함수. `ANALYST_SECTOR_MAP`은 `sector_rules.py`의 값 사용 | `test_interest.py`, `test_sector_rules.py`의 백엔드 비교 |
| `backend/app/peers.py` | `GET /api/stocks/{code}/peers`, `peers`, `chart_of`, `financial_ratios`, `stock_exists` | `sector_trends`와 그 계산 함수. `stock_profile.py`가 쓰는 `ordered_sector`, `ratios_from_rows`, 재무 계정 상수 | `test_peers.py` |
| `backend/app/analyst.py` | `GET /api/analyst/sectors`, `sector_opinions` | `stock_opinions`, `months_before` | `test_analyst.py` |
| `backend/app/glossary.py` | 파일 전체 (`GET /api/glossary`) | `glossary` 표와 챗봇의 `chat/glossary.py` | `test_glossary.py` |
| `backend/app/models.py` | `NewsBrief`, `MartAnalystSummary`, `Glossary` | 나머지 | 위 테스트 |
| `pipeline/llm/news_brief.py` | `target_sectors`, `card_prompt`, `check_card`, `write_card`, `save_card`, `run` | `parse_json`, `strip_citations`, `citations`, `make_client`, `BANNED`, `KST`, `CARD_TOKENS` | `test_news_brief.py` |

- `news_briefs` 표는 삭제하지 않음

## 11. 선택 기능

| 기능 | 구현한 범위 | 남은 작업 |
|---|---|---|
| RPT-06 종목 리포트 | 종목 등락, 공시·실적, 업종 요약, 종가와 등락률, 현재가와 핵심 지표, 업종 비교, 감사의견, 애널리스트 의견(5-7), 차트(5-8), 비슷한 사례(5-9) | 14장의 종목 리포트 항목 3개 |
| RPT-07 관계 보기 | `claims`의 값과 근거로 그린 연결 그림 | - |
| DAT-06 급변일 연결 | 적재와 화면 표시(5-8) | - |
| DAT-07 사건 뒤 수익률 | 적재와 화면 표시(5-9) | - |
| CAL-01, DAT-08 금융 캘린더 | 일정 수집, 달력 화면(5-10) | - |
| GEN-07 일정 전 움직임 | 시장·산업군·종목 리포트와 챗봇 근거(5-10) | - |
| WAT-03 관심 종목 종합 리포트 | 생성, 저장, 화면(5-11) | 기준값의 팀 확정. 기능 명세서의 "첫 버전 이후" 항목 |

- 저장하는 표와 열, 자료의 한계는 데이터 명세서 12장

## 12. 보안과 LLM 전송 데이터

| 호출 | 보내는 값 | 보내지 않는 값 |
|---|---|---|
| 리포트 문장 작성 | 산업군 이름, 계산 값, 규칙별 기본 문장 | 사용자 정보 |
| 이슈 수집 | 날짜, 산업군 이름 | 사용자 정보, 빅카인즈 기사 |
| 업계 의견 요약 | 업종명, 증권사명, 의견, 발표일, 리포트 제목 | 사용자 정보 |
| 검색 자료 임베딩 | 용어 풀이, 공시 본문, 보도자료 본문 | 사용자 정보, 빅카인즈 기사 |
| 챗봇 분류, 검색용 임베딩, 답변 | 질문, 최근 대화 3개(분류만), 산업군 이름 목록, 리포트 사실과 근거, 검색 근거 | 닉네임, 회원 번호, 세션, 관심 종목 목록 |
| 챗봇 웹 검색 | 질문 | 이전 대화, 리포트, 사용자 정보 |

- 비밀번호는 Argon2id 해시로 저장. 로그인 토큰은 HttpOnly 쿠키(`SameSite=Lax`, 서버에서는 HTTPS 전용)로 보내고 DB에는 SHA-256 해시만 저장. 서버의 쿠키 이름은 `__Host-`로 시작해 다른 주소가 만들거나 바꿀 수 없음
- 보안 헤더는 `deploy/Caddyfile`에서 추가. 화면은 자기 주소의 파일만 불러오고, 다른 사이트의 화면 안에 들어가지 않음. 외부 글꼴, 이미지, 스크립트를 쓰려면 이 파일의 `Content-Security-Policy`에 주소를 추가
- 요청 위조 방어: `Origin` 헤더가 있는 변경 요청은 `ALLOWED_ORIGINS`에 있는 주소에서 온 것만 처리
- 로그인 시도와 가입 수 제한은 기능 명세서 ACC-01, 질문 수 제한은 CHT-02의 기준. 가입 수와 질문 수는 `backend/app/usage.py`의 `take_daily`가 `llm_usage`에 세고, 동시에 온 요청도 한도를 넘지 않음. 한도는 `.env`의 `SIGNUP_DAILY_LIMIT`, `LLM_DAILY_REQUEST_LIMIT`, `LLM_TOTAL_DAILY_REQUEST_LIMIT`
- API 키와 DB 비밀번호는 `.env`에만 저장하고 저장소에 올리지 않음
- 산업군·종목 리포트의 로그인 확인은 서버에서 처리. 화면의 잠금 표시는 안내용
- 네이버페이 증권에는 종목코드만 보냄. 관심 종목은 등록한 종목코드를 한 번에 보내며, 회원 정보는 보내지 않음
- 관심 종목에서 찾은 답변도 최근 대화에 들어가므로, 그 답변에 나온 회사 이름은 다음 질문을 분류할 때 LLM에 함께 보냄
- 이슈의 기사 주소는 `http(s)`만 저장하고 새 창에서 `rel="noopener noreferrer"`로 엶
- LLM이 고른 조건은 허용 목록으로 확인한 뒤 바인딩 값으로만 조회. LLM이 SQL을 만들지 않음
- 서버 DB에 반영할 작업은 로컬 DB에서 시험하고 승인받은 뒤 진행

## 13. 테스트

DB와 API 키 없이 실행 (SQLite, 가짜 LLM). PostgreSQL이 필요한 테스트는 접속 주소를 정하지 않으면 건너뜀. CI는 `main`, `develop` 대상 PR과 push마다 파이프라인·백엔드 테스트와 화면 빌드 실행

| 파일 | 확인하는 내용 |
|---|---|
| `tests/test_listing_risk.py` | 상장 위험 공시의 단계, 해소와 재발생, 제외할 공시, 횡령·배임 비율과 누계 벌점의 경계값, 조회 기간, 오래 거래가 없는 회사의 이전 공시, 서버 확인용 조회문의 공시 제목 |
| `tests/test_sector_rules.py` | 규칙 8종, 재무 규칙에 쓸 보고서 선택, `filing_date`까지의 사건 집계, `audit_unknown`, 백엔드와 같은 상수 |
| `tests/test_report_build.py` | `body`와 `values`의 항목이 예시 자료와 같은 형식, 새 사건의 순서 |
| `tests/test_report_common.py` | 문장 검사, 기본 문장, 문장에 맞는 근거 선택, `facts`, `values`의 `rule_name`과 `criteria`. 기준 문장을 LLM에 보내지 않음 |
| `tests/test_report_changes.py` | 새로 해당, 단계 변경, 해소와 조회 기간이 지나 빠진 회사의 구분, 보고서나 규칙 버전이 바뀐 경우, 산업군별 선택, 챗봇 근거. 직전 판단 조회는 `RULE_FINDINGS_TEST_DSN`이 필요해 CI에서는 건너뜀 |
| `tests/test_report_issues.py` | 출처 없는 이슈, 금지 표현, 등락률, 조사 과정 설명 제외. 2회 실패하면 빈 목록 |
| `tests/test_report_run.py` | 날짜 인자, 건너뛰기, 사건 추출 확인, 판단 저장 순서, 일부 실패 시 계속 진행 |
| `tests/test_rule_findings.py` | 판단의 모든 대상과 근거 저장, 같은 기준일 교체, 저장 실패 시 이전 판단 유지. `RULE_FINDINGS_TEST_DSN`이 필요해 CI에서는 건너뜀 |
| `tests/test_ontology.py` | 온톨로지의 표, 키, 관계, 사건 종류가 DB 구조와 일치. 모든 규칙의 `criteria`가 `thresholds`의 항목을 빠짐없이 사용 |
| `tests/test_disclosure_events.py` | 사건 종류, 세부 값, 정정 공시 연결, 철회. 철회 뒤 본문 없는 정정 공시가 와도 철회일 유지 |
| `tests/test_event_links.py` | 급변일 판정, 장 마감 전후 공시와 이슈 연결, 다시 실행해도 같은 결과. `EVENT_LINKS_TEST_DSN`이 필요해 CI에서는 건너뜀 |
| `tests/test_event_returns.py` | 기준일 선택, 시세가 빠진 기간 제외. 적재와 중앙값 조회는 `EVENT_RETURNS_TEST_DSN`이 필요해 CI에서는 건너뜀 |
| `tests/test_financial_calendar.py` | 공시에서 날짜 추출, 정정 공시, 배당락일과 만기일, 제출 기한 뒤 기업설명회 제외, 10거래일 전 날짜, 일정 전 움직임 |
| `tests/test_web_report.py` | 웹 검색 비교용 리포트의 저장과 이름 가리기, 업계 의견 근거의 제목 |
| `tests/test_dart_corrected.py` | 정정된 정기보고서의 대상 선택, 보고서 단위 교체, 오래된 파일을 다시 적재해도 정정된 값 유지, 한 사업연도에 사업보고서가 2개인 회사. DB를 쓰는 4개는 `DART_CORRECTED_TEST_DSN`이 필요해 CI에서는 건너뜀 |
| `tests/test_collect_incremental.py` | 공시, 재무제표, 시세의 이어받기. 시세 CSV의 변환, 기준가격과 원천 등락률이 맞지 않거나 없으면 둘 다 저장하지 않음. 전일 대비 값이 없는 CSV를 다시 적재해도 저장된 기준가격 유지 |
| `tests/test_crontab.py`, `tests/test_run_all.py` | 실행 시각, `daily` 뒤 `news` 실행, 중복 실행 방지 |
| `tests/test_load_financials.py` | 분기·반기보고서의 누적 금액과 전년 같은 기간 금액의 적재 |
| `tests/test_restore_state.py` | DB 기준으로 만든 이어받기 기록. 받은 자료는 건너뛰고, 확인하지 못한 보고서와 빠진 최신 보고서는 다시 받음 |
| `tests/test_fill_server.py` | 서버에 채울 단계의 선택. 실패하거나 오래된 단계의 묶음, 실행 순서, 입력할 수 없는 환경에서는 실행하지 않음 |
| `tests/test_receive_db.py` | 서버 DB 교체와, 교체 전후에 실패하거나 접속이 끊겼을 때의 되돌리기 |
| `backend/tests/test_accounts.py` | 가입 규칙과 닉네임 중복, 가입과 로그인의 제한, 프록시 뒤의 실제 IP, 세션 쿠키의 발급·연장·만료, 다른 주소의 변경 요청 거부, 임시 비밀번호, 비밀번호 변경, 탈퇴 |
| `backend/tests/test_config.py` | 로컬과 서버에서 접속할 DB 주소의 결정 |
| `backend/tests/test_reports_model.py` | 예시 리포트가 DB 모델과 같은 구조 |
| `backend/tests/test_market.py` | 코스피·코스닥의 순서와 변화율, 최근 20거래일만 사용, 자료가 부족한 지수 제외, 비로그인 조회 |
| `backend/tests/test_financial_calendar.py` | 월별 조회와 잘못된 달, 종목 리포트의 일정 선택과 움직임, 기준가격이 없을 때의 `null`, 챗봇 근거 |
| `backend/tests/test_reports.py` | 최신 리포트 선택, 관심 업종 대체 순서 |
| `backend/tests/test_report_detail.py` | `facts` 제외, 저장된 `rule_name`과 `criteria`, 두 값이 없는 리포트의 `null`, 비로그인 401, 404 |
| `backend/tests/test_sector_reports.py` | 산업군 흐름, 지난 리포트의 순서와 개수, 리포트마다 맞는 추천 질문 |
| `backend/tests/test_sector_folder.py` | 즐겨찾기의 추가, 삭제, 반복 요청, 없는 산업군, 회원별 분리, 홈의 관심 업종 유지 |
| `backend/tests/test_report_chat.py` | 리포트 근거 답변, 숫자 대조, 없는 리포트에서 질문 수가 줄지 않음, 리포트를 열지 않은 질문의 리포트 선택과 검색 전환 |
| `backend/tests/test_event_filter.py` | 조건 검증, 철회 제외, 리포트와 같은 건수, 0건, 종목 리포트에서 앞 대화의 회사를 물은 질문의 구분 |
| `backend/tests/test_chat_lists.py` | 이어 보기의 순서와 끝, 날짜 지정 기간과 철회, 날짜가 없는 질문의 지시문 유지, 관심 종목 제한, 앞 답변의 회사와 기간 안에서 다시 찾기, 회사 하나의 부채비율 질문과 유상증자를 함께 묻는 질문, 회사 하나의 매출·영업이익·영업이익률·순이익 질문, 회사 두 곳의 비교 질문, 분류 LLM이 고른 회사와 항목의 확인, 종목·산업군 화면 링크와 업종의 산업군 연결, 공시 뒤 주가 질문의 구분 |
| `backend/tests/test_chat_tables.py` | 부채총계, "작년 실적"처럼 여러 항목을 묻는 질문, 해가 바뀐 뒤의 "작년" 질문, 매출액 항목이 없는 회사의 분기 매출, 분기의 3개월과 누적 금액, 다른 분기와 연도 제외, 12월 결산이 아닌 회사의 기간 표시, 분기 비교, 주가와 지정한 날의 종가, 주가와 실적을 함께 묻는 질문, 금융 일정, 공시 금액 순서와 이어 보기 |
| `backend/tests/test_finding_filter.py` | 조건 검증, 여러 조건을 모두 만족하는 회사, 리포트와 같은 기준일의 판단만 사용, 긴 목록의 회사 수, 판단이 없을 때 기존 순서 |
| `backend/tests/test_stock_quote.py` | 핵심 지표 계산, 적자와 자본잠식, 거래정지, 유효 시간 동안 요청 공유, 시세나 실적을 받지 못한 경우, 비로그인 401, 404, 관심 종목의 시세를 요청 1건으로 조회 |
| `backend/tests/test_watchlist.py` | 종목 검색의 일치 조건과 순서, 검색어가 없을 때의 전체 종목, 50개씩 이어 받기, 관심 종목의 등록·삭제와 30종목 제한 |
| `backend/tests/test_watchlist_report.py` | 두 글자 이름과 일반 낱말의 보도자료 연결, 먼저 확인할 종목의 순서, 새 공시 기간, 시장 리포트가 바뀔 때만 재생성, 회원별 분리. 동시 요청과 탈퇴 시 삭제는 `WATCHLIST_REPORT_TEST_DATABASE_URL`이 필요해 CI에서는 건너뜀 |
| `backend/tests/test_stock_reports.py` | 공유, 생성 중 응답, 종목·업종 요약과 이슈 선택, 주요 공시 선택과 실적 문장, 값이 없을 때의 문장, 늦게 저장된 시장·산업군 리포트 반영, KRX 기준가격 등락률과 20거래일 계산, 이전 규칙 버전 리포트의 재계산, 업종 비교와 제출일 제한, 시세 기준일의 시가총액 순위, 기준일까지의 차트 자료, 이동평균과 분할·병합·권리락 처리. |

- 표에 없는 테스트는 스톡냥이에서 가져온 것이며, 확인하는 내용은 각 파일의 첫 줄에 있음
- 백엔드의 사건 5종 목록(`chat/events.py`)이 `shared/ontology.json`과 같은지는 테스트로 확인하지 않음

| 평가 | 방법 | 목표 |
|---|---|---|
| 기존 챗봇 유지 | 스톡냥이 `backend/eval/`의 평가 코드와 질문으로 `report_id` 없이 측정 | 챗봇 수정 전 결과보다 낮지 않음 |
| 리포트 챗봇 | [챗봇 평가](../eval/chatbot_eval.md) | 기획안 10장 |
| 리포트의 정확도와 사용자 평가 | [웹 검색 비교](../eval/web_comparison.md), [사용자 평가](../eval/user_eval.md) | 기획안 10장 |

- 기존 챗봇 평가 코드(`rag_goal_eval.py`, `rag_goal_questions.csv`, `chat_eval.py`)는 이 저장소에 없음
- 질문 55개 중 46개 사용. 학습 자료 질문 9개(L07 ~ L15)는 이 서비스에 없는 학습 문항이 출처라 제외
- 스톡냥이의 마지막 기록(55개 기준 근거 일치 40건 중 38건, 거절 15건 중 15건)은 챗봇 프롬프트 `chat-v10`의 결과. 현재 코드는 `chat-v29`

## 14. 남은 작업과 알려진 문제

| 항목 | 위치 | 영향 |
|---|---|---|
| 리포트를 열고 산업군을 다른 말로 물으면 찾지 못함 | `chat/events.py`의 `match_sector`가 산업군 이름에 들어 있는 말과 "2차전지"만 인정 | 종목·시장 리포트를 열고 "조선 산업"의 공시를 물으면 "정확한 정보를 찾지 못했어요"로 답변. 리포트를 열지 않은 질문은 LLM이 산업군 목록에서 골라 조회됨 |
| 기준가격 채우기 (종목 리포트, 산업군 기간 수익률) | 이미 적재한 기간은 데이터 명세서 12장의 방법으로 채움. EC2의 DB는 2026-11-26 ~ 12-28의 22거래일을 채움 (2026-12-30) | EC2에서는 종목 리포트의 최근 20거래일 등락률을 계산할 수 있음. 3개월, 6개월 산업군 수익률은 기준가격이 없는 거래일에 기존 분할·병합 보정을 사용. 채우지 않은 DB에서는 최근 20거래일 등락률을 표시하지 못함 |
| 기존 챗봇 회귀 평가 | 13장의 평가 코드 가져오기 | 챗봇 수정 뒤 일반 질문의 정확도를 측정하지 않음. 리포트를 열지 않은 질문도 `chat-v14`부터 리포트를 먼저 사용하므로 다시 평가 필요. 리포트 질문 20개는 [평가 질문](../eval/chatbot_eval.md) 6장에서 확인 |
| 쓰지 않는 코드 제거 | 10장 | - |
| 장 중과 장외 시간의 실시간 시세 확인 | `stock_quote.py`의 `parse_quote`. 2026-12-31 휴장일의 응답과 가짜 응답으로만 확인 | 2027-01-04 장 중에 장 상태와 10초 갱신, 16:00 ~ 20:00에 현재가와 시각을 확인해야 함 |
| 서버 운영 검증 | EC2에서 일요일 `weekly`의 첫 예약 실행 (2027-01-03 00:30) | `daily`와 이어서 실행한 `news`는 2026-12-31까지의 예약 실행에서 모두 성공 ([Issue 59](https://github.com/AI-Campus-1st/finance_report_final_project/issues/59)). 예약 실행이 실패했을 때의 동작은 서버에서 확인한 적이 없음 |

## 15. 확정이 필요한 항목

| 항목 | 제안 | 이유 |
|---|---|---|
| WAT-03의 기준값 | 등락률 ±5%, 산업군과의 차이 3%p, 새 공시와 보도자료 최대 7일, 먼저 확인할 종목의 순서 | 자료로 알맞은 값을 비교하지 않고 정한 값 |
| `daily` 시작 시각 | 06:00으로 설정. EC2 소요 시간은 약 6분 ([데이터 수집](../ops/data_collection.md) 2장) | 리포트가 `daily` 직후에 생성되므로 `daily`의 소요 시간만큼 리포트가 늦어짐 |

알려진 한계

- 리포트로 답할 수 있는 질문인지는 LLM이 판단하므로, 회사 목록 질문에 일부 회사만 답할 수 있음
- 한국거래소만 쉬는 날(12월 31일 등) 뒤나 하루 생성이 빠진 날 뒤에는 새 공시 목록에서 하루치가 빠질 수 있음. 최근 1개월 건수에는 포함
- 시장·산업군의 `data_only` 리포트는 다음 실행에서 다시 생성되므로 `base_date`가 같은 리포트가 날짜만 다르게 2건 남을 수 있음
- 자료의 한계는 데이터 명세서 7-1, 10-4, 12장
