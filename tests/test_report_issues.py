'''리포트 이슈 수집과 실행 순서 테스트 (네트워크·DB 없음, 웹 검색은 가짜 클라이언트)'''
import json
import sys
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

PIPELINE = Path(__file__).resolve().parents[1] / 'pipeline'
sys.path[:0] = [str(PIPELINE / name) for name in ('collect', 'process', 'llm')]
import report  # noqa: E402
import report_issues  # noqa: E402

SECTOR, URL = '자본재', 'https://news.example.com/a?id=1'
NAMES = {'sectors': {SECTOR, '은행'}, 'companies': {'가나중공업'}}


def issue(text='가나중공업이 새 공장을 열었어요', url=URL, **change):
    return {'text': text, 'sectors': [], 'companies': ['가나중공업', '없는회사'], 'sources': [{'title': '기사', 'url': url, 'publisher': '일보'}], **change}


class Client:
    '''answers를 차례로 돌려줌. 검색이 찾은 주소는 URL 1개'''
    def __init__(self, *answers):
        self.answers, self.calls, self.responses = list(answers), 0, self

    def create(self, **request):
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        call = SimpleNamespace(action=SimpleNamespace(sources=[SimpleNamespace(url=f'{URL}&utm_source=openai')]))
        return SimpleNamespace(output=[call], output_text=json.dumps({'issues': answer}), usage=SimpleNamespace(input_tokens=1, output_tokens=1))


def collect(*answers, sector=None):
    client = Client(*answers)
    return report_issues.collect(client, 'm', date(2026, 12, 30), NAMES, sector), client.calls


def test_issue_keeps_known_names_and_searched_source():
    found, calls = collect([issue(url=f'{URL}&utm_source=openai')])
    assert calls == 1
    assert found == [{'text': '가나중공업이 새 공장을 열었어요', 'sectors': [], 'companies': ['가나중공업'],
                      'sources': [{'title': '기사', 'url': URL, 'publisher': '일보'}]}]
    assert collect([issue()], sector=SECTOR)[0][0]['sectors'] == [SECTOR]


@pytest.mark.parametrize('bad', [
    issue(url='https://made-up.example.com/1'), issue(url='javascript:alert(1)'), issue(sources=[]), issue('가' * 101),
    issue('금리 인하로 인해 주가가 올랐어요'), issue('이 종목을 추천해요'),
    issue('법안 발효가 가까워진 가운데 가나중공업 주가가 2.72% 내렸어요'),
    issue('현재 기준일은 2026년 12월 30일이라 새 공장 소식만 있어요'), issue('12월 31일 보도는 아직 확인할 수 없고, 새 공장이 문을 열었어요'),
    issue('가나중공업 관련 기사를 찾지 못했어요')])
def test_bad_issue_is_dropped(bad):
    assert len(collect([bad, issue()])[0]) == 1


@pytest.mark.parametrize('text', ['가나중공업이 배당 기준일을 3월 31일로 바꿨어요', '공장 화재의 원인은 아직 확인되지 않았어요',
                                  '보도에 따르면 가나중공업이 새 공장을 열었어요'])
def test_news_with_similar_words_is_kept(text):
    assert collect([issue(text)])[0][0]['text'] == text


def test_limit_and_no_issue():
    assert len(collect([issue(f'이슈 {n}이에요') for n in range(5)])[0]) == 3
    assert collect([]) == ([], 1)


def test_retry_then_empty():
    assert len(collect(RuntimeError('timeout'), [issue()])[0]) == 1
    assert collect(RuntimeError('timeout'), [issue(sources=[])]) == ([], 2)


def test_one_failed_report_does_not_stop_others(monkeypatch):
    saved, rolled_back = [], []
    conn = SimpleNamespace(execute=lambda *args: [], rollback=lambda: rolled_back.append(1))
    monkeypatch.setattr(report, 'connect', lambda: nullcontext(conn))
    monkeypatch.setattr(report, 'check_events', lambda conn: None)
    source = pd.DataFrame({'sector_name': ['자본재', '은행'], 'stock_name': ['가나중공업', '가나은행']})
    monkeypatch.setattr(report.sector_rules, 'load', lambda *args: {'base_date': date(2026, 12, 28), 'sectors': source})
    monkeypatch.setattr(report.sector_rules, 'save_findings', lambda *_: 0)
    monkeypatch.setattr(report.sector_rules, 'compute', lambda data: {'sectors': {}})
    monkeypatch.setattr(report.financial_calendar, 'upcoming', lambda *args: [])
    monkeypatch.setattr(report.report_changes, 'load', lambda *args: None)
    monkeypatch.setattr(report.report_market, 'filing_date', lambda *args: None)
    monkeypatch.setattr(report.report_market, 'build', lambda *args: 1 / 0)
    monkeypatch.setattr(report.report_sector, 'build', lambda conn, result, sector: {'claims': [], 'body': {'issues': []}, 'sector': sector})
    monkeypatch.setattr(report, 'save', lambda conn, draft, written, **kwargs: saved.append(draft['sector']))
    with pytest.raises(RuntimeError, match='시장'):
        report.run(data_only=True)
    assert saved == ['은행', '자본재'] and rolled_back == [1]
