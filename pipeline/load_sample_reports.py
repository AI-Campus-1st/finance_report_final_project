'''예시 리포트 2건(시장, 산업군)을 로컬 DB에 넣음. 생성 기능 없이 API와 화면을 개발할 때 사용

- 자료: `tests/fixtures/report_*.json` (회사 이름과 값은 가상). 같은 날짜의 리포트가 이미 있으면 넣지 않음
- 로컬 DB가 아니면 실행하지 않음
- 실행: 저장소 루트에서 `.venv/Scripts/python pipeline/load_sample_reports.py`
'''
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline' / 'collect'))

from psycopg.types.json import Jsonb  # noqa: E402

from load_raw import ENV, connect  # noqa: E402

COLUMNS = ('report_date', 'base_date', 'kind', 'sector_name', 'headline', 'status', 'rule_version', 'prompt_version', 'llm_model')


def insert(conn, report):
    '''리포트 1건 저장 → report_id. 같은 날짜의 리포트가 있으면 None'''
    row = conn.execute(
        f'''INSERT INTO reports ({", ".join(COLUMNS)}, summary, body, usage) VALUES ({", ".join(["%s"] * 12)})
            ON CONFLICT ON CONSTRAINT uq_reports_day DO NOTHING RETURNING report_id''',
        (*(report[c] for c in COLUMNS), Jsonb(report['summary']), Jsonb(report['body']), Jsonb(report['usage']))).fetchone()
    if row is None:
        return None
    for c in report['claims']:
        conn.execute('INSERT INTO report_claims (report_id, seq, text, tone, rule, values, evidence) VALUES (%s, %s, %s, %s, %s, %s, %s)',
                     (row[0], c['seq'], c['text'], c['tone'], c['rule'], Jsonb(c['values']), Jsonb(c['evidence'])))
    return row[0]


def main():
    if ENV.get('POSTGRES_HOST', 'localhost') not in ('localhost', '127.0.0.1'):
        raise SystemExit('로컬 DB에서만 실행 가능. .env의 POSTGRES_HOST 확인 필요')
    with connect() as conn:
        for path in sorted((ROOT / 'tests' / 'fixtures').glob('report_*.json')):
            report_id = insert(conn, json.loads(path.read_text(encoding='utf-8')))
            print(f'{path.name}: ' + ('같은 날짜의 리포트가 있어 건너뜀' if report_id is None else f'report_id {report_id}'))


if __name__ == '__main__':
    main()
