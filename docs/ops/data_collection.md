# 서버(EC2) 데이터 수집

- 기본은 EC2가 매일 자동 수집. EC2가 받지 못하는 자료는 팀원 PC에서 채움 (3장)
- 자료별 출처, 저장 표, 이용 조건은 [데이터 명세서](../spec/data_specification.md) 3장, 주기별 단계와 시각은 [기술 명세서](../spec/technical_spec.md) 5-1
- 서버는 EC2 한 대. 팀원 PC는 이 저장소로 개발하는 각자의 컴퓨터이며 항상 켜 둘 필요 없음
- 서버 준비와 서비스 실행은 [배포](deploy.md). 서버 명령은 저장소 폴더에서 실행
- `<IP>`는 서버의 고정 IP, `<키.pem>`은 접속 키 파일

## 1. 처음 한 번: 데이터 옮기기

서버에서 수집 폴더를 먼저 만듦. 만들지 않으면 Docker가 관리자 소유로 만들어 수집 파일을 저장하지 못함

```bash
mkdir -p data/logs data/raw/krx data/processed data/db_backup
```

임베딩까지 끝난 팀원 PC의 DB를 파일째 옮김. 검색 자료의 벡터 인덱스가 3GB 안팎이라 메모리 4GB 서버에서 새로 만들면 오래 걸리기 때문

- 서버 회원 정보는 저장했다가 되돌림. PC DB에 있던 회원은 옮기지 않음
- 옮기는 동안(약 10분) 서비스가 멈춤
- PC와 서버의 DB 버전이 같아야 함. 서버 버전은 `docker-compose.prod.yml`의 `db.image`, PC 버전 확인: `docker compose exec db sh -c 'cat /etc/os-release; psql --version'`
- 서버 `.env`의 `POSTGRES_USER`, `POSTGRES_DB`가 PC와 같아야 함

Git Bash에서 실행 (PowerShell은 파일 내용을 바꿔서 전달하므로 사용 금지)

```bash
scp -i <키.pem> -r data/raw/krx/krics ubuntu@<IP>:finance_report_final_project/data/raw/krx/
docker compose exec -T db sh -c 'pg_basebackup -U $POSTGRES_USER -D - -Ft -X fetch -Z gzip:1' | ssh -i <키.pem> ubuntu@<IP> 'bash finance_report_final_project/deploy/receive_db.sh'
```

- 바꾸기 전 DB는 볼륨 `finance_report_final_project_db_data_before`에 남음. 서비스 확인 뒤 `docker volume rm`으로 삭제. 남아 있으면 다음에 옮길 때 스크립트가 중단됨
- 도중에 실패하면 스크립트가 바꾸기 전 DB로 되돌리고 서비스를 다시 켬. 서비스를 확인하고 이 볼륨을 삭제한 뒤 다시 시도
- "되돌리지 못함"이 표시되면 바꾸기 전 DB가 이 볼륨에만 있으므로 삭제하지 않음
- 파일째 옮길 수 없을 때는 `pg_dump -Fc`로 만든 전체 덤프를 서버의 `data/db_backup/`에 두고 `bash deploy/restore_db.sh <덤프>` 실행
  - 표가 하나라도 있는 DB에서는 중단됨. `deploy.sh`가 표를 만들므로 그보다 먼저 실행
  - 덤프에 든 PC의 회원 정보도 함께 복원됨
  - README의 로컬용 덤프는 표 구조가 없어 사용할 수 없음
- DB 파일과 덤프는 팀 안에서만 전달 (데이터 명세서 3-4)

## 2. EC2의 매일 자동 수집

첫 수집 전에 이어받기 기록을 만들고 한 번 직접 실행한 뒤 등록

```bash
docker compose --profile batch run --rm pipeline python pipeline/collect/restore_state.py
docker compose --profile batch run --rm pipeline python pipeline/run_all.py --schedule daily
docker compose --profile batch run --rm pipeline python pipeline/process/event_returns.py --backfill
bash deploy/install_cron.sh
```

- `restore_state.py`를 빼면 공시와 재무제표를 처음부터 다시 받아 DART 하루 한도를 넘김 (데이터 명세서 3-1)
- `event_returns.py --backfill`은 지난 사건의 수익률을 계산 (기술 명세서 5-9). `daily`는 최근 65거래일의 사건만 다시 계산하므로, 운영 중인 서버도 `event_returns` 표가 비어 있으면 한 번 실행. EC2에서 약 3분 20초 걸림 (2026-12-30)
- 주가 급변일과 공시·이슈의 연결은 `news`가 최근 60일을 매번 다시 만들므로 따로 채우지 않음
- 종목 리포트의 등락률에 쓰는 KRX 기준가격은 새로 받은 시세부터 저장됨. EC2의 DB에는 2026-11-26부터 채워져 있음. 새 DB에서 이미 적재한 기간을 채우는 방법은 데이터 명세서 12장. 채우기 전에는 최근 20거래일 등락률이 표시되지 않음
- 같은 자료를 팀원 PC에서 함께 수집하면 DART 호출 한도를 나눠 씀. 등록 뒤 팀원 PC에서는 3장의 방법으로 빠진 자료만 채움

실행 시각을 정한 이유

- `news`를 `daily`에 이어서 실행하는 이유: 수집이 끝나기 전에 만든 리포트는 이전 공시로 저장되고 자동으로 고쳐지지 않음. 새 시세와 리포트가 화면에 반영되는 간격도 짧아짐
  - 다른 `daily`가 실행 중이라 건너뛴 날(종료 코드 2)에는 실행하지 않으므로 아래 명령으로 직접 생성
  - 리포트의 이슈 검색도 이때 실행되므로 그 뒤에 나온 기사는 포함되지 않음
- `daily`를 06:00에 시작하는 이유: 리포트가 전날 접수된 공시를 모두 사용해야 함. 14:00에 수집하면 그 뒤에 접수된 공시가 다음 날 리포트에서 빠짐
  - 소요 시간: EC2에서 약 6분, 그중 임베딩이 약 3분 30초 (2026-12-30). 새로 받을 자료가 많으면 더 걸리며 날짜별 시간은 아래 조회로 확인
  - 이 시각에 받는 시세의 기준일은 기술 명세서 4장. 12-28 시세는 12-29 09:05에 없었고 09:43에 있었음
- `weekly`를 00:30에 시작하는 이유: 06:00 `daily`와 겹치지 않아야 함. 1월에는 지난해 사업보고서를 새로 확인하느라 DART를 최대 19,000회 호출하고, 1회 0.35~0.6초로 계산하면 2~3시간 남짓 걸림 (로컬 수집 기록으로 추정, EC2에서 확인 필요)
- 챗봇 검색 자료를 저장하는 동안(5~10분) 디스크 사용이 늘어 챗봇 답변이 10초에서 최대 40초로 느려짐
- 하루 실패해도 다음 실행에서 빠진 날짜부터 이어서 수집
- 한국거래소 보도자료는 요청 간격이 4초라 게시물 1건에 약 16초. 접속이 막히면 바로 멈추고, 새 글이 7일 넘게 없으면 `collect_press_krx`를 실패로 기록

확인

```bash
tail -n 30 data/logs/run_all.log
docker compose exec db sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -c "select step, status, finished_at, left(error, 80) from pipeline_runs order by run_id desc limit 30"'
```

- `run_all.log`에는 단계의 시작, 완료, 실패만 기록. 단계 안의 진행 출력은 `data/logs/cron_<주기>_<한국 날짜>.log`에 있고 30일 뒤 삭제됨

`daily` 소요 시간. 리포트는 이 시간이 지난 뒤 생성됨. 손으로 다시 실행한 날은 그 시각까지 포함되므로 제외하고 확인

```bash
docker compose exec db sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -c "select (started_at at time zone '"'"'Asia/Seoul'"'"')::date as day, min(started_at) as started, max(finished_at) as finished, max(finished_at) - min(started_at) as took from pipeline_runs where schedule = '"'"'daily'"'"' group by 1 order by 1 desc limit 7"'
```

- 시각을 바꿀 때는 `pipeline/crontab.example`을 고치고 서버에서 `bash deploy/install_cron.sh`를 다시 실행. 이 프로젝트의 줄만 바뀌고 중복되지 않음

`daily`가 실패했을 때: 실패한 단계를 다시 실행한 뒤 리포트 생성

```bash
docker compose --profile batch run --rm pipeline python pipeline/run_all.py --schedule daily --only collect_disclosures load_disclosures extract_disclosure_body extract_events
docker compose --profile batch run --rm pipeline python pipeline/run_all.py --schedule news
```

- `--only` 뒤에는 실패한 단계와 그 뒤에 이어지는 단계를 적음. 위는 공시 수집이 실패한 예
- 시세 수집이 실패했으면 `collect_prices load_prices sector_trend calculate_event_returns`
- `calculate_event_returns`는 시세가 있는 날까지의 사건만 계산하므로 전날 공시만 다시 받을 때는 넣지 않음. 여러 날의 공시를 다시 받았으면 `extract_events` 뒤에 추가
- 다시 받은 공시를 챗봇 검색 자료에 바로 넣으려면 리포트 생성 뒤 `--schedule daily --only label_disclosures embed_documents` 실행. 실행하지 않으면 다음 `daily`에서 들어감
- 실패한 단계가 있어도 `news`는 실행되므로 리포트가 이미 있을 수 있음. 시세 기준일이 같은 리포트가 있으면 두 번째 명령은 리포트를 다시 만들지 않음
- 다시 받은 공시를 이미 만든 리포트에 반영할 때는 두 번째 명령 대신 아래 명령 실행 (LLM 비용 발생)

```bash
docker compose --profile batch run --rm pipeline python pipeline/llm/report.py --force
```

### 분기 누적 금액 확인과 채우기

재무 부담과 실적 전환은 분기·반기보고서의 누적 금액을 사용 (기술 명세서 5-2). 챗봇의 분기 실적도 전년 같은 기간과 누적 금액을 표시할 때 사용 (기술 명세서 8-3). 값이 비어 있으면 오류 없이 사업보고서로 판단하므로 새 코드를 배포할 때 한 번 확인. EC2의 DB에는 2026년 1분기, 반기, 3분기 값이 채워져 있음 (2026-12-31)

1. 서버에서 누적 금액 확인. 아무것도 바꾸지 않음

```bash
docker compose exec -T db sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB' <<'SQL'
SELECT reprt_code, count(DISTINCT corp_code) AS "보고서가 있는 회사",
       count(DISTINCT corp_code) FILTER (WHERE thstrm_add_amount IS NOT NULL AND account_id IN
         ('dart_OperatingIncomeLoss', 'ifrs-full_ProfitLossFromOperatingActivities')) AS "누적 영업이익이 있는 회사"
FROM raw_financials WHERE bsns_year = 2026 AND reprt_code <> '11011' GROUP BY 1 ORDER BY 1;
SQL
```

- 두 수가 비슷하면 이미 채워진 상태이므로 2번을 건너뜀. `11014`가 3분기, `11012`가 반기, `11013`이 1분기보고서
- 두 번째 수가 0이거나 크게 적으면 2번 실행

2. 비어 있을 때만 실행. 서버 DB를 만든 팀원 PC의 원본 파일에서 분기·반기보고서만 보내 적재. 회사 수가 적은 PC의 파일을 쓰면 그 PC에 없는 회사는 채워지지 않음

PC의 저장소 폴더에서 실행 (Git Bash)

```bash
grep -E '"reprt_code": "1101[234]"' data/raw/dart/full/financials.jsonl | gzip -1 | ssh -i <키.pem> ubuntu@<IP> 'mkdir -p finance_report_final_project/data/fill/full && gunzip > finance_report_final_project/data/fill/full/financials.jsonl'
```

서버에서 실행. `daily`나 `weekly`가 실행 중이 아닐 때 진행

```bash
docker compose --profile batch run --rm pipeline python -c "
import sys; sys.path.insert(0, 'pipeline/collect')
from pathlib import Path
import load_raw
load_raw.DART_DIR = Path('data/fill')
with load_raw.connect() as conn:
    load_raw.load_financials(conn)
"
```

- 서버의 `data/raw/dart/full/financials.jsonl`은 이어받기 기록이므로 덮어쓰지 않음. 그래서 `data/fill`에 따로 둠
- 보고서 단위로 교체하므로 다시 실행해도 중복되지 않음. 서버가 더 늦은 정정본을 가지고 있으면 서버의 값 유지
- 압축해서 약 57MB 전송. 123만 행 적재에 PC의 임시 DB에서 약 100초, EC2에서 약 2분 30초 걸림 (2026-12-31)
- 1번을 다시 실행해 확인한 뒤 서버에서 `rm -r data/fill` 실행

3. 새 코드를 배포한 뒤 어느 보고서로 판단하는지 확인. DB와 리포트는 바꾸지 않고 LLM도 사용하지 않음

```bash
docker compose --profile batch run --rm pipeline python pipeline/process/sector_rules.py
docker compose --profile batch run --rm pipeline python -c "
import json
rows = [f for s in json.load(open('data/processed/sector_rules.json', encoding='utf-8'))['sectors'].values() for f in s['findings']]
for rule in ('earnings_turn', 'financial_burden'):
    found = [f for f in rows if f['rule'] == rule]
    print(rule, len(found), sorted({f['values']['report_name'] for f in found}))
"
```

- 두 줄 모두 `2026년 3분기보고서`가 나오면 정상. `2025년 사업보고서`가 나오면 1번부터 다시 확인
- 새 기준은 다음에 만드는 리포트부터 반영. 시세 기준일이 같은 리포트가 이미 있으면 다시 만들지 않으므로 바로 바꾸려면 위의 `report.py --force` 실행 (LLM 비용 발생)

### 상장 위험 공시 확인

상장 위험은 최근 36개월의 공시와 본문을 사용 (기술 명세서 5-2). 빠져 있으면 오류 없이 해당 회사가 목록에서 빠지므로 새 코드를 배포하거나 DB를 옮길 때 한 번 확인. EC2의 DB에는 빠진 공시와 본문이 없음 (2026-12-31)

서버에서 실행. 읽기 전용이라 아무것도 바꾸지 않음. EC2에서 약 10초 걸림

```bash
docker compose exec -T db sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB' <<'SQL'
BEGIN READ ONLY;
SET LOCAL statement_timeout = '60s';

-- 1. 기간마다 공시와 본문이 기준 이상인지
WITH expected (since, until, filings, bodies) AS (VALUES
  (date '2024-01-01', date '2024-03-31', 478, 474), ('2024-04-01', '2024-06-30', 622, 587),
  ('2024-07-01', '2024-09-30', 450, 433), ('2024-10-01', '2024-12-31', 444, 425),
  ('2025-01-01', '2025-03-31', 608, 594), ('2025-04-01', '2025-06-30', 689, 645),
  ('2025-07-01', '2025-09-30', 469, 448), ('2025-10-01', '2025-12-31', 383, 363),
  ('2026-01-01', '2026-03-31', 536, 527), ('2026-04-01', '2026-06-30', 876, 838),
  ('2026-07-01', '2026-09-30', 658, 632), ('2026-10-01', '2026-11-30', 446, 429),
  ('2026-12-01', current_date, NULL, NULL)  -- 아직 늘어나는 기간이라 기준 없음
), filing AS (
  SELECT rcept_dt, coalesce(octet_length(body), 0) > 0 AS has_body,
         regexp_replace(report_nm, '\s|\[[^]]*\]', '', 'g')
           ~ '^횡령[ㆍ·]배임|^불성실공시법인지정(?!예고|유예)|실질심사결과안내|^주권매매거래정지$' AS needs_body
  FROM raw_disclosures
  WHERE rcept_dt >= '2024-01-01' AND stock_code IS NOT NULL
    AND report_nm ~ '상장폐지|상장적격성|개선기간|상장유지|정리매매|주권매매거래정지|불성실공시법인|횡령|배임|회생'
), counted AS (
  SELECT e.*, count(f.rcept_dt) AS found, count(*) FILTER (WHERE f.has_body) AS with_body,
         count(*) FILTER (WHERE f.needs_body AND NOT f.has_body) AS missing_body
  FROM expected e LEFT JOIN filing f ON f.rcept_dt BETWEEN e.since AND e.until
  GROUP BY e.since, e.until, e.filings, e.bodies
)
SELECT since AS "시작", until AS "끝", found AS "공시", with_body AS "본문 있음", missing_body AS "꼭 필요한 본문 없음",
       CASE WHEN found < filings THEN '공시 ' || filings - found || '건 부족'
            WHEN with_body < bodies THEN '본문 ' || bodies - with_body || '건 부족'
            WHEN filings IS NULL AND (missing_body > 0 OR with_body < found * 0.9) THEN '본문 확인 필요' ELSE '정상' END AS "판정"
FROM counted ORDER BY since;

-- 2. 최근 36개월에 공시가 하나도 없는 거래일, 오래 거래가 없는 회사를 찾는 데 쓰는 시세
WITH day AS (
  SELECT DISTINCT trade_date FROM raw_prices WHERE source = 'krx' AND trade_date >= current_date - interval '36 months'
), gap AS (
  SELECT trade_date FROM day EXCEPT SELECT rcept_dt FROM raw_disclosures
)
SELECT (SELECT max(rcept_dt) FROM raw_disclosures) AS "마지막 공시일", (SELECT max(trade_date) FROM day) AS "마지막 거래일",
       (SELECT count(*) FROM day) AS "36개월 거래일",
       (SELECT count(*) FROM day WHERE trade_date >= (SELECT max(trade_date) FROM day) - 220) AS "220일 거래일",
       (SELECT count(*) FROM gap) AS "공시 없는 거래일", (SELECT string_agg(trade_date::text, ', ' ORDER BY trade_date) FROM gap) AS "그 날짜";

-- 3. 저장된 판단
SELECT base_date AS "시세 기준일", filing_date AS "공시 기준일", rule_version AS "규칙 버전",
       count(*) FILTER (WHERE rule = 'listing_risk') AS "상장 위험 회사",
       count(*) FILTER (WHERE rule = 'listing_risk' AND values @> '{"reasons": [{"kind": "상장폐지"}]}') AS "상장폐지",
       count(*) FILTER (WHERE rule = 'listing_risk' AND values @> '{"reasons": [{"kind": "회생절차"}]}') AS "회생절차",
       count(*) FILTER (WHERE rule = 'listing_risk' AND values @> '{"reasons": [{"kind": "횡령·배임"}]}') AS "횡령·배임",
       count(*) FILTER (WHERE rule = 'listing_risk' AND values @> '{"reasons": [{"kind": "불성실공시"}]}') AS "불성실공시"
FROM rule_findings GROUP BY 1, 2, 3 ORDER BY 1 DESC, 2 DESC LIMIT 5;
ROLLBACK;
SQL
```

| 표 | 정상 | 정상이 아닐 때 |
|---|---|---|
| 1. 기간별 공시와 본문 | 모든 줄이 "정상" | "공시 부족"인 기간의 회사가 빠짐. "본문 부족"이면 횡령·배임, 불성실공시, 실질심사 결과를 판단하지 못하거나 자회사의 공시를 회사의 일로 잘못 판단할 수 있음 |
| 2. 공시가 없는 거래일 | 0일. "220일 거래일"은 150일 안팎 | 적힌 날짜의 공시가 빠짐. 거래일 수가 훨씬 적으면 거래 중인 회사를 오래 거래가 없는 회사로 볼 수 있음 |
| 3. 저장된 판단 | 규칙 버전 `sector-rules-v6`에서 상장 위험 107곳 안팎 (상장폐지 100, 회생절차 19, 횡령·배임 12, 불성실공시 17) | 규칙 버전이 v6보다 낮거나 줄이 없으면 새 코드로 만든 리포트가 아직 없음. v6인데 크게 적으면 1, 2번을 다시 확인 |

- 1번의 기준은 팀원 PC의 DB에서 센 건수 (2026-12-31). 1건만 적어도 부족으로 표시. 원문이 없어 본문을 받지 못한 공시는 기준에서 뺌
- "꼭 필요한 본문 없음"은 2026년 3분기의 2건(인베니아, 에스아이리소스)이 정상
- 2026년 12월은 아직 늘어나는 기간이라 건수를 비교하지 않음. 하루치 전체가 아니라 일부만 빠진 공시는 찾지 못함
- 3번의 수는 시세 기준일 2026-12-24, 공시 기준일 2026-12-29로 계산한 값이라 날짜에 따라 달라짐. 한 회사가 여러 종류에 해당할 수 있음

### 금융 캘린더 일정 추가

- 매년 12월에 데이터 명세서 3-5의 출처에서 다음 해 날짜를 확인해 `shared/financial_calendar.csv`에 추가하고 배포. 다음 `daily`부터 반영
- 추가하지 않으면 12월 초부터 `update_calendar` 단계가 실패로 기록됨. 이때도 저장된 일정은 계속 표시
- 새 서버나 원본 파일이 없는 컴퓨터의 첫 실행은 최근 60일 공시 약 1,100건을 읽음. EC2에서 약 3분 걸림 (2026-12-31). 그 뒤에는 새 공시만 읽음

## 3. EC2가 받지 못하는 자료 채우기

EC2가 받지 못하는 자료는 아래 3종. 화면에 필요한 것은 KRICS 업종 파일뿐. 사용하는 기능은 데이터 명세서 3-2

| 자료 | EC2가 받지 못하는 이유 | `missing`이 하는 일 |
|---|---|---|
| KRICS 업종 파일 | 정보데이터시스템 약관 제10조가 자동화 수단을 이용한 무단 수집을 금지. 사람이 내려받아야 함 | 새 파일이 `data/raw/krx/krics/`에 있으면 EC2로 전송. 다음 `daily`부터 반영 |
| KIND 관리종목 | `robots.txt`를 포함해 시험한 주소가 모두 403 (2026-12-29). 팀원 PC에서는 접속됨 | 목록을 받아 적재 |
| 빅카인즈 뉴스 | 로그인한 뒤 엑셀을 직접 내려받는 방식. 공식 API는 확인하지 못함 | 새 엑셀이 `data/raw/bigkinds/`에 있으면 적재 |

새 파일을 받았을 때 팀원 PC에서 `pipeline/fill_server.py`를 직접 실행. 실행하는 동안만 PC가 켜져 있으면 됨

- 필요한 것: 이 저장소의 코드와 `.env`(`full`은 수집 API 키 필요), 접속 키, 국내 IP. 보안 그룹의 22번 포트에 그 IP가 허용돼 있어야 함
- 처음 쓰는 PC는 `ssh -i <키.pem> ubuntu@<IP>`로 한 번 접속해 서버를 등록. 등록하지 않으면 스크립트가 접속하지 못함

| 순서 | 명령 | 하는 일 |
|---|---|---|
| 1 | `missing` | 빠진 자료를 먼저 채움. 확인 없이 실행되므로 예약 실행 가능 |
| 2 | `check` | EC2의 `daily` 단계별 성공 여부와 자료별 최신 날짜 표시. 아무것도 바꾸지 않음. `news`와 `weekly`는 2장의 조회로 확인 |
| 3 | `full` | `check`를 먼저 하고, 실패했거나 실행되지 않은 묶음만 다시 수집. `y`를 입력해야 실행 |

```powershell
.venv/Scripts/python pipeline/fill_server.py --server ubuntu@<IP> --key <키.pem> missing
```

- SSH로 EC2의 DB에 연결하므로 DB 포트를 열지 않음. 팀원 PC의 DB는 쓰지 않음
- EC2에서 `daily`가 실행 중이면 `missing`과 `full`은 중단
- `full`이 시세나 공시를 다시 받으면 사건 뒤 수익률도 함께 계산
- `full --all`은 성공한 묶음도 다시 수집
- LLM을 쓰는 애널리스트 요약과 검색 자료 임베딩은 비용이 다시 들어 `full`에서 항상 제외. 빠졌으면 `check`와 `full`이 표시하는 명령을 EC2에서 실행
- `full`은 리포트를 다시 만들지 않음. 필요하면 2장의 방법으로 생성
- KIND는 현재 목록만 제공하므로 실행하지 않은 사이에 지정됐다가 해제된 종목은 기록되지 않음
- 분할·병합 판정, 주가 급변일 저장, pykrx 자료는 `run_all.py`의 주기에 없어 `full`에서도 제외. 필요할 때 직접 실행
  - 분할·병합 판정 결과(`mart_price_adjust_events`)는 사건 뒤 수익률과 급변일 연결에서 제외할 날을 정할 때 사용
- 접속이 막힌 사이트를 다른 주소로 우회하지 않음

KIND 목록을 매일 남기려면 팀원 PC 한 대의 Windows 작업 스케줄러에 `missing`을 등록

- 예약 시각에 PC가 켜져 있고 Windows에 로그인돼 있어야 함 (작업 스케줄러 기본 설정). `StartWhenAvailable` 설정을 켜 두면 꺼져 있어 놓친 실행을 PC를 켠 뒤 시작함
- 시작 위치는 저장소 폴더로 지정하고, 키 파일은 전체 경로로 적음
- 두 대 이상에 등록하지 않음. 스크립트가 다른 PC의 실행 여부를 확인하지 않아 같은 수집이 겹칠 수 있음
