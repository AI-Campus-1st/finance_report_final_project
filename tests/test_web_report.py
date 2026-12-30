'''비교 평가용 웹 검색 리포트 테스트 (네트워크·DB 없음, 웹 검색은 가짜 클라이언트)'''
import json
import re
import sys
from contextlib import nullcontext
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline' / 'eval'))
import web_report as w  # noqa: E402

TODAY = datetime.now(w.KST).date()
EVIDENCE = [
    {'type': 'disclosure', 'title': '사업보고서', 'rcept_no': '20260318001574', 'stock_code': '1', 'stock_name': '가나건설'},
    {'type': 'price', 'date': '2026-12-28', 'previous_date': '2026-12-24', 'stock_code': '1', 'stock_name': '가나건설'},
    {'type': 'analyst_opinion', 'broker': '다라증권', 'post_id': '1', 'stock_code': '1', 'stock_name': '가나건설', 'published_at': '2026-12-23'},
    {'type': 'analyst_opinion', 'broker': '마바증권', 'post_id': '2', 'sector_name': '자본재', 'published_at': '2026-12-24'},  # 업계 의견
]


class Conn:
    def __init__(self, status='generated', without=()):
        self.rows = [(n, sector, date(2026, 12, 28), status, 'model-a', '비밀 우리 제목', ['우리 요약'],
                      [{'text': '우리 분석', 'evidence': EVIDENCE}, {'text': '우리 분석 2', 'evidence': []}])
                     for n, (pair, sector) in enumerate(w.PAIRS.items(), 1) if pair not in without]

    def execute(self, sql, params):
        assert sql.lstrip().startswith('SELECT')
        return self.rows


class Client:
    def __init__(self, change=None):
        self.requests, self.responses, self.change = [], self, change or {}

    def create(self, **request):
        self.requests.append(request)
        item = {'text': '웹 문장 <b> ([a.kr](https://a.kr/1))', 'sources': [
            {'title': '기사', 'publisher': '일보', 'published_at': '2026-12-28', 'url': 'https://a.kr/1?utm_source=openai'},
            {'title': '없는 기사', 'publisher': '일보', 'published_at': '2026-12-28', 'url': 'https://fake.kr/2'}]}
        answer = {'headline': '웹 제목. 매수 추천', 'summary': [item], 'claims': [item]}
        call = SimpleNamespace(action=SimpleNamespace(sources=[SimpleNamespace(url='https://a.kr/1')]))
        return SimpleNamespace(**{'status': 'completed', 'output': [call], 'output_text': json.dumps(answer, ensure_ascii=False),
                                  'usage': SimpleNamespace(input_tokens=1, output_tokens=2), **self.change})


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setattr(w, 'OUT', tmp_path)
    conn = Conn()
    monkeypatch.setattr(w.load_raw, 'connect', lambda: nullcontext(conn))
    return lambda *args, client=None: w.main(list(args), client)


def test_check_never_calls_llm(run, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(w, 'make_client', lambda: pytest.fail('LLM 호출'))
    assert run() == 0
    assert '분석 2문장' in capsys.readouterr().out and not list(tmp_path.iterdir())


def test_run_saves_raw_answer_once(run, tmp_path):
    client = Client()
    assert run('run', client=client) == 0
    assert len(client.requests) == 5 and {r['model'] for r in client.requests} == {'model-a'}
    assert all('우리' not in r['input'] and '- 분석 2문장' in r['input'] for r in client.requests)  # 우리 내용은 보내지 않음
    assert client.requests[0]['tools'][0]['user_location']['country'] == 'KR'
    saved = json.loads((tmp_path / str(TODAY) / 'S4.json').read_text(encoding='utf-8'))
    assert saved['web']['headline'] == '웹 제목. 매수 추천'  # 금지 표현도 평가할 수 있게 그대로 저장
    assert [s['searched'] for s in saved['web']['claims'][0]['sources']] == [True, False]
    assert run('run', client=client) == 0 and len(client.requests) == 5  # 다시 실행해도 새로 만들지 않음


@pytest.mark.parametrize('change', [{'status': 'incomplete'}, {'output_text': '형식 아님'}, {'output_text': '{"headline": "제목", "summary": []}'}])
def test_failure_is_recorded_and_can_retry(run, tmp_path, change):
    out = tmp_path / str(TODAY)
    assert run('run', client=Client(change)) == 1
    assert not list(out.glob('*.json')) and len((out / 'attempts.jsonl').read_text(encoding='utf-8').splitlines()) == 5
    assert run('run', client=Client()) == 0 and len(list(out.glob('*.json'))) == 5


def test_past_date_and_unusable_reports(run, monkeypatch, capsys):
    with pytest.raises(SystemExit):
        run('run', '--date', '2026-12-01', client=Client())
    conn = Conn(status='data_only', without=('S2',))
    monkeypatch.setattr(w.load_raw, 'connect', lambda: nullcontext(conn))
    client = Client()
    assert run('run', client=client) == 1 and not client.requests
    out = capsys.readouterr().out
    assert 'data_only' in out and 'S2 배터리 및 전기 장비: 이 날짜의 우리 리포트 없음' in out


def test_sheets_hide_names(run, tmp_path):
    run('run', client=Client())
    assert run('sheets') == 0
    pages = {p.stem: p.read_text(encoding='utf-8') for p in (tmp_path / str(TODAY) / 'sheets').iterdir()}
    assert set(pages) == set(w.ORDER)
    for page in pages.values():
        assert not re.search(r'ours|web|웹 검색|model-a|https?://|searched', page)
        assert '웹 문장 &lt;b&gt;<' in page  # 링크 표시를 지우고 태그로 해석되지 않게 함
        assert '가나건설 사업보고서, 금융감독원 전자공시, 2026-03-18' in page
        assert '자본재 애널리스트 의견, 마바증권, 2026-12-24' in page
    assert pages['P1'].index('비밀 우리 제목') < pages['P1'].index('웹 제목') and pages['P2'].index('웹 제목') < pages['P2'].index('비밀 우리 제목')


def test_order_matches_document():
    names = {'우리': 'ours', '웹 검색': 'web'}
    text = (ROOT / 'docs' / 'eval' / 'web_comparison.md').read_text(encoding='utf-8')
    rows = re.findall(r'^\| (P\d) \| (\S.*?) \| (\S.*?) \| (S\d) \| (\S.*?) \| (\S.*?) \|$', text, re.M)
    assert {p: (names[a], s, names[c]) for p, a, _, s, c, _ in rows} == w.ORDER
    assert all(a != b and c != d for _, a, b, _, c, d in rows)
