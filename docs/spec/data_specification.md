# 데이터 명세서

- 작성일: 2026-12-30
- 근거: [기획안](../plan/proposal.md), [기능 명세서](functions.md), [기술 명세서](technical_spec.md), 이 저장소 develop `f196d8f`, [스톡냥이](https://github.com/AI-Campus-1st/stock_nyange) develop `d0c3e57`
- "(제안)" 표시 항목은 팀 확정 전

## 1. 설계 방향

스톡냥이가 수집·적재한 자료와 표를 그대로 사용하고, 리포트에 필요한 값은 기존 표에서 계산해 `reports`에 저장

### 1-1. 스톡냥이 자료에 추가한 것

| 구분 | 추가 | 함께 사용하는 것 |
|---|---|---|
| 외부 출처, API 키 | 금융 일정의 공식 페이지 (3-5). API 키는 없음 | 스톡냥이의 수집 코드와 `.env` 항목. 이슈는 기존 뉴스 카드의 웹 검색 사용 |
| 수집 범위 | 2026년부터 분기·반기 재무제표 | 같은 DART API와 `raw_financials` |
| DB 표 | `events`(`0002`), `reports`, `report_claims`(`0004`), `event_links`(`0006`), `event_returns`(`0007`), `rule_findings`(`0009`), `user_sector_folder`(`0010`), `calendar_events`(`0011`), `user_watchlist_reports`(`0012`) | 항목별 값은 JSONB 열에 저장 |
| DB 열 | `raw_financials`의 누적·전년 동기 금액 3개(`0003`), `reports.stock_code`(`0005`), `raw_prices`의 `reference_price`, `source_change_pct`(`0008`) | - |
| 정의 파일 | `shared/ontology.json` (개체, 관계, 규칙), `shared/financial_calendar.csv` (금융 일정) | - |

### 1-2. 필요한 값과 재사용하는 자료

| 필요한 값 | 사용하는 자료 | 추가하지 않는 것 |
|---|---|---|
| 24개 산업군의 흐름 (RPT-04) | 최신 시장 리포트의 `reports.body.sectors` | 산업군 값 표 |
| 온톨로지의 관계 | 기존 표의 키를 연결한 조회 (6-2) | 관계 표, 그래프 데이터베이스 |
| 주가 움직임 | `raw_prices`에서 계산. 자료가 연결된 급변일만 `event_links`에 저장 | 모든 주가 움직임을 저장하는 표 |
| 이슈 | `reports.body.issues` | 이슈 표, 기사 본문, 기사 날짜 |
| 업계 의견 한 줄 요약 | `mart_analyst_summaries.headline` | 리포트용 LLM 호출 |
| 리포트 기준 질문의 근거 (CHT-04) | `reports.body`의 `facts`, `analyst`, `issues`, `report_claims.evidence` | 리포트 임베딩 |
| 조건으로 찾는 질문 (CHT-05) | `events`와 `stock_sectors`, 저장된 판단은 `rule_findings`. 회사의 재무 값은 `raw_financials`, 주가는 `raw_prices`, 금융 일정은 `calendar_events`, 공시 뒤 주가는 `event_returns`. 관심 종목으로 좁히면 `user_watchlist` | 집계 표 |
| 자유 질문의 검색 자료 (CHT-02) | 스톡냥이 DB의 `public_docs`를 변환해 복사 (8-1) | 전체 임베딩 |
| 홈에 표시할 관심 업종 | `user_sector_prefs`, `user_sector_signals` | 새 회원 표 |
| 화면 개발용 자료 | `tests/fixtures/report_*.json`, `pipeline/load_sample_reports.py` | 별도 시험 자료 |
| 로컬 개발용 DB | README의 덤프 복원 또는 스톡냥이 서버 DB 복사 | PC마다 전체 수집 |

### 1-3. 이 문서의 범위

| 내용 | 기준 |
|---|---|
| 출처, 사용하는 열과 조건, 저장 값의 형식과 단위, 이용 조건, 보관 | 이 문서 |
| 계산식, 처리 순서, API 응답 | [기술 명세서](technical_spec.md), `pipeline/process/sector_rules.py` |
| 모든 표의 전체 열과 제약 | `migrations/versions/` (`0001_initial_schema.sql`의 주석 포함) |
| 출처별 호출 방법과 조사 기록 | 스톡냥이 저장소의 `docs/data_spec.md` 3~5장, 각 수집 코드의 첫머리 설명 |

## 2. 데이터 흐름

```text
외부 출처 -> data/raw/ -> raw_*
raw_* -> events, stock_sectors, mart_*
raw_*, events, stock_sectors, mart_* -> reports, report_claims -> 화면, 챗봇
                                        -> rule_findings
LLM 웹 검색 -> reports.body.issues
raw_prices, stock_sectors, raw_disclosures, reports.body (시장, 산업군) -> reports, report_claims (종목 리포트. 백엔드가 처음 조회할 때 저장)
raw_prices, raw_disclosures, reports.body.issues -> event_links -> 종목 리포트의 차트
events, raw_prices, stock_sectors -> event_returns -> 종목 리포트의 비슷한 사례
공시 원문, shared/financial_calendar.csv -> calendar_events -> 캘린더 화면, reports.body.calendar
raw_disclosures, raw_press_releases, glossary -> public_docs -> 챗봇 검색
```

| 계층 | 위치 | 내용 | 다시 만드는 방법 |
|---|---|---|---|
| 원본 파일 | `data/raw/` (git 제외) | API 응답, 내려받은 파일 | 다시 수집 |
| 원본 표 | `raw_*` | 형식만 맞춘 값 | `load_raw.py`로 다시 적재 |
| 가공 표 | `events`, `event_links`, `event_returns`, `calendar_events`, `stock_sectors`, `mart_*`, `public_docs` | 추출·계산한 값 | 각 처리 코드 실행 |
| 판단 | `rule_findings` | 분석 규칙의 판단 전체 (6-4) | `sector_rules.py --load-db` |
| 리포트 | `reports`, `report_claims` | 생성 시점의 값과 문장 | 시장·산업군은 `report.py --force`. LLM 문장은 실행마다 달라질 수 있음. 종목은 저장된 행을 지운 뒤 다시 조회 |
| 회원 | `users` 등 10개 (9장) | 서비스 이용 중 생긴 값 | 다시 만들 수 없음 |

- 보도자료 크롤링(`press_collect.py`)은 적재 단계 없이 DB에 바로 저장

## 3. 데이터 출처

### 3-1. 자동 수집

단계 이름은 `pipeline/run_all.py`의 `STEPS` 기준. 스톡냥이와 다른 점은 재무제표의 분기·반기 수집, 한국거래소 보도자료의 매일 수집, 정정된 정기보고서의 재수집, 새 공시의 유형 판정

| 자료 | 출처 | 수집 / 적재 단계 | 원본 파일 (`data/raw/`) | 저장 표 | 주기 |
|---|---|---|---|---|---|
| 일별 시세 | 공공데이터포털 금융위원회_주식시세정보 | `collect_prices` / `load_prices` | `krx/daily/*.csv` | `raw_prices` (`krx`) | 매일 |
| KOSPI·KOSDAQ 지수 | 공공데이터포털 금융위원회_지수시세정보 | `collect_index` / `load_index` | `fsc/index/*.csv` | `raw_indicators` (`fsc`) | 매일 |
| 국고채 금리 8종 | 한국은행 ECOS `817Y002` | `collect_rates` / `load_rates` | `ecos/ktb_daily.csv` | `raw_indicators` (`ecos`) | 매일 |
| 외국인 일별 순매수 (KOSPI, KOSDAQ) | 한국은행 ECOS `802Y001` | `collect_investor_flow` / `load_investor_flow` | `ecos/investor_net_buying.csv` | `raw_indicators` (`ecos`) | 매일 |
| 개인·기관·외국인 월별 순매수 (KOSPI) | 한국은행 ECOS `901Y055` | 위와 같음 | 위와 같음 | `raw_indicators` (`ecos`, `frequency = 'M'`) | 매일 |
| 공시 목록 | DART `list.json` | `collect_disclosures` / `load_disclosures` | `dart/disclosures/list.jsonl` | `raw_disclosures` | 매일 |
| 공시 원문 | DART `document.xml` | `collect_disclosures` / `extract_disclosure_body` | `dart/disclosures/documents/` | `raw_disclosures.body` | 매일 |
| 실적발표일, 배당기준일 | DART `document.xml` | `update_calendar` | `dart/calendar.jsonl` (원문 대신 읽은 날짜만 저장) | `calendar_events` | 매일 |
| 애널리스트 의견 | 미래에셋증권 리서치 게시판 목록 | `collect_analyst` / `load_analyst` | `mirae/report_list.jsonl` | `raw_analyst_opinions` | 매일 |
| 금융감독원 보도자료 | 금융감독원 API | `collect_press_fss` / `load_press` | `fss/press/` | `raw_press_releases` (`fss`) | 매일 |
| 금융위원회·정책브리핑 보도자료, 소비자경보 | 각 홈페이지 | `collect_press_crawl` | `press/<출처>/` | `raw_press_releases` (`fsc`, `korea_kr`, `fss_alert`) | 매일 |
| 한국거래소 보도자료 | 한국거래소 홈페이지 | `collect_press_krx` | `press/krx/` | `raw_press_releases` (`krx`) | 매일 |
| 회사 고유번호 | DART `corpCode.xml` | `collect_corp_codes` / `load_corp_codes` | `dart/corp_codes.csv` | `raw_corp_codes` | 매주 |
| 재무제표, 감사의견 | DART `fnlttSinglAcntAll`, `accnutAdtorNmNdAdtOpinion` | `collect_financials` / `load_financials` | `dart/full/*.jsonl` | `raw_financials`, `raw_audit_opinions` | 매주 |
| 정정된 정기보고서의 재무제표, 사업보고서의 감사의견 | 위와 같음 | `refresh_corrected_reports` | 위와 같음 | 위와 같음 | 매일 |

- 시세와 지수는 다음 영업일 13시 이후 공개. 리포트의 시세 기준일이 직전 거래일보다 한 거래일 앞서는 이유
- 투자자별 순매수는 시장 전체의 값. 종목별·산업군별 값, KOSDAQ의 개인·기관 값, 개인·기관의 일별 값은 없음
  - 코드: 일별 `KOSPI_NET_FOREIGN`, `KOSDAQ_NET_FOREIGN`. 월별 `KOSPI_NET_INDIVIDUAL_M`, `KOSPI_NET_INSTITUTION_M`, `KOSPI_NET_FOREIGN_M`
  - 단위는 모두 억원, 음수는 순매도. 월별은 백만원으로 받아 억원으로 바꿔 저장
  - 월별 `obs_date`는 그 달의 마지막 날. 실제 공개일은 그 뒤이고 저장하지 않으므로, 지난 기준일로 조회하면 그때 아직 공개되지 않은 값이 나올 수 있음
  - 월별 원천에는 기타법인과 기타외국인도 있어 저장한 세 값의 합은 0이 아님
  - 금융감독원의 월별 외국인 증권투자 동향은 결제 기준, 한국거래소는 체결 기준이라 값과 방향이 다를 수 있음. 두 값을 섞지 않음
  - 시장 리포트의 `market.investors`에 사용 (7-3). 화면에는 아직 표시하지 않음
- 공시 원문은 주요사항보고서 전체와, 제목에 위험 관련 단어가 있는 거래소 공시만 수집. 거래소 공시인 최대주주변경은 이 단어 목록에 포함
- 재무제표는 연결을 먼저 요청하고, 없으면 별도를 저장
- 재무제표와 감사의견은 한 번 받은 보고서를 다시 요청하지 않음. 정정된 값은 `refresh_corrected_reports` 단계(`pipeline/collect/dart_corrected.py`)가 반영
  - 대상: 최근 60일에 나온 [기재정정] 정기보고서 중 접수번호가 DB의 재무제표나 감사의견보다 뒤인 것. [첨부정정]은 DART API가 정정 전 값을 그대로 주므로 제외
  - 저장된 보고서를 통째로 교체. 원본 파일에는 정정 전·후 응답이 모두 남고, 적재할 때 마지막 응답 사용. 저장된 접수번호가 더 뒤이면 적재하지 않음
  - 이미 만든 리포트는 바뀌지 않음
- 이어 받는 위치는 DB가 아니라 `data/raw/`의 원본 파일로 정함. DB만 복원한 컴퓨터에서는 첫 수집 전에 `pipeline/collect/restore_state.py`로 이어받기 기록을 만듦. 만들지 않으면 공시를 2021년, 재무제표를 2015년부터 다시 받음
- 새 공시의 유형은 매일 `label_disclosures` 단계가 보고서 제목으로 판정해 `mart_disclosure_labels`에 추가. 기존 판정은 바꾸지 않음
- `collect_corp_info`로 받는 기업 기본정보(`raw_corp_info`)는 매주 적재되지만 조회하는 코드가 없음

### 3-2. 수동 수집

| 자료 | 출처 | 방법 | 저장 | 사용하는 기능 |
|---|---|---|---|---|
| KRICS 업종 분류 | 한국거래소 정보데이터시스템 | 담당자가 중분류별 `.xls` 24개를 내려받아 `data/raw/krx/krics/`에 저장. `sector_trend` 단계가 매일 읽음 | `stock_sectors`, `mart_sector_*` | 산업군이 필요한 모든 기능 |
| 금융 일정 | 중앙은행, 통계 기관, 거래소 (3-5) | 담당자가 `shared/financial_calendar.csv`에 추가. `update_calendar` 단계가 매일 읽음 | `calendar_events` | CAL-01, GEN-07 |
| 용어 사전 | `shared/glossary_terms.csv` 2,599행 | `load_raw.py glossary` | `glossary` | CHT-02 |
| 관리종목 현재 목록 | KIND | 국내 IP PC에서 `fill_server.py missing` (서버 DB) 또는 `run_all.py --schedule local` (PC의 DB) | `raw_market_actions` | 없음 |
| 뉴스 | 빅카인즈 | 사람이 엑셀을 내려받아 `data/raw/bigkinds/`에 저장한 뒤 `fill_server.py missing` 또는 `load_raw.py news` | `raw_news` | 산업군 목록의 최근 관심순 정렬에 쓰는 뉴스 수 |
| 과거 수정주가 | pykrx | `pykrx_collect.py adjusted`, `load_raw.py pykrx_prices` | `raw_prices` (`pykrx`) | DAT-06 |
| 분할·병합·권리락일 | KRX 시세와 pykrx 수정주가의 비율 | `price_adjust_events.py`, `load_realdata_inputs.py adjust_events` | `mart_price_adjust_events` | DAT-06, DAT-07 |
| 공시 접수 시각 | KIND | 국내 IP PC에서 `kind_disclosure_times.py`, `load_realdata_inputs.py rcept_time` | `raw_disclosures.rcept_time` | DAT-06, DAT-07 |

- KRICS, 관리종목, 뉴스를 서버에 채우는 방법과 자동 수집하지 못하는 이유는 [데이터 수집](../ops/data_collection.md) 3장
- KRICS 파일을 새로 받기 전까지 새로 상장한 종목은 산업군이 없어 리포트와 관심 종목 검색에서 빠짐. 2026-12-03 ~ 12-24에 상장한 회사 중 스팩을 뺀 6개가 해당
- 보통주만 저장. 우선주, 스팩, 해외 기업, 코넥스는 산업군이 없음
- 스톡냥이 서버 DB의 용어는 2,785개. 이 중 186개(시사 용어 등)는 두 저장소의 develop CSV에 없음

### 3-3. LLM 웹 검색 (GEN-03)

- `report_issues.py`가 OpenAI 웹 검색으로 수집
- 저장하는 값: 이슈 1문장, 관련 산업군과 회사 이름, 기사 제목·주소·매체. 기사 본문과 날짜는 저장하지 않음
- 형식은 7-3의 `issues`, 검사 기준은 기술 명세서 5-4

### 3-4. 이용 조건

| 출처 | 확인된 조건 | 이 서비스의 사용 방법 |
|---|---|---|
| DART | 개인 키 하루 20,000회 | 키마다 하루 19,000회에서 중단. 공시 제목과 원문 링크 표시 |
| 공공데이터포털 시세·지수 | 한국거래소 자료. 공공누리 유형은 안내마다 달라 재확인 필요 | 지수 값, 계산한 수익률, 종목 리포트의 종가와 최근 2년 시세 차트 표시. 원본 시세는 외부에 배포하지 않음 |
| 한국은행 ECOS | 재가공과 배포 가능. ECOS에서 제공한 정보임을 표시해야 함. 상업적 이용을 제한한 통계는 작성기관의 승인 필요. 인증키는 발급일부터 2년이고 연장 신청 가능 | 국고채 금리 값 표시. 투자자별 순매수(한국거래소 작성)는 화면에 표시하지 않음 |
| 네이버페이 증권 (3-6) | 비공식 주소. 이용 허락을 받지 않았고, 예고 없이 바뀌거나 막힐 수 있음 | 소수 지인 범위에서 로그인한 회원에게만 표시. DB에 저장하지 않고, 종목 리포트의 요청은 모든 회원이 함께 사용 |
| 증권사 API (종목별 투자자 매매) | 키움증권은 시세를 본인 업무에만 쓰고 제3자에게 제공하지 못함. LS증권은 다른 서비스에 다시 쓰면 이용 제한 | 수집하지 않음 |
| 미래에셋증권 게시판 | 자동 대량 수집 금지 고지 있음 | 하루 1회, 새 글의 제목만 수집. PDF 미수집, 목표주가 미저장 |
| 한국거래소, KIND | 사전 동의 없는 복제·배포 금지 | 챗봇에 짧은 인용과 원문 링크만 표시 |
| 금융감독원 | 비영리, 출처 표시. 원문 링크 사용 시 통지 필요 | 챗봇 출처 카드에 기관명과 링크 표시 |
| 금융위원회, 정책브리핑 | 출처 표시. 금융위원회는 비상업 이용, 정책브리핑은 공공누리 제1유형 | 챗봇 출처 카드에 기관명과 링크 표시 |
| 빅카인즈 | 자동 수집 불가. 기사 전재·배포 금지 | 화면 표시 금지. 이용 조건 확인 전 LLM 입력 금지 |
| 웹 검색 기사 | 언론사 저작권 | 새로 쓴 1문장과 기사 링크만 표시 |
| 금융 일정의 공식 페이지 (3-5) | 기관별 조건은 확인 필요 | 날짜와 일정 이름만 표시. 자동으로 수집하지 않음 |
| 용어 사전의 원천 (재정경제부, 한국은행) | 확인 필요 | 풀이와 출처 표시 |

- 덤프에는 뉴스와 보도자료 본문이 있으므로 팀 안에서만 전달. 저장소, Issue, PR에 올리지 않음

### 3-5. 금융 일정 파일

`shared/financial_calendar.csv`의 열은 `event_date`, `kind`, `title`, `source`. 아래 날짜는 2026-12-31에 확인

| `kind` | 출처 | 들어 있는 기간 |
|---|---|---|
| `rate_kr` | [한국은행 통화정책방향 결정회의](https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do?mtgSe=A&menuNo=200755) | 2027년 8회 |
| `rate_us` | [미국 연방준비제도 회의 일정](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm) | 2027년 8회 |
| `rate_jp` | [일본은행 금융정책결정회의](https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm) | 2027년 8회 |
| `cpi_kr` | [국가데이터처 보도계획](https://mods.go.kr/newsPln.es?mid=a10305000000) | 2026-12-31 ~ 2027-12-31 |
| `cpi_us` | [미국 노동통계국 발표 일정](https://www.bls.gov/schedule/news_release/cpi.htm) | 2027년 12회 |
| `holiday_kr` | [한국거래소 휴장일](https://open.krx.co.kr/contents/MKD/01/0110/01100305/MKD01100305.jsp) | 2026-12-31 ~ 2027-12-31 |
| `holiday_us` | [뉴욕증권거래소 휴장일](https://www.nyse.com/markets/hours-calendars) | 2027년 10일 |

- 날짜는 한국 시간. 미국 기준금리는 현지 시간 회의 둘째 날 오후에 발표하므로 하루 뒤 날짜로 적음. `holiday_us`만 현지 날짜
- 매년 12월에 다음 해 날짜를 추가. 한국 휴장일은 거래일 계산에도 쓰므로 반드시 추가
- 임시공휴일이 정해지거나 회의 날짜가 바뀌면 파일을 고침. 다음 `daily`부터 반영
- 조기 폐장은 넣지 않음

### 3-6. 실시간 시세와 최신 실적 (RPT-06, WAT-01)

네이버페이 증권의 비공식 주소를 `backend/app/stock_quote.py`가 화면 요청을 받을 때 조회

| 자료 | 주소 | 사용하는 값 | 서버 메모리의 유효 시간 |
|---|---|---|---|
| 시세 | `https://polling.finance.naver.com/api/realtime/domestic/stock/{종목코드}` | 현재가, 전 거래일 대비 금액과 등락률, 시가총액, 장 상태, 거래정지, 시세 시각 | 10초 |
| 실적 | `https://m.stock.naver.com/api/stock/{종목코드}/integration` | `eps`, `bps`, `dividend`와 각각의 기준 연월(`valueDesc`) | 1시간 |

| 지표 | 계산식 | 표시하지 않는 경우 |
|---|---|---|
| PER | 현재가 ÷ EPS | EPS가 없거나 0 이하 (적자) |
| PBR | 현재가 ÷ BPS | BPS가 없거나 0 이하 (자본잠식) |
| ROE | EPS ÷ BPS × 100 | BPS가 없거나 0 이하 |
| 배당수익률 | 주당배당금 ÷ 현재가 × 100 | 주당배당금이 없음 |
| 시가총액 | 출처의 값 (현재가 × 상장주식 수) | - |

- 시세는 종목코드를 쉼표로 이어 여러 종목을 한 번에 조회. 출처에 없는 종목은 응답에서 빠짐. 관심 종목은 등록한 종목 전체(최대 30개)를 요청 1건으로 조회
- EPS는 최근 4분기 순이익, BPS는 마지막 분기 말 자본 기준. 2026-12-31에 36개 종목으로 확인
  - EPS: 34개 종목에서 네이버 분기 EPS 4개의 합과 5% 이내로 같음
  - BPS: DART 2026년 3분기 지배기업 자본을 상장주식 수(우선주 포함)로 나눈 값과의 차이는 중앙값 0.46%, 3개 종목은 10% 초과. 자기주식을 세는 방법이 다른 것으로 추정
- ROE는 네이버 화면의 값과 다름. 네이버의 분기 ROE는 적자인데 양수인 종목이 있어(우리기술 EPS -162원, ROE 19.05%) 함께 표시하는 EPS, BPS로 계산
- `raw_financials`를 쓰지 않는 이유: 재무제표를 매주 수집해 새 보고서가 늦게 반영되고, 분기 누적 금액(7-1)을 채우지 않은 DB에서는 최근 4분기 순이익을 계산할 수 없음
- Yahoo Finance(`https://query1.finance.yahoo.com/v8/finance/chart/{종목코드}.KS`)를 쓰지 않는 이유: 응답은 하지만 2026-12-30 삼성전자의 마지막 값이 15:30의 176,100원으로 네이버의 176,500원(20:00)과 다르고, 장 상태와 EPS, BPS가 없음
- 전 거래일 대비 값은 KRX 공식 종가 기준. 장이 끝난 뒤의 현재가는 다음 영업일에 공개되는 KRX 공식 종가와 다를 수 있음
- 로컬과 서버(EC2)에서 모두 응답 확인. 휴장일에 확인했으므로 장 중과 16:00 ~ 20:00의 응답은 확인 전

## 4. 보유 자료와 사용 범위

### 4-1. 보유 규모

스톡냥이 서버 DB를 2026-12-29에 로컬로 복사해 조회한 값. 사건은 복사한 자료에서 추출한 결과

| 자료 | 규모 | 기간 |
|---|---|---|
| 공시 | 630,352건, 3,193개 회사 | 2021-12-01 ~ 2026-12-29 |
| 시세 (`krx`) | 443만 행 | 2020-01-02 ~ 2026-12-24 |
| 지수, 국고채 금리 | KOSPI·KOSDAQ, 국고채 8종 | 지수 2015-01-02 ~ 2026-12-24, 금리 2021-12-01 ~ 2026-12-28 |
| 산업군 | 2,572개 종목, 24개 산업군 | 기준일 8개. 2026-12-02, 12-15 ~ 12-17, 12-21 ~ 12-24 |
| 재무제표 (사업보고서) | 3,089개 회사 | 2015 ~ 2025년 |
| 재무제표 (분기·반기) | 스톡냥이 서버 DB에 없어 추가 수집. 로컬 DB와 EC2의 DB에 1,290,284행, 보고서마다 2,734 ~ 2,750개 회사 (2026-12-30) | 2026년 1분기, 반기, 3분기 |
| 감사의견 | 산업군 종목 2,572개 중 2,474개의 2025년 의견 확인. 나머지 98개는 자료가 없거나 "확인 불가" | 2015 ~ 2025년 |
| 애널리스트 의견 | 종목 56건, 업계 16건. 미래에셋증권 1곳 | 2026-11-06 ~ 2026-12-23 |
| 보도자료 | 15,343건 | 2021-12-01 ~ 2026-12-28 |
| 사건 | 6,618건. 이 중 철회 350건 (`events-v2`) | 2026-12-28까지 |
| 검색 자료 | 문서 90,895개, 청크 369,310개 | 공시 3년, 보도자료 5년 |

- 시세는 2026-12-29 08:30에 수집한 결과라 직전 거래일인 12-28 값이 없음
- 2026-12-30 로컬 DB의 크기는 약 11GB. 행 수는 `raw_prices` 약 1,121만(`krx`와 `pykrx` 합계), `raw_financials` 약 568만
- 감사의견은 `term`이 `당기` 또는 `NULL`인 행으로 셈 (`sector_rules.py`와 같은 조건). 기획안 5-1의 2,413개는 `당기`인 행만 센 값

사건 종류별 건수

| 유상증자 | 전환사채 | 최대주주변경 | 감자 | 회사분할 |
|---|---|---|---|---|
| 2,786건 | 2,185건 | 1,068건 | 417건 | 162건 |

### 4-2. 표 42개의 사용 구분

`0001`의 33개와 이 저장소에서 추가한 9개

| 구분 | 표 | 개수 |
|---|---|---|
| 유지: 수집 자료 | `raw_corp_codes`, `raw_disclosures`, `raw_financials`, `raw_audit_opinions`, `raw_prices`, `raw_indicators`, `raw_analyst_opinions`, `raw_press_releases`, `raw_news` | 9 |
| 유지: 가공 자료 | `stock_sectors`, `mart_sector_trend`, `mart_analyst_summaries`, `mart_disclosure_labels`, `mart_price_adjust_events`, `glossary` | 6 |
| 유지: 회원 | `users`, `sessions`, `login_attempts`, `llm_usage`, `user_watchlist`, `user_sector_prefs`, `user_sector_signals`, `user_activity_days` | 8 |
| 유지: 검색, 운영 | `public_docs`, `pipeline_runs` | 2 |
| 신규 | `events`, `reports`, `report_claims`, `event_links`, `event_returns`, `rule_findings`, `user_sector_folder`, `calendar_events`, `user_watchlist_reports` | 9 |
| 화면에서 호출하지 않는 API만 조회 | `news_briefs` | 1 |
| 적재되지만 서비스에서 조회하지 않음 | `raw_corp_info`, `mart_sector_leaders`, `raw_market_actions`, `mart_price_jumps` | 4 |
| 비어 있음 | `corp_master`, `raw_kind_managed`, `raw_delisting` | 3 |

- 조회하지 않는 표와 비어 있는 표도 삭제하지 않음. 삭제하면 마이그레이션이 필요하고 얻는 이점이 없음
- `raw_market_actions`는 스톡냥이 서버 DB에 비어 있음. 3-2의 방법으로 채운 DB에만 값이 있음
- `raw_market_actions`와 `mart_sector_leaders`는 `fill_server.py`가 최신 날짜를 표시할 때만 조회
- `mart_price_adjust_events`는 `event_links.py`와 `event_returns.py`가 분할·병합·권리락일을 제외할 때, 백엔드가 종목 리포트의 차트를 만들 때 조회
- `news_briefs`에 새로 저장하는 배치는 없음
- `corp_master`가 비어 있어도 챗봇은 `raw_disclosures`에서 회사를 찾음 (기존 동작)
- `mart_disclosure_labels`는 챗봇 검색 자료의 부가 정보에만 쓰임. 비어 있어도 동작

## 5. 공통 규칙

### 5-1. 식별자와 연결

| 식별자 | 형식 | 연결하는 표 | 주의 사항 |
|---|---|---|---|
| `corp_code` | 8자리 (DART) | 재무제표, 감사의견, 공시, 사건 | 종목코드가 필요하면 `raw_corp_codes`로 연결 |
| `stock_code` | 6자리 문자열 | 시세, 산업군, 종목 의견, 사건, 관심 종목 | 영문이 섞인 코드가 있으므로 숫자로 변환 금지 |
| `rcept_no` | 14자리 (DART) | 공시, 사건, 근거 | 앞 8자리는 제출일. 접수일(`rcept_dt`)과 다를 수 있음 |
| `sector_name` | KRICS 중분류명 24개 | 산업군, 리포트, 관심 업종 | 이름 자체가 키. 증권사 업종명은 `ANALYST_SECTOR_MAP`으로 변환 |
| `broker`, `post_id` | 문자열 | 애널리스트 의견, 근거 | 두 값을 함께 사용 |

### 5-2. 시점

- 날짜는 한국 시간 기준. 시각은 시간대가 있는 `TIMESTAMPTZ`로 저장
- 리포트의 날짜 3개(`report_date`, `base_date`, `filing_date`)는 기술 명세서 4장을 따름
- 지난 날짜의 리포트를 만들 때도 그 시점까지 공개된 자료만 사용

| 자료 | 공개 여부를 판단하는 값 |
|---|---|
| 시세, 지수, 금리 | `trade_date`, `obs_date`가 `base_date` 이하 |
| 재무제표, 감사의견 | `rcept_no` 앞 8자리가 `base_date` 이하 |
| 공시, 사건 | `rcept_dt`, `event_date`가 `filing_date` 이하. 주가 움직임과 같은 시기의 공시는 `base_date` 이하 |
| 애널리스트 의견 | `published_at`이 `filing_date` 이하 |
| 실적발표, 배당락 일정 | `rcept_no` 앞 8자리가 `report_date`보다 앞섬 |
| 급변일 연결, 사건 뒤 수익률 | 종목 리포트의 `base_date` 이하인 `trade_date`, `end_date` |
| 종목 리포트의 업종 분류, 애널리스트 의견 | `base_date` 이하인 `stock_sectors.base_date`, `published_at` |

### 5-3. 단위

| 값 | 단위 | 저장 형식 |
|---|---|---|
| 금액, 시가총액 | 원 | 숫자. 만·억·조 표기는 문장과 화면에서만 사용 |
| 수익률, 비율 (`reports`, `report_claims`, `event_links`, `event_returns`, `raw_prices.source_change_pct`) | % | 3.1은 3.1% |
| 시장 대비 차이, 금리 변화 | %p | 소수 2자리. 금리 변화는 소수 3자리 |
| `mart_sector_trend`의 수익률 | 비율 | 0.031은 3.1%. 리포트 값과 단위가 다름 |
| 사건의 비율 (`new_share_ratio` 등) | % | 공시에 적힌 값 또는 주식 수로 계산한 값 |

### 5-4. 빈 값과 중복

- 원본의 빈 문자열과 `-`는 `NULL`로 저장. 0으로 바꾸지 않음
- 화면에 표시할 값이 없으면 `null` 또는 빈 목록으로 저장하고, 표시 문구는 기능 명세서 4-2를 따름
- 원본 표는 기본 키 기준으로 덮어쓰므로 다시 실행해도 중복 없음
- 같은 종목·날짜의 시세가 `krx`와 `pykrx`에 함께 있음. 조회할 때 `source = 'krx'` 조건 필수. `pykrx`는 분할·병합·권리락일을 찾을 때만 사용

## 6. 온톨로지 자료

### 6-1. 개체

`shared/ontology.json`의 정의. 키가 실제 표에 있는지는 `tests/test_ontology.py`가 확인

| 개체 | 저장 위치 | 키 |
|---|---|---|
| 시장 | `raw_indicators` | `indicator_code` |
| 산업군 | `stock_sectors` | `sector_name` |
| 회사 | `stock_sectors` | `stock_code` |
| 공시 | `raw_disclosures` | `rcept_no` |
| 사건 | `events` | `rcept_no` |
| 재무 | `raw_financials` | `corp_code`, `bsns_year`, `reprt_code` |
| 감사의견 | `raw_audit_opinions` | `corp_code`, `bsns_year` |
| 애널리스트 의견 | `raw_analyst_opinions` | `broker`, `post_id` |
| 주가 움직임 | `raw_prices` | `stock_code`, `trade_date` |
| 분석 문장 | `report_claims` | `claim_id` |
| 이슈 | `reports` | `body` |

- 이슈는 별도 표가 없고 `reports.body`의 `issues` 목록에 저장
- `rule_findings`(6-4)와 `calendar_events`(12장)는 `shared/ontology.json`에 없음
- `event_links`, `event_returns`와 "주가 움직임 - 같은 시기 -> 이슈", "사건 - 이후 변화 -> 주가" 관계는 `shared/ontology.json`에 없음. 표의 내용은 12장

### 6-2. 관계를 얻는 방법

아래 관계는 저장하지 않고 조회할 때 기존 키로 연결

| 관계 | 연결 방법 |
|---|---|
| 시장 - 포함 -> 산업군 - 포함 -> 회사 | 기준일이 같은 `stock_sectors`의 `sector_name`, `stock_code` |
| 회사 - 제출 -> 공시 | `raw_disclosures.stock_code` |
| 공시 - 알림 -> 사건 | `events.rcept_no` (최초 공시), `latest_rcept_no` (마지막 정정 공시) |
| 회사 - 보유 -> 재무, 회사 - 받음 -> 감사의견 | `raw_corp_codes`로 `stock_code`와 `corp_code` 연결 |
| 회사 - 겪음 -> 주가 움직임 | `raw_prices.stock_code` |
| 주가 움직임 - 같은 시기 -> 공시 | 같은 종목이고 접수일이 직전 거래일 ~ `base_date`인 공시. 종목 리포트의 급변일은 `event_links`에 저장한 연결 사용 |
| 애널리스트 의견 - 대상 -> 산업군, 회사 | 업계 의견은 `ANALYST_SECTOR_MAP`, 종목 의견은 `stock_code` |
| 이슈 - 언급 -> 산업군, 회사 | `issues`의 `sectors`, `companies` |
| 분석 문장 - 근거 -> 공시, 주가 움직임, 의견 | `report_claims.evidence` |

- 재무와 감사의견 근거는 해당 정기보고서의 접수번호를 공시 근거로 저장
- "같은 시기"는 날짜가 겹친다는 뜻이며 원인을 뜻하지 않음

### 6-3. 사건 (`events`)

| 열 | 내용 |
|---|---|
| `rcept_no` | 최초 공시의 접수번호. 수집 범위에 최초 공시가 없으면 가장 이른 정정 공시 |
| `latest_rcept_no` | 마지막 정정 공시의 접수번호 |
| `corp_code`, `stock_code` | 공시를 낸 회사 |
| `sector_name` | 추출할 때의 최신 산업군. 업종 자료에 없는 회사는 `NULL` |
| `event_type` | `유상증자`, `전환사채`, `최대주주변경`, `감자`, `회사분할` |
| `event_date` | 최초 공시의 접수일. 최초 공시가 수집 범위에 없으면 본문에 적힌 최초제출일. 정정 공시는 새 사건으로 세지 않음 |
| `withdrawn_on` | 철회한 날. 철회하지 않았거나, 철회 뒤에 값이 다시 채워진 정정 공시가 오면 `NULL` |
| `details` | 종류별 세부 값 (아래 표) |
| `rule_version`, `extracted_at` | 추출 규칙 버전 `events-v2`, 추출 시각 |

| 사건 | `details` 항목 |
|---|---|
| 유상증자 | `method`, `new_shares`, `shares_before`, `new_share_ratio`, `purposes`, `amount`, `payment_date`, `decided_on` |
| 전환사채 | `round`, `face_amount`, `purposes`, `issue_method`, `conversion_price`, `new_shares`, `new_share_ratio`, `maturity_date`, `decided_on` |
| 최대주주변경 | `holder_before`, `ratio_before`, `holder_after`, `ratio_after`, `reason`, `changed_on` |
| 감자 | `reduced_shares`, `reduction_ratio`, `method`, `reason`, `record_date`, `decided_on` |
| 회사분할 | `method`, `new_company`, `split_date`, `decided_on` |

- `details`에서 값을 찾지 못한 항목은 넣지 않음. `purposes`는 자금 목적별 금액(`facility`, `operating`, `debt_repayment` 등)
- 리포트는 `details`를 사용하지 않음. 사건 건수, 회사, 날짜만 사용. 챗봇은 금액이 큰 순서를 물을 때만 유상증자의 `amount`와 전환사채의 `face_amount` 사용
- 건수 조건: 철회일이 없거나 기준일보다 뒤인 사건. 산업군은 `events.sector_name`이 아니라 리포트의 `base_date`에 맞는 `stock_sectors`로 연결
- 실행할 때마다 전체를 다시 계산하고, 더 이상 나오지 않는 사건은 삭제

| 한계 | 영향 |
|---|---|
| 별도의 철회 공시만 있고 정정 공시에 값이 남아 있으면 철회로 보지 않음 | 건수에 포함됨 |
| 최대주주변경은 철회를 판정하지 않음 | 건수에 포함됨 |
| 감자비율은 회사가 적은 값 그대로 저장 | 남는 비율을 적은 회사가 있어 회사끼리 비교 불가 |

### 6-4. 판단 (`rule_findings`)

24개 산업군에 분석 규칙을 적용한 결과. 리포트 문장은 대상과 근거를 최대 5개까지 저장하지만(7장) 이 표에는 모두 저장

| 열 | 내용 |
|---|---|
| `base_date`, `filing_date` | 시세 기준일, 공시 기준일. 같은 계산으로 만든 시장·산업군 리포트의 `base_date`, `body.filing_date`와 같음 |
| `seq` | 같은 기준일 안의 순서. 앞의 두 날짜와 함께 기본 키. 다시 계산하면 바뀔 수 있으므로 다른 표에서 가리키지 않음 |
| `rule` | 규칙의 키. `shared/ontology.json`의 `rules` |
| `sector_name` | 산업군 |
| `stock_code`, `stock_name` | 대상 종목. 대상이 산업군이면 `NULL` |
| `values` | 계산 값. 항목은 `report_claims.values.items`와 같고, 산업군과 종목은 위의 열에 저장 |
| `evidence` | 근거 전체. `report_claims.evidence`와 달리 판단 대상의 산업군과 종목을 근거마다 반복하지 않음. 공시 제목이 없으면 `raw_disclosures`에서 접수번호로 조회 |
| `criteria`, `rule_version` | 판단할 때의 기준 문장과 규칙 버전 |
| `calculated_at` | 계산 시각 |

- 규칙, 산업군, 종목이 같은 판단이 여러 건일 수 있음 (사건 종류별 사건 집중, 증권사별 의견 비교). 회사 수를 셀 때는 `stock_code`의 중복 제외
- 기준일의 행이 없으면 계산하지 않은 것이고, 기준일의 행은 있는데 대상이 없으면 해당하는 판단이 없는 것
- 같은 기준일로 다시 계산하면 그때의 원본 자료로 교체. 이미 만든 리포트의 문장과 수가 다를 수 있음

## 7. 리포트 자료

### 7-1. 입력

시장·산업군 리포트의 입력. 기간과 기준값은 기술 명세서 4장과 `shared/ontology.json`을 따름. 종목 리포트의 입력은 12장

| 표 | 사용하는 열 | 조건 | 사용하는 항목 |
|---|---|---|---|
| `stock_sectors` | `stock_code`, `stock_name`, `market`, `sector_name` | `base_date` 이하의 가장 늦은 기준일. 없으면 가장 이른 기준일 | 전체 |
| `raw_prices` | `close`, `volume`, `market_cap`, `listed_shares` | `source = 'krx'`, 최근 220일 | 흐름, 하루 움직임, 시가총액 순위 |
| `raw_indicators` | `value` | `KS11`, `KQ11`, `KTB3Y`, `KTB10Y`, 투자자별 순매수 5종(3-1) | 시장 흐름, 의견과 흐름 비교, 투자자별 순매수 |
| `events` | `event_type`, `event_date`, `withdrawn_on` | 최근 13개월, 철회 제외 | 사건 건수, 사건 집중, 재무 부담 |
| `raw_disclosures` | `report_nm`, `rcept_dt` | 새 공시 기간의 주요사항보고서, 크게 움직인 종목의 직전 거래일 ~ `base_date` 공시, 근거로 쓴 접수번호 | 주요 사건, 종목 고유 움직임의 근거, 공시 제목 |
| `raw_disclosures` | `report_nm`, `rcept_dt`, `body` | `filing_date`까지 최근 36개월의 상장폐지, 회생절차, 횡령·배임, 불성실공시 공시. 회사마다 사용하는 기간과 고르는 방법은 기술 명세서 5-2 | 상장 위험 |
| `raw_financials` | `fs_div`, `sj_div`, `account_id`, `account_nm`, `thstrm_amount`, `frmtrm_amount` | 사업보고서(`11011`), 최근 사업연도, 연결 우선 | 대표 기업. 쓸 수 있는 분기·반기보고서가 없을 때의 재무 부담, 실적 전환 |
| `raw_financials` | 위의 열과 `thstrm_add_amount`, `frmtrm_add_amount`, `frmtrm_q_amount` | 최근 분기·반기보고서(`11013`, `11012`, `11014`), 연결 우선. 선택 방법은 기술 명세서 5-2 | 재무 부담, 실적 전환 |
| `raw_audit_opinions` | `opinion_group`, `emphasis` | 최근 사업연도, `term`이 `당기` 또는 `NULL` | 감사 위험, 확인 불가 회사 수 |
| `raw_analyst_opinions` | `target_type`, `sector`, `stock_code`, `opinion`, `published_at` | 최근 1개월 | 의견 목록, 의견과 흐름 비교 |
| `mart_analyst_summaries` | `headline` | 새 업계 의견이 있는 날만. 그 의견을 포함하고 `filing_date` 뒤의 의견은 포함하지 않은 최신 1건 | 시장 리포트의 의견 요약 |

시세

- 수집한 종가는 KRX 원 종가. `reference_price`, `source_change_pct`를 함께 검증해 적재한 거래일은 산업군 기간 수익률에 활용 (기술 명세서 5-2)
- 원천 기준가격이 없는 거래일은 기존 시가총액 보정 범위 밖의 권리락이 하락으로 계산될 수 있음
- 6개월 수익률에는 시세 121거래일이 필요
- 종목 리포트의 등락률은 최근 21거래일의 `close`, `reference_price`, `source_change_pct`로 계산하고 거래량이 0인 날은 제외 (12장). 차트는 `base_date`까지 730일의 시가·고가·저가·종가(`source = 'krx'`)이며 거래량이 0인 날을 제외하고 분할·병합을 보정하지 않음. 이동평균 계산은 기술 명세서 5-8
- 시가총액 순위는 `raw_prices.market_cap` 사용. 종목 리포트의 업종 안 순위도 `base_date`의 `source = 'krx'` 값으로 계산. `stock_sectors.market_cap`은 KRICS 파일을 받은 날의 값이라 리포트에서 사용하지 않음

재무와 감사의견

- 최근 사업연도: 4월부터 전년도, 3월까지는 전전년도. 2027-04-01부터 2026년 사업보고서를 사용하므로 그 전에 주간 수집이 끝나야 함. 종목 리포트는 날짜와 관계없이 `base_date`까지 제출된 가장 늦은 사업보고서 사용
- 분기·반기 손익계산서의 `thstrm_amount`는 3개월 금액이고 사업보고서는 연간 금액이라 직접 비교 불가. 규칙은 누적 금액끼리 비교
- 분기·반기보고서의 기간은 `raw_disclosures.report_nm`의 "(2026.09)" 같은 결산월로 확인. 12월 결산이 아니어서 기간이 다른 회사는 재무 부담과 실적 전환에서 제외
- 분기·반기의 누적 금액은 `thstrm_add_amount`, 전년 같은 기간은 `frmtrm_q_amount`와 `frmtrm_add_amount`. 마이그레이션 `0003` 이전에 적재한 행은 `load_raw.py financials`를 다시 실행해야 값이 채워짐
- 감사의견은 한 회사에 여러 행이 있음 (연결·별도 등). 한 행이라도 조건에 맞으면 감사 위험으로 판단

애널리스트 의견

| 대상 | 저장 값 (`opinion`) | 긍정 | 부정 |
|---|---|---|---|
| 종목 | `바이`, `홀드`, `셀` | `바이` | `셀` |
| 업계 | `비중확대`, `중립`, `비중축소` | `비중확대` | `비중축소` |

- Not Rated와 대응표에 없는 표현은 저장하지 않음
- 모든 화면이 저장 값 `opinion`을 그대로 표시. 원문 표현은 `opinion_raw`에 보관
- 증권사 업종명 11개만 산업군과 대응. 대응표에 없는 업종명은 산업군 리포트에 표시되지 않으므로 새 이름이 나오면 `ANALYST_SECTOR_MAP`에 추가

- `rule_findings`의 재무 부담 판단에 실제 부채·자본 입력값과 통화, 연결·별도 구분, 재무 공시 번호 보관. 산업군 상세 API의 `rights_burden`은 기준일이 일치하고 경로·부채비율 검사를 통과한 판단만 조회

### 7-2. `reports`

| 열 | 형식 | 내용 |
|---|---|---|
| `report_id` | 숫자 | 번호. 같은 날 다시 만들어도 유지 |
| `report_date`, `base_date` | 날짜 | 만든 날, 시세 기준일 |
| `kind` | `market`, `sector`, `stock` | 리포트 종류 |
| `sector_name` | 문자열 | 산업군 리포트만 값 있음 |
| `stock_code` | 문자열 | 종목 리포트만 값 있음 |
| `headline` | 60자 이하 | 제목 |
| `summary` | 문자열 목록 | 요약 1~3개 |
| `body` | JSONB | 항목별 계산 값 (7-3) |
| `status` | `generated`, `data_only` | LLM 문장, 기본 문장. 종목 리포트는 항상 `data_only` |
| `rule_version`, `prompt_version`, `llm_model` | 문자열 | 만든 조건의 기록. LLM을 쓰지 않으면 뒤의 두 값은 `NULL` |
| `usage` | JSONB | `input_tokens`, `output_tokens`. 이슈 수집의 토큰은 포함하지 않음. 종목 리포트는 빈 값 |
| `generated_at` | 시각 | 마지막으로 만든 시각 |

- `report_date`, `kind`, `sector_name`, `stock_code`가 같으면 1건
- 종목 리포트는 `stock_code`, `base_date`가 같으면 1건. 모든 회원이 함께 사용

### 7-3. `reports.body`

항목 목록은 기술 명세서 6-2. 이 절은 항목 안의 형식과 단위

시장 리포트

| 항목 | 형식 | 내용 |
|---|---|---|
| `market.indices` | 목록 | `code`, `name`, `value`, `change`(%), `date`. `base_date`의 값이 있는 지수만 |
| `market.rates` | 목록 | `code`, `name`, `value`(%), `change`(%p), `date`. 최근 14일 안의 마지막 두 발표일 비교 |
| `market.investors.foreign_daily` | 목록 | 외국인 하루 순매수. `code`, `name`, `value`(억원), `date`. `base_date`의 값이 있는 시장만 |
| `market.investors.monthly` | 목록 | KOSPI 월별 순매수(억원). `month`(`YYYY-MM`), `individual`, `institution`, `foreign`. `base_date`까지 끝난 최근 6개월, 오래된 달부터. 세 값이 모두 있는 달만 |
| `market.median_1d`, `return_1m`, `return_3m`, `return_6m` | 숫자 | 전체 종목의 하루 중앙값, 시가총액 가중 수익률(%) |
| `sectors` | 목록 24개 | `sector_name`, `median_1d`, `return_*`(%), `excess_*`(%p). `excess_1m`이 큰 순서 |
| `events` | 목록 | `stock_code`, `stock_name`, `sector_name`, `rcept_no`, `title`, `date`(접수일). 시가총액이 큰 순서 |
| `analyst_headline` | 문자열, `null` | 업계 의견 한 줄 요약 |

산업군 리포트

| 항목 | 형식 | 내용 |
|---|---|---|
| `trend` | 객체 | `median_1d`, `return_*`(%), `median_*`(%), `excess_*`(%p). 기간은 `1m`, `3m`, `6m` |
| `events` | 객체 | `{사건 종류: {recent, monthly_average}}`. 최근 1개월 건수와 이전 12개월 월평균 |
| `new_events` | 목록 | `stock_code`, `stock_name`, `event_type`, `rcept_no`, `title`, `event_date` |
| `fiscal_year` | 숫자 | 대표 기업의 재무와 감사의견의 사업연도. 재무 부담과 실적 전환의 기간은 `report_claims.values.items`에 있음 |
| `leaders` | 목록 최대 5개 | `stock_code`, `stock_name`, `market_cap`(원), `revenue_growth`, `op_margin`, `debt_ratio`(%) |
| `audit_unknown` | 숫자 | 감사의견을 확인할 수 없는 회사 수 |
| `audit_unknown_companies` | 객체 목록 | 기준일에 감사의견을 확인할 수 없는 회사의 `stock_code`, `stock_name` |
| `watch` | 문자열 목록 최대 3개 | 확인할 점. `shared/ontology.json`의 `watch` 문구 |

공통

| 항목 | 형식 | 내용 |
|---|---|---|
| `filing_date` | `YYYY-MM-DD` | 공시 기준일 |
| `issues` | 목록 최대 3개 | `text`, `sectors`, `companies`, `sources`(`title`, `url`, `publisher`) |
| `analyst` | 목록 | `broker`, `published_at`, `target`, `opinion`, `post_id`. 최신순 |
| `calendar` | 목록 | `date`, `kind`, `title`, `stock_code`, `rcept_no`, `since`(일정 10거래일 전 날짜), `moves`. `moves`는 `name`, `change`, `unit`(`%` 또는 `%p`) 목록이며 계산할 수 없는 `change`는 `null`. 날짜 순서. 형식은 종목 리포트도 같음 |
| `changes` | 객체 또는 `null` | 직전 판단과의 비교 (기술 명세서 5-3). `since`(직전 판단의 공시 기준일), `rule_changed`(규칙 버전이 바뀌어 비교하지 않았는지), `skipped`(비교하지 않은 규칙 이름), `dropped`(해소 공시 없이 빠진 회사 수), `items` |
| `changes.items` | 목록 | `rule`, `rule_name`, `stock_code`, `stock_name`, `sector_name`, `change`(`new`, `stage`, `solved`), `before`, `after`(없으면 `null`), `date`(공시 접수일), `rcept_no`, `title`. 상장 위험, 감사 위험, 재무 부담, 실적 전환 순서이며 규칙 안에서는 시가총액이 큰 순서 |
| `facts` | 문자열 목록 | 챗봇이 읽는 사실. 화면에는 보내지 않음 |

종목 리포트

| 항목 | 형식 | 내용 |
|---|---|---|
| `stock_name` | 문자열 | 종목 이름 |
| `close` | 숫자 | `base_date`의 종가(원) |
| `facts` | 문자열 목록 | 요약에 쓴 종목 등락, 공시나 실적, 업종 문장(이슈 제외), 종가, 기준 거래일 등락률, 최근 20거래일 등락률, 예정된 일정 문장. 등락률을 확인할 수 없으면 그 사실을 적은 문장 |
| `issues` | 목록 최대 1개 | 요약에 쓴 산업군 리포트의 이슈. 형식은 위의 공통 항목과 같음 |
| `price_basis_complete` | 참, 거짓 | 등락률 계산에 필요한 기준가격이 모두 있었는지 여부. 이 항목을 추가하기 전에 만든 리포트에는 없음 |
| `market_basis_complete` | 참, 거짓 | 요약을 만들 때 같은 `base_date`의 시장 리포트와 산업군 리포트가 모두 있었는지 여부. 업종 분류가 없는 종목은 시장 리포트만 확인. 이 항목을 추가하기 전에 만든 리포트에는 없음 |
| `profile` | 객체 | 업종 안 순위와 재무 비교, 감사의견, 애널리스트 의견 (아래 표) |

`profile`의 형식

| 항목 | 형식 | 내용 |
|---|---|---|
| `position` | 객체, `null` | `sector`, `market`, `date`(순위에 쓴 시가총액의 날짜. 리포트의 `base_date`와 같음), `rank`(시가총액 순위. 그날 시가총액이 없으면 `null`), `ranked_count`(그날 시가총액이 있는 종목 수). 업종 분류가 없는 종목은 `null` |
| `financial` | 객체, `null` | `year`, `rcept_no`(사업보고서), `metrics`. `metrics`는 `revenue_growth`, `op_margin`, `debt_ratio`마다 `value`(%), `peer_median`(%), `sample_count`, `gap`(%p) |
| `financial_excluded` | 참, 거짓 | 금융 업종이라 재무 비교를 뺐는지 여부 |
| `audit` | 객체, `null` | `year`, `rcept_no`, `opinions`. `opinions`는 `auditor`, `opinion`, `emphasis` 목록. 의견이 비어 있으면 "확인 불가" |
| `opinions` | 목록 | 증권사별 최신 의견의 `broker`, `opinion`(`바이`, `홀드`, `셀`), `published_at`. 상세 조회 시 기준일 이전 의견을 최신순으로 조회. 조회한 의견이 없으면 저장된 의견을 표시하고 5단계 `level`은 `opinion`으로 변환 |

- `profile`이 없는 이전 리포트는 저장된 행을 바꾸지 않고 조회할 때 계산. 등락률과 요약도 규칙 버전이 `stock-price-v4`가 아니거나 `price_basis_complete`, `market_basis_complete` 중 하나가 참이 아니면 같은 방법으로 다시 계산
- 종목 리포트의 차트와 비슷한 사례는 저장하지 않고 `event_links`, `event_returns`에서 조회 (12장)

- 산업군 리포트의 `events`에는 최근 13개월 동안 1건 이상 나온 사건만 키가 있음. 키가 없는 사건은 0건으로 처리
- 자본잠식 회사의 `debt_ratio`는 `null`이라 자료가 없는 회사와 구분되지 않음. 두 경우 모두 화면에 "-"로 표시
- `trend`는 산업군 전체 종목을 시가총액으로 가중한 값, `mart_sector_trend`는 시장별 대장주 3개의 값. 관심 종목 화면(WAT-01)의 비교 한 줄과 산업군 리포트의 수익률이 다른 이유

### 7-4. `report_claims`

| 열 | 내용 |
|---|---|
| `claim_id`, `report_id`, `seq` | 번호, 리포트, 순서. 리포트를 지우면 함께 삭제 |
| `text`, `tone` | 분석 문장, `positive`·`negative`·`neutral` |
| `rule` | 규칙 키 |
| `values` | `{rule_name, criteria, count, items}`. `criteria`는 리포트를 만들 때의 기준값을 넣은 문장. `rule_name`과 `criteria`는 이전에 만든 리포트에 없음. 실적 전환에는 `to_profit`, `to_loss`, `reclassified`(손익 재분류 영향이 있는 회사 이름 목록), 감사 위험에는 `reasons`(사유별 회사 수), 상장 위험에는 `reasons`(종류별 회사 수)와 `not_traded`(거래가 없던 회사 수)가 함께 있음 |
| `evidence` | 근거 최대 5개. 형식은 기술 명세서 6-3 |

`values.items`의 항목. 회사 단위 규칙에는 `stock_code`, `stock_name`이 있고, 모든 규칙에 `sector_name`이 있음

| 규칙 | 단위 | `items`의 계산 값 |
|---|---|---|
| `sector_move` 산업 동반 움직임 | 산업군 | `sector_median`, `market_median`, `same_direction`, `stock_count` |
| `stock_move` 종목 고유 움직임 | 회사 | `change`, `sector_median` |
| `event_surge` 사건 집중 | 산업군 | `event_type`, `recent`, `monthly_average`. `rule_findings`에만 저장하며 `report_claims`에는 `report-v5`까지의 리포트에만 있음 |
| `opinion_gap` 의견과 흐름 비교 | 산업군, 회사 | `opinion`, `return_1m`, `market_return_1m` |
| `financial_burden` 재무 부담 | 회사 | `fiscal_year`, `balance_date`(예: 2026년 9월 말), `report_name`, `debt_ratio`, `capital_impaired`, `sector_cutoff` |
| `earnings_turn` 실적 전환 | 회사 | `fiscal_year`, `period`(예: 2026년 1~3분기), `previous_period`, `report_name`, `operating_income`, `previous_operating_income`, `turn`, `reclassified`(손익 재분류 영향 여부) |
| `audit_risk` 감사 위험 | 회사 | `fiscal_year`, `opinions`, `going_concern` |
| `listing_risk` 상장 위험 | 회사 | `reasons`(`kind`, `stage`, `date`, `rcept_no`. 횡령·배임은 `ratio`, 불성실공시는 `points` 추가), `not_traded`(`base_date`에 거래가 없었는지 여부) |

- 종목 리포트의 공시나 실적 문장은 규칙 키가 `stock_highlight`이고 `values`는 `{rule_name}`. `rule_name`은 `최근 1개월 주요 공시`, `최근 사업연도 실적` 중 하나
- 종목 리포트의 등락률 문장은 규칙 키가 `stock_price_change`이고 `values`는 `{rule_name, change}`. `rule_name`은 `KRX 기준가격 등락률`, `원 종가 비교`, `20거래일 KRX 기준가격 연결 등락률` 중 하나
- `count`는 전체 대상 수, `items`는 최대 5개. 화면에 개수를 표시할 때 `items`의 길이를 세지 않음
- `balance_date`, `period`, `previous_period`, `report_name`은 `sector-rules-v4`부터 저장. 없는 리포트는 `fiscal_year`로 표시
- `financial_burden`의 자금 조달 공시 근거에는 `event_type`이 함께 있음

## 8. 챗봇 자료

### 8-1. 검색 자료 (`public_docs`)

스톡냥이의 자료와 범위를 유지. 리포트는 넣지 않음

| 종류 | 원본 | `source_key` | 범위 | 문서 |
|---|---|---|---|---|
| 용어 사전 | `glossary` | `glossary:<용어>:<분류>` | 전체 | 2,785개 |
| 공시 본문 | `raw_disclosures.body` | 접수번호 | 최근 3년 | 41,143개 |
| 공시 항목 표 | 같은 본문의 번호 항목 | `<접수번호>:table` | 최근 3년 | 38,372개 |
| 보도자료 | `raw_press_releases.body`. 한국거래소는 첨부 텍스트 포함 | `<출처>:<게시물 키>` | 최근 5년 | 8,595개 |

- 임베딩은 1,536차원, 모델은 `RAG_EMBED_MODEL`. 질문도 같은 모델을 쓰므로 모델을 바꾸면 전체를 다시 만들어야 함
- 내용이 바뀐 문서만 다시 임베딩하고, 범위를 벗어난 문서는 삭제
- 덤프에 들어 있지 않음. 새 DB에는 스톡냥이 DB의 `public_docs`를 아래와 같이 변환해 복사. 스톡냥이 DB를 사용할 수 없을 때만 `rag_index.py`로 생성하며 비용이 발생함

| 열 | 스톡냥이 | 이 저장소 |
|---|---|---|
| `source_type` | 용어 사전은 `lesson` | `glossary` |
| `publisher` | 용어 사전은 `스톡냥이 학습 자료` | `용어 사전` |
| `chapter_no` | 있음 | 열 없음 |
| 학습 문항 (`metadata.kind`가 `question`) | 있음 | 복사하지 않음 |

- 본문, 임베딩, `content_hash`가 같으므로 다시 임베딩할 문서가 없음. 복사한 뒤 `rag_index.py all --dry-run`의 결과가 0개인지 확인
- `glossary` 표도 스톡냥이 DB에서 함께 복사. CSV만 적재하면 다음 임베딩 때 용어 186개의 문서가 삭제됨
- 벡터 인덱스는 복사가 끝난 뒤 생성

### 8-2. 질문별 사용 자료

| 질문 | 자료 |
|---|---|
| 리포트 기준 질문 (CHT-04, 리포트를 열지 않은 CHT-02) | `reports.body`의 `facts`, `analyst`, `issues`와 `report_claims`. 개념 질문은 `glossary` 추가 |
| 조건으로 찾는 질문 (CHT-05) | 1-2의 표와 `raw_disclosures`(제목) |
| 자유 질문 (CHT-02) | `public_docs`, `glossary` |

- 리포트를 열지 않은 질문은 최신 시장 리포트와 질문에 나온 산업군의 최신 리포트를 먼저 사용하고, 답하지 못하면 아래 두 행의 자료 사용
- 종목 리포트의 `profile`은 챗봇이 읽지 않음
- 리포트의 공시 근거와 `public_docs`의 공시가 같은 접수번호를 사용. 관심 업종 신호를 기존 코드로 적립하기 위함
- 임베딩되지 않은 공시(본문 없음, 3년 이전)를 인용한 답변은 신호로 적립되지 않음

## 9. 회원 자료

스톡냥이의 표와 규칙을 유지. 새로 받는 개인정보 없음

| 표 | 저장하는 값 | 보관 |
|---|---|---|
| `users` | 닉네임, 비밀번호 해시(Argon2id), 상태 | 탈퇴할 때까지 |
| `sessions` | 토큰 해시, 최근 대화 20개(질문, 답변, 출처, 시각, 마지막 답변의 목록을 이어 볼 조회 조건과 회사 종목코드) | 마지막 이용 뒤 30일. 로그아웃하면 삭제. 대화는 챗봇 창에서 따로 삭제 가능 |
| `login_attempts` | 입력한 닉네임, IP, 실패 시각 | 로그인에 성공하면 그 닉네임의 기록 삭제. 나머지는 15분이 지난 뒤 누군가 가입하거나 로그인할 때 삭제 |
| `llm_usage` | 날짜별 횟수. 회원의 질문 수(`user:<회원 번호>`), 서비스 전체의 질문 수(`all`), IP의 가입 수(`ip:<주소>`) | IP의 행은 날짜가 지난 뒤 누군가 가입하거나 로그인할 때 삭제. 나머지는 삭제 규칙이 없고 탈퇴해도 남음 |
| `user_watchlist` | 종목코드, 등록일 | 탈퇴할 때까지 |
| `user_watchlist_reports` | 관심 종목 종합 리포트의 날짜, 제목, 요약, 본문(만들 때의 종목코드 포함) | 회원마다 가장 최근 1건. 새로 만들면 교체하고 탈퇴하면 삭제 |
| `user_sector_prefs` | 관심 업종 1개 | 탈퇴할 때까지 |
| `user_sector_folder` | 즐겨찾기에 추가한 산업군, 추가한 시각 | 탈퇴할 때까지 |
| `user_sector_signals` | 챗봇 답변에 나온 산업군, 시각 | 탈퇴할 때까지. 계산에는 최근 30일만 사용 |
| `user_activity_days` | 접속한 날짜와 시각 | 탈퇴할 때까지 |

- 탈퇴하면 `users`를 삭제하고, 외래 키가 있는 표의 행도 함께 삭제. `llm_usage`와 `login_attempts`에는 외래 키가 없음
- 이메일, 실명, 전화번호, 보유 수량, 금액은 받지 않음
- 시장·산업군·종목 리포트 생성은 회원 자료를 사용하지 않음. 관심 종목 종합 리포트(WAT-03)만 본인의 관심 종목 사용. 관심 업종을 읽는 뉴스 카드 생성 코드(`news_brief.py`의 `run`)는 남아 있지만 배치에서 실행하지 않음. LLM에 보내지 않는 값은 기술 명세서 12장을 따름
- 화면의 질문 중인 리포트(`report_id`)는 DB에 저장하지 않음

## 10. 품질 확인

### 10-1. 코드가 확인하는 것

| 확인 | 위치 |
|---|---|
| 온톨로지의 표, 키, 관계, 사건 종류가 DB 구조와 일치 | `tests/test_ontology.py` |
| 리포트 `body`의 항목이 예시 자료와 일치 | `tests/test_report_build.py` |
| 증권사 업종명 대응표가 백엔드와 일치 | `tests/test_sector_rules.py`. `interest.py`를 제거하면 비교도 제거 |
| 사건 종류, 리포트 종류와 상태, 문장 어조의 허용 값 | DB 제약 조건 |
| 문장의 숫자, 회사, 근거, 금지 표현 | `report_common.py`의 `check` |
| 시세 갱신 지연 | `backend/app/data_status.py` |

### 10-2. 리포트 생성 전에 확인할 값

새 DB 복원 뒤나 리포트가 만들어지지 않았을 때 실행

```sql
SELECT (SELECT max(trade_date) FROM raw_prices WHERE source = 'krx') AS base_date,
       (SELECT max(rcept_dt) FROM raw_disclosures WHERE rcept_dt < (now() AT TIME ZONE 'Asia/Seoul')::date) AS filing_date,
       (SELECT max(base_date) FROM stock_sectors) AS sector_date,
       (SELECT count(DISTINCT sector_name) FROM stock_sectors
        WHERE base_date = (SELECT max(base_date) FROM stock_sectors)) AS sector_count,
       (SELECT max(event_date) FROM events) AS last_event,
       (SELECT max(published_at) FROM raw_analyst_opinions) AS last_opinion;
```

| 값 | 정상 (`daily` 직후 기준) | 다를 때 |
|---|---|---|
| `base_date` | 직전 거래일보다 한 거래일 앞선 날 | `collect_prices`, `load_prices` 확인 |
| `filing_date` | 직전 거래일 | `collect_disclosures`, `load_disclosures` 확인 |
| `sector_date` | `base_date`와 같음 | `sector_trend` 확인. KRICS 파일과 시세 원본 필요 |
| `sector_count` | 24 | KRICS 파일 24개 확인 |
| `last_event` | `filing_date`와 가까움 | `extract_disclosure_body`, `extract_events` 확인 |
| `last_opinion` | 최근 1개월 안 | `collect_analyst`, `load_analyst` 확인 |

### 10-3. 사람이 확인하는 것

| 확인 | 기준 | 상태 |
|---|---|---|
| 사건 100건을 공시 원문과 대조 | 95% 이상 일치 (기획안 10장) | Claude 대조에서 종류 100건 일치. 사람 확인 남음 |
| 분기·반기 실적 10개 회사를 원문과 대조 | 모두 일치 (작업분담 P1) | 남음 |
| 리포트 20건의 숫자를 DB 값과 대조 | 오류 0건 (기획안 10장) | 남음 |

### 10-4. 알려진 문제

| 문제 | 영향 |
|---|---|
| 2026-12-02까지의 공시가 기획 당시보다 323건 많음. 서버 DB도 같은 값이며 원인 미확인 | 사건 건수가 기획안 6장의 값과 다를 수 있음 |
| 분기·반기 재무제표에서 자산과 부채·자본의 합이 맞지 않는 7건, 분기 매출 합계가 누적과 다른 65개 회사 | 규칙은 회사가 공시한 누적 금액을 그대로 사용. 2026년 3분기에 차이로 실적 전환이 달라질 수 있는 디와이덕양, 케이바이오랩스, 티피씨글로벌, 서진시스템은 원문과 대조해 금액이 같음을 확인. 손익 재분류로 흑자와 적자가 달라진 회사는 안내 문구 표시 |
| 애널리스트 의견이 증권사 1곳이고 대부분 긍정 | 의견 수와 증권사 수를 함께 표시 |
| 한국거래소 보도자료는 2024-11-21 ~ 2026-12-03만 있음. 그 뒤는 EC2의 `collect_press_krx`가 이어서 수집 | 챗봇이 그 밖의 기간 자료를 찾지 못함 |
| 과거의 업종 변경이 반영되지 않음 | 지난 날짜의 리포트에도 현재 산업군 사용 |

## 11. 갱신과 보관

| 자료 | 다시 실행할 때 | 보관 |
|---|---|---|
| `raw_*` | 기본 키 기준으로 덮어씀 | 기간 제한 없음 |
| `stock_sectors`, `mart_sector_trend` | 같은 기준일의 행을 교체 | 기준일별로 모두 보관 |
| `events` | 전체를 다시 계산해 교체 | 현재 결과만 |
| `calendar_events` | 통째로 교체 | 현재 결과만. 최근 약 60일에 접수된 공시와 그 전에 읽은 공시의 일정 |
| `event_links` | 대상 기간(기본은 최근 60일)의 행을 지우고 다시 저장 | 그 전 기간은 모두 보관. 연결한 공시나 리포트를 지우면 함께 삭제 |
| `event_returns` | 최근 65거래일의 사건을 지우고 다시 계산. `--backfill`은 전체 | 모두 보관. 사건을 지우거나 철회하면 함께 삭제 |
| `mart_analyst_summaries` | 같은 날의 행을 덮어씀 | 날짜별로 모두 보관 |
| `rule_findings` | 시세 기준일과 공시 기준일이 같은 행을 통째로 교체 | 기준일별로 모두 보관 |
| `reports`, `report_claims` | 시장·산업군은 같은 날의 같은 리포트를 교체. 종목은 저장된 리포트를 다시 사용 | 모두 보관. 화면에는 산업군별 최근 30건 |
| `public_docs` | 바뀐 문서만 교체 | 공시 3년, 보도자료 5년 |
| `pipeline_runs` | 단계마다 1행 추가 | 모두 보관 |
| `data/raw/` | 새 자료만 추가 | 수집하는 컴퓨터에 보관. 이어 받기에 필요하므로 삭제 금지 |

- 지난 리포트의 값과 문장은 원본 표가 바뀌어도 유지. 숫자를 다시 계산하지 않고 `body`와 `values`를 그대로 표시. 종목 리포트의 등락률, 요약, `profile`만 7-3의 조건에서 다시 계산
- 시장·산업군 리포트의 저장량은 하루 25건과 분석 문장 최대 171개(시장 3개, 산업군마다 7개)라 삭제 규칙을 두지 않음. 종목 리포트는 회원이 처음 연 종목과 시세 기준일마다 1건 추가

덤프로 옮기는 범위 (README의 "로컬 데이터 준비"). 서버로 옮길 때는 DB 전체를 파일째 복사 ([데이터 수집](../ops/data_collection.md) 1장)

| 표 | 덤프 | 받은 뒤 채우는 방법 |
|---|---|---|
| `raw_*`, `mart_*`, `stock_sectors` | 포함 | - |
| `events` | 없음 | `disclosure_events.py` |
| `event_returns` | 없음 | `events`를 채운 뒤 `event_returns.py --backfill` |
| `glossary` | 없음 | 스톡냥이 DB에서 복사(2,785개) 또는 `load_raw.py glossary`(2,599개) |
| `reports`, `report_claims` | 없음 | `report.py` 또는 예시 자료 `load_sample_reports.py` |
| `rule_findings` | 없음 | `report.py`가 리포트를 만들 때 저장. 리포트 없이 저장하려면 `sector_rules.py --load-db` |
| `calendar_events` | 없음 | `financial_calendar.py`. `raw_indicators`와 `raw_disclosures`를 채운 뒤 실행 |
| `event_links` | 없음 | `event_links.py`. 60일보다 앞선 기간은 `--start` 지정 |
| `public_docs` | 없음 | 스톡냥이 DB에서 변환해 복사(8-1) 또는 `rag_index.py`(비용 발생) |
| `pipeline_runs` | 없음 | 수집을 실행하면 기록됨. 그 전까지 화면에 "갱신 지연" 표시 |

## 12. 선택 기능의 자료

계산 방법과 실행 순서는 기술 명세서 5-7 ~ 5-10, API 응답은 7-2, 7-5, 7-6

| 기능 | 추가한 표, 열 | 사용하는 자료 |
|---|---|---|
| RPT-06 종목 리포트 | `reports.stock_code`, `reports.kind`의 `stock`, `raw_prices`의 `reference_price`와 `source_change_pct` | `raw_prices`, `stock_sectors`, `raw_disclosures`, `raw_corp_codes`, `raw_financials`(사업보고서), `raw_audit_opinions`, `raw_analyst_opinions`, `event_links`, `event_returns`, `mart_price_adjust_events`, 시장·산업군 리포트의 `reports.body`. 현재가와 핵심 지표는 네이버페이 증권 (3-6) |
| RPT-07 관계 보기 | 없음 | `report_claims.values`, `report_claims.evidence` |
| DAT-06 움직임과 공시·이슈 연결 | `event_links` | `raw_prices`, `raw_indicators`(`KS11`), `mart_price_adjust_events`, `raw_disclosures`, `stock_sectors`(종목 이름), `reports.body.issues` |
| DAT-07 사건 뒤 주가 변화 | `event_returns` | `events`, `raw_disclosures.rcept_time`, `raw_prices`, `mart_price_adjust_events`, `stock_sectors` |
| CAL-01, DAT-08 금융 캘린더 | `calendar_events` | `shared/financial_calendar.csv`, `raw_disclosures`(제목), DART 원문, `raw_indicators`(`KS11`의 거래일) |
| GEN-07 일정 전 움직임 | `reports.body.calendar` | `calendar_events`, `raw_prices`, `raw_indicators`(`KS11`, `KQ11`, `KTB3Y`), `stock_sectors` |

`raw_prices`의 기준가격 (RPT-06)

| 열 | 내용 |
|---|---|
| `reference_price` | 그날의 KRX 기준가격(원). 시세 CSV의 `TDD_CLSPRC - CMPPREVDD_PRC`로 계산 |
| `source_change_pct` | 시세 CSV에 적힌 등락률 `FLUC_RT`(%) |

- 기준가격으로 계산한 등락률과 `FLUC_RT`의 차이가 0.01%p 이하일 때만 두 값을 저장. 차이가 더 크거나 원본에 값이 없으면 새 행은 둘 다 `NULL`, 이미 값이 있는 행은 저장된 값 유지
- 이미 적재한 기간은 직접 수집한 시세 CSV가 있을 때 `python pipeline/collect/load_raw.py prices --prices-from YYYY-MM-DD`로 다시 적재
- 직접 수집한 CSV가 없으면 `python pipeline/collect/krx_daily_prices.py <시작일> <종료일> <새 폴더>`로 다시 받은 뒤, `load_raw.py`의 `load_prices`에 그 폴더와 시작일을 넘겨 적재. 하루에 API 1회 호출
- EC2의 DB에는 2026-11-26 ~ 12-28의 22거래일, 60,978행이 채워져 있음 (2026-12-30). 원 종가는 다시 받은 값과 모두 같고 검증에서 빠진 행은 없음
- `restore_state.py`가 DB에서 만든 시세 CSV에는 전일 대비 값이 없어 두 열을 채우지 못함. 이 파일을 적재해도 이미 저장된 값은 유지
- 값을 채우면 저장된 종목 리포트도 상세와 챗봇에서 조회할 때 같은 번호로 다시 계산됨 (기술 명세서 5-7)

`event_links`. 급변일 1개와 자료 1건의 연결이 1행

| 열 | 내용 |
|---|---|
| `link_id` | 번호. 대상 기간을 다시 저장하면 바뀜 |
| `stock_code`, `trade_date`, `change` | 종목, 급변일, 그날의 등락률(%) |
| `rcept_no` | 연결한 공시. 이슈 행은 `NULL` |
| `report_id`, `issue_idx` | 이슈를 저장한 리포트와 `issues` 목록의 순서(1부터). 공시 행은 `NULL` |
| `evidence` | 공시는 `title`, `date`(접수일), `time`(접수 시각 또는 `null`). 이슈는 `text`, `date`(리포트 날짜), `sources` |

`event_returns`. 사건 1건과 기간 1개가 1행

| 열 | 내용 |
|---|---|
| `rcept_no`, `days` | 사건의 최초 공시, 거래일 수(1, 5, 20, 60) |
| `base_date`, `end_date` | 수익률의 기준일과 종료일 |
| `stock_return` | 공시를 낸 종목의 수익률(%) |
| `sector_return` | 같은 산업군의 가중 평균 수익률(%). 계산할 수 없으면 `NULL` |
| `control_return` | 비교 종목의 수익률 중앙값(%). 비교 종목이 없으면 `NULL` |

`calendar_events`. 일정 1개가 1행

| 열 | 내용 |
|---|---|
| `event_id` | 번호. 매일 바뀜 |
| `event_date` | 일정 날짜 (3-5의 날짜 기준) |
| `kind` | 3-5의 7종, `expiry`(만기일), `earnings`(실적발표), `ex_dividend`(배당락) |
| `title` | 화면에 표시하는 이름 |
| `stock_code`, `rcept_no` | 실적발표와 배당락의 종목과 근거 공시. 나머지는 `NULL` |
| `run_up_from` | 일정 10거래일 전 날짜 |

| 한계 | 영향 |
|---|---|
| 접수 시각은 KIND에서 받은 4,029건에만 있음 (2026-12-28 조회, [기획안 5-1](../plan/proposal.md)). 매일 수집하는 공시에는 없음 | 급변일 연결은 접수일로만 판단하고 화면에 "시각 미확인" 표시. 사건 뒤 수익률은 직전 거래일 종가에서 시작 |
| 마이그레이션 `0008` 전에 적재한 시세에는 기준가격이 없음 | 다시 적재하기 전까지 종목 리포트의 기준 거래일 등락률은 직전 종가와 비교하고, 최근 20거래일 등락률은 표시하지 못함 |
| 산업군 자료가 2026-12-02부터 있음 | 기준일이 그 전인 사건은 `sector_return`이 `NULL`. 비슷한 사례의 산업군 값은 표본이 적거나 "-"로 표시 |
| pykrx 수정주가가 2026-12-04까지만 있음. 2026-12-25 이후 수집 가능 여부는 확인하지 않음 | 그 뒤의 분할·병합은 주식 수와 주가 변화로 찾음. 가격제한폭 안의 권리락은 제외되지 않을 수 있음 |

- `raw_news`는 웹 검색 이슈가 없는 과거 날짜의 이슈 집계에만 사용 (제안). 주제, 언론사, 건수만 쓰고 제목과 본문은 표시하지 않음

## 13. 확정이 필요한 항목

| 항목 | 제안 | 이유 |
|---|---|---|
| 서버 DB에만 있는 용어 186개 | `shared/glossary_terms.csv`에 추가 | CSV로 새 DB를 만들면 챗봇의 용어 답변과 검색 자료에서 빠짐 |
| KRICS 파일 갱신 주기 | 월 1회와 발표 전 1회 | 새로 상장한 종목이 산업군에서 빠짐. 자동 수집 금지라 담당자 필요 |
| 탈퇴한 회원의 `llm_usage` | 탈퇴할 때 함께 삭제 | 회원 번호와 질문 수만 남지만 삭제 규칙이 없음 |
| 실시간 시세의 주소 | 네이버페이 증권을 사용하고, 더 나은 주소를 찾으면 교체 | 비공식 주소라 예고 없이 막힐 수 있음 |
| 외부 자료의 이용 조건 | 배포 전 확인 | 시세의 공공누리 유형, 증권사 게시판, 빅카인즈의 LLM 입력, 용어 사전 원천 |
