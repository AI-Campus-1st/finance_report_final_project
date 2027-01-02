'''챗봇 질문 처리 흐름 (docs/spec/technical_spec.md 8-1)

1. 하루 요청 수 초과면 429 RATE_LIMITED
2. 용어 사전 1단계: 뜻만 묻는 질문이고 단어가 사전에 있으면 LLM 없이 사전 뜻풀이로 답함 (glossary.py)
3. 질문 분류(LLM): 잡담은 차단, 앱 사용법은 고정 안내, 금융 질문은 검색으로 진행. 매매 권유는 정규식으로도 확인
   - 재무 부담, 감사 위험, 상장 위험, 실적 전환에 해당하는 회사를 찾는 질문은 저장된 판단으로 답함 (findings.py)
   - 그 밖에는 리포트 근거로 먼저 답하고, 답할 수 없으면 공시 조건 조회, 검색 순서로 진행
   - 종목 리포트를 열었으면 "이 종목"을 그 회사로 보고, 공시 조건 조회와 검색도 그 회사로 좁힘
   - 리포트를 열지 않았으면 최신 시장 리포트와 질문에 나온 산업군의 최신 리포트를 사용 (default_report)
     산업군이 없는 개념 질문과 특정 회사의 공시·매매 질문은 사전·공시 검색이 더 정확하므로 리포트를 건너뜀
4. 다시 쓴 검색 질문과 원래 질문을 임베딩 → public_docs 검색 후 합침 → 유사도 기준 이상만 남기고 재정렬. 근거로 뽑힌 공시는 그 공시의 머리 청크(결정 요약)를 앞에 함께 넣음. 질문에 든 사전 단어의 문서를 앞에 추가 (2단계)
   - 사실 질문이면 사전 문서를 넣지 않고 검색 결과의 사전 문서도 뺌
   - 회사명이 있는 질문은 그 이름을 제목이나 본문에 담은 보도자료를 근거 뒤에 3청크까지 더함 (press_search)
   - 회사 없이 날짜가 있는 질문은 그날 발표한 보도자료를 후보에 넣어 날짜 가중치를 주고, 순위에서 밀린 청크도 3청크까지 더함
   - 회사 없는 질문은 공시를 근거에서 빼고, 핵심 단어 2개 이상을 제목에 담은 보도자료를 근거 뒤에 2건까지 더함 (같은 주제의 시작·변경·종료 보도)
   - 키워드 검색 최상위 청크가 근거보다 핵심 단어를 많이 담으면 그 1건을 더함 (keyword_anchor)
   - 근거에 '예정' 보도자료가 있으면 그 뒤에 발표한 실제 시행·출범 보도자료를 1건 더함 (scheduled_followup)
5. 근거로 답변 생성(LLM). 실제로 있는 근거 번호만 인정
   - 사실 질문: 공시·보도자료 근거를 인용하지 않으면 근거 없음 안내 (CHT-02)
     - 화면의 [일반 정보 찾아보기] 버튼 → web_search 요청 → 웹 검색 답변. 직전 답변이 같은 질문의 근거 없음일 때만 허용
   - 개념 질문: 근거가 없으면 일반 설명으로 답하고 [일반 설명] 표시
   - 매매 권유: 판단 거절 문구 + 관련 근거 정리 (CHT-03)
6. 큰 수 읽기 보조: 100만 이상 금액·주식 수 앞에 만·억·조 단위 표기를 붙임 (예: 1,500,000,000원 → 15억 원(1,500,000,000원))
   모델이 답변에 넣은 근거 번호([1])를 지움 (출처는 출처 카드로 표시)
7. 질문·답변·출처 카드·용어 보조 정보를 세션 대화에 저장 (근거 자료로 다시 저장하지 않음)
8. 업종 관심 신호 (HOM-02): 답변이 인용한 근거 문서(public_docs)의 회사(corp_code) → 종목코드 → 업종을 user_sector_signals에 적립 (app/sectors.py)
   - 참조 키는 답변 시각(chat:<ISO 시각>). 회사가 없는 출처(용어 사전, 종목을 언급하지 않은 보도자료)는 적립하지 않음
   - 신호 적립이 실패해도 답변은 그대로 응답
'''

import re
from dataclasses import dataclass, field, replace
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import Request
from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session

from app.chat import glossary, prompts, state
from app.chat.company_financials import Company, answer_company_financials, parse_financial_filter, with_open_stock
from app.chat.events import (DATED, LISTED, LISTED_WATCHED, OWN_PERIOD, WATCHED, EventAnswer, answer_events, answer_stock_events,
                             asks_recent_stock_disclosures, join_answers, parse_event_filter, recent_stock_disclosures, report_filing_date)
from app.chat.findings import answer_findings, parse_finding_filter
from app.chat.guard import MAX_QUESTION_CHARS, Route, alias_code, is_stock_code, parse_route
from app.chat.llm import LLMClient, LLMUnavailable
from app.chat.page_links import page_links, parse_open_pages
from app.chat.price import answer_prices, parse_price_filter
from app.chat.schedule import answer_schedule, parse_schedule_filter
from app.chat.report import default_chunks, numbers_supported, parse_sectors, report_chunks, sector_names
from app.chat.retrieval import (MAX_CORP_KEYWORD, MAX_DISCLOSURES_NO_CORP, MAX_FOLLOWUPS, MAX_MATCHED_PRESS, RECENT_PATTERN, SEARCH_LIMIT, SOURCE_LABELS, Chunk, Retriever,
                                append_new, asks_any_kind, context_block, is_official, merge_glossary,
                                keyword_anchor, latest_corrections, merge_results, question_dates, recent_filings, rerank, scheduled_followup, source_cards, title_words, topic_extras,
                                valid_citations, with_heads)
from app.chat.returns import answer_event_returns
from app.chat.rights_burden import answer_company_burden, answer_rights_burden, asked_sectors, asks_rights_and_debt, named_companies
from app.activity import today_kst
from app.config import get_settings
from app.errors import AppError
from app.models import RawCorpCode, Report
from app.report_detail import load_report
from app.reports import latest_report
from app.sectors import add_signals, sectors_of_stocks
from app.usage import take_daily
from app.watchlist import get_watchlist_entries

ROUTER_TOKENS = 3000  # 추론 토큰 포함. 모자라면 추론만 하고 분류 결과가 비어 503이 됨
# 종목 리포트를 열고 그 종목을 가리키는 말. 분류 LLM이 회사명 대신 그대로 옮기는 경우에도 사용
# '이 회사들', '이 회사 중에서'는 앞 답변의 목록을 가리키므로 제외
THIS_STOCK = re.compile(r'(?<![가-힣])이\s*(?:종목|회사|기업|주식)(?!\s*들|\s*중(?:에|(?![가-힣])))')
# 회사를 적지 않아도 열어 본 종목을 묻는 것으로 보는 말. '왜 높아?'처럼 앞 답변을 이어서 묻는 질문은 제외
STOCK_TOPIC = re.compile(r'주가|종가|시세|등락|수익률|거래량|시가총액|공시|증자|사채|최대주주|감자|분할|배당|실적|매출|이익|부채|자본|재무|감사의견')
# 열어 본 종목이 아니라 앞 대화의 회사를 이어서 묻는 말
EARLIER_STOCK = re.compile(r'(?<![가-힣])그\s*(?:회사|종목|기업|주식|곳)|거기|아까|방금|(?:앞|위)의?\s*(?:회사|종목|기업)|그럼|그러면|그렇다면')
WATCHLIST = re.compile(r'관심\s*종목')
EARLIER_LIST = re.compile(r'그\s*중|거기서|그\s*(?:회사|종목|기업)들?')  # 앞 답변의 관심 종목을 이어서 묻는 말
# 앞 답변의 회사 목록 안에서 다시 찾는 말. '집중', '이 산업 중'은 제외
PREVIOUS_LIST = re.compile(r'(?<![가-힣])[그이]\s*중(?:에서|에)?도?(?![가-힣])|거기서|여기서'
                           r'|(?:(?<![가-힣])[그이]|위의?|앞의|앞에\s*나온|방금\s*(?:말한|알려\s*준|보여\s*준))\s*(?:회사|종목|기업|곳)(?:들|\s*중)')
# 앞 답변의 목록을 이어서 보여 달라는 질문. 새 조건이 섞인 질문은 분류 LLM이 처리
MORE_WORD = r'나머지|남은|남아있는|다음|더|계속|이어서|전부|모두|다른|그밖의|그외'
MORE = re.compile(rf'(?=.*(?:{MORE_WORD}|다보여|다알려))(?:{MORE_WORD}|그럼|그러면|그|또|다|좀|회사|기업|종목|공시|목록|리스트|들|곳|것|거|도|은|는|를|을|의|이|가'
                  r'|\d+(?:곳|개|건)|보여|알려|말해|볼래|보고싶어|볼수|있어|있나|없어|뭐|어디|야|줘|주세요|줄래|줄수|요)+[?!.~]*')
CITATION = re.compile(r'\s*\[\d+\]')  # 답변 본문의 근거 번호
GLOSSARY_PUBLISHER = '용어 사전'  # 파이프라인 rag_docs와 같은 값
ANSWER_TOKENS = 3000  # 추론 토큰 포함. 모자라면 추론만 하고 답변이 비어 503이 됨


@dataclass
class ChatResult:
    answer: str
    answer_type: str      # answer / general / no_evidence / web / advice / off_topic / app_help / links
    sources: list[dict] = field(default_factory=list)
    links: list[dict] = field(default_factory=list)  # 앱 화면 링크 {label, path}
    remaining_today: int = 0
    term_notes: list[dict] = field(default_factory=list)  # 사전 직접 답변의 영어 이름·분류 (화면에서 회색 글씨)
    cited_keys: list[str] = field(default_factory=list)  # 인용한 근거의 source_key (업종 신호용, 응답에는 넣지 않음)
    more: dict | None = None  # 이어 볼 목록의 조건 (응답에는 넣지 않고 대화에 저장)
    stocks: list[str] | None = None  # 답변한 회사 목록 전체의 종목코드. "그중" 질문에 사용 (응답에는 넣지 않고 대화에 저장)
    period: dict | None = None  # 회사 목록을 찾은 공시 기간. 기간을 적지 않은 "그중" 질문에 사용 (응답에는 넣지 않고 대화에 저장)


def list_result(answer: EventAnswer, report: Report | None) -> ChatResult:
    '''표에서 조회한 답변. 이어 볼 때 같은 기준일로 조회하도록 리포트 번호를 함께 기록'''
    more = {**answer.more, 'report_id': report.report_id} if answer.more and report is not None else None
    return ChatResult(answer.text, 'events', answer.sources, links=answer.links, cited_keys=answer.keys, more=more, stocks=answer.stocks,
                      period=answer.period)


def ask(db: Session, request: Request, user_id: int, question: str, llm: LLMClient, retriever: Retriever,
        web_search: bool = False, *, report_id: int | None = None) -> ChatResult:
    question = question.replace('\x00', '').strip()  # PostgreSQL은 NUL 문자를 저장하지 못함
    if not question:
        raise AppError(422, 'EMPTY_QUESTION', '질문을 입력해 주세요')
    if len(question) > MAX_QUESTION_CHARS:
        raise AppError(422, 'QUESTION_TOO_LONG', f'질문은 {MAX_QUESTION_CHARS}자 이내로 입력해 주세요')
    report = None
    report_evidence = []
    if report_id is not None:
        report, claims = load_report(db, report_id, user_id)
        if not web_search:
            report_evidence = report_chunks(report, claims)
    elif not web_search:
        report = latest_report(db, today_kst())
    settings = get_settings()
    session_row = state.load_session(db, request, user_id)
    if web_search and not _web_offered(session_row, question):
        # 범위 밖 질문·임의 요청으로 웹 검색 비용이 나가지 않게, 직전 근거 없음 답변이 있을 때만 허용
        db.commit()
        raise AppError(409, 'WEB_SEARCH_NOT_OFFERED', '이 질문은 일반 정보 찾아보기를 쓸 수 없어요')
    remaining = take_daily(db, f'user:{user_id}', settings.llm_daily_limit)
    if remaining is None:
        db.commit()
        raise AppError(429, 'RATE_LIMITED', f'오늘은 질문을 {settings.llm_daily_limit}번 모두 했어요. 내일 다시 물어봐 주세요')
    if take_daily(db, 'all', settings.llm_total_daily_limit) is None:
        db.rollback()  # 답하지 않은 질문은 회원의 횟수에서 빼지 않음
        raise AppError(429, 'SERVICE_LIMIT_REACHED', '오늘 서비스가 답할 수 있는 질문을 모두 썼어요. 내일 다시 물어봐 주세요')
    db.commit()  # 요청 수는 LLM 실패와 관계없이 차감 (반복 실패 요청으로 비용이 나가는 것 방지)

    context = state.context_messages(session_row)
    try:
        if web_search:
            result = _web_answer(question, llm)
        else:
            result = _answer(question, context, llm, retriever, settings.rag_min_score,
                             db=db, report=report, report_evidence=report_evidence,
                             default_report=report_id is None, user_id=user_id, turns=state.history(session_row))
    except LLMUnavailable as exc:
        raise AppError(503, 'LLM_UNAVAILABLE', '지금은 답변을 만들 수 없어요. 잠시 후 다시 시도해 주세요') from exc
    if result.answer_type != 'events':
        result.answer = CITATION.sub('', korean_amounts(result.answer))
    result.remaining_today = remaining
    answered_at = state.now_utc().isoformat()
    db.refresh(session_row)  # 답변을 만드는 사이 지운 대화가 되살아나지 않게 다시 조회
    state.append_turn(session_row, {'question': question, 'answer': result.answer, 'answer_type': result.answer_type,
                                    'sources': result.sources, 'links': result.links, 'term_notes': result.term_notes, 'at': answered_at,
                                    'more': result.more, 'stocks': result.stocks, 'period': result.period})
    db.commit()
    if result.cited_keys:
        record_chat_signals(db, user_id, f'chat:{answered_at}', result.cited_keys)
    return result


def record_chat_signals(db: Session, user_id: int, ref_key: str, source_keys: list[str]) -> None:
    '''인용한 근거 문서의 회사 → 종목코드 → 업종 신호 적립. 실패해도 답변에 영향 없음'''
    try:
        stocks = set(db.execute(text(
            'SELECT DISTINCT c.stock_code FROM public_docs d JOIN raw_corp_codes c ON c.corp_code = d.corp_code '
            'WHERE d.source_key IN :keys AND c.stock_code IS NOT NULL'
        ).bindparams(bindparam('keys', expanding=True)), {'keys': list(source_keys)}).scalars())
        add_signals(db, user_id, 'chat', ref_key, sectors_of_stocks(db, stocks))
    except Exception:  # noqa: BLE001 - 신호는 부가 기능이라 어떤 오류도 답변을 막지 않게 함
        db.rollback()


def _answer(question: str, context: list[dict], llm: LLMClient, retriever: Retriever, min_score: float,
            *, db: Session, report: Report | None, report_evidence: list[Chunk],
            default_report: bool = False, user_id: int | None = None, turns: list[dict] = ()) -> ChatResult:
    following = _next_page(db, turns[-1], question, user_id) if turns else None
    if following is not None:
        return following

    if (report is not None and report.kind == 'stock' and report.stock_code
            and asks_recent_stock_disclosures(question)):
        return list_result(recent_stock_disclosures(db, report), report)

    # 바로 앞 답변의 회사 목록. 질문이 그 목록을 가리키지 않으면 None
    listed = turns[-1].get('stocks') if turns and report is not None and PREVIOUS_LIST.search(question) else None
    previous = turns[-1]['question'] if turns else ''

    # 산업군 전체를 답하는 조회라 앞 답변의 회사 안에서 찾는 질문에는 쓰지 않음
    burden = answer_rights_burden(db, report, question) if listed is None else None
    # 회사 하나를 묻는 질문일 수 있으면 산업군 질문으로 답하지 않고 분류 결과를 확인
    if burden is not None and not named_companies(db, report, question):
        return list_result(burden, report)

    candidates = glossary.definition_candidates(question)
    rows = retriever.find_term(candidates) if candidates else []
    if rows:
        return _glossary_result(rows)

    system = prompts.ROUTER_SYSTEM
    all_sectors = sector_names(report) if report is not None and default_report else []
    stock_report = report if report is not None and report.kind == 'stock' else None
    if report is not None:
        if default_report:
            system += prompts.DEFAULT_REPORT_RULES + ', '.join(all_sectors)
        elif stock_report is None:
            report_context = report.sector_name or '시장'
            system += f'\n열어 본 리포트는 {report_context} 리포트다. "이 산업", "이 리포트"는 그 리포트를 가리킨다.'
        system += prompts.EVENT_FILTER_RULES + prompts.FINDING_FILTER_RULES + prompts.FINANCIAL_FILTER_RULES
        system += prompts.PRICE_FILTER_RULES + prompts.SCHEDULE_FILTER_RULES + prompts.OPEN_PAGES_RULES
        last = report_filing_date(report)
        if last is not None and (DATED.search(question) or (listed is not None and DATED.search(previous))):
            system += prompts.EVENT_DATE_RULES.format(today=today_kst(), last=last)
        if WATCHLIST.search(question):
            system += prompts.WATCHLIST_RULES
        if listed is not None:
            system += prompts.PREVIOUS_LIST_RULES
    if stock_report is not None:
        stock_name = stock_report.body.get('stock_name') or stock_report.stock_code
        system += prompts.STOCK_REPORT_RULES.format(name=stock_name, code=stock_report.stock_code)
        position = (stock_report.body.get('profile') or {}).get('position')
        if position:
            system += prompts.STOCK_SECTOR_RULE.format(sector=position['sector'])
    raw_route = llm.complete_json(system, [*context, {'role': 'user', 'content': question}], ROUTER_TOKENS)
    route = parse_route(raw_route, question)
    if (stock_report is not None and listed is None and _carried_over(route.stock, question, context)
            and not _asks_report_stock(route, question, stock_name, stock_report.stock_code)):
        # 열어 본 종목을 물었는데 앞 대화의 다른 회사로 분류했으면 앞 대화를 빼고 한 번 더 분류
        raw_route = llm.complete_json(system, [{'role': 'user', 'content': question}], ROUTER_TOKENS)
        route = parse_route(raw_route, question)
    has_filter = bool(raw_route.get('event_filter') or raw_route.get('finding_filter'))
    narrowing = listed is not None and has_filter
    period = turns[-1].get('period') if narrowing else None
    if period and isinstance(raw_route.get('event_filter'), dict) and raw_route['event_filter'] and not OWN_PERIOD.search(question):
        # 이어 보기나 다른 조건을 거치면 분류 LLM이 앞 질문의 기간을 놓치므로 저장한 기간 사용
        raw_route = {**raw_route, 'event_filter': {**raw_route['event_filter'], **period}}
    if narrowing and route.stock and route.stock not in question:
        route = replace(route, stock=None, stock_code=None)  # 앞 답변의 회사가 1곳이면 그 이름을 적기도 함
    about_report_stock = stock_report is not None and _asks_report_stock(route, question, stock_name, stock_report.stock_code)
    if about_report_stock:
        route = replace(route, stock=stock_name, stock_code=stock_report.stock_code)
    codes = _watchlist_codes(db, user_id, question, f'{previous} {route.search_query}') if report is not None else None
    group = WATCHED
    if narrowing:
        # 앞 답변이 관심 종목에서 찾은 목록이면 이미 좁혀져 있음. 이번 질문에서 새로 적었을 때만 함께 적용
        both = codes is not None and WATCHLIST.search(question)
        codes = [code for code in listed if code in codes] if both else listed
        group = LISTED_WATCHED if both else LISTED
    pages = parse_open_pages(raw_route.get('open_pages')) if report is not None and not route.advice else None
    if pages is not None:
        if stock_report is not None:
            opened = Company(stock_name, stock_name, stock_report.stock_code)
            pages = replace(pages, stocks=tuple(opened if THIS_STOCK.fullmatch(c.name) else c for c in pages.stocks))
        text, links = page_links(db, report, pages, lambda name: _listed_code(db, retriever.find_corp(name)))
        return ChatResult(text, 'links', links=links)
    if route.topic == 'off_topic':
        return ChatResult(prompts.OFF_TOPIC_MESSAGE, 'off_topic')
    if route.topic == 'app_help' and not route.advice and not (codes is not None and has_filter):
        return ChatResult(prompts.APP_HELP_MESSAGE, 'app_help')

    if narrowing and not listed and not route.advice:
        return ChatResult(prompts.EMPTY_LIST_MESSAGE, 'events', stocks=[])
    if codes == [] and has_filter and not narrowing and not route.advice:
        return ChatResult(prompts.NO_WATCHLIST_MESSAGE, 'app_help')
    if burden is not None and route.stock is None:
        return list_result(burden, report)
    if report is not None and not route.advice:
        # 문서 검색보다 먼저, 계산해 둔 표로 답할 수 있는 질문
        schedule = parse_schedule_filter(raw_route.get('schedule_filter'))
        if asks_rights_and_debt(question):
            code = stock_report.stock_code if about_report_stock else _stock_code(db, retriever, route)
            result = answer_company_burden(db, report, code, with_rights=True) if code else None
        elif schedule:
            result = answer_schedule(db, schedule)
        else:
            opened = Company(stock_name, stock_name, stock_report.stock_code) if about_report_stock else None
            result = _company_values(db, report, raw_route, question, opened, lambda name: _listed_code(db, retriever.find_corp(name)))
        if result is None and route.stock is None and codes is None:
            result = answer_event_returns(db, report, question)
        if result is not None:
            return list_result(result, report)

    sectors = parse_sectors(raw_route.get('sectors'), all_sectors)
    scope = {}
    if codes is not None:
        scope = {'codes': codes, 'group': group}
        # 분류 LLM이 관심 종목이나 앞 답변 회사의 업종을 산업군으로 적기도 하므로 질문에 적힌 산업군만 인정
        sectors = asked_sectors(question, all_sectors) or []
    # 리포트 문장에는 대상이 최대 5개만 있으므로 회사를 찾는 질문은 저장된 판단 전체에서 먼저 조회
    finding = parse_finding_filter(raw_route.get('finding_filter')) if report is not None else None
    if finding is not None and not route.advice and not route.stock:
        if finding.sector is None and len(sectors) == 1:
            finding = replace(finding, sector=sectors[0])
        # 산업군을 2개 물으면 한 번에 조회할 수 없으므로 전체 산업군으로 답하지 않음
        result = answer_findings(db, report, finding, **scope) if finding.sector or len(sectors) < 2 else None
        if result is not None:
            return replace(list_result(result, report), period=period)

    events = None
    if report is not None and not route.advice:
        events = _event_answer(db, report, raw_route.get('event_filter'), sectors, route, about_report_stock, scope)
    # 리포트에는 사건별 회사가 일부만 있으므로 공시 종류를 지정한 질문은 공시 목록 전체에서 먼저 조회
    if events is not None and raw_route['event_filter'].get('event_types') and (about_report_stock or not route.stock):
        return events

    # 회사의 공시나 매매를 묻는 질문은 시장 값보다 그 회사 공시가 알맞음
    company_filing = route.stock and (route.advice or '공시' in question)
    if report is not None and default_report and (sectors or route.kind == 'fact') and not company_filing:
        report_evidence = default_chunks(db, report, sectors, user_id)

    # 개념 질문은 질문에 든 단어의 사전 풀이도 근거로 씀
    terms = retriever.glossary_chunks(f'{question} {route.search_query}') if route.kind != 'fact' else []
    if report_evidence:
        # 리포트에는 수치만 있어, 사전 풀이가 없으면 이유를 묻는 질문에 수치만 나열하고 끝남
        result = _report_answer(question, route.search_query, report_evidence + terms, llm, advice=route.advice)
        if result is not None:
            return result
        if route.advice and not default_report:
            return ChatResult(prompts.ADVICE_REFUSAL, 'advice')

    if events is not None:
        return events

    # 열어 본 종목 리포트의 회사는 이름이 같은 다른 회사가 잡히지 않게 종목코드로 먼저 찾음
    corp_code = (about_report_stock and retriever.find_corp(route.stock_code)) or _find_corp(retriever, route)
    # 보도자료 검색용 이름: 질문에 적힌 이름과 정식 회사명 (보도자료마다 '네이버', 'LG화학'처럼 쓰는 이름이 다름)
    official = retriever.corp_name(corp_code) if corp_code else None
    names = tuple(dict.fromkeys(n for n in (route.stock, official) if n and not is_stock_code(n)))
    # 다시 쓴 검색 질문과 원래 질문 둘 다 검색 (분류 LLM이 '코너스톤투자자' 같은 핵심 단어를 빼는 경우 대비)
    vectors = llm.embed(list(dict.fromkeys([route.search_query, question])))
    # 질문에 날짜가 있으면 그 회사의 그날 문서를 따로 검색해 합침 (같은 종류 공시가 많으면 일반 검색 후보에서 밀려남)
    dates = question_dates(question)
    found = merge_results([retriever.search(v, corp_code, SEARCH_LIMIT) for v in vectors]
                          + [retriever.search(v, corp_code, SEARCH_LIMIT, dates) for v in vectors if corp_code and dates]
                          # 회사 없는 질문은 공시를 뺀 검색을 더함 (공시 청크가 후보를 독점해 제도 보도자료가 못 들어오는 것 방지)
                          + [retriever.search(v, None, SEARCH_LIMIT, no_disclosures=True) for v in vectors if not corp_code])
    # 회사 없는 질문은 핵심 단어를 2개 이상 담은 문서도 후보에 넣음 (긴 보도자료 중간의 '담보비율' 같은 단어는 의미 검색이 놓침)
    by_keyword = retriever.keyword_search(vectors[0], route.keywords, SEARCH_LIMIT) if not corp_code else []
    # 보도자료는 회사 코드가 없어 회사로 좁힌 검색에서 빠지므로 회사명으로 따로 찾음
    press = retriever.press_search(vectors[0], names, dates, SEARCH_LIMIT) if names or dates else []
    found = merge_results([found, by_keyword, [] if names else press])
    if route.kind == 'fact':
        # 사실 질문(공시·제도)은 DB 자료로만 답함. 용어 사전 뜻풀이는 순위를 매기기 전에 뺌 (근거 자리를 차지하지 않게)
        found = [c for c in found if not c.source_key.startswith('glossary:')]
    chunks = rerank(found, min_score, fact=route.kind == 'fact', dates=dates,
                    max_disclosures=None if corp_code else MAX_DISCLOSURES_NO_CORP,
                    keyword_ids=frozenset(c.doc_id for c in by_keyword))
    chunks = with_heads(chunks, retriever.head_chunks([c.source_key for c in chunks if c.source_type == 'disclosure']))
    if route.kind != 'fact':
        chunks = merge_glossary(terms, chunks)
    # 회사 공시나 제목이 같은 다른 날짜 보도자료가 순위를 채워 밀려나지 않게, 순위와 따로 골라 사전 근거까지 합친 뒤에 붙임
    chunks = append_new(chunks, rerank(press, min_score, top_k=MAX_MATCHED_PRESS, dates=dates))
    if corp_code and not dates:
        # 회사 공시끼리는 유사도 차이가 작아 답이 든 공시가 밀려남. 핵심 단어를 담은 그 회사 공시를 더함 (날짜가 있으면 그날 문서를 이미 따로 검색)
        by_corp = retriever.corp_keyword_search(vectors[0], corp_code, title_words(route.keywords), SEARCH_LIMIT)
        chunks = append_new(chunks, [c for c in by_corp if c.score >= min_score], limit=MAX_CORP_KEYWORD)
        filings = retriever.filings(corp_code)
        # 같은 건의 정정이 여러 번이면 이전 공시가 순위를 채움. 최신 정정 공시에서 핵심 단어를 담은 청크를 더함
        keys = latest_corrections(filings, chunks)
        if keys:
            chunks = append_new(chunks, retriever.correction_chunks(vectors[0], corp_code, title_words(route.keywords), keys))
        if RECENT_PATTERN.search(question):
            keys = recent_filings(filings, found, asks_any_kind(question, title_words(route.keywords), names))
            chunks = append_new(chunks, retriever.recent_chunks(vectors[0], corp_code, keys))
    if not corp_code:
        # 의미 검색 상위가 관계없는 자료로 차면 핵심 단어를 담은 자료를 1건 보장 (뒤의 '예정' 후속 검색 기준도 이 자료로 잡힘)
        chunks = keyword_anchor(chunks, [c for c in by_keyword if c.score >= min_score], tuple(route.keywords))
        # 기간·경과 질문은 시작·연장·종료 보도가 따로 나와 유사도 상위에 한 건만 들어오기 쉬움. 제목이 같은 주제인 보도자료를 더함
        # 분류 LLM이 사실·개념을 오가도 같게 적용하고, 사전 근거를 합쳐 TOP_K로 자른 뒤에 붙임
        related = retriever.title_search(vectors[0], title_words(route.keywords), SEARCH_LIMIT)
        chunks = topic_extras(chunks, [c for c in related if c.score >= min_score])
        # '예정' 보도자료만 있으면 실제 시행 여부를 모름. 시행·출범 사실은 다른 주제 보도자료 본문 중간에 있어 유사도가 낮음
        followup = scheduled_followup(chunks)
        if followup:
            after, due_dates = followup
            later = retriever.followup_search(vectors[0], title_words(route.keywords), after, due_dates, SEARCH_LIMIT)
            # 예정일 표기까지 맞으면 유사도 기준 없이 인정 (본문 한 문장이라 유사도가 기준 아래로 나옴)
            chunks = topic_extras(chunks, [c for c in later if due_dates or c.score >= min_score], limit=MAX_FOLLOWUPS)

    company = _company_note(route.stock, official)
    if route.advice:
        return _advice(question, route.search_query, chunks, llm, company)

    if chunks:
        raw = llm.complete_json(prompts.ANSWER_SYSTEM,
                                [{'role': 'user', 'content': _user_prompt(question, route.search_query, chunks, company)}],
                                ANSWER_TOKENS)
        citations = valid_citations(raw.get('citations'), len(chunks))
        answer = raw.get('answer') if isinstance(raw.get('answer'), str) else ''
        grounded = bool(answer.strip()) and bool(citations)
        if route.kind == 'fact':
            grounded = grounded and any(is_official(chunks[n - 1]) for n in citations)
        if grounded:
            return ChatResult(answer.strip(), 'answer', source_cards(chunks, citations), cited_keys=cited_keys(chunks, citations))

    if route.kind == 'fact':
        return ChatResult(prompts.NO_EVIDENCE_MESSAGE, 'no_evidence')
    raw = llm.complete_json(prompts.GENERAL_SYSTEM,
                            [{'role': 'user', 'content': route.search_query}], ANSWER_TOKENS)
    answer = raw.get('answer') if isinstance(raw.get('answer'), str) else ''
    if not answer.strip():
        return ChatResult(prompts.NO_EVIDENCE_MESSAGE, 'no_evidence')
    return ChatResult(f'{prompts.GENERAL_NOTICE}\n{answer.strip()}', 'general')


def _carried_over(stock: str | None, question: str, context: list[dict]) -> bool:
    '''종목 리포트를 열고 회사를 적지 않은 질문에 분류 LLM이 앞 대화의 회사를 적었는지. "그 회사"처럼 이어서 물었으면 False'''
    about_open_stock = THIS_STOCK.search(question) or (STOCK_TOPIC.search(question) and not PREVIOUS_LIST.search(question))
    if stock is None or EARLIER_STOCK.search(question) or not about_open_stock:
        return False
    name, asked, earlier = (re.sub(r'\s', '', text).casefold() for text in (stock, question, ' '.join(m['content'] for m in context)))
    return name not in asked and name in earlier


def _asks_report_stock(route: Route, question: str, name: str, code: str) -> bool:
    '''열어 본 종목 리포트의 회사를 묻는 질문인지. 회사명이 없으면 "이 종목" 같은 말로 판단'''
    if route.stock is None:
        return bool(THIS_STOCK.search(question))
    same_name = re.sub(r'\s', '', route.stock).casefold() == re.sub(r'\s', '', name).casefold()
    return same_name or code in (route.stock, route.stock_code) or bool(THIS_STOCK.fullmatch(route.stock))


def _company_values(db: Session, report: Report, raw_route: dict, question: str, opened: Company | None, find_code) -> EventAnswer | None:
    '''회사의 주가와 재무 값. 둘 다 물었으면 이어 붙이고, 하나라도 답할 수 없으면 None'''
    answers = []
    for ask, answer in ((parse_price_filter(raw_route.get('price_filter')), answer_prices),
                        (parse_financial_filter(raw_route.get('financial_filter')), answer_company_financials)):
        if ask is not None:
            ask = with_open_stock(ask, question, opened, THIS_STOCK) if opened else ask
            answers.append(answer(db, report, ask, question, find_code))
    return answers[0] if len(answers) == 1 else join_answers(answers)


def _event_answer(db: Session, report: Report, raw, sectors: list[str], route: Route,
                  about_report_stock: bool, scope: dict) -> ChatResult | None:
    '''분류가 적은 공시 조건으로 조회. 조건이 없거나 표현할 수 없으면 None'''
    filters = parse_event_filter(raw)
    if filters is not None and sectors and filters.sector not in sectors:
        # 산업군을 sectors에만 적었거나 줄여 쓴 경우 sectors의 정식 이름 사용. 2개면 한 번에 조회할 수 없으므로 전체 건수로 답하지 않고 검색으로 진행
        filters = replace(filters, sector=sectors[0]) if len(sectors) == 1 else None
    if filters is None:
        return None
    if report.kind == 'stock' and route.stock and filters.sector is None:
        # 종류를 지정하지 않은 공시 질문은 사건 5종 밖의 공시도 뜻하므로 그 회사의 공시 검색으로 진행
        if not about_report_stock or not raw.get('event_types'):
            return None
        result = answer_stock_events(db, report.stock_code, report.body.get('stock_name') or report.stock_code,
                                     report.base_date, filters)
    else:
        result = answer_events(db, report, filters, **scope)
    return result and list_result(result, report)


def _next_page(db: Session, turn: dict, question: str, user_id: int | None) -> ChatResult | None:
    '''바로 앞 답변의 목록을 이어서 표시. 이어 볼 목록이 아니면 None'''
    if turn['answer_type'] != 'events' or 'more' not in turn or not turn.get('sources'):
        return None
    if not MORE.fullmatch(''.join(question.split())):
        return None
    more = turn['more']
    if more is None:
        return ChatResult(prompts.LIST_END_MESSAGE, 'events', stocks=turn.get('stocks'), period=turn.get('period'))
    try:
        report, _ = load_report(db, more['report_id'], user_id)
    except AppError:  # 그 사이 지워진 리포트
        return None
    kind, offset = more['kind'], more['offset']
    if kind == 'events':
        result = answer_events(db, report, parse_event_filter(more['filter']), offset, more['codes'], more.get('group', WATCHED))
    elif kind == 'stock_events':
        result = answer_stock_events(db, more['code'], more['name'], date.fromisoformat(more['last']),
                                     parse_event_filter(more['filter']), offset)
    elif kind == 'findings':
        result = answer_findings(db, report, parse_finding_filter(more['filter']), offset, more['codes'], more.get('group', WATCHED))
    elif kind == 'rights_burden':
        result = answer_rights_burden(db, report, more['question'], offset)
    else:
        result = recent_stock_disclosures(db, report, offset)
    return result and list_result(result, report)


def _watchlist_codes(db: Session, user_id: int | None, question: str, earlier: str) -> list[str] | None:
    '''질문이 관심 종목으로 범위를 좁혔으면 등록한 종목코드. 관심 종목 질문이 아니면 None'''
    if user_id is None or not (WATCHLIST.search(question)
                               or (EARLIER_LIST.search(question) and WATCHLIST.search(earlier))):
        return None
    return [entry.stock_code for entry in get_watchlist_entries(db, user_id)]


def _find_corp(retriever: Retriever, route: Route) -> str | None:
    '''질문에 적힌 회사명, 별칭 표, LLM이 아는 종목코드 순으로 찾음 (LLM이 적은 코드는 빠지거나 다른 회사 것일 수 있음)'''
    asked = [route.stock, alias_code(route.stock), route.stock_code]
    return next(filter(None, map(retriever.find_corp, filter(None, asked))), None)


def _stock_code(db: Session, retriever: Retriever, route: Route) -> str | None:
    return _listed_code(db, _find_corp(retriever, route))


def _listed_code(db: Session, corp_code: str | None) -> str | None:
    return db.scalar(select(RawCorpCode.stock_code).where(RawCorpCode.corp_code == corp_code)) if corp_code else None


def _report_answer(question: str, search_query: str, chunks: list[Chunk], llm: LLMClient,
                   *, advice: bool) -> ChatResult | None:
    base = prompts.ADVICE_SYSTEM if advice else prompts.ANSWER_SYSTEM
    system = base + prompts.REPORT_RULES
    raw = llm.complete_json(system, [{'role': 'user', 'content': _user_prompt(question, search_query, chunks)}],
                            ANSWER_TOKENS)
    answer = raw.get('answer')
    citations = valid_citations(raw.get('citations'), len(chunks))
    if (not isinstance(answer, str) or not answer.strip() or not citations
            or not numbers_supported(CITATION.sub('', answer), [chunks[n - 1] for n in citations])):
        return None
    text = f'{prompts.ADVICE_NOTICE}\n{answer.strip()}' if advice else answer.strip()
    return ChatResult(text, 'advice' if advice else 'report', source_cards(chunks, citations),
                      cited_keys=[key for key in cited_keys(chunks, citations) if key.isdigit()])


def _web_offered(row, question: str) -> bool:
    turns = state.history(row)
    return bool(turns) and turns[-1]['answer_type'] == 'no_evidence' and turns[-1]['question'] == question


_MD_SOURCE = re.compile(r'\s*\(\[[^\]]*\]\([^)]*\)\)')  # ([사이트](주소)) 출처 표기
_MD_LINK = re.compile(r'\[([^\]]*)\]\([^)]*\)')          # [글](주소) → 글
_MD_BOLD = re.compile(r'\*\*(.+?)\*\*')
_BARE_URL = re.compile(r'\s*\(?https?://[^\s)]+\)?')


# 100만 이상 금액·주식 수: 쉼표 숫자 또는 7자리 이상 숫자 + 원·주. 이미 괄호 안에 병기된 숫자는 제외
_BIG_NUMBER = re.compile(r'(?<![\d,(])(\d{1,3}(?:,\d{3}){2,}|\d{7,})\s?(원|주)')


def korean_amounts(text: str) -> str:
    '''100만 이상 금액·주식 수 앞에 조·억·만 단위 표기를 붙임. 원래 숫자는 괄호에 그대로 남겨 값을 바꾸지 않음'''
    def repl(match: re.Match) -> str:
        digits, unit_word = match.groups()
        n = int(digits.replace(',', ''))
        if n < 10 ** 6:
            return match.group(0)
        parts = []
        for unit, size in (('조', 10 ** 12), ('억', 10 ** 8), ('만', 10 ** 4)):
            if n >= size:
                parts.append(f'{n // size:,}{unit}')
                n %= size
        if n:
            parts.append(f'{n:,}')
        return f'{" ".join(parts)} {unit_word}({digits}{unit_word})'
    return _BIG_NUMBER.sub(repl, text)


def clean_web_text(text: str) -> str:
    '''웹 검색 답변 본문의 출처 링크·주소·굵은 글씨 표시를 지움 (출처는 출처 카드로 표시)'''
    for pattern, repl in ((_MD_SOURCE, ''), (_MD_LINK, r'\1'), (_MD_BOLD, r'\1'), (_BARE_URL, '')):
        text = pattern.sub(repl, text)
    return text.strip()


def _strip_tracking(url: str) -> str:
    '''주소의 utm_* 추적 값 제거 (예: ?utm_source=openai)'''
    parts = urlsplit(url)
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.startswith('utm_')])
    return urlunsplit(parts._replace(query=query))


def web_source_cards(pages: list[dict]) -> list[dict]:
    '''웹 검색 출처 카드. 같은 주소는 한 번, 날짜가 없어 published_at은 빈 문자열'''
    cards, seen = [], set()
    for page in pages:
        url = _strip_tracking(page['url'])
        if url in seen:
            continue
        seen.add(url)
        site = urlsplit(url).netloc
        cards.append({'n': len(cards) + 1, 'source_type': 'web', 'label': SOURCE_LABELS['web'],
                      'title': page.get('title') or site, 'publisher': site, 'published_at': '', 'url': url})
    return cards


def _web_answer(question: str, llm: LLMClient) -> ChatResult:
    '''근거 없음 뒤 웹 검색 답변: 안내 문구 + 정리한 본문 + 웹 출처 카드'''
    text, pages = llm.web_answer(prompts.WEB_SYSTEM, question, ANSWER_TOKENS)
    text = clean_web_text(text)
    if not text:
        raise LLMUnavailable('빈 웹 검색 답변')
    return ChatResult(f'{prompts.WEB_NOTICE}\n{text}', 'web', web_source_cards(pages))


def _glossary_result(rows: list[dict]) -> ChatResult:
    '''사전 직접 답변: 출처 카드는 그 단어의 사전 문서 1장'''
    term = rows[0]['term']
    updated = max((r['updated_at'] for r in rows if r['updated_at']), default=None)
    card = {'n': 1, 'source_type': 'glossary', 'label': SOURCE_LABELS['glossary'], 'title': f'용어 사전: {term}',
            'publisher': GLOSSARY_PUBLISHER, 'published_at': (updated or state.now_utc()).date().isoformat(),
            'url': f'/glossary/{term}'}
    return ChatResult(glossary.glossary_answer(rows), 'answer', [card], term_notes=glossary.term_notes(rows))


def _advice(question: str, search_query: str, chunks, llm: LLMClient, company: str = '') -> ChatResult:
    '''매매 권유 질문: 거절 문구는 항상 맨 앞에 고정, 근거가 있으면 관련 내용만 덧붙임'''
    if not chunks:
        return ChatResult(prompts.ADVICE_REFUSAL, 'advice')
    raw = llm.complete_json(prompts.ADVICE_SYSTEM,
                            [{'role': 'user', 'content': _user_prompt(question, search_query, chunks, company)}], ANSWER_TOKENS)
    citations = valid_citations(raw.get('citations'), len(chunks))
    answer = raw.get('answer') if isinstance(raw.get('answer'), str) else ''
    if not answer.strip() or not citations:
        return ChatResult(prompts.ADVICE_REFUSAL, 'advice')
    return ChatResult(f'{prompts.ADVICE_NOTICE}\n{answer.strip()}', 'advice', source_cards(chunks, citations),
                      cited_keys=cited_keys(chunks, citations))


def cited_keys(chunks, citations: list[int]) -> list[str]:
    '''인용한 근거의 source_key (용어 사전 제외. 회사가 없는 문서는 신호 적립 때 걸러짐)'''
    return list(dict.fromkeys(chunks[n - 1].source_key for n in citations if chunks[n - 1].source_type != 'glossary'))


def _company_note(asked: str | None, official: str | None) -> str:
    '''별칭 표에 있는 이름으로 물었을 때 어느 회사인지 알리는 문구. 표에 없는 이름은 LLM이 준 코드가 틀렸을 수 있어 적지 않음
    - '포스코'로 물으면 이름이 같은 비상장 자회사의 공시를 POSCO홀딩스의 것으로 답하는 경우 방지'''
    if not official or not alias_code(asked) or asked == official:
        return ''
    return (f"\n\n[질문의 회사]\n{official} (질문의 '{asked}'는 이 회사를 가리킴. 제목에 '자회사의 주요경영사항'이 있는 공시는 "
            f'자회사의 내용이므로 질문이 자회사를 물을 때만 씀)')


def _user_prompt(question: str, search_query: str, chunks, company: str = '') -> str:
    # 오늘 날짜: 예정일이 지난 근거를 '예정이다'로 옮기지 않게 함 (ANSWER_SYSTEM 규칙)
    return (f'[오늘]\n{today_kst().isoformat()}\n\n[근거]\n{context_block(chunks)}\n\n[질문]\n{question}'
            f'\n\n[질문 뜻]\n{search_query}{company}')
