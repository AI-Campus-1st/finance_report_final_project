'''정정된 사업보고서의 감사의견·재무제표를 다시 받아 DB의 이전 값을 교체

- `dart_full_collect.py`는 한 번 받은 보고서를 다시 요청하지 않으므로, 재감사 등으로 바뀐 값은 이 파일이 반영
- 대상: 최근 LOOKBACK_DAYS일에 나온 [기재정정] 사업보고서 중 접수번호가 DB의 감사의견이나 재무제표보다 뒤인 것
  - [첨부정정]은 제외. DART API가 정정 전 접수번호와 값을 그대로 줌
  - 분기·반기보고서는 제외. 분석 규칙이 사용하지 않음
  - DB에 없는 보고서는 제외. `dart_full_collect.py`의 수집 대상
- 받은 응답은 `dart_full_collect.py`와 같은 JSONL 파일 끝에 추가하고, 다시 받은 보고서만 적재 (보고서 단위로 교체)
- DART에 아직 정정 전 값이 있거나 적재에 실패하면 접수번호가 그대로라 다음 실행 때 다시 요청
- 실행: 공시 목록 적재 뒤. 저장소 루트에서 `.venv/Scripts/python pipeline/collect/dart_corrected.py`
'''
from datetime import datetime, timedelta

import dart_full_collect as dart
import load_raw

LOOKBACK_DAYS = 60

# 보고서 이름의 연도는 결산월과 관계없이 DART의 사업연도와 같음: '사업보고서 (2025.06)' → 2025
CORRECTED = r'''
    SELECT d.corp_code, coalesce(c.stock_code, ''), d.bsns_year
    FROM (SELECT corp_code, substring(report_nm FROM '\((\d{4})\.')::int AS bsns_year, max(rcept_no) AS rcept_no
          FROM raw_disclosures
          WHERE report_nm ~ '^\[기재정정\]\s*사업보고서 \(\d{4}\.' AND rcept_dt >= %(since)s
          GROUP BY 1, 2) d
    JOIN raw_corp_codes c USING (corp_code)
    WHERE d.rcept_no > (SELECT max(a.rcept_no) FROM raw_audit_opinions a
                        WHERE a.corp_code = d.corp_code AND a.bsns_year = d.bsns_year AND a.reprt_code = %(code)s)
       OR d.rcept_no > (SELECT max(f.rcept_no) FROM raw_financials f
                        WHERE f.corp_code = d.corp_code AND f.bsns_year = d.bsns_year AND f.reprt_code = %(code)s)
    ORDER BY 1, 3
'''


def find(conn, since):
    '''다시 받을 (고유번호, 종목코드, 사업연도)'''
    return conn.execute(CORRECTED, {'since': since, 'code': dart.REPRT_CODE}).fetchall()


def run():
    since = datetime.now(dart.KST).date() - timedelta(days=LOOKBACK_DAYS)
    with load_raw.connect() as conn:
        targets = find(conn, since)
        if not targets:
            load_raw.log('다시 받을 정정 사업보고서 없음')
            return
        if not dart.API_KEY:
            raise SystemExit('.env에 DART_API_KEY(또는 DART_API_KEY_1)가 없음')
        dart.OUT_DIR.mkdir(parents=True, exist_ok=True)
        caller, fetched = dart.Caller(), set()
        for corp_code, stock_code, year in targets:
            try:
                dart.collect_one(caller, corp_code, stock_code, year, dart.REPRT_CODE, set(), set())
            except dart.DailyLimitReached:
                load_raw.log(f'일일 한도 도달로 종료: {len(fetched)}/{len(targets)}. 다음 실행 때 이어서 수집')
                break
            fetched.add((corp_code, year, dart.REPRT_CODE))
        if fetched:
            load_raw.load_financials(conn, only=fetched)
            load_raw.load_audit(conn, only=fetched)
        left = find(conn, since)
        load_raw.log(f'정정 사업보고서 {len(targets)}건 중 {len(targets) - len(left)}건 반영, 남은 {len(left)}건은 다음 실행 때 다시 요청')


if __name__ == '__main__':
    run()
