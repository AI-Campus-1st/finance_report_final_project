# 명세서 안내

`docs/`의 명세서를 참조할 때 가장 먼저 읽는 유일한 진입점. 이 문서에서 작업에 맞는 명세서를 고른 뒤 필요한 장만 읽음

- 이 문서에는 명세서의 위치, 역할, 관계만 기록. 기능, 형식, 수치는 각 명세서에 기록

## 1. 작업별로 읽을 문서

| 하려는 일 | 먼저 읽을 곳 | 이어서 읽을 곳 |
|---|---|---|
| 서비스의 목적과 범위 파악 | [기획안](plan/proposal.md) 1, 2장 | [아키텍처](spec/architecture.md) |
| 기능 추가, 수정 | [기능 명세서](spec/functions.md) 2장에서 기능 번호 확인 후 4장 | [기술 명세서](spec/technical_spec.md)에서 같은 기능 번호가 있는 장 |
| 분석 규칙, 온톨로지 변경 | [기획안](plan/proposal.md) 3장 | [기술 명세서](spec/technical_spec.md) 5-2, [데이터 명세서](spec/data_specification.md) 6장 |
| 수집, 가공, 리포트 생성 수정 | [기술 명세서](spec/technical_spec.md) 5장 | [데이터 명세서](spec/data_specification.md) 3, 7장 |
| API, 화면 수정 | [기술 명세서](spec/technical_spec.md) 7, 9장 | [기능 명세서](spec/functions.md) 3장 |
| 화면의 색, 글자, 부품, 배치 수정 | [디자인 명세서](spec/design_spec.md) 1장에서 원칙 확인 후 해당 장 | `frontend/src/styles.css` |
| 챗봇 수정 | [기술 명세서](spec/technical_spec.md) 8장 | [기능 명세서](spec/functions.md) 4-3, [챗봇 평가](eval/chatbot_eval.md) |
| DB 표, 저장 형식 확인 | [데이터 명세서](spec/data_specification.md) 4 ~ 7장 | `migrations/versions/` |
| 외부 자료의 이용 조건 확인 | [데이터 명세서](spec/data_specification.md) 3-4 | - |
| 금융 캘린더의 다음 해 일정 추가 | [데이터 명세서](spec/data_specification.md) 3-5 | `shared/financial_calendar.csv` |
| 남은 작업, 알려진 문제 확인 | [기술 명세서](spec/technical_spec.md) 14, 15장 | [작업분담](plan/task_assignment.md) |
| 서버 배포 | [배포](ops/deploy.md) | [데이터 수집](ops/data_collection.md) 1, 2장 |
| 서버의 수집 실패, 빠진 자료 처리 | [데이터 수집](ops/data_collection.md) 2, 3장 | [문제 해결 기록](ops/troubleshooting.md) |
| 오류 원인 조사 | [문제 해결 기록](ops/troubleshooting.md) | [기술 명세서](spec/technical_spec.md) 14장 |
| 테스트, 평가 | [기술 명세서](spec/technical_spec.md) 13장 | `eval/`의 해당 문서 |
| 온톨로지, 챗봇, 데이터 정제의 시도별 지표 변화 확인 | `log/`의 해당 프로젝트 폴더 | - |

로컬 실행 방법은 저장소 루트의 `README.md`

## 2. 폴더 구조

```text
docs/
  masterplan.md             진입점 (이 문서)
  plan/                     1단계: 왜, 무엇을, 누가
    proposal.md             기획안 (기준 문서)
    task_assignment.md      작업분담
  spec/                     2단계: 기능, 구조, 자료 형식
    functions.md            기능 명세서 (기준 문서)
    technical_spec.md       기술 명세서 (기준 문서)
    data_specification.md   데이터 명세서 (기준 문서)
    design_spec.md          디자인 명세서 (기준 문서)
    architecture.md         아키텍처
  ops/                      3단계: 배포와 운영
    deploy.md               배포
    data_collection.md      데이터 수집
    troubleshooting.md      문제 해결 기록
  eval/                     3단계: 평가와 시험
    chatbot_eval.md         챗봇 평가
    web_comparison.md       웹 검색 비교 기록지
    user_eval.md            사용자 평가
    test_cases.md           테스트 상황
  log/                      시도별 지표 기록 (포트폴리오용)
    finance_report/         이 저장소의 기록
      ontology.md           온톨로지와 분석 문장
      chatbot.md            리포트 챗봇
      data_eda.md           데이터 탐색과 정제
    stock_nyange/           스톡냥이 저장소의 기록
      chatbot.md            검색 기반 챗봇
      data_eda.md           데이터 탐색과 정제
      community_filter.md   커뮤니티 게시물 판별
```

## 3. 명세서별 내용

### 3-1. 계획 (`plan/`)

| 문서 | 내용 | 여기에만 기록하는 것 |
|---|---|---|
| [기획안](plan/proposal.md) | 문제, 대상 사용자, 원칙, 리포트 종류, 온톨로지 설계, 사전 조사, 화면, 평가 계획, 진행 순서 | 목적과 원칙, 범위를 정한 이유, 사전 조사 값, 평가 목표 |
| [작업분담](plan/task_assignment.md) | 배정 근거, 기능별 담당, 함께 쓰는 코드의 담당, 일정과 검수 | 담당자, 일정, 교차 검수 상태 |

### 3-2. 설계 (`spec/`)

| 문서 | 내용 | 여기에만 기록하는 것 |
|---|---|---|
| [기능 명세서](spec/functions.md) | 용어, 기능 목록과 번호, 화면 구성, 기능별 동작, 포함하지 않는 기능 | 사용자에게 보이는 동작, 우선순위, 안내 문구 |
| [기술 명세서](spec/technical_spec.md) | 시스템 구성, 날짜 기준, 파이프라인, API, 챗봇, 화면 구성 요소, 보안, 테스트 | 구현 상태, 처리 순서와 조건, API 응답, 자동 테스트 범위, 남은 작업과 알려진 문제 |
| [데이터 명세서](spec/data_specification.md) | 출처, 보유 자료, 공통 규칙, 온톨로지·리포트·챗봇·회원 자료, 품질 확인, 보관 | 출처와 이용 조건, 표의 사용 구분, 저장 값의 형식과 단위, 자료의 한계 |
| [디자인 명세서](spec/design_spec.md) | 디자인 원칙, 색·글자·간격 토큰, 화면 틀, 공통 부품, 화면별 배치, 값 표기, 접근성 | 색과 부품의 사용 규칙, 화면 폭 기준, 문구와 값의 표기 방식 |
| [아키텍처](spec/architecture.md) | 구성도, 데이터 흐름도, 선택 이유와 대안, 서버 한 대의 한계 | 그림, 기술을 선택한 이유 |

### 3-3. 운영 (`ops/`)

| 문서 | 내용 | 여기에만 기록하는 것 |
|---|---|---|
| [배포](ops/deploy.md) | 서버 준비, 환경 변수, 서비스 시작, 접속 문제 확인 | 서버 사양, 배포 명령 |
| [데이터 수집](ops/data_collection.md) | 서버로 DB 이전, 매일 자동 수집, 서버가 받지 못하는 자료 채우기 | 운영 명령, 실행 시각을 정한 이유, 실패했을 때의 재실행 방법 |
| [문제 해결 기록](ops/troubleshooting.md) | 발생한 문제의 원인, 해결, 결과, 남은 한계 | 문제를 해결한 과정 |

### 3-4. 평가 (`eval/`)

| 문서 | 내용 | 여기에만 기록하는 것 |
|---|---|---|
| [챗봇 평가](eval/chatbot_eval.md) | 질문 20개와 정답, 평가 방법, 회차별 결과 | 질문별 정답과 판정 |
| [웹 검색 비교 기록지](eval/web_comparison.md) | 비교할 리포트를 만드는 방법, 정확도 판정 기준, 이름 배정 | 이름 배정표. **평가 참여자에게 보여 주지 않음** |
| [사용자 평가](eval/user_eval.md) | 진행 순서, 안내와 동의, 질문지, 앱 과제, 기록지 | 진행자가 읽는 문장, 참여자 기록 |
| [테스트 상황](eval/test_cases.md) | 정상·오류·예외 상황, 매매 판단 거절, 자동 테스트 실행 결과 | 직접 실행해 확인한 결과와 날짜 |

### 3-5. 시도별 기록 (`log/`)

평가 지표와 시도마다의 지표 변화, 변경사항, 개선점, 한계를 정리한 포트폴리오용 기록. 명세서가 아니므로 현재 동작의 기준으로 사용하지 않음

| 폴더 | 문서 | 내용 |
|---|---|---|
| `log/finance_report/` | [온톨로지](log/finance_report/ontology.md), [챗봇](log/finance_report/chatbot.md), [데이터](log/finance_report/data_eda.md) | 이 저장소의 시도 |
| `log/stock_nyange/` | [챗봇](log/stock_nyange/chatbot.md), [데이터](log/stock_nyange/data_eda.md), [게시물 판별](log/stock_nyange/community_filter.md) | 스톡냥이 저장소의 시도 |

- 두 프로젝트의 기록은 서로 이어서 쓰거나 비교하지 않음

## 4. 명세서 사이의 관계

위 단계의 문서가 아래 단계의 기준. 화살표는 기준이 되는 방향

```mermaid
flowchart TD
  M["masterplan.md"] --> P["plan/proposal.md"]
  P -->|범위, 원칙| F["spec/functions.md"]
  F -->|기능 번호| T["spec/technical_spec.md"]
  F -->|화면 구성| G["spec/design_spec.md"]
  P -->|온톨로지 설계| D["spec/data_specification.md"]
  T <-->|처리 순서, 저장 형식| D
  F -->|기능 번호| W["plan/task_assignment.md"]
  T -->|구성, 처리 과정| A["spec/architecture.md"]
  T -->|실행 주기, 구성| O["ops/"]
  D -->|출처, 이용 조건| O
  P -->|평가 목표| E["eval/"]
  T -->|테스트 범위, 알려진 문제| E
```

| 연결 | 방식 |
|---|---|
| 기능 번호 (`HOM`, `RPT`, `CAL`, `CHT`, `WAT`, `ACC`, `COM`, `GEN`, `DAT`) | 기능 명세서 2장에서 정하고, 기술 명세서, 데이터 명세서, 작업분담, 코드 주석이 같은 번호 사용 |
| 규칙의 이름과 기준값 | `shared/ontology.json`이 기준. 정한 이유는 기획안 3-3, 계산 방법은 기술 명세서 5-2 |
| 디자인 명세서와 `frontend/src/styles.css` | 명세서 2, 6-3, 7-1 ~ 7-9장과 `styles.css`의 구역 주석이 같은 번호 사용. 값은 `styles.css`가 기준 |
| 문제 해결 기록과 챗봇 평가 | 원인과 해결은 문제 해결 기록, 회차별 시험 결과는 챗봇 평가 |
| 웹 검색 비교와 사용자 평가 | 비교 용지를 만드는 방법과 이름 배정은 웹 검색 비교, 참여자에게 묻는 질문은 사용자 평가 |

### 설명이 서로 다를 때

1. 현재 동작은 코드가 기준. 문서가 다르면 문서를 고침
2. 문서끼리 다르면 3장에서 그 내용을 "여기에만 기록하는 것"으로 정한 문서가 기준
3. 목적과 범위는 기획안이 기준. 코드가 기획안의 원칙과 다르면 팀에서 결정

## 5. 명세서를 고칠 때

- 같은 내용을 두 문서에 적지 않음. 3장에서 정한 문서에 적고, 다른 문서에서는 문서 이름과 장 번호로 가리킴
- 다른 문서가 장 번호로 가리키므로 장을 지우거나 번호를 바꾸면 `docs/`와 코드 주석에서 그 번호를 검색해 함께 수정
- 문서를 추가하거나 이름, 위치를 바꾸면 이 문서의 1 ~ 4장을 함께 수정
- 파일 이름은 영어 소문자와 밑줄(`_`) 사용
- "(제안)"은 팀 확정 전이라는 표시. 확정되면 삭제
- 변경 이력은 문서에 적지 않음. git 기록으로 확인. `log/`는 시도별 지표를 남기는 폴더라 예외이며, `eval/`의 수치를 요약해 적을 수 있음
- `eval/web_comparison.md` 3장의 이름 배정표는 `tests/test_web_report.py`가 읽으므로 형식 유지
