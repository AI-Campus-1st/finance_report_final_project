'''오늘의 뉴스 카드 생성 (배치 `build_news_briefs`, docs/spec/technical_spec.md 10장)

- 실행 시각: `run_all.py`에 등록하지 않음. 카드 날짜(`brief_date`)는 실행일(KST)
- 카드: 일반 시황 1개(`kind = 'market'`) + 생성 대상 업종마다 1개(`kind = 'sector'`)
  - 생성 대상 업종 = 사용자가 고른 업종(`user_sector_prefs`)과 개인화 업종의 합집합. 아무도 고르지 않은 업종은 만들지 않음
  - 개인화 업종: 최근 30일(KST, 오늘 포함) 신호 수가 가장 많은 업종, 같으면 마지막 신호가 최근인 업종 (`PERSONAL_SECTOR_SQL`)
- 카드 작성: OpenAI Responses API의 웹 검색 도구(`web_search`)로 그날 뉴스를 찾아 LLM이 새 문장으로 작성
  - 헤드라인 1줄(60자 이하), 요약 1~3줄, 줄글 심화 내용, 검색 출처(제목, URL, 발행처, 일자) → `news_briefs`
  - 웹 검색 응답이 문장 안에 넣는 인용 링크(`([사이트](URL))`, `[사이트](URL)`)는 지움. 출처는 `sources`로만 보관
  - 검사(`check_card`): 형식, 헤드라인 길이, 요약 줄 수, 출처 1개 이상, 매매 권유·미래 단정 표현 금지(CHT-03 기준)
  - 실패하면 1회 다시 생성하고, 그래도 실패하면 그 카드는 만들지 않음
- 다시 실행: 같은 날 같은 카드는 덮어씀
- 실패 처리: 카드마다 따로 저장. 만들지 못한 카드가 있으면 마지막에 예외로 올려 `pipeline_runs`에 실패로 기록
- 모델: `.env`의 `LLM_NEWS_MODEL`, 없으면 `LLM_CHAT_MODEL`. 프롬프트 버전 `news-v4`
- 실행: 저장소 루트에서 `.venv/Scripts/python pipeline/llm/news_brief.py`
'''
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'collect'))

from psycopg.types.json import Jsonb  # noqa: E402

from load_raw import ENV, connect, log  # noqa: E402

PROMPT_VERSION = 'news-v4'  # v2: 본문에 링크·출처 표시 금지, v4: 용어 목록 전달 제거
KST = timezone(timedelta(hours=9))
HEADLINE_MAX = 60  # news_briefs.headline VARCHAR(60)
SUMMARY_MAX_LINES = 3
CARD_TOKENS = 6000
SIGNAL_DAYS = 30
# 매매 권유·미래 단정 표현 (CHT-03 기준). 시황 기사에 흔한 '순매수'·'매도세' 같은 사실 서술은 막지 않음
BANNED = ['매수하세요', '매도하세요', '사세요', '파세요', '추천', '목표주가', '목표가', '투자하세요', '담으세요',
          '오를 것', '내릴 것', '상승할 것', '하락할 것', '오를 전망', '내릴 전망', '수익을 낼', '유망']

# 문장 속 인용 링크: '([news.co.kr](https://...))' 또는 '[news.co.kr](https://...)'
CITATION = re.compile(r'\s*\(\[[^\]]*\]\([^)]*\)\)|\s*\[[^\]]*\]\(https?://[^)]*\)')

CARD_SYSTEM = '''너는 주식 초보에게 그날 아침 국내 주식시장 소식을 전하는 뉴스 요약 작성자야.
웹 검색으로 최근 24시간 안의 믿을 만한 언론 기사를 찾아 읽고, 기사 문장을 옮기지 말고 새 문장으로 써.
규칙:
- headline: 그날 가장 중요한 소식 1문장, 60자 이하
- summary: 핵심 소식 1~3개, 항목마다 1문장
- body: 초보도 이해할 수 있게 배경과 의미를 풀어 쓴 줄글 4~8문장. 금융 용어는 그대로 쓰고 필요하면 짧게 풀어 줘
- sources: 실제로 참고한 기사 1~5개. title, url, publisher, published_at(YYYY-MM-DD)
- headline, summary, body 안에는 링크나 출처 표시를 넣지 마. 출처는 sources에만 써
- 확인한 사실만 써. 매수·매도 권유, 종목 추천, 목표주가, 주가가 오르거나 내릴 것이라는 단정은 쓰지 마
- 해요체로 짧고 쉽게 써
응답은 다른 말 없이 JSON 객체 하나:
{"headline": "...", "summary": ["...", "..."], "body": "...", "sources": [{"title": "...", "url": "https://...", "publisher": "...", "published_at": "YYYY-MM-DD"}]}'''

PERSONAL_SECTOR_SQL = '''
SELECT DISTINCT ON (user_id) user_id, sector_name
FROM (SELECT user_id, sector_name, count(*) AS n, max(created_at) AS last_at
      FROM user_sector_signals
      WHERE created_at >= ((now() AT TIME ZONE 'Asia/Seoul')::date - %(days)s + 1)::timestamp AT TIME ZONE 'Asia/Seoul'
      GROUP BY user_id, sector_name) s
ORDER BY user_id, n DESC, last_at DESC
'''


def target_sectors(conn):
    '''그날 카드를 만들 업종 = 선택 업종과 개인화 업종의 합집합 (이름 순)'''
    chosen = {r[0] for r in conn.execute('SELECT sector_name FROM user_sector_prefs')}
    personal = {r[1] for r in conn.execute(PERSONAL_SECTOR_SQL, {'days': SIGNAL_DAYS})}
    return sorted(chosen | personal)


def card_prompt(today, sector=None):
    day = today.isoformat()
    if sector is None:
        return (f'오늘은 {day}이야. 전 거래일 국내 증시(코스피·코스닥) 마감 흐름과 오늘 장 시작 전에 알아 둘 '
                f'국내외 주요 소식으로 일반 시황 카드를 써 줘.')
    return (f'오늘은 {day}이야. 국내 주식시장의 "{sector}" 업종과 그 업종 기업에 관한 최근 소식으로 '
            f'업종 카드를 써 줘. 그 업종 소식이 적으면 업종 전반의 흐름 위주로 써.')


def parse_json(text):
    '''응답 문자열에서 JSON 객체 1개를 꺼냄 (앞뒤 설명·코드 블록 표시 무시)'''
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end < start:
        raise ValueError('JSON 객체 없음')
    return json.loads(text[start:end + 1])


def strip_citations(text):
    '''문장 속 인용 링크를 지우고 남은 공백 정리'''
    return re.sub(r'[ \t]{2,}', ' ', CITATION.sub('', text)).strip()


def check_card(result):
    '''카드 검사 → {'headline', 'summary', 'body', 'sources'}. 규칙 위반이면 ValueError'''
    if not isinstance(result, dict):
        raise ValueError('응답 형식 오류')
    headline, summary, body = result.get('headline'), result.get('summary'), result.get('body')
    if not (isinstance(headline, str) and headline.strip()) or '\n' in headline.strip():
        raise ValueError('헤드라인은 빈 칸 없는 1줄')
    headline = strip_citations(headline)
    if len(headline) > HEADLINE_MAX:
        raise ValueError(f'헤드라인 {len(headline)}자 (최대 {HEADLINE_MAX}자)')
    if isinstance(summary, str):
        summary = summary.splitlines()
    if not isinstance(summary, list) or not all(isinstance(s, str) for s in summary):
        raise ValueError('요약 형식 오류')
    summary = [strip_citations(s) for s in summary if strip_citations(s)]
    if not 1 <= len(summary) <= SUMMARY_MAX_LINES:
        raise ValueError(f'요약 {len(summary)}줄 (1~{SUMMARY_MAX_LINES}줄)')
    if not (isinstance(body, str) and body.strip()):
        raise ValueError('심화 내용 없음')
    sources = []
    for s in result.get('sources') or []:
        if isinstance(s, dict) and isinstance(s.get('url'), str) and re.match(r'^https?://', s['url']):
            sources.append({k: (s.get(k) or None) for k in ('title', 'url', 'publisher', 'published_at')})
    if not sources:
        raise ValueError('출처(URL) 없음')
    text = '\n'.join([headline, *summary, body])
    banned = [word for word in BANNED if word in text]
    if banned:
        raise ValueError(f'금지 표현: {banned}')
    return {'headline': headline, 'summary': '\n'.join(summary), 'body': strip_citations(body), 'sources': sources}


def citations(response):
    '''웹 검색 응답의 인용 출처 [{title, url}] (모델이 sources를 빠뜨렸을 때 보충용)'''
    found = []
    for item in getattr(response, 'output', None) or []:
        for content in getattr(item, 'content', None) or []:
            for a in getattr(content, 'annotations', None) or []:
                if getattr(a, 'type', '') == 'url_citation' and a.url not in {f['url'] for f in found}:
                    found.append({'title': getattr(a, 'title', None), 'url': a.url})
    return found


def write_card(client, model, today, sector=None):
    '''웹 검색으로 카드 1개 작성 → 검사 통과한 카드. 실패하면 1회 다시 작성, 그래도 실패면 ValueError'''
    error = None
    for _ in range(2):
        response = client.responses.create(model=model, instructions=CARD_SYSTEM,
                                           input=card_prompt(today, sector),
                                           tools=[{'type': 'web_search'}], max_output_tokens=CARD_TOKENS)
        try:
            result = parse_json(response.output_text or '')
            if isinstance(result, dict) and not result.get('sources'):
                result['sources'] = citations(response)
            return check_card(result)
        except (ValueError, json.JSONDecodeError) as e:
            error = e
    raise ValueError(f'카드 검사 실패: {error}')


def save_card(conn, today, kind, sector, card, model):
    '''카드 upsert → brief_id. 같은 날 같은 카드는 덮어씀'''
    return conn.execute(
        '''INSERT INTO news_briefs (brief_date, kind, sector_name, headline, summary, body, sources, llm_model, prompt_version)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT ON CONSTRAINT uq_news_briefs_day DO UPDATE SET
               headline = EXCLUDED.headline, summary = EXCLUDED.summary, body = EXCLUDED.body,
               sources = EXCLUDED.sources, llm_model = EXCLUDED.llm_model,
               prompt_version = EXCLUDED.prompt_version, generated_at = now()
           RETURNING brief_id''',
        (today, kind, sector, card['headline'], card['summary'], card['body'], Jsonb(card['sources']), model,
         PROMPT_VERSION)).fetchone()[0]


def make_client():
    api_key = ENV.get('OPENAI_API_KEY') or os.getenv('OPENAI_API_KEY')
    if not api_key:
        raise RuntimeError('.env에 OPENAI_API_KEY가 없음')
    from openai import OpenAI
    return OpenAI(api_key=api_key, timeout=180, max_retries=2)


def run(today=None, client=None):
    '''오늘 카드 생성. 카드마다 따로 저장하고, 만들지 못한 카드가 있으면 마지막에 예외'''
    today = today or datetime.now(KST).date()
    model = (ENV.get('LLM_NEWS_MODEL') or os.getenv('LLM_NEWS_MODEL')
             or ENV.get('LLM_CHAT_MODEL') or os.getenv('LLM_CHAT_MODEL'))
    if not model:
        raise RuntimeError('.env에 LLM_NEWS_MODEL 또는 LLM_CHAT_MODEL이 없음')
    client = client or make_client()
    failed = []
    with connect() as conn:
        sectors = target_sectors(conn)
        log(f'오늘의 뉴스 {today}: 일반 시황 1개 + 업종 {len(sectors)}개 {sectors}')
        for kind, sector in [('market', None), *(('sector', s) for s in sectors)]:
            name = sector or '일반 시황'
            try:
                card = write_card(client, model, today, sector)
            except Exception as e:  # 카드 하나의 실패가 다른 카드 생성을 막지 않게 함
                failed.append(name)
                log(f'  {name} 카드 실패: {e}')
                continue
            brief_id = save_card(conn, today, kind, sector, card, model)
            conn.commit()
            log(f'  {name} 카드 저장 (brief_id {brief_id})')
    if failed:
        raise RuntimeError(f'만들지 못한 카드: {failed}')


if __name__ == '__main__':
    run()
