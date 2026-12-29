'''오늘의 리포트 1건과 산업군 리포트 4건 생성

- 같은 기준일의 LLM 리포트가 있으면 건너뜀 (휴장일 비용 방지). 기본 문장으로 저장된 리포트는 다시 생성
- 리포트마다 웹 검색으로 이슈를 1회 수집 (`report_issues.py`). `--data-only`와 `--base-date`를 쓰면 수집하지 않음
- 리포트마다 따로 저장하고, 실패하거나 기본 문장으로 저장한 리포트가 있으면 마지막에 예외로 올림
- 모델: `.env`의 `LLM_CHAT_MODEL`, 이슈 수집은 `LLM_NEWS_MODEL` (비우면 같은 모델)
- 실행: 저장소 루트에서 `.venv/Scripts/python pipeline/llm/report.py`
  - `--data-only`: LLM 없이 기본 문장으로 저장 (API 키와 비용 없음). `--force`: 이미 있어도 다시 생성. `--base-date 2026-12-02`
'''
import argparse
import os
import sys
from datetime import date, datetime
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PIPELINE / name) for name in ('collect', 'process', 'llm')]

import report_issues  # noqa: E402
import report_market  # noqa: E402
import report_sector  # noqa: E402
import sector_rules  # noqa: E402
from load_raw import ENV, connect, log  # noqa: E402
from news_brief import KST, make_client  # noqa: E402
from report_common import save, write  # noqa: E402


def run(base_date=None, force=False, data_only=False, client=None):
    model = ENV.get('LLM_CHAT_MODEL') or os.getenv('LLM_CHAT_MODEL')
    if not data_only and not model:
        raise RuntimeError('.env에 LLM_CHAT_MODEL이 없음')
    news_model = ENV.get('LLM_NEWS_MODEL') or os.getenv('LLM_NEWS_MODEL') or model
    with connect() as conn:
        data = sector_rules.load(conn, base_date)
        done = {r[0] for r in conn.execute("SELECT sector_name FROM reports WHERE base_date = %s AND status = 'generated'", (data['base_date'],))}
        targets = [s for s in (None, *report_sector.REPORT_SECTORS) if force or s not in done]
        if not targets:
            log(f'기준일 {data["base_date"]} 리포트가 이미 있음')
            return
        client = None if data_only else client or make_client()
        result = sector_rules.compute(data)
        names = {'sectors': set(result['sectors']), 'companies': set(data['sectors']['stock_name'])}
        failed = []
        for sector in targets:
            name = sector or '시장'
            try:
                draft = (report_sector if sector else report_market).build(conn, result, sector)
                if client and base_date is None:  # 지난 기준일은 그때의 기사를 찾을 수 없어 이슈 제외
                    draft['body']['issues'] = report_issues.collect(client, news_model, datetime.now(KST).date(), names, sector)
                written = None if data_only else write(client, model, draft)
                report_id = save(conn, draft, written)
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
        raise RuntimeError(f'생성하지 못했거나 기본 문장으로 저장한 리포트: {failed}')


def main():
    parser = argparse.ArgumentParser(description='오늘의 리포트와 산업군 리포트 생성')
    parser.add_argument('--base-date', type=date.fromisoformat, help='기준일 YYYY-MM-DD (기본: 시세 마지막 거래일)')
    parser.add_argument('--force', action='store_true', help='이미 있는 리포트도 다시 생성')
    parser.add_argument('--data-only', action='store_true', help='LLM 없이 기본 문장으로 저장')
    args = parser.parse_args()
    run(args.base_date, args.force, args.data_only)


if __name__ == '__main__':
    main()
