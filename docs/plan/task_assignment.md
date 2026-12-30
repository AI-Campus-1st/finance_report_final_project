# 작업분담

- 2026-12-29 기준 · 팀 합의 전
- 기능의 내용은 [기능 명세서](../spec/functions.md), 구현 상태와 남은 작업은 [기술 명세서](../spec/technical_spec.md) 1-2, 14장

## 1. 배정 근거

[스톡냥이 develop](https://github.com/AI-Campus-1st/stock_nyange/tree/431a307218f8a6c96697c3b1a9435c45064548e0)의 기능별 구현 이력을 기준으로 분담. 공동 개발한 기능은 파일과 인수 조건을 분리

| 담당 | 스톡냥이 구현 근거 | 금융 리포트에서 이어받을 책임 |
|---|---|---|
| 안현우 | [RAG 적재·검색·답변 API](https://github.com/AI-Campus-1st/stock_nyange/commit/023c28a26c488e8ec719253b6487c2551805ea07), [날짜별 공시 검색](https://github.com/AI-Campus-1st/stock_nyange/commit/c072a4f43fcd95e40f2c3dca10bf67a8aae95e77), [검색 정확도 개선](https://github.com/AI-Campus-1st/stock_nyange/commit/19446dc7fe9c6086ec1a6e3f6e8fb3cc7e2bd7ab), [사전·평가 세트](https://github.com/AI-Campus-1st/stock_nyange/commit/4fc5049e296a5a1acfb0611226ad5fa87c453aaa) | 챗봇 전반과 상세 조회 API. 상세에서 본 수치·출처와 챗봇이 인용하는 근거의 일치 |
| 한규호 | [급변일·공시 연결](https://github.com/AI-Campus-1st/stock_nyange/commit/9c43794adbc5ff1f5a1b694ab1b7ac5a46d6c705), [공시 본문 판정](https://github.com/AI-Campus-1st/stock_nyange/commit/171b6eea9651d105b706fb6ab6bb0c557f1ec19a), [8개 유형 생성 규칙](https://github.com/AI-Campus-1st/stock_nyange/commit/09dd6f91a1d76a8923fb7698332af555436a97d3), [지수 수집](https://github.com/AI-Campus-1st/stock_nyange/commit/0b345807a6402f353abfc958e4fe1afbf992b56e) | 사건 판정·산업군 계산·분석 문장 검사 및 산업군 화면. 원천 데이터에서 계산 결과까지 검증 |
| 한도윤 | [뉴스 배치·홈·관심 업종](https://github.com/AI-Campus-1st/stock_nyange/commit/e516582b0aa1c9a55f1ee6fcd78b3e3c941ed2c2), [관심 종목 API](https://github.com/AI-Campus-1st/stock_nyange/commit/211f3be187416ed9f0bbbed6209ff886706652dc), [업종 분류](https://github.com/AI-Campus-1st/stock_nyange/commit/a48eda98e5a14579850b2c3d76d52fa3ae37b34a), [챗봇 창](https://github.com/AI-Campus-1st/stock_nyange/commit/0e57b31ace716e59a678c49e3251d461f06e75c7), [앱 디자인](https://github.com/AI-Campus-1st/stock_nyange/pull/576) | 홈·공통 화면·관심 종목 API 및 배포. 챗봇의 화면 진입과 창 배치 검토 |

## 2. 기능별 담당

| 담당 | 기능 |
|---|---|
| 안현우 | RPT-06, CHT-01 ~ CHT-06, GEN-03, GEN-06, DAT-04, DAT-06, DAT-07 |
| 한규호 | RPT-02, WAT-01, GEN-01, GEN-02, GEN-04, GEN-05, DAT-03 |
| 한도윤 | HOM-01, HOM-02, RPT-01, RPT-03 ~ RPT-05, RPT-07, WAT-02, ACC-01 ~ ACC-03, COM-01, COM-03, COM-04, DAT-01, DAT-02, DAT-05 |

기능 번호가 없는 작업

| 작업 | 담당 | 상태 |
|---|---|---|
| P1 분기·반기 실적의 원문 표본 확인 | 안현우 | [Issue 60](https://github.com/AI-Campus-1st/finance_report_final_project/issues/60)에 완료로 기록 |
| P3 철회 판정 수정 | 한규호 | 완료 ([PR 105](https://github.com/AI-Campus-1st/finance_report_final_project/pull/105)). 서버에서 철회일 4건 확인 (2026-12-30) |
| 규칙의 기준값 저장과 표시 | 한규호 | 코드 수정 완료 ([PR 107](https://github.com/AI-Campus-1st/finance_report_final_project/pull/107)). 서버에 배포함. 새로 만든 리포트에서 표시 확인 남음 |
| J2 배포와 서버 운영 검증 ([데이터 수집](../ops/data_collection.md) 2장) | 한도윤 | 배포함. `daily` 뒤에 이어서 실행하는 `news`와 `weekly`의 첫 예약 실행 확인 남음 ([Issue 59](https://github.com/AI-Campus-1st/finance_report_final_project/issues/59)) |

## 3. 함께 사용하는 코드의 담당

| 대상 | 담당 | 함께 확인할 것 |
|---|---|---|
| `App.jsx`, `api.js`, `TabBar.jsx`, 공통 스타일, `main.py`의 라우터 등록 | 한도윤 | 리포트 번호 주소는 `/{report_id:int}` 형식을 유지해 고정 주소 `/today`, `/event-returns`와 구분 |
| 리포트 상세 조회(`report_detail.py`의 `load_report`) | 안현우 | 상세 화면과 챗봇이 같은 조회 함수 사용 |
| KRICS 업종 구성과 대장주 산출 | 한도윤 | 한규호가 업종 구성(`stock_sectors`)으로 산업군 수익률과 대표 기업 비교 계산 |
| `report_market.py`의 시장 수치와 의견 기준 | 안현우 | 한도윤이 홈과 상세 화면에 표시 |
| 리포트의 `facts`, `claims` | 한규호 | 안현우가 챗봇 인용 테스트로 확인 |

- 데이터 형식은 기술 명세서 4 ~ 8장을 우선하고, 예시 자료, 저장 값, API 응답이 같은지 테스트로 확인
- 스키마(`migrations/`) 변경은 전원 리뷰

## 4. 일정과 검수

1월 7일 제출, 8일 발표를 가정한 제안. 두 날짜의 근거를 저장소에서 확인할 수 없어 팀 최종 확인 필요

- 1월 4~5일 · J3 전체 동선과 재실행, 교차 평가, 사용자 5명 관찰, 피드백 1건 이상 반영
- 1월 6~7일 · J4 비교 결과와 시연 자료 확정

| 문서 | 담당 | 상태 |
|---|---|---|
| D1 사건 뒤 20거래일 수익률 검정 | 안현우 | 결과 문서가 저장소에 없음. 기획안 6-3에는 통계 검정을 하지 않는다고 적혀 있어 팀 확인 필요 |
| D2 요구사항·화면 | 한규호 | 결과 문서를 저장소에서 확인하지 못함 |
| D3 아키텍처·테스트 | 한도윤 | 작성됨. [아키텍처](../spec/architecture.md), [테스트 상황](../eval/test_cases.md) |

교차 검수. 목표 수치는 [기획안](proposal.md) 10장

| 담당 | 대상 | 방법 | 상태 |
|---|---|---|---|
| 한도윤 E1 | 리포트에서 이어지는 질문 20개. 인용·권한·거절 포함 | [챗봇 평가](../eval/chatbot_eval.md) | [Issue 62](https://github.com/AI-Campus-1st/finance_report_final_project/issues/62)에 완료로 기록 |
| 한규호 E2, 안현우 E3 | 시장 4건과 산업군 16건의 숫자와 금지 표현, 분석 문장 100개의 근거 | 저장 값과 원문 대조 | 분석 문장 100개는 [Issue 61](https://github.com/AI-Campus-1st/finance_report_final_project/issues/61)에 완료로 기록. 리포트 20건의 결과는 저장소와 이슈에 없음 |
| 전원 | 사건 표본 100건 | 공시 원문 대조 | 사람 확인 남음 ([데이터 명세서](../spec/data_specification.md) 10-3) |
| 전원 | 같은 날짜와 산업군의 웹 검색 리포트, 익명 비교 | [웹 검색 비교](../eval/web_comparison.md), [사용자 평가](../eval/user_eval.md) | 진행 전 |

- 완료 계획 없음으로 닫힌 GitHub 이슈는 구현 증거로 사용하지 않음. 코드로 확인
