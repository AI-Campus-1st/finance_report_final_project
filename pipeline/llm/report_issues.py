'''리포트의 이슈 수집. 시장과 산업군 리포트가 함께 사용하고, 결과는 `body.issues`에 저장

- OpenAI 웹 검색(`web_search`)으로 최근 기사의 주제를 최대 3개 찾음. 기사 본문은 저장하지 않음
- 출처는 웹 검색이 실제로 찾은 주소만 인정하고, 출처가 남지 않은 이슈는 제외 (LLM이 지어낸 주소 방지)
- 산업군과 회사는 `names`에 있는 이름만 연결
- 금지 표현이 있는 이슈는 제외. 원인 단정과 전망도 포함
- 주가·지수의 등락률을 쓴 이슈도 제외. 리포트의 시세 기준일과 날짜가 다르고 코드로 대조할 수 없음
- 기준일이나 검색하지 못한 보도를 설명한 이슈도 제외. LLM의 조사 과정이며 있었던 일이 아님
- 모든 시도에 실패하면 빈 목록을 돌려주고 리포트는 이슈 없이 생성
- 모델: `.env`의 `LLM_NEWS_MODEL`, 없으면 `LLM_CHAT_MODEL`
'''
import re
from urllib.parse import parse_qsl, urlencode, urlsplit

from load_raw import log
from news_brief import BANNED as ADVICE
from news_brief import CARD_TOKENS, citations, parse_json, strip_citations
from report_common import UNCERTAIN

MAX_ISSUES, MAX_SOURCES, TEXT_MAX = 3, 3, 100
BANNED = [*ADVICE, *UNCERTAIN]
PRICE_MOVE = re.compile(r'(주가|지수|코스피|코스닥|KOSPI|KOSDAQ).*\d\s*(%|포인트)|\d\s*(%|포인트).*(주가|지수|코스피|코스닥|KOSPI|KOSDAQ)')
# '배당 기준일'이나 '원인은 확인되지 않았어요' 같은 기사 내용은 제외하지 않음
SEARCH_NOTE = re.compile(r'현재 기준일|검색 결과|(보도|기사)[은는이가를을]?\s*(아직\s*)?(확인할 수 없|확인하지 못|확인되지 않|찾을 수 없|찾지 못)')
SYSTEM = '''너는 국내 주식시장의 최근 이슈를 정리하는 조사원이야. 웹 검색으로 최근 언론 기사를 찾아 많이 다룬 주제를 골라.
규칙:
- issues: 서로 다른 주제 최대 3개. 찾지 못하면 빈 목록
- text: 어떤 일이 있었는지 새 문장 1개로 써. 100자 이하, 해요체. 링크나 출처 표시는 넣지 마
- sectors: 관련 산업군. 입력의 sector_names에 있는 이름만 그대로 써. 없으면 빈 목록
- companies: 기사에 나온 관련 국내 상장회사 이름. 없으면 빈 목록
- sources: 실제로 검색에서 찾은 기사 1~3개. title, url, publisher
- 확인한 사실만 써. 주가가 움직인 원인으로 단정하지 마. '때문', '인해', '영향으로', '덕분'은 쓰지 마
- 기준일, 검색 과정, 찾지 못한 보도는 text에 쓰지 마
- 주가나 지수가 오르고 내린 일은 이슈로 쓰지 마. 시세는 리포트의 다른 항목에서 따로 보여 줘
- 매수·매도 권유, 추천, 목표주가, '예상'·'전망' 같은 미래 예측은 쓰지 마
응답은 다른 말 없이 JSON 객체 하나:
{"issues": [{"text": "...", "sectors": ["..."], "companies": ["..."], "sources": [{"title": "...", "url": "https://...", "publisher": "..."}]}]}'''


def clean_url(url):
    '''검색 도구가 붙인 `utm_*` 값을 지운 주소. 웹 주소가 아니면 None'''
    parts = urlsplit(url if isinstance(url, str) else '')
    if parts.scheme not in ('http', 'https') or not parts.netloc:
        return None
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.startswith('utm_')])
    return parts._replace(query=query, fragment='').geturl()


def searched_urls(response):
    '''웹 검색이 실제로 찾은 주소'''
    urls = [c['url'] for c in citations(response)]
    for item in response.output or []:
        for source in getattr(getattr(item, 'action', None), 'sources', None) or []:
            urls.append(getattr(source, 'url', None))
    return {clean_url(u) for u in urls} - {None}


def pick(answer, found, names, sector=None):
    '''응답에서 규칙에 맞는 이슈만 고름. names: {'sectors', 'companies'}, found: 검색이 찾은 주소'''
    if not isinstance(answer, dict) or not isinstance(answer.get('issues'), list):
        raise ValueError('issues 목록이 없음')
    issues = []
    for item in answer['issues']:
        if not isinstance(item, dict) or not isinstance(item.get('text'), str):
            continue
        text = strip_citations(item['text'])
        sources = {}
        for s in item.get('sources') or []:
            url = clean_url(s.get('url')) if isinstance(s, dict) else None
            if url in found and s.get('title'):
                sources.setdefault(url, {'title': str(s['title']), 'url': url, 'publisher': s.get('publisher') or None})
        reason = ('출처 없음' if not sources else '문장 길이' if not 0 < len(text) <= TEXT_MAX
                  else '금지 표현' if any(word in text for word in BANNED) else '등락률' if PRICE_MOVE.search(text)
                  else '조사 설명' if SEARCH_NOTE.search(text) else None)
        if reason:
            log(f'  이슈 제외 ({reason}): {text[:TEXT_MAX]}')
            continue
        linked = {key: [n for n in dict.fromkeys(item.get(key) or []) if n in names[key]] for key in ('sectors', 'companies')}
        if sector and sector not in linked['sectors']:
            linked['sectors'].insert(0, sector)
        issues.append({'text': text, **linked, 'sources': list(sources.values())[:MAX_SOURCES]})
    if answer['issues'] and not issues:
        raise ValueError('규칙에 맞는 이슈가 없음')
    return issues[:MAX_ISSUES]


def collect(client, model, today, names, sector=None):
    '''이슈 목록 [{'text', 'sectors', 'companies', 'sources'}]. 실패하면 1회 다시 시도하고, 그래도 실패하면 빈 목록'''
    subject = f'"{sector}" 산업군과 소속 회사' if sector else '국내 주식시장 전체'
    prompt = (f'오늘은 {today}이야. {subject}에 관해 최근 24시간 동안 언론이 많이 다룬 이슈를 찾아 줘. 주말이나 휴일이면 직전 영업일부터 찾아.\n'
              f'sector_names: {", ".join(sorted(names["sectors"]))}')
    for _ in range(2):
        try:
            response = client.responses.create(model=model, instructions=SYSTEM, input=prompt, tools=[{'type': 'web_search'}],
                                               include=['web_search_call.action.sources'], max_output_tokens=CARD_TOKENS)
            log(f'  {sector or "시장"} 이슈 검색 토큰 {response.usage.input_tokens}+{response.usage.output_tokens}')
            return pick(parse_json(response.output_text or ''), searched_urls(response), names, sector)
        except Exception as error:  # noqa: BLE001 - 이슈 수집 실패가 리포트 생성을 막지 않게 함
            log(f'  {sector or "시장"} 이슈 수집 실패: {error}')
    return []
