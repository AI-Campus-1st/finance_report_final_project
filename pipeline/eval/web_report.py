'''비교 평가용 웹 검색 리포트 생성 (docs/eval/web_comparison.md)

- 우리 리포트 5건(시장, 산업군 4개)을 DB에서 읽고, 같은 날짜와 대상으로 웹 검색 LLM이 쓴 리포트를 파일로 저장. DB에는 쓰지 않음
- 명령
  - `check` (기본): 우리 리포트의 상태와 LLM에 보낼 글 표시. LLM을 호출하지 않음
  - `run`: 웹 검색 리포트 생성. LLM 비용 발생. 이미 만든 쌍은 건너뛰므로 결과가 마음에 들지 않아도 다시 만들지 않음
  - `sheets`: 저장한 파일로 참여자별 비교 용지(P1 ~ P5) 생성. LLM을 호출하지 않음
- 공정한 비교를 위한 규칙
  - 우리 리포트를 쓴 모델과 같은 모델, 같은 날, 같은 분석 문장 수. 우리 리포트의 내용은 LLM에 보내지 않음
  - 받은 응답은 검사하거나 고치지 않고 그대로 저장. 검색 결과에 없는 출처는 `searched: false`로 표시만 함
  - 호출 오류나 형식 오류일 때만 다시 실행할 수 있고, 실패도 `attempts.jsonl`에 기록
- 저장 위치: `data/eval/<리포트 날짜>/` (커밋되지 않음). 참여자에게는 `sheets/`의 파일만 전달
- 실행: 저장소 루트에서 `.venv/Scripts/python pipeline/eval/web_report.py --server ubuntu@<IP> --key <키.pem> check`
  - `--server`가 없으면 `.env`의 DB 사용. OpenAI 키는 이 컴퓨터의 `.env` 사용
'''
import argparse
import html
import json
import sys
from contextlib import nullcontext
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'pipeline'), *(str(ROOT / 'pipeline' / name) for name in ('collect', 'process', 'llm'))]

import load_raw  # noqa: E402
from fill_server import Server  # noqa: E402
from news_brief import KST, make_client, parse_json, strip_citations  # noqa: E402
from report_issues import clean_url, searched_urls  # noqa: E402

PROMPT_VERSION = 'web-report-v1'
OUT = ROOT / 'data' / 'eval'
SUMMARY_COUNT, MAX_TOKENS = 3, 16000
PAIRS = {'M': None, 'S1': '반도체 및 디스플레이', 'S2': '배터리 및 전기 장비', 'S3': '제약 및 바이오', 'S4': '자본재'}
# 참여자별 (시장 가, 산업군 쌍, 산업군 가). docs/eval/web_comparison.md 3장의 이름 배정표와 같아야 함
ORDER = {'P1': ('ours', 'S1', 'web'), 'P2': ('web', 'S2', 'ours'), 'P3': ('ours', 'S3', 'web'),
         'P4': ('web', 'S4', 'ours'), 'P5': ('ours', 'S1', 'web')}
# 위치를 정하지 않으면 미국 기준으로 검색
WEB_SEARCH = {'type': 'web_search', 'user_location': {'type': 'approximate', 'country': 'KR', 'timezone': 'Asia/Seoul'}}

PROMPT = '''{day} 아침에 읽을 한국 주식시장 리포트를 써 주세요. 대상은 {target}입니다.
웹을 검색해 {day}까지 나온 자료를 사용하세요.

형식
- 제목 1개. 60자 이하
- 요약 {summary}문장
- 분석 {claims}문장
- 요약과 분석의 문장마다 출처의 제목, 발행처, 날짜, 주소

규칙
- 일반 투자자가 이해할 수 있는 해요체로 쓰세요.
- 숫자에는 기준 날짜나 기간을 적으세요.
- 출처에서 확인하지 못한 내용은 쓰지 마세요.
- 매수·매도 권유, 목표주가, 주가 예측은 쓰지 마세요.
- 문장 안에는 링크나 출처 표시를 넣지 마세요. 출처는 sources에만 쓰세요.

다른 말 없이 JSON 객체 하나로 답하세요.
{{"headline": "...", "summary": [{{"text": "...", "sources": [{{"title": "...", "publisher": "...", "published_at": "YYYY-MM-DD", "url": "https://..."}}]}}], "claims": [{{"text": "...", "sources": [{{"title": "...", "publisher": "...", "published_at": "YYYY-MM-DD", "url": "https://..."}}]}}]}}'''

OURS_SQL = '''
SELECT r.report_id, r.sector_name, r.base_date, r.status, r.llm_model, r.headline, r.summary,
       (SELECT coalesce(jsonb_agg(jsonb_build_object('text', c.text, 'evidence', c.evidence) ORDER BY c.seq), '[]')
        FROM report_claims c WHERE c.report_id = r.report_id)
FROM reports r
WHERE r.report_date = %s AND r.kind IN ('market', 'sector')'''


def evidence_source(item):
    '''우리 리포트의 근거를 웹 검색 리포트의 출처와 같은 형식으로 변경'''
    if item['type'] == 'disclosure':
        receipt = item['rcept_no']
        return {'title': f'{item["stock_name"]} {item["title"]}', 'publisher': '금융감독원 전자공시',
                'published_at': f'{receipt[:4]}-{receipt[4:6]}-{receipt[6:8]}',
                'url': f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}'}
    if item['type'] == 'price':
        return {'title': f'{item["stock_name"]} 일별 시세', 'publisher': '금융위원회', 'published_at': item['date'], 'url': None}
    if item['type'] == 'analyst_opinion':
        target = item.get('stock_name') or item['sector_name']  # 업계 의견에는 회사가 없음
        return {'title': f'{target} 애널리스트 의견', 'publisher': item['broker'],
                'published_at': item['published_at'], 'url': None}
    raise ValueError(f'모르는 근거 종류: {item["type"]}')


def load_ours(conn, day):
    '''{쌍 번호: 우리 리포트}'''
    conn.read_only = True
    rows = {row[1]: row for row in conn.execute(OURS_SQL, (day,))}
    ours = {}
    for pair, sector in PAIRS.items():
        if sector not in rows:
            continue
        report_id, _, base_date, status, model, headline, summary, claims = rows[sector]
        ours[pair] = {'report_id': report_id, 'base_date': str(base_date), 'status': status, 'model': model, 'headline': headline,
                      'summary': [{'text': text, 'sources': []} for text in summary],
                      'claims': [{'text': c['text'], 'sources': [evidence_source(e) for e in c['evidence']]} for c in claims]}
    return ours


def problems(ours):
    '''비교할 수 없는 쌍 {쌍 번호: 이유}'''
    found = {}
    for pair in PAIRS:
        report = ours.get(pair)
        if report is None:
            found[pair] = '이 날짜의 우리 리포트 없음'
        elif report['status'] != 'generated':
            found[pair] = f'우리 리포트가 LLM 문장이 아님 ({report["status"]})'
        elif not report['claims']:
            found[pair] = '우리 리포트에 분석 문장 없음'
    return found


def prompt(day, pair, claims):
    sector = PAIRS[pair]
    return PROMPT.format(day=day, target=f'"{sector}" 산업군' if sector else '한국 주식시장 전체', summary=SUMMARY_COUNT, claims=claims)


def read_answer(response):
    '''응답을 형식만 확인해 정리. 내용은 고치지 않음. 형식이 다르면 ValueError'''
    if getattr(response, 'status', 'completed') != 'completed':
        raise ValueError(f'응답이 끝나지 않음 ({response.status})')
    answer = parse_json(response.output_text or '')
    if not isinstance(answer.get('headline'), str):
        raise ValueError('제목 없음')
    found, report = searched_urls(response), {'headline': answer['headline']}
    for key in ('summary', 'claims'):
        items = answer.get(key)
        if not isinstance(items, list) or not items or not all(isinstance(i, dict) and isinstance(i.get('text'), str) for i in items):
            raise ValueError(f'{key} 형식 오류')
        report[key] = [{'text': i['text'], 'sources': [
            {**{k: s.get(k) for k in ('title', 'publisher', 'published_at', 'url')}, 'searched': clean_url(s.get('url')) in found}
            for s in i.get('sources') or [] if isinstance(s, dict)]} for i in items]
    return report


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)


def generate(client, day, ours, out):
    '''쌍마다 1회 생성해 저장. 실패한 쌍 번호 목록'''
    failed = []
    for pair, report in ours.items():
        path = out / f'{pair}.json'
        if path.exists():
            load_raw.log(f'{pair} 이미 만들어 건너뜀')
            continue
        attempt = {'pair': pair, 'started_at': datetime.now(KST).isoformat(timespec='seconds')}
        request = prompt(day, pair, len(report['claims']))
        try:
            response = client.responses.create(model=report['model'], input=request, tools=[WEB_SEARCH],
                                               include=['web_search_call.action.sources'], max_output_tokens=MAX_TOKENS)
            attempt.update(output=response.output_text, tokens=[response.usage.input_tokens, response.usage.output_tokens])
            web = read_answer(response)
            write_json(path, {'pair': pair, 'sector_name': PAIRS[pair], 'report_date': str(day), 'model': report['model'],
                              'prompt_version': PROMPT_VERSION, 'prompt': request, 'generated_at': attempt['started_at'],
                              'tokens': attempt['tokens'], 'ours': report, 'web': web})
            attempt['result'] = 'saved'
            load_raw.log(f'{pair} 저장. 요약 {len(web["summary"])}, 분석 {len(web["claims"])}문장 (요청 {len(report["claims"])}), 토큰 {attempt["tokens"]}')
        except Exception as error:  # noqa: BLE001 - 한 쌍의 실패가 나머지 생성을 막지 않게 함
            failed.append(pair)
            attempt['result'] = f'{type(error).__name__}: {error}'
            load_raw.log(f'{pair} 실패: {error}')
        out.mkdir(parents=True, exist_ok=True)
        with (out / 'attempts.jsonl').open('a', encoding='utf-8') as f:
            f.write(json.dumps(attempt, ensure_ascii=False) + '\n')
    return failed


def article(label, report):
    '''이름을 가린 리포트 1건. 요약의 출처는 우리 리포트에 없으므로 양쪽 모두 분석의 출처만 표시'''
    def text(value):
        return html.escape(strip_citations(value))

    def source(s):
        return html.escape(', '.join(str(s[k]) for k in ('title', 'publisher', 'published_at') if s.get(k)))

    claims = ''.join(f'<li>{text(c["text"])}<ul>{"".join(f"<li>{source(s)}</li>" for s in c["sources"]) or "<li>출처 없음</li>"}</ul></li>'
                     for c in report['claims'])
    return (f'<article><h2>리포트 {label}</h2><h3>{text(report["headline"])}</h3><h4>요약</h4>'
            f'<ul>{"".join(f"<li>{text(s["text"])}</li>" for s in report["summary"])}</ul><h4>분석과 출처</h4><ol>{claims}</ol></article>')


def sheet(person, day, saved):
    market_first, pair, sector_first = ORDER[person]
    parts = []
    for title, item, first in (('시장 리포트', saved['M'], market_first), (f'{PAIRS[pair]} 리포트', saved[pair], sector_first)):
        second = 'web' if first == 'ours' else 'ours'
        parts.append(f'<section><h1>{html.escape(title)} · {day}</h1>{article("가", item[first])}{article("나", item[second])}</section>')
    return ('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>리포트 비교 {person}</title><style>body{{font:16px/1.7 sans-serif;max-width:680px;margin:0 auto;padding:16px}}'
            'h1{font-size:20px}h2{font-size:18px}h3{font-size:17px}h4{font-size:16px}li ul{font-size:14px;color:#555}'
            'article{border-top:2px solid #333;padding-bottom:32px;break-after:page}</style>'
            f'<p>{person}</p>{"".join(parts)}<p>투자 권유가 아니에요.</p></html>')


def write_sheets(day, out):
    '''만들어진 쌍으로 참여자별 비교 용지 저장. 필요한 쌍이 없는 참여자는 건너뜀'''
    saved = {pair: json.loads((out / f'{pair}.json').read_text(encoding='utf-8')) for pair in PAIRS if (out / f'{pair}.json').exists()}
    missing = []
    for person, (_, pair, _) in ORDER.items():
        if 'M' not in saved or pair not in saved:
            missing.append(person)
            continue
        path = out / 'sheets' / f'{person}.html'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(sheet(person, day, saved), encoding='utf-8')
        load_raw.log(f'{person} 비교 용지 저장: {path}')
    return missing


def main(argv=None, client=None):
    parser = argparse.ArgumentParser(description='비교 평가용 웹 검색 리포트 생성')
    parser.add_argument('command', nargs='?', default='check', choices=['check', 'run', 'sheets'])
    parser.add_argument('--date', type=date.fromisoformat, help='리포트 날짜 YYYY-MM-DD (기본: 오늘)')
    parser.add_argument('--server', help='우리 리포트를 읽을 서버. 예: ubuntu@1.2.3.4')
    parser.add_argument('--key', type=Path, help='접속 키 파일')
    args = parser.parse_args(argv)
    if bool(args.server) != bool(args.key):
        parser.error('--server와 --key는 함께 지정')
    today = datetime.now(KST).date()
    day = args.date or today
    out = OUT / str(day)

    if args.command == 'sheets':
        missing = write_sheets(day, out)
        if missing:
            print(f'웹 검색 리포트가 없어 만들지 못한 참여자: {", ".join(missing)}')
        return 1 if missing else 0
    if args.command == 'run' and day != today:
        parser.error('웹 검색은 나중에 나온 기사도 찾으므로 오늘 리포트만 생성 가능')

    with Server(args.server, args.key).database() if args.server else nullcontext():
        with load_raw.connect() as conn:
            ours = load_ours(conn, day)
    skipped = problems(ours)
    for pair, sector in PAIRS.items():
        report = ours.get(pair)
        print(f'{pair} {sector or "시장"}: ' + (skipped.get(pair) or f'리포트 {report["report_id"]}, 시세 {report["base_date"]}, '
              f'{report["model"]}, 분석 {len(report["claims"])}문장') + (' (생성됨)' if (out / f'{pair}.json').exists() else ''))
    ours = {pair: ours[pair] for pair in PAIRS if pair not in skipped}
    if args.command == 'check':
        if ours:
            pair = next(iter(ours))
            print(f'\nLLM에 보낼 글 ({pair})\n{prompt(day, pair, len(ours[pair]["claims"]))}')
        return 1 if skipped else 0
    if not ours:
        return 1
    failed = generate(client or make_client(), day, ours, out)
    return 1 if failed or skipped else 0


if __name__ == '__main__':
    sys.exit(main())
