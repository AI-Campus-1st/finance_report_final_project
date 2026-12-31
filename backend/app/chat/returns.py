'''공시 뒤 주가를 묻는 질문에 계산해 둔 과거 수익률(`event_returns`)로 답변 작성

- 회사를 지정하지 않은 질문만 사용. 값은 종목 리포트의 비슷한 사례와 같은 계산
- 이유, 원리, 계산 방법을 묻는 질문은 용어 사전과 문서 검색으로 진행
'''

import re

from sqlalchemy.orm import Session

from app.chat.events import EventAnswer, event_labels
from app.event_returns import NOTICE, summarize_periods
from app.models import Report

KINDS = (('유상증자', '유상증자'), ('전환사채', '전환사채'), ('최대주주변경', r'최대주주(?:가|의)?(?:변경|바뀐|바뀌)'),
         ('감자', r'(?<![가-힣])감자|무상감자|유상감자'), ('회사분할', '회사분할|인적분할|물적분할'))
AFTER = re.compile(r'뒤|이후|(?:공시|발표|결정|발행|증자|사채|감자|분할|변경)후|후에|나서|나면|하면|한다음')
PRICE = re.compile(r'주가|수익률|주식가격')
OTHER = re.compile(r'왜|이유|때문|원리|영향|계산|방법|공식|이론|발행가|기준가|권리락|할인|부채비율|어디|어느|목록'
                   r'|(?:회사|기업|종목)들?(?:을|를|만|도)?(?:알려|보여|찾아|골라)|\d+년|\d+월|지난달|올해|작년')


def asked_kinds(question: str) -> list[str]:
    '''공시 뒤 주가를 묻는 질문이면 공시 종류, 아니면 빈 목록'''
    compact = ''.join(question.split())
    if not AFTER.search(compact) or not PRICE.search(compact) or OTHER.search(compact):
        return []
    # '감자' 앞 글자를 확인하므로 띄어쓰기를 유지한 질문도 함께 확인
    return [kind for kind, words in KINDS if re.search(words, question) or re.search(words, compact)]


def answer_event_returns(db: Session, report: Report, question: str) -> EventAnswer | None:
    '''공시 종류별 과거 수익률 중앙값. 계산해 둔 값이 없으면 None'''
    kinds = asked_kinds(question)
    if not kinds:
        return None
    periods = summarize_periods(db, kinds, report.base_date)
    lines = []
    for kind in kinds:
        if not periods[kind]:
            continue
        lines.append(f'과거 {event_labels((kind,))} 공시 뒤의 주가 수익률 중앙값이에요.')
        lines += [f'- {p.days}거래일 뒤: 공시 종목 {p.stock_median:+.2f}%, 같은 기간 비교 종목 {p.control_median:+.2f}% ({p.sample_count:,}건)'
                  for p in periods[kind]]
    if not lines:
        return None
    lines.append(f'전체 산업군의 공시 중 {report.base_date}까지 기간이 끝난 것만 계산했어요. '
                 '비교 종목은 같은 기간의 KOSPI·KOSDAQ 종목이에요.')
    lines.append(f'{NOTICE}.')
    return EventAnswer('\n'.join(lines), [], [])
