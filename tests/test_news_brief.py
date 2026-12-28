'''오늘의 뉴스 카드 생성 테스트 (네트워크·DB 없음, LLM은 가짜 클라이언트)'''
import importlib.util
import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline' / 'collect'))
spec = importlib.util.spec_from_file_location('news_brief', ROOT / 'pipeline' / 'llm' / 'news_brief.py')
news = importlib.util.module_from_spec(spec)
spec.loader.exec_module(news)

CARD = {'headline': '코스피가 반도체 강세로 2% 올랐어요',
        'summary': ['외국인이 반도체 대형주를 순매수했어요.', '기준금리 동결 소식도 있었어요.'],
        'body': '전 거래일 코스피는 반도체 대형주 강세로 2% 올랐어요. 한국은행은 기준금리를 동결했어요.',
        'sources': [{'title': '증시 마감', 'url': 'https://news.example.com/1', 'publisher': '예시일보',
                     'published_at': '2026-12-21'}]}


def checked_card():
    return news.check_card(json.loads(json.dumps(CARD)))


def test_check_card_joins_summary_lines():
    card = checked_card()
    assert card['summary'].splitlines() == CARD['summary']
    assert card['sources'][0]['url'] == 'https://news.example.com/1'


@pytest.mark.parametrize('change', [
    {'headline': '가' * 61},  # 60자 초과
    {'headline': '첫 줄\n둘째 줄'},  # 2줄
    {'summary': ['1', '2', '3', '4']},  # 요약 4줄
    {'summary': []},  # 요약 없음
    {'body': ' '},  # 심화 내용 없음
    {'sources': [{'title': '링크 없음', 'url': 'news.example.com'}]},  # http(s) 아님
    {'body': '반도체주를 지금 담으세요.'},  # 권유
    {'body': '코스피는 내일도 상승할 것으로 보여요.'},  # 미래 단정
])
def test_check_card_rejects_rule_violations(change):
    with pytest.raises(ValueError):
        news.check_card({**CARD, **change})


def test_check_card_allows_fact_words_like_net_buying():
    assert news.check_card({**CARD, 'body': '외국인 순매수와 기관 매도세가 이어졌어요.'})


def test_check_card_strips_inline_citations():
    body = ('코스피는 소폭 내렸어요. ([news2day.co.kr](https://www.news2day.co.kr/article/1)) '
            '나스닥은 올랐어요. [yna.co.kr](https://www.yna.co.kr/view/2)')
    card = news.check_card({**CARD, 'body': body, 'summary': ['요약이에요. ([a.kr](https://a.kr/1))']})
    assert card['body'] == '코스피는 소폭 내렸어요. 나스닥은 올랐어요.'
    assert card['summary'] == '요약이에요.'


def test_parse_json_ignores_wrapping_text():
    assert news.parse_json('결과예요\n```json\n{"a": 1}\n```') == {'a': 1}
    with pytest.raises(ValueError):
        news.parse_json('JSON 없음')


class FakeResponses:
    def __init__(self, texts):
        self.texts = list(texts)
        self.responses = SimpleNamespace(create=self.create)

    def create(self, **kwargs):
        assert kwargs['tools'] == [{'type': 'web_search'}]
        annotation = SimpleNamespace(type='url_citation', url='https://news.example.com/2', title='인용 기사')
        output = [SimpleNamespace(content=[SimpleNamespace(annotations=[annotation])])]
        return SimpleNamespace(output_text=self.texts.pop(0), output=output)


def test_write_card_retries_once_then_fills_sources_from_citations():
    bad = json.dumps({**CARD, 'headline': '가' * 70}, ensure_ascii=False)
    good = json.dumps({**CARD, 'sources': []}, ensure_ascii=False)
    card = news.write_card(FakeResponses([bad, good]), 'gpt-test-model', date(2026, 12, 21), '반도체')
    assert card['sources'] == [{'title': '인용 기사', 'url': 'https://news.example.com/2', 'publisher': None,
                                'published_at': None}]


def test_write_card_fails_after_two_bad_answers():
    bad = json.dumps({**CARD, 'body': '지금 사세요'}, ensure_ascii=False)
    with pytest.raises(ValueError):
        news.write_card(FakeResponses([bad, bad]), 'gpt-test-model', date(2026, 12, 21))


def test_card_prompt_mentions_sector_and_date():
    assert '반도체' in news.card_prompt(date(2026, 12, 21), '반도체')
    assert '2026-12-21' in news.card_prompt(date(2026, 12, 21))
