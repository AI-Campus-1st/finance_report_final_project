'''챗봇 API 요청·응답 형식'''

from pydantic import BaseModel


class ChatIn(BaseModel):
    # 길이는 서비스(service.ask)가 앞뒤 공백을 지운 뒤 확인: 빈 질문 EMPTY_QUESTION, 500자 초과 QUESTION_TOO_LONG
    question: str
    report_id: int | None = None
    web_search: bool = False  # 근거 없음 답변의 [일반 정보 찾아보기] 버튼 요청 (CHT-02)


class SourceCard(BaseModel):
    n: int                    # LLM에 넘긴 근거 번호
    source_type: str          # glossary / disclosure / press / web
    label: str                # 용어 사전 / 공시 / 보도자료 / 웹 검색
    title: str
    publisher: str | None
    published_at: str         # 웹 검색 출처는 날짜가 없어 빈 문자열
    url: str


class PageLink(BaseModel):
    '''앱 안의 화면 링크 (종목 리포트, 산업군)'''
    label: str
    path: str


class TermNote(BaseModel):
    '''사전 직접 답변의 보조 정보 (답변 아래 회색 글씨)'''
    term: str
    english: str | None
    category: str
    subcategory: str | None


class ChatOut(BaseModel):
    answer: str
    answer_type: str          # answer / general / no_evidence / web / advice / off_topic / app_help / links
    sources: list[SourceCard]
    links: list[PageLink] = []  # 화면을 띄워 달라는 질문, 주가와 금융 일정 답변에만 값이 있음
    term_notes: list[TermNote] = []  # 사전으로 바로 답한 경우에만 값이 있음
    remaining_today: int


class ChatTurn(BaseModel):
    question: str
    answer: str
    answer_type: str
    sources: list[SourceCard]
    links: list[PageLink] = []
    term_notes: list[TermNote] = []  # 이 항목이 생기기 전 대화는 빈 배열
    at: str
