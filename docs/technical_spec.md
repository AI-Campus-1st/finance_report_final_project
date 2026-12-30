# 기술 명세서

- 작성일: 2026-12-29
- 근거: [기능 명세서](functions.md), [기획안](기획안.md), 이 저장소 develop `9fd90c6`, [스톡냥이](https://github.com/AI-Campus-1st/stock_nyange) develop `d0c3e57`
- "(제안)" 표시 항목은 팀 확정 전
- 코드 주석의 `docs/tech_spec.md`는 스톡냥이 저장소의 기술 명세서. 이 문서와 장 번호가 다름

## 1. 설계 방향

스톡냥이의 구조를 그대로 사용: 배치가 계산과 문장 작성을 끝내 DB에 저장하고, 백엔드는 저장된 값을 조회하고, 화면은 API 응답을 표시

### 1-1. 필수 범위에서 새로 늘어나는 것

| 구분 | 추가 | 대신 사용하는 것 |
|---|---|---|
| 서버, 컨테이너 | 없음 | 기존 `docker-compose.yml`의 4개 서비스 |
| DB 표, 마이그레이션 | 없음 | develop에 있는 `events`, `reports`, `report_claims`. 추가 값은 `reports.body`와 `report_claims.values`(JSONB)에 저장 |
| 외부 패키지 | 없음 | `openai`, `pandas`, `recharts`, `react-router-dom` |
| 환경 변수 | 없음 | 문장 작성은 `LLM_CHAT_MODEL`, 이슈 수집은 `LLM_NEWS_MODEL` |
| 실행 주기 | 없음 | `news` 주기의 단계를 교체하고 `daily`에 이어서 실행 |

### 1-2. 구현 상태

기능 명세서의 필수 기능 32개 기준

| 상태 | 기능 | 개수 |
|---|---|---|
| 구현됨 (스톡냥이 코드) | CHT-01 ~ CHT-03, WAT-02, ACC-01 ~ ACC-03, COM-03, COM-04, DAT-01, DAT-02, DAT-04, DAT-05 | 13 |
| 구현됨 (이 저장소에서 추가) | GEN-01, GEN-02, GEN-04, GEN-05, DAT-03. 5장의 보완 필요 | 5 |
| 일부 구현 | GEN-06. 생성 코드는 있고 매일 실행에 등록되지 않음 | 1 |
| 남음 | HOM-01, HOM-02, RPT-01 ~ RPT-05, CHT-04 ~ CHT-06, WAT-01, COM-01, GEN-03 | 13 |

## 2. 시스템 구성

```text
외부 API ─> pipeline (cron) ─────────────> PostgreSQL + pgvector
            collect: 수집·적재                     │
            process: 사건, 산업군 값, 규칙          │ 조회
            llm:     이슈, 문장, 검사, 임베딩        v
                                          backend (FastAPI) ─> frontend (React, nginx)
                                                 │
                                                 └─> OpenAI API (챗봇 질문이 있을 때만)
```

| 계층 | 책임 | 하지 않는 일 |
|---|---|---|
| `pipeline/` | 숫자 계산, 규칙 적용, 문장 작성과 검사, 저장 | 사용자 정보 사용 |
| `backend/` | 저장된 리포트 조회, 로그인 확인, 챗봇 답변, 사건 건수 조회 | 수익률·재무 재계산, 리포트 문장 생성 |
| `frontend/` | API 응답 표시, 화면 이동 | 투자 판단에 쓰이는 값 계산 |
| `shared/ontology.json` | 개체, 관계, 규칙 이름과 기준값 | - |

- `backend` 이미지에는 `pipeline/`과 `shared/`가 없음. 백엔드에 필요한 규칙 이름과 기준은 생성할 때 DB에 함께 저장(6-3)

| 구분 | 사용 기술 (모두 기존 버전 유지) |
|---|---|
| 배치 | Python 3.12, pandas 3.1.1, psycopg 3.3.9, openai 3.62.2 |
| 백엔드 | FastAPI 0.165.0, SQLAlchemy 2.1.9, Pydantic 2.14.4 |
| 화면 | React 18.3.1, react-router-dom 6.30.6, Recharts 3.11.3, Vite 6.0.7, vite-plugin-pwa 0.21.1 |
| DB | PostgreSQL 16, pgvector. 마이그레이션은 Alembic |

## 3. 기능별 재사용 지도

| 방법 | 뜻 |
|---|---|
| 그대로 | 코드 수정 없음. 문구만 고치는 경우 포함 |
| 수정 | 기존 파일 안에서 수정 |
| 이동 | 파일 이름을 바꾸고(`git mv`) 내용 수정. 기록 유지 |
| 새 파일 | 재사용할 코드가 없거나 역할이 다른 경우 |

### 3-1. 남은 기능

| 기능 | 재사용할 코드 | 방법 |
|---|---|---|
| HOM-01, HOM-02 | `backend/app/news.py`: 카드 조회, 상세 조회, 로그인 확인 구조 | `backend/app/reports.py`로 이동 |
| HOM-01, HOM-02 | `backend/app/sectors.py`: `personal_sector`, `chosen_sector` | 그대로 |
| HOM-01, HOM-02 | `frontend/src/news/NewsCards.jsx`: 조회, 로그인·업종 변경 때 재조회, 카드 색, 오류·빈 상태 | `frontend/src/reports/ReportCards.jsx`로 이동 |
| RPT-01, RPT-02 | `report_market.py`, `report_sector.py`의 `body` | 수정 (5-3) |
| RPT-01, RPT-02 | `PeersPage.jsx`: 재무비율 표, 기간 버튼, 차트 축·툴팁 설정, `pct`·`ratio` | 새 파일로 옮겨 사용 (9-2) |
| RPT-01, RPT-02 | `NewsCards.jsx`: `SourceItem`(기사 링크 1줄) | 그대로 |
| RPT-03 | `report_claims`의 `values`, `evidence` | 새 파일 `ClaimList.jsx` |
| RPT-04, RPT-05 | 최신 시장 리포트의 `body.sectors`(24개 산업군 값) | 새 화면 2개, API 2개 |
| CHT-04 | `chat/retrieval.py`: `Chunk`, `context_block`, `valid_citations`, `source_cards`. `prompts.py`: `ANSWER_SYSTEM`, `ADVICE_SYSTEM` | `service.py` 수정, 새 파일 `chat/report.py` |
| CHT-05 | `events` 표, `backend/app/analyst.py`의 `months_before` | 새 파일 `chat/report.py` |
| CHT-06 | `ChatPanel.jsx`의 추천 질문 버튼 | 수정 |
| WAT-01 | `WatchlistPage.jsx`, `peers.py`의 `sector_trends` | 버튼과 문구만 제거 |
| COM-01 | `TabBar.jsx`, `AppLayout.jsx`, `App.jsx` | 수정 |
| GEN-03 | `pipeline/llm/news_brief.py`: 웹 검색 호출, 1회 재시도, JSON 해석, 출처 보충, 금지 표현 | 수정 (5-4) |
| GEN-06 | `pipeline/run_all.py`: 실행 기록, 중복 실행 방지, 실패 시 계속 진행 | `STEPS` 1줄 교체 (5-1) |

### 3-2. 구현된 기능에서 고칠 부분

| 기능 | 위치 | 고칠 내용 |
|---|---|---|
| CHT-02 | `backend/app/chat/prompts.py`의 `APP_HELP_MESSAGE` | 메뉴 설명을 [홈], [산업군], [관심 종목]에 맞게 수정 |
| ACC-03 | `frontend/src/news/SectorPickModal.jsx` | "이 업종 뉴스"를 "이 업종 리포트"로 수정. 파일 위치 유지 |
| COM-01 | `frontend/src/layout/AppLayout.jsx` | 로그인 안내 바의 "관심 업종 뉴스"를 "관심 업종 리포트"로 수정 |
| GEN-01, GEN-02 | `pipeline/process/sector_rules.py` | 5-2 |
| DAT-03 | `pipeline/process/disclosure_events.py` | 5-6 |

나머지 유지 기능은 코드 수정 없음

## 4. 날짜 기준

시세와 공시는 공개 시각이 달라 날짜 3개를 구분

| 이름 | 뜻 | 정하는 방법 | 저장 위치 |
|---|---|---|---|
| `report_date` | 리포트 날짜 | 실행일 (한국 시간) | `reports.report_date` |
| `base_date` | 시세 기준일 | `raw_prices`(출처 `krx`)의 마지막 거래일 | `reports.base_date` |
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
| 사건 건수, 재무 부담의 자금 조달 공시, 최근 1개월 의견 | `filing_date`까지 |
| 새 공시, 새 사건, 새 업계 의견 | `base_date` 다음 날 ~ `filing_date`. 휴장일이 없으면 직전 거래일 하루 |

- 최근 1개월: `filing_date`의 1개월 전 날짜보다 뒤이고 `filing_date`까지. 1개월 전 같은 날짜가 없으면 그 달의 마지막 날

## 5. 파이프라인

### 5-1. 실행 순서 (GEN-06)

| 주기 | 시각 | 단계 | 바꿀 점 |
|---|---|---|---|
| `daily` | 06:00 | 시세 → 업종 → 보도자료 → 금리 → 공시 → 사건 → 의견 → 업계 의견 요약 → 임베딩 | 시작 시각을 06:00으로 변경 |
| `news` | `daily`가 끝난 직후 | `build_reports` | `build_news_briefs`를 교체하고 `daily`와 같은 cron 줄에서 실행 |
| `weekly` | 일요일 00:30 | 고유번호, 기업 정보, 재무, 감사의견 | 시작 시각을 00:30으로 변경 |

- `run_all.py`의 `STEPS['news']`를 `('build_reports', report.run)`으로 교체
- `pipeline/crontab.example`의 시각과 설명, `run_all.py` 첫머리의 주기 설명도 함께 수정
- 주기 이름 `news`는 유지. `pipeline_runs.schedule`의 허용 값이라 이름을 바꾸면 마이그레이션이 필요
- 생성 순서: 시장 1건, 산업군 4건. `sector_rules.load`와 `compute`는 한 번만 실행 (현재 `report.py`와 같음)
- `report.py`에 `--report-date` 추가 (평가용 지난 날짜 생성)
  - `report_date`가 오늘이 아니면 `--base-date`도 필수. 지난 날짜에는 이슈를 수집하지 않음
  - 현재는 지난 `base_date`로 실행해도 `report_date`가 오늘이라 오늘 리포트를 덮어씀

| 상황 | 처리 |
|---|---|
| 같은 `base_date`의 `generated` 리포트가 있음 | 건너뜀. `--force`면 다시 생성 |
| 같은 날 다시 생성 | 같은 `report_id`의 내용을 교체 (`uq_reports_day`) |

종목 리포트는 로그인 후 관심 종목에서 열며, 종목코드와 해당 종목의 최신 KRX 시세 기준일로 공용 저장본 조회. 저장본이 없으면 PostgreSQL 트랜잭션 잠금을 얻은 요청 한 건만 생성. 생성 중 응답은 202이며 화면에서 재조회. 당일 신규 10건 이후 또는 모델 호출 실패 시 시세 기본 문장을 같은 키로 저장해 반복 호출 방지. 데이터 기준일이 바뀌면 첫 조회에서 새 리포트 생성.
| LLM 오류 또는 검사 2회 실패 | 기본 문장으로 저장(`data_only`)하고 다음 리포트 진행. 단계는 실패로 기록 |
| 이슈 수집 실패 | 이슈를 빈 목록으로 두고 계속 진행. 로그에 기록 |
| 마지막 공시 적재 뒤 사건 추출이 끝나지 않음 | 리포트를 생성하지 않고 중단. 단계는 실패로 기록. `extract_events`를 실행한 뒤 다시 생성 |

### 5-2. 산업군 값과 규칙 보완 (GEN-01, GEN-02)

`pipeline/process/sector_rules.py`. 계산식과 규칙 7종의 기준값은 유지

| 위치 | 수정 |
|---|---|
| `load(conn, base_date, filing_date=None)` | 사건과 의견을 `filing_date`까지 조회. 결과에 `filing_date` 추가 |
| `compute` | 최근 1개월, 이전 12개월, 최근 6개월 사건 기간을 `filing_date` 기준으로 계산. `filing_date`가 없으면 `base_date` 사용 (기존 테스트 유지) |
| 산업군 결과 | `audit_unknown` 추가: 해당 사업연도 감사의견이 없거나 "확인 불가"인 회사 수 |
| 종목 고유 움직임의 시세 근거 | `change`(등락률) 추가. 산업 동반 움직임의 근거와 같은 형식 |
| `RULE_VERSION` | `sector-rules-v2` |

`shared/ontology.json`의 규칙마다 화면에 표시할 기준 문장 `criteria` 추가. 숫자는 `thresholds`에서 채움

```json
"event_surge": {
  "criteria": "최근 1개월 건수가 {min_count}건 이상이고, 이전 12개월 월평균의 {average_times}배 이상",
  "thresholds": {"average_times": 2, "min_count": 3}
}
```

### 5-3. 내용 선정 보완 (RPT-01, RPT-02)

| 파일 | 수정 |
|---|---|
| `report_market.py` | `major_events`, `new_opinions`의 기간을 `base_date` 다음 날 ~ `filing_date`로 변경 |
| `report_market.py` | 새 업계 의견이 있으면 `mart_analyst_summaries`의 최신 `headline`을 `analyst_headline`에 저장 |
| `report_sector.py` | `new_events` 추가: 새 사건 공시 목록. `events`와 `raw_disclosures`를 접수번호로 연결 |
| `report_sector.py` | `audit_unknown` 추가. `analyst_opinions`의 기준을 `filing_date`로 변경 |
| `report_common.py` | `group_claims`가 `values`에 `rule_name`, `criteria` 저장 |
| `report_common.py` | 챗봇이 읽을 사실 목록 `facts` 생성 |

- `facts`: `body_lines`와 `claim_lines`의 줄에 다음을 추가한 문자열 목록. 백엔드에 같은 계산을 다시 만들지 않기 위해 저장
  - 시장: 24개 산업군의 하루 중앙값 순위, 최근 1개월 시장 대비 순위
  - 산업군: 새 사건 공시, 감사의견 확인 불가 회사 수, 확인할 점
- 문장 작성 LLM에는 지금처럼 `body_lines`와 `claim_lines`만 전달하므로 프롬프트와 비용이 바뀌지 않음

### 5-4. 이슈 수집 (GEN-03)

`pipeline/llm/news_brief.py` 안에서 카드 생성 함수를 이슈 수집 함수로 교체

| 현재 | 변경 |
|---|---|
| `CARD_SYSTEM`, `card_prompt` | 이슈 최대 3개를 JSON으로 받는 지시문. "최근 24시간 기사", "새 문장으로 작성" 규칙 유지 |
| `write_card` | `find_issues(client, model, today, sector=None)`. 웹 검색 도구와 1회 재시도 유지 |
| `check_card` | 이슈별 검사. 통과한 이슈만 남기고, 0개이면 1회 재시도 |
| `parse_json`, `strip_citations`, `citations`, `make_client`, `BANNED` | 그대로. `report_common.py`와 `report.py`에서도 사용 중 |
| `target_sectors`, `PERSONAL_SECTOR_SQL`, `save_card`, `run` | 제거. 대상은 `REPORT_SECTORS`, 저장은 `report_common.save` 사용 |

```json
{"text": "이슈 1문장", "sectors": ["반도체 및 디스플레이"], "companies": ["가상전자"],
 "sources": [{"title": "기사 제목", "url": "https://...", "publisher": "매체", "published_at": "2026-12-29"}]}
```

- 검사: 1줄 160자 이하, 금지 표현 없음, `http(s)` 주소가 있는 출처 1개 이상
- 응답에 인용 주소(`url_citation`)가 있으면 그 목록에 있는 출처만 남김 (제안). LLM이 만든 주소를 거르기 위함. `utm_source` 같은 추적 값은 빼고 비교
- `sectors`, `companies`는 `stock_sectors`에 있는 이름만 남김
- 이슈는 분석 문장과 `facts`에 넣지 않고 `body.issues`에만 저장
- 모델은 `LLM_NEWS_MODEL`, 없으면 `LLM_CHAT_MODEL`
- `shared/ontology.json`에 이슈 개체와 산업군·회사 언급 관계 추가

### 5-5. 문장 작성과 검사 (GEN-04, GEN-05)

`report_common.py`의 `write`, `check`, `save`를 그대로 사용

```text
build (코드) -> draft -> write (LLM) -> check (코드) -> save
                            ^               │ 실패: 이유를 붙여 1회 재작성
                            └───────────────┘ 다시 실패: default_written (data_only)
```

- 실행당 LLM 호출: 문장 작성 5~10회, 웹 검색 5~10회. 토큰 수는 문장 작성만 `reports.usage`에 저장
- 한계: 2자 이하 회사 이름은 "항목에 없는 이름" 검사에서 제외됨. 해석이 타당한지는 판정하지 못하므로 사람 평가 필요

### 5-6. 사건 추출 보완 (DAT-03)

- [Issue 15](https://github.com/AI-Campus-1st/finance_report_final_project/issues/15): 철회 뒤에 본문 없는 정정 공시가 오면 `withdrawn_on`이 지워짐. `build_events`에서 본문 값이 있거나 철회일 때만 갱신하도록 수정
- 사건 건수와 CHT-05의 정확도에 영향을 주므로 두 기능의 평가 전에 완료

## 6. 데이터

### 6-1. 사용하는 표

| 용도 | 표 | 쓰는 곳 |
|---|---|---|
| 리포트 | `reports`, `report_claims` | 배치가 저장, 백엔드가 조회 |
| 사건 | `events` | 배치가 저장, 백엔드가 조회(CHT-05) |
| 산업군 구성 | `stock_sectors` | 배치가 저장, 양쪽에서 조회 |
| 회원 | `users`, `sessions`, `user_sector_prefs`, `user_sector_signals`, `user_watchlist`, `llm_usage` | 백엔드 |
| 챗봇 검색 | `public_docs`, `glossary` | 배치가 저장, 백엔드가 조회 |
| 원본과 계산 자료 | `raw_*`, `mart_*` | 배치. `raw_prices`, `raw_analyst_opinions`, `mart_sector_trend`는 백엔드도 조회 |

- 백엔드 모델은 `events`에 대응하는 `Event`만 추가. `Report`, `ReportClaim`은 있음
- `news_briefs` 표는 사용하지 않지만 삭제하지 않음. 모델 `NewsBrief`만 제거

### 6-2. `reports.body`

| 항목 | 시장 | 산업군 | 내용 | 상태 |
|---|---|---|---|---|
| `market` | O | - | 지수, 금리, 시장 수익률 | 있음 |
| `sectors` | O | - | 24개 산업군의 하루 중앙값, 1·3·6개월 수익률과 시장 대비 차이 | 있음 |
| `trend` | - | O | 산업군의 하루 중앙값, 1·3·6개월 수익률, 시장 대비 차이, 종목 중앙값 | 있음 |
| `events` | O | O | 시장: 큰 회사의 주요사항보고서 목록. 산업군: 사건 종류별 최근 1개월 건수와 월평균 | 있음 |
| `leaders`, `fiscal_year` | - | O | 시가총액 상위 5개의 재무 값과 기준 사업연도 | 있음 |
| `analyst` | O | O | 증권사, 발표일, 대상, 의견 | 있음 |
| `watch` | - | O | 확인할 점 최대 3개 | 있음 |
| `issues` | O | O | 5-4의 형식. 현재는 빈 목록 | 채우기 |
| `filing_date` | O | O | 공시 기준일 | 있음 |
| `analyst_headline` | O | - | 업계 의견 한 줄 요약 또는 `null` | 추가 |
| `new_events` | - | O | 회사, 사건 종류, 접수번호, 제목, 날짜 | 있음 |
| `audit_unknown` | - | O | 감사의견을 확인할 수 없는 회사 수 | 있음 |
| `facts` | O | O | 챗봇이 읽는 사실 목록. 조회 API 응답에서는 제외 | 추가 |

- 값이 없으면 항목을 빼지 않고 `null` 또는 빈 목록 저장
- `tests/fixtures/report_market.json`, `report_sector.json`에도 같은 항목 추가

### 6-3. `report_claims`

| 열 | 내용 |
|---|---|
| `text`, `tone`, `rule`, `seq` | 분석 문장, 긍정·부정·중립, 규칙 키, 순서 |
| `values` | `{rule_name, criteria, count, items}`. `items`는 시가총액이 큰 순서로 최대 5개. 실적 전환은 `to_profit`과 `to_loss`, 감사 위험은 `reasons` 추가 |
| `evidence` | 최대 5개. 여러 산업군을 묶은 문장은 저장할 때 문장에 나온 산업군과 사건 종류의 근거만 고름. 아래 형식 |

| `evidence.type` | 항목 |
|---|---|
| `disclosure` | `rcept_no`, `title`, `stock_code`, `stock_name`, `sector_name` |
| `price` | `date`, `previous_date`, `stock_code`, `stock_name`, `sector_name`, `change` |
| `analyst_opinion` | `broker`, `post_id`, `published_at`, `sector_name`. 종목 의견은 `stock_code`, `stock_name` 추가 |

- `sector_name`은 관계 보기(RPT-07)에서 회사를 산업군에 연결할 때 사용. 이 항목을 추가하기 전에 만든 리포트와 종목 리포트에는 없음
- `rule_name`과 `criteria`를 생성 시점에 저장하는 이유: 기준값을 바꿔도 지난 리포트에는 당시 기준이 표시되고, 백엔드가 `shared/ontology.json`을 읽지 않아도 됨

## 7. API

기존 API 중 계정, 관심 종목, 용어 사전, 데이터 기준 시점, 챗봇 기록은 변경 없음. 오류 형식은 `{"error": {"code", "message"}}`

- DB에 연결하지 못하면 모든 API가 5초 안팎에 503 `DB_UNAVAILABLE` 응답. `GET /api/health`도 DB 연결을 확인

| 주소 | 로그인 | 응답 | 구분 |
|---|---|---|---|
| `GET /api/reports/today` | 선택 | 홈 카드 2개 | `GET /api/news/today`에서 변경 |
| `GET /api/reports/{report_id}` | 산업군만 필요 | 리포트 상세 | `GET /api/news/{brief_id}`에서 변경 |
| `GET /api/reports?sector_name=&limit=30` | 필요 | 지난 리포트 목록, 최신순. `limit`은 1~30. 항목은 홈 카드(7-1)와 같음 | 추가 |
| `GET /api/sectors/overview` | 불필요 | 24개 산업군의 흐름 | 추가 |
| `POST /api/chat` | 필요 | 답변 | 요청에 `report_id` 추가 |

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
- `sector`: `personal_sector`, `chosen_sector` 순서로 찾아 리포트가 있는 첫 산업군의 최신 리포트
  - 기존 뉴스 카드와 달리 시장 리포트와 날짜가 같지 않아도 표시. 산업군 1건의 생성이 실패한 날에 직전 리포트를 보여 주기 위함
- `sector_trend`: 둘 다 리포트가 없을 때만 값이 있음. `chosen_sector`의 값을 최신 시장 리포트의 `body.sectors`에서 조회
- 비로그인이면 `sector`와 `sector_trend` 모두 `null`
- 리포트 제공 산업군 목록은 백엔드에 두지 않고 `reports`에 리포트가 있는지로 판단. 24개로 늘려도 백엔드 수정 없음

### 7-2. 리포트 상세

- 홈 카드의 항목에 `status`, `body`(`facts` 제외), `claims` 추가
- `claims`: `claim_id`, `seq`, `text`, `tone`, `rule`, `rule_name`, `criteria`, `values`, `evidence`
- 공시 원문 주소와 접수일은 화면에서 접수번호로 만듦: `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=<접수번호>`, 접수일은 앞 8자리

### 7-3. 산업군 흐름

- 응답: `report_date`, `base_date`, `sectors`. 산업군마다 `sector_trend`와 같은 값에 최신 리포트 번호 `report_id`(없으면 `null`) 추가
- 최신 시장 리포트의 `body.sectors`를 사용하고 다시 계산하지 않음

### 7-4. 오류

| 상황 | 응답 |
|---|---|
| 없는 리포트 (상세, 챗봇) | `404 REPORT_NOT_FOUND` |
| 비로그인으로 산업군 리포트나 지난 리포트 조회 | `401 UNAUTHORIZED` |
| 리포트가 없는 산업군의 지난 리포트 | 빈 목록 |

`/api/reports/today`는 `/api/reports/{report_id}`보다 먼저 등록

## 8. 챗봇

### 8-1. 처리 순서

`report_id`가 없으면 최신 시장 리포트를 기본으로 사용. 처리 순서는 아래와 같고 차이는 세 가지

- 질문 분류에 24개 산업군 이름과 `sectors` 항목(최대 2개)을 추가하고, 그 산업군의 최신 리포트를 시장 리포트 앞에 근거로 추가. 리포트가 없는 산업군은 시장 리포트의 순위로 답변
- 산업군이 없는 개념 질문과 특정 회사의 공시·매매 질문은 5번을 건너뜀
- 매매 권유 질문에 리포트로 답하지 못하면 7번의 검색으로 진행. 조건 조회의 `sector`가 비어 있고 `sectors`가 1개면 그 산업군으로 조회, 2개면 조건 조회를 건너뜀

시장 리포트가 1건도 없으면 리포트 단계를 모두 건너뜀

1. 질문 길이 확인, **`report_id`가 있으면 리포트 조회(없으면 404, 질문 수 차감 전)**, 하루 질문 수 차감
2. 뜻만 묻는 질문이면 용어 사전으로 답변
3. 질문 분류(LLM). **리포트가 있으면 리포트 이름과 `event_filter` 항목을 분류 지시문 뒤에 추가**
4. 금융과 무관한 질문과 앱 사용법은 고정 문구로 답변
5. **리포트 근거로 답변(8-2). 인용한 근거가 없으면 다음 단계로 진행**
6. **`event_filter`가 유효하고 매매 권유가 아니면 조건 조회(8-3)로 답변**
7. 기존 공시·보도자료 검색과 답변

- 리포트에 있는 건수와 순위는 5번에서 답하고, 리포트에 없는 회사 목록·기간·사건 종류는 6번에서 답함
- 매매 권유 질문은 5번에서 `ADVICE_SYSTEM`을 사용해 거절 문구를 먼저 표시
- 대화 저장, 최근 대화 3개 반영, 하루 20회 제한, 업종 관심 신호 적립은 기존 코드 사용

| 질문 | LLM 호출 | 임베딩 |
|---|---|---|
| 용어 뜻 | 0회 | 0회 |
| 리포트로 답한 질문 | 2회 (분류, 답변) | 0회 |
| 리포트에 답이 없어 조건 조회로 답한 질문 | 2회 (분류, 답변 시도) | 0회 |
| 리포트에 답이 없어 검색한 질문 | 3회. 근거 없는 개념 질문은 4회 | 1회 |

- 호출 제한 시간이 30초이므로 `frontend/nginx.conf`의 `proxy_read_timeout`을 60초에서 120초로 변경 (제안)

### 8-2. 리포트 기준 답변 (CHT-04)

리포트를 검색 결과와 같은 `Chunk` 목록으로 바꿔 기존 답변 함수에 전달

| `source_type` | `content` | 출처 카드 |
|---|---|---|
| `report` | 대상(시장 전체, 산업군, 종목 이름), `body.facts`, 증권사 의견 목록 | "리포트", 리포트 이름과 날짜. 원문 링크 없음 |
| `disclosure` | 분석 문장과 해당 공시 제목 | "공시", DART 원문 링크. 날짜는 접수번호 앞 8자리 |
| `web` | 이슈 문장 | "웹 검색", 기사 링크 |
| `glossary` | 질문에 든 용어의 사전 풀이. 개념 질문일 때만 추가 | "용어 사전" |

- `retrieval.py`의 `SOURCE_LABELS`에 `report` 추가. 날짜가 없는 기사도 넣을 수 있게 `context_block`과 `source_cards`에서 빈 날짜 허용
- 공시의 `source_key`는 접수번호. `public_docs`의 키와 같아 업종 관심 신호 적립(`record_chat_signals`)을 수정 없이 사용
- `answer_type`은 `report`. 화면은 기존 답변과 같은 모양으로 표시
- 리포트가 있을 때만 `ANSWER_SYSTEM` 뒤에 지시문 1개 추가: 회사 목록을 묻는데 근거에 일부 회사만 있으면 답할 수 없는 질문으로 처리. 문장별 근거가 최대 5개라 일부를 전체 목록처럼 답하는 것을 막기 위함
- `body.facts`가 없는 리포트는 5번을 건너뛰고 다음 단계로 진행

### 8-3. 조건으로 찾는 질문 (CHT-05)

```json
"event_filter": {"sector": "배터리 및 전기 장비", "event_types": ["유상증자", "전환사채"], "months": 1}
```

| 값 | 검증 (`chat/report.py`) |
|---|---|
| `sector` | `latest_sector_names`에 있는 이름. 비어 있으면 산업군 리포트는 그 산업군, 시장 리포트는 24개 전체 |
| `event_types` | 사건 5종만 허용. DB 값은 `최대주주변경`이고 화면에는 "최대주주 변경"으로 표시. "자금 조달"은 유상증자와 전환사채 |
| `months` | 1~12 (제안). 비어 있으면 1 |

- 형식이 맞지 않거나 허용 값이 아니면 `event_filter`를 버리고 검색으로 진행
- 조회 조건: 산업군, 사건 종류, 기간(4장의 최근 1개월과 같은 방식), `withdrawn_on`이 없거나 기준일보다 뒤
- 기준일은 리포트의 `body.filing_date`, 산업군 구성은 리포트의 `base_date`에 맞는 `stock_sectors`. 같은 조건의 건수가 리포트의 `body.events`와 일치
- 답변 문장은 LLM 없이 코드로 작성: 조건과 기간, 전체 건수, 회사 수, 최근 공시 순서의 회사 최대 10개
- 출처 카드는 회사마다 가장 최근 공시 1건. `answer_type`은 `events`
- 0건이면 사용한 조건과 함께 0건으로 답변

### 8-4. 추천 질문 (CHT-06)

`backend/app/reports.py`에서 조건에 맞는 질문을 위에서부터 3개 선택. 답할 자료가 있는 질문만 표시

| 리포트 | 질문 | 조건 |
|---|---|---|
| 시장 | 오늘 가장 약했던 산업군은 어디야? | 항상 |
| 시장 | 평소보다 공시가 늘어난 산업군은 어디야? | 사건 집중 문장 있음 |
| 시장 | 산업군과 다르게 움직인 종목은 어디야? | 종목 고유 움직임 문장 있음 |
| 시장 | 최근 1개월 가장 강했던 산업군은 어디야? | 항상 |
| 시장 | 국고채 금리는 어떻게 변했어? | 금리 값 있음 |
| 산업군 | 이 산업에서 자금 조달 공시를 낸 회사는 어디야? | 유상증자·전환사채 최근 1건 이상 |
| 산업군 | 영업이익이 흑자나 적자로 바뀐 회사는 몇 개야? | 실적 전환 문장 있음 |
| 산업군 | 감사의견을 확인해야 하는 회사가 있어? | 감사 위험 문장 있음 |
| 산업군 | 이 산업은 시장보다 강했어? | 1개월 값 있음 |
| 산업군 | 대표 기업의 부채비율을 비교해 줘 | 대표 기업 값 있음 |
| 산업군 | 최근 1개월 사건 공시는 몇 건이야? | 항상 |

- 오른쪽 아래 버튼으로 열면 `SUGGESTIONS` 3개 사용. 시장·산업군 리포트로 답할 수 있는 질문만 넣음

## 9. 화면

### 9-1. 주소

| 주소 | 화면 | 파일 | 구분 |
|---|---|---|---|
| `/home` | 홈 | `pages/HomePage.jsx`, `reports/ReportCards.jsx` | 변경 |
| `/reports/:id` | 리포트 상세 | `reports/ReportPage.jsx` | 추가 |
| `/reports/:id/relations` | 관계 보기 | `reports/RelationPage.jsx`, `reports/relations.js` | 추가 |
| `/sectors` | 산업군 목록 | `sectors/SectorsPage.jsx` | 추가 |
| `/sectors/:name` | 산업군 1개 | `sectors/SectorPage.jsx` | 추가 |
| `/watchlist`, `/account` | 관심 종목, 계정 | 기존 파일 | 유지 |
| `/analyst`, `/stocks/:code/peers` | - | - | 제거. 기존 규칙에 따라 홈으로 이동 |

### 9-2. 구성 요소

| 파일 | 내용 | 재사용 |
|---|---|---|
| `reports/ReportCards.jsx` | 홈 카드 2개. 카드 전체 버튼을 [자세히 보기], [챗봇에게 질문하기]로 변경. 산업군 흐름만 있는 카드 추가 | `NewsCards.jsx` 이동 |
| `reports/ReportPage.jsx` | 날짜, 제목, 요약, 항목, 분석, 근거 목록. 401이면 `Locked` 표시 | `StatusView.jsx` |
| `reports/ClaimList.jsx` | 분석 문장과 [근거 보기]. HTML `<details>` 사용 | - |
| `reports/MarketSections.jsx` | 지수·금리, 산업군 순위, 주요 공시, 이슈, 의견 | `SourceItem`, `.peers-table` |
| `reports/SectorSections.jsx` | 흐름, 사건, 이슈, 대표 기업, 감사의견, 의견, 확인할 점 | `PeersPage.jsx`의 재무비율 표 |
| `reports/TrendChart.jsx` | 1·3·6개월 산업군과 시장 수익률 막대 차트. 필요할 때만 내려받음 | `PeersPage.jsx`의 축, 툴팁, 색 |
| `sectors/SectorsPage.jsx` | 24개 산업군 표, 기간 버튼, "리포트 있음" 표시 | `PeersPage.jsx`의 기간 버튼과 표 |
| `sectors/SectorPage.jsx` | 흐름, 최신 리포트([자세히 보기], [챗봇에게 질문하기]), 지난 리포트. 목록은 `RequireLogin`으로 보호 | `RequireLogin.jsx` |
| `chat/chatContext.jsx` | 챗봇 창의 열림 상태와 질문 중인 리포트 | `auth.jsx`와 같은 Context 방식 |

- 차트의 시장 수익률은 `return - excess`로 표시. 일별 시세를 추가로 저장하지 않음
- 산업군 순위는 `body.sectors`의 `excess_1m`이 큰 3개와 작은 3개
- 감사의견 항목은 감사 위험 분석 문장의 `values`(회사 수, 상위 5개)와 `body.audit_unknown` 사용
- 근거 목록은 `claims`의 공시, `issues`의 기사, `analyst`의 의견을 화면에서 모아 중복 제거

### 9-3. 챗봇 창 연결

| 파일 | 수정 |
|---|---|
| `layout/ChatbotButton.jsx` | 열림 상태를 `chatContext`에서 사용. 비로그인 잠금 안내는 유지 |
| `chat/ChatPanel.jsx` | 질문 중인 리포트 이름과 [끄기], 리포트별 추천 질문 표시. 리포트가 있으면 이전 대화가 있어도 추천 질문 표시 |
| `api.js` | `chatAsk`에 `reportId` 추가. 뉴스, 애널리스트 업종, 대장주 비교 함수 제거 |

- 공유 상태: `{open, report: {report_id, title, suggested_questions}}`
- [챗봇에게 질문하기]: `report`를 바꾸고 창을 엶. 이전 대화는 유지
- `title`: "오늘의 리포트", "<산업군 이름> 리포트", 종목 리포트는 "<종목 이름> 리포트"
- 오른쪽 아래 버튼: `report`를 비우고 창을 엶
- `REPORT_NOT_FOUND` 응답: 오류 문구를 표시하고 `report`를 비움
- 새로고침하면 `report`가 비워지고 대화만 복원

### 9-4. 메뉴와 화면 폭

- `TabBar.jsx`: [홈], [산업군], [관심 종목]. 비로그인 잠금은 [관심 종목]에만 표시
- 기존 `styles.css`의 1099px, 767px 기준과 색 변수 사용. 표는 `.table-scroll` 안에 배치
- 확인 폭: 390px, 768px, 1440px

### 9-5. 관심 종목 (WAT-01)

- `WatchlistPage.jsx`에서 [대장주 비교] 버튼과 `Link` 제거
- 대장주 비교를 안내하는 문구 3곳을 "최근 1개월 비교" 기준으로 수정. 비교 한 줄(`trendLine`)과 `GET /api/me/watchlist/sector-trends`는 유지

## 10. 제거할 코드

리포트 화면이 동작한 뒤 마지막에 제거. 스톡냥이 저장소에는 그대로 남음

| 대상 | 제거 | 유지 | 함께 고칠 테스트 |
|---|---|---|---|
| `backend/app/interest.py` | 파일 전체 | `ANALYST_SECTOR_MAP`은 `sector_rules.py`의 값 사용 | `test_interest.py` 제거, `test_sector_rules.py`의 백엔드 비교 제거 |
| `backend/app/peers.py` | `GET /api/stocks/{code}/peers`, `peers`, `chart_of`, `financial_ratios`, `stock_exists`, 재무 계정 상수 | `sector_trends`와 그 계산 함수 | `test_peers.py`, `test_sector_rules.py` |
| `backend/app/analyst.py` | `GET /api/analyst/sectors`, `sector_opinions` | `stock_opinions`, `months_before` | `test_analyst.py` |
| `backend/app/models.py` | `NewsBrief`, `MartAnalystSummary`, `RawFinancial` | 나머지 | `test_news.py`, `test_analyst.py`, `test_peers.py` |
| `frontend/src/analyst/AnalystPage.jsx`, `peers/PeersPage.jsx` | 파일 전체 | `AnalystStockModal.jsx` | - |
| `frontend/src/news/NewsCards.jsx`의 상세 팝업 | `NewsDetailModal` | `SourceItem` | - |

- `backend/app/main.py`의 라우터 등록과 `README.md`의 기능 설명도 함께 수정
- `test_news.py`에는 업종 선택과 관심 신호 테스트가 있으므로 `test_reports.py`로 이름을 바꾸고 해당 테스트 유지

## 11. 선택 기능

필수 범위가 끝난 뒤 진행. RPT-07을 제외하고 마이그레이션 필요

| 기능 | 재사용할 코드 | 추가 |
|---|---|---|
| RPT-06 종목 리포트 | `report_common.py`의 묶기·작성·검사·저장, `analyst.py`의 5단계 의견, 리포트 상세 화면 | `reports.kind`에 `stock` 허용, `stock_code` 열, 중복 방지 조건 변경, `report_stock.py` |
| RPT-06 주가 차트 | 스톡냥이 `frontend/src/challenge/MaterialChart.jsx`(날짜 표시가 있는 종가 차트), `backend/app/challenge.py`의 `chart_of` | 표시할 날짜를 여러 개로 확장 |
| DAT-06 움직임과 공시 연결 | `sector_rules.py`의 `daily_returns`, `price_jumps.py`의 제외 조건 | `event_links` 표 |
| DAT-07 사건 뒤 주가 변화 | `events`, `daily_returns` | `event_returns` 표 |
| RPT-07 관계 보기 | `shared/ontology.json`의 관계, `claims`의 값과 근거 | 화면 1개, 근거의 `sector_name`. DB 표와 API 변경 없음 |

- 분할·병합 제외는 `daily_returns`의 방식(가격제한폭 초과와 주식 수 변화)을 사용. `price_adjust_events.py`는 2026-12-04까지만 있는 pykrx 수정주가가 필요

## 12. 보안과 LLM 전송 데이터

| 호출 | 보내는 값 | 보내지 않는 값 |
|---|---|---|
| 리포트 문장 작성 | 산업군 이름, 계산 값, 규칙별 기본 문장 | 사용자 정보 |
| 이슈 수집 | 날짜, 산업군 이름 | 사용자 정보, 빅카인즈 기사 |
| 챗봇 분류와 답변 | 질문, 최근 대화 3개(분류만), 리포트 사실과 근거, 검색 근거 | 닉네임, 회원 번호, 세션, 관심 종목 |
| 챗봇 웹 검색 | 질문 | 이전 대화, 리포트, 사용자 정보 |

- 로그인, 세션, 요청 위조 방어, 로그인 시도 제한은 기존 코드 사용
- 산업군 리포트의 로그인 확인은 서버에서 처리. 화면의 잠금 표시는 안내용
- 이슈의 기사 주소는 `http(s)`만 저장하고 새 창에서 `rel="noopener noreferrer"`로 엶
- LLM이 고른 조건은 허용 목록으로 확인한 뒤 바인딩 값으로만 조회. LLM이 SQL을 만들지 않음
- 서버 DB에 반영할 작업은 로컬 DB에서 시험하고 승인받은 뒤 진행

## 13. 테스트

DB와 API 키 없이 실행하는 기존 방식(SQLite, 가짜 LLM) 유지. CI 설정 변경 없음

| 파일 | 확인할 내용 |
|---|---|
| `tests/test_sector_rules.py` | `base_date`보다 뒤, `filing_date` 이전의 사건이 건수에 포함됨. `audit_unknown` 값 |
| `tests/test_report_build.py` | 추가한 `body` 항목이 예시 자료와 같은 형식. `values`에 `rule_name`, `criteria` 있음 |
| `tests/test_ontology.py` | 모든 규칙의 `criteria`를 `thresholds`로 채울 수 있음 |
| `tests/test_news_brief.py` | 주소 없는 이슈, 금지 표현이 있는 이슈 제외. 2회 실패하면 빈 목록 |
| `tests/test_disclosure_events.py` | 철회 뒤 본문 없는 정정 공시가 와도 철회일 유지 |
| `backend/tests/test_reports.py` | 최신 리포트 선택, 관심 업종 대체 순서, 404, 비로그인 401, `facts` 제외 |
| `backend/tests/test_chat.py` | `report_id`가 없으면 기존 테스트 통과. 조건 검증, 철회 제외, 0건, 리포트로 답하면 조건 조회를 하지 않음, 리포트에 답이 없으면 조건 조회와 검색 순서로 진행, 없는 리포트에서 질문 수가 줄지 않음 |

- `test_chat.py`의 가짜 LLM은 분류 지시문이 정확히 같은지로 구분하므로 시작 부분 비교로 수정
- 사건 5종 목록은 백엔드와 `shared/ontology.json`에 따로 있으므로 같은지 테스트로 확인

| 평가 | 방법 | 목표 |
|---|---|---|
| 기존 챗봇 유지 | 스톡냥이 `backend/eval/`의 평가 코드와 질문을 가져와, 챗봇 수정 전과 후에 `report_id` 없이 측정 | 수정 전 결과보다 낮지 않음 |
| 숫자, 근거, 챗봇, 안전성 | 기획안 10장 | 기획안 10장 |

- 가져올 파일: `rag_goal_eval.py`, `rag_goal_questions.csv`, `chat_eval.py`(환경 변수를 읽는 함수 사용)
- 질문 55개 중 46개 사용. 학습 자료 질문 9개(L07 ~ L15)는 이 서비스에 없는 학습 문항이 출처라 제외
- 스톡냥이의 마지막 기록(55개 기준 근거 일치 40건 중 38건, 거절 15건 중 15건)은 챗봇 프롬프트 `chat-v10`의 결과. 현재 코드는 `chat-v13`이라 수정 전 값을 다시 측정

## 14. 구현 순서

작업 번호는 [작업분담.md](작업분담.md) 기준

| 순서 | 작업 | 내용 | 끝난 뒤 가능한 것 |
|---|---|---|---|
| 1 | G3, T3 | `reports.py`로 이동, 상세 화면 틀, 홈 카드 | 예시 자료(`load_sample_reports.py`)로 화면 확인 |
| 2 | P3, 5-2, 5-3 | 철회 오류, 날짜 기준, `body` 보완 | 실제 리포트의 값 확정 |
| 3 | T2, S2 | 이슈 수집 | 이슈가 있는 리포트 |
| 4 | T4, S3, S4 | 시장·산업군 항목, 산업군 화면 | 리포트 화면 완성 |
| 5 | Q1 ~ Q4 | 리포트 기준 질문, 조건 질문, 추천 질문 | 챗봇 연결 |
| 6 | J1 | `STEPS` 교체, 실행 시각 변경 | 매일 자동 생성 |
| 7 | 10장 | 사용하지 않는 코드 제거 | - |

- 1과 2는 동시에 진행 가능. 1은 예시 자료만 사용
- 형식이 작업분담.md 4장과 다른 부분은 이 문서를 따름 (제안): `values`의 `{rule_name, criteria, count, items}` 구조, 추가한 `body` 항목, `sector_trend`

## 15. 확정이 필요한 항목

| 항목 | 제안 | 이유 |
|---|---|---|
| `daily` 시작 시각 | 06:00으로 설정. EC2 소요 시간을 잰 뒤 확정 ([수집.md](수집.md) 2번) | 리포트가 `daily` 직후에 생성되므로 `daily`의 소요 시간만큼 리포트가 늦어짐 |
| 조건 질문의 범위 | 리포트에서 연 경우에만 사용 | 오른쪽 아래 버튼까지 넓히면 기존 분류 지시문이 바뀌어 챗봇 재평가 필요 |
| 이슈 출처 확인 | 응답의 인용 주소와 비교 | 인용 주소가 항상 오는지 실제 호출로 확인 필요 |

알려진 한계

- 리포트로 답할 수 있는 질문인지는 LLM이 판단하므로, 회사 목록 질문에 일부 회사만 답할 수 있음. 리포트 질문 20개 평가(기획안 10장)에 목록 질문을 넣어 확인
- 한국거래소만 쉬는 날(12월 31일 등) 뒤나 하루 생성이 빠진 날 뒤에는 새 공시 목록에서 하루치가 빠질 수 있음. 최근 1개월 건수에는 포함
- `data_only` 리포트는 다음 실행에서 다시 생성되므로 `base_date`가 같은 리포트가 날짜만 다르게 2건 남을 수 있음
- 재무 값은 2025년 사업보고서 기준. 2026년 분기 실적은 저장만 하고 규칙에 사용하지 않음
