'''정정된 정기보고서의 감사의견·재무제표를 다시 받아 DB의 이전 값을 교체

- `dart_full_collect.py`는 한 번 받은 보고서를 다시 요청하지 않으므로, 재감사 등으로 바뀐 값은 이 파일이 반영
- 대상: 최근 LOOKBACK_DAYS일에 나온 [기재정정] 사업보고서 또는 분기·반기보고서 중 접수번호가 DB의 감사의견이나 재무제표보다 뒤인 것
  - [첨부정정]은 제외. DART API가 정정 전 접수번호와 값을 그대로 줌
  - 분기·반기보고서는 재무제표만 비교. 1분기인지 3분기인지는 이름에 없고 결산월에 따라 다르므로, 같은 기간의 정정 전 보고서를 DB에서 찾아 종류를 정함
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
    SELECT d.corp_code, coalesce(c.stock_code, ''), d.bsns_year, %(code)s AS reprt_code
    FROM (SELECT corp_code, substring(report_nm FROM '\((\d{4})\.')::int AS bsns_year, max(rcept_no) AS rcept_no
          FROM raw_disclosures
          WHERE report_nm ~ '^\[기재정정\]\s*사업보고서 \(\d{4}\.' AND rcept_dt >= %(since)s
          GROUP BY 1, 2) d
    JOIN raw_corp_codes c USING (corp_code)
    WHERE d.rcept_no > (SELECT max(a.rcept_no) FROM raw_audit_opinions a
                        WHERE a.corp_code = d.corp_code AND a.bsns_year = d.bsns_year AND a.reprt_code = %(code)s)
       OR d.rcept_no > (SELECT max(f.rcept_no) FROM raw_financials f
                        WHERE f.corp_code = d.corp_code AND f.bsns_year = d.bsns_year AND f.reprt_code = %(code)s)
    UNION
    SELECT f.corp_code, coalesce(c.stock_code, ''), f.bsns_year, f.reprt_code
    FROM (SELECT corp_code, substring(report_nm FROM '\(\d{4}\.\d{2}\)') AS period, max(rcept_no) AS rcept_no
          FROM raw_disclosures
          WHERE report_nm ~ '^\[기재정정\]\s*(분기|반기)보고서 \(\d{4}\.' AND rcept_dt >= %(since)s
          GROUP BY 1, 2) d
    JOIN raw_corp_codes c USING (corp_code)
    JOIN (SELECT corp_code, bsns_year, reprt_code, max(rcept_no) AS rcept_no FROM raw_financials
          WHERE reprt_code = ANY(%(quarters)s) GROUP BY 1, 2, 3) f USING (corp_code)
    JOIN raw_disclosures o ON o.rcept_no = f.rcept_no AND strpos(o.report_nm, d.period) > 0
    WHERE d.rcept_no > f.rcept_no
    ORDER BY 1, 3, 4
'''


def find(conn, since):
    '''다시 받을 (고유번호, 종목코드, 사업연도, 보고서 종류)'''
    return conn.execute(CORRECTED, {'since': since, 'code': dart.REPRT_CODE, 'quarters': list(dart.QUARTER_REPORTS)}).fetchall()


def run():
    since = datetime.now(dart.KST).date() - timedelta(days=LOOKBACK_DAYS)
    with load_raw.connect() as conn:
        targets = find(conn, since)
        if not targets:
            load_raw.log('다시 받을 정정 정기보고서 없음')
            return
        if not dart.API_KEY:
            raise SystemExit('.env에 DART_API_KEY(또는 DART_API_KEY_1)가 없음')
        dart.OUT_DIR.mkdir(parents=True, exist_ok=True)
        caller, fetched = dart.Caller(), set()
        for corp_code, stock_code, year, reprt_code in targets:
            try:
                dart.collect_one(caller, corp_code, stock_code, year, reprt_code, set(), set())
            except dart.DailyLimitReached:
                load_raw.log(f'일일 한도 도달로 종료: {len(fetched)}/{len(targets)}. 다음 실행 때 이어서 수집')
                break
            fetched.add((corp_code, year, reprt_code))
        if fetched:
            load_raw.load_financials(conn, only=fetched)
        if annual := {report for report in fetched if report[2] == dart.REPRT_CODE}:  # 감사의견은 사업보고서에만 있음
            load_raw.load_audit(conn, only=annual)
        left = find(conn, since)
        load_raw.log(f'정정 정기보고서 {len(targets)}건 중 {len(targets) - len(left)}건 반영, 남은 {len(left)}건은 다음 실행 때 다시 요청')


if __name__ == '__main__':
    run()
