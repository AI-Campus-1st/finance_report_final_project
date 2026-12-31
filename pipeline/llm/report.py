'''오늘의 리포트 1건과 기준일 산업군 전체 리포트 생성

- 같은 기준일의 LLM 리포트가 있으면 건너뜀 (휴장일 비용 방지). 기본 문장으로 저장된 리포트는 다시 생성
- 리포트마다 웹 검색으로 이슈를 1회 수집 (`report_issues.py`). 기본 문장 모드 또는 과거 날짜에는 수집하지 않음
- 공시를 적재한 뒤 사건 추출이 끝나지 않았으면 생성하지 않고 예외로 중단. 추출하지 못한 사건을 0건으로 저장하지 않기 위함
- 리포트를 쓰기 전에 24개 산업군의 판단 전체를 `rule_findings`에 저장 (`sector_rules.save_findings`). 리포트와 같은 계산 결과 사용
- 10거래일 안으로 다가온 일정과 일정 전 움직임을 모든 리포트에 사용 (`financial_calendar.upcoming`). 실패하면 일정 없이 생성
- 직전 리포트의 판단과 비교해 새 공시로 달라진 회사를 모든 리포트에 저장 (`report_changes.py`). 실패하면 비교 없이 생성
- 리포트마다 따로 저장하고, 실패하거나 기본 문장으로 저장한 리포트가 있으면 마지막에 예외로 올림
- 모델: `.env`의 `LLM_CHAT_MODEL`, 이슈 수집은 `LLM_NEWS_MODEL` (비우면 같은 모델)
- 실행: 저장소 루트에서 `.venv/Scripts/python pipeline/llm/report.py`
  - `--data-only`: LLM 없이 기본 문장으로 저장 (API 키와 비용 없음). `--force`: 이미 있어도 다시 생성. `--base-date 2026-12-02 --report-date 2026-12-03`
'''
import argparse
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PIPELINE / name) for name in ('collect', 'process', 'llm')]

import financial_calendar  # noqa: E402
import report_changes  # noqa: E402
import report_issues  # noqa: E402
import report_market  # noqa: E402
import report_sector  # noqa: E402
import sector_rules  # noqa: E402
from load_raw import ENV, connect, log  # noqa: E402
from news_brief import KST, make_client  # noqa: E402
from report_common import save, write  # noqa: E402


def check_events(conn):
    '''마지막 공시 적재 뒤에 사건을 추출했는지 확인. 두 시각은 적재와 추출을 실행할 때마다 갱신됨'''
    loaded, extracted = conn.execute(
        'SELECT (SELECT max(collected_at) FROM raw_disclosures), (SELECT max(extracted_at) FROM events)').fetchone()
    if loaded and (extracted is None or extracted < loaded):
        raise RuntimeError('공시 적재 뒤 사건 추출이 끝나지 않음. '
                           'run_all.py --schedule daily --only extract_disclosure_body extract_events 실행 뒤 다시 생성')


def run(base_date=None, force=False, data_only=False, client=None, *, report_date=None):
    today = datetime.now(KST).date()
    if base_date is not None and report_date is None:
        raise ValueError('--base-date를 지정할 때는 저장할 --report-date도 필요')
    if report_date is not None and report_date < today and base_date is None:
        raise ValueError('과거 --report-date에는 --base-date가 필요')
    report_date = report_date or today
    if report_date > today or (base_date is not None and base_date >= report_date):
        raise ValueError('시세 기준일은 리포트 날짜보다 앞서야 하며 리포트 날짜는 오늘까지 지정 가능')
    cutoff = base_date or report_date - timedelta(days=1)
    model = ENV.get('LLM_CHAT_MODEL') or os.getenv('LLM_CHAT_MODEL')
    if not data_only and not model:
        raise RuntimeError('.env에 LLM_CHAT_MODEL이 없음')
    news_model = ENV.get('LLM_NEWS_MODEL') or os.getenv('LLM_NEWS_MODEL') or model
    with connect() as conn:
        filing_date = report_market.filing_date(conn, report_date)
        data = sector_rules.load(conn, cutoff, filing_date)
        done = {r[0] for r in conn.execute(
            '''SELECT sector_name FROM reports
               WHERE base_date = %s AND report_date <= %s AND status = %s
                 AND kind IN ('market', 'sector')''',
            (data['base_date'], report_date, 'generated'))}
        sectors = sorted(data['sectors']['sector_name'].dropna().unique())
        targets = [sector for sector in (None, *sectors) if force or sector not in done]
        if not targets:
            log(f'기준일 {data["base_date"]} 리포트가 이미 있음')
            return
        check_events(conn)
        client = None if data_only else client or make_client()
        result = sector_rules.compute(data)
        result.update(report_date=report_date, filing_date=filing_date, calendar=[], changes=None)
        names = {'sectors': set(result['sectors']), 'companies': set(data['sectors']['stock_name'])}
        failed = []
        try:
            log(f'판단 {sector_rules.save_findings(conn, result, filing_date)}건 저장')
        except Exception as error:  # noqa: BLE001 - 판단 저장의 실패가 리포트 생성을 막지 않게 함
            conn.rollback()
            failed.append('판단 저장')
            log(f'판단 저장 실패: {error}')
        try:
            result['calendar'] = financial_calendar.upcoming(conn, data, report_date)
        except Exception as error:  # noqa: BLE001 - 일정 조회의 실패가 리포트 생성을 막지 않게 함
            conn.rollback()
            failed.append('일정')
            log(f'일정 조회 실패: {error}')
        try:
            result['changes'] = report_changes.load(conn, result)
        except Exception as error:  # noqa: BLE001 - 비교의 실패가 리포트 생성을 막지 않게 함
            conn.rollback()
            failed.append('직전 비교')
            log(f'직전 리포트와 비교 실패: {error}')
        for sector in targets:
            name = sector or '시장'
            try:
                draft = (report_sector if sector else report_market).build(conn, result, sector)
                if client and report_date == today and base_date is None:
                    draft['body']['issues'] = report_issues.collect(client, news_model, report_date, names, sector)
                written = None if data_only else write(client, model, draft)
                report_id = save(conn, draft, written, report_date=report_date)
            except Exception as error:  # noqa: BLE001 - 리포트 1건의 실패가 나머지 생성을 막지 않게 함
                conn.rollback()
                failed.append(name)
                log(f'{name} 리포트 생성 실패: {error}')
                continue
            log(f'{name} 리포트 저장 (report_id {report_id}, 분석 문장 {len(draft["claims"])}개, 이슈 {len(draft["body"]["issues"])}개'
                + (')' if data_only else f', {written["status"]}, 토큰 {written["usage"]["input_tokens"]}+{written["usage"]["output_tokens"]})'))
            if written and written['status'] != 'generated':
                failed.append(name)
    if failed:
        raise RuntimeError(f'저장하지 못했거나 기본 문장으로 저장한 항목: {failed}')


def main():
    parser = argparse.ArgumentParser(description='오늘의 리포트와 산업군 리포트 생성')
    parser.add_argument('--base-date', type=date.fromisoformat, help='기준일 YYYY-MM-DD (기본: 시세 마지막 거래일)')
    parser.add_argument('--report-date', type=date.fromisoformat, help='저장할 리포트 날짜 YYYY-MM-DD')
    parser.add_argument('--force', action='store_true', help='이미 있는 리포트도 다시 생성')
    parser.add_argument('--data-only', action='store_true', help='LLM 없이 기본 문장으로 저장')
    args = parser.parse_args()
    try:
        run(args.base_date, args.force, args.data_only, report_date=args.report_date)
    except ValueError as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
