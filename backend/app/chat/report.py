'''저장된 리포트의 근거 청크와 답변 수치 검사'''

import json
import re
from datetime import date
from decimal import Decimal
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from app.activity import today_kst
from app.chat.retrieval import Chunk
from app.models import Report, ReportClaim
from app.report_detail import load_report
from app.reports import latest_report

# 분석 항목의 이름. event_surge는 지난 리포트에만 있음. 리포트에는 규칙마다 일부 대상만 저장하므로 전체 개수를 근거에 함께 적을 때 사용
LIST_NAMES = {
    'sector_move': '함께 움직인 산업군', 'stock_move': '산업군보다 크게 움직인 종목', 'event_surge': '평소보다 늘어난 공시(산업군과 공시 종류별)',
    'opinion_gap': '증권사 의견과 흐름이 다른 대상', 'financial_burden': '부채비율이 높고 자금 조달 공시를 낸 회사',
    'earnings_turn': '영업이익이 흑자나 적자로 바뀐 회사', 'audit_risk': '감사보고서에 주의할 내용이 있는 회사',
    'listing_risk': '공시로 볼 때 상장 유지 여부를 확인해야 하는 회사',
}
PERIOD_RETURN = re.compile(r'최근 \d+개월 수익률 ')
MAX_SECTORS = 2  # 리포트를 열지 않은 질문에 함께 쓰는 산업군 리포트 수
RECEIPT = re.compile(r'[0-9]{14}')
DATE = re.compile(r'(?<!\d)(\d{4})(?:-|년\s*)(\d{1,2})(?:-|월\s*)(\d{1,2})(?:일)?(?!\d)')
MONTH_DAY = re.compile(r'(?<!\d)(\d{1,2})월\s*(\d{1,2})일')
NUMBER = re.compile(r'(?<!\d)([+\-−]?\d[\d,]*(?:\.\d+)?)\s*(%p|%|개월|년|월|일|조|억|만|원|주|건|곳|개|배)?')
# '0.007%p 내렸고'처럼 숫자 바로 뒤에서 방향을 적은 말. '3.456%로 내렸어요'는 내린 뒤의 값이므로 제외
FALL = re.compile(r'\s*(?:정도|가량|만큼|씩|나|의)?\s*(?:더\s*)?'
                  r'(?:하락|내렸|내려|내린|내리|내림|떨어|빠졌|빠진|낮|감소|줄었|줄어|줄인|줄고|'
                  r'약했|약한|약하|약세|부진|저조|밀렸|밀려|밀린|뒤처|뒤졌|뒤떨|밑돌|하회)')
# '0.007%p, 10년은 0.018%p 내렸어요'처럼 뒤 숫자와 방향을 함께 쓰는 나열
LISTED = re.compile(r'\s*(?:,|·|와|과|및)[^.\n]{0,20}')


def parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return None


def list_ranges(claims: list[ReportClaim]) -> list[str]:
    '''분석 항목별로 근거에 적힌 대상이 전체인지 일부인지 알리는 줄'''
    lines = []
    for claim in claims:
        name, total, items = LIST_NAMES.get(claim.rule), claim.values.get('count'), claim.values.get('items')
        if name and isinstance(total, int) and isinstance(items, list) and items:
            # '나머지 2개'처럼 답해도 숫자 검사를 통과하도록 나머지 개수도 표시
            shown = (f'{total}개를 모두 표시' if total <= len(items) else
                     f'{total}개 중 {len(items)}개만 표시. 나머지 {total - len(items)}개는 리포트에 없음')
            lines.append(f'목록 범위: {name} 전체 {shown}')
    return lines


def day_extremes(sectors: list[dict]) -> list[str]:
    '''하루 중앙값이 가장 높은 산업군과 가장 낮은 산업군. 순위 줄만으로는 마지막 순위를 다르게 읽는 답변이 있어 따로 표시'''
    medians = {s['sector_name']: s['median_1d'] for s in sectors if s.get('median_1d') is not None}
    if not medians:
        return []
    return [f'하루 중앙값이 가장 {label} 산업군: {", ".join(n for n, v in medians.items() if v == value)} {value:+.2f}%'
            for label, value in (('높은', max(medians.values())), ('낮은', min(medians.values())))]


def evidence_facts(report: Report, target: str) -> list[str]:
    '''리포트에 저장된 사실 중 다른 뜻으로 읽힐 수 있는 문장을 고쳐 씀

    - 산업군 수익률: 회사의 수익률로 읽지 않게 산업군 이름을 붙임
    - 금리: 변화 폭만 답하지 않게 직전 값과 현재 값을 함께 표시
    '''
    rates = (report.body.get('market') or {}).get('rates') or []
    lines = []
    for fact in report.body['facts']:
        rate = next((r for r in rates if fact.startswith(f'{r["name"]} 금리 ') and r.get('change') is not None), None)
        if rate:
            value, change = Decimal(str(rate['value'])), Decimal(str(rate['change']))
            fact = f'{rate["name"]} 금리: 직전 발표일 {value - change:.3f}% → {rate["date"]} {value:.3f}% ({change:+.3f}%p)'
        elif report.kind == 'sector' and PERIOD_RETURN.match(fact):
            fact = f'{target} 산업군의 {fact}'
        lines.append(fact)
    return lines


def report_chunks(report: Report, claims: list[ReportClaim]) -> list[Chunk]:
    '''답변에 쓸 사실과 원문. 사실을 저장하지 않은 리포트는 기존 검색으로 연결'''
    facts = report.body.get('facts')
    if not isinstance(facts, list) or not facts:
        return []
    chunks: list[Chunk] = []

    def add(kind, key, content, title, published, url='', publisher=None):
        chunks.append(Chunk(len(chunks) + 1, kind, key, content, title, url, published, publisher, 1.0))

    opinions = report.body.get('analyst', [])
    # 리포트 여러 건을 함께 근거로 쓸 때 어느 대상의 값인지 구분
    target = report.body.get('stock_name') or report.sector_name or '시장 전체'
    lines = [f'대상: {target}', f'시세 기준일 {report.base_date}', *evidence_facts(report, target),
             *day_extremes(report.body.get('sectors') or []), *list_ranges(claims)]
    if report.kind == 'sector':
        lines.insert(1, f'아래에 나온 회사는 모두 {target} 산업군 소속')
    if opinions:
        lines.append(f'제3자 증권사 의견: {json.dumps(opinions, ensure_ascii=False)}')
    add('report', f'report:{report.report_id}', '\n'.join(lines), report.headline, report.report_date)

    for claim in claims:
        for evidence in claim.evidence:
            key = evidence.get('rcept_no') or ''
            if evidence.get('type') != 'disclosure' or not RECEIPT.fullmatch(key):
                continue
            title = evidence.get('title') or '공시'
            filed = parse_date(f'{key[:4]}-{key[4:6]}-{key[6:8]}')
            if filed:
                add('disclosure', key, claim.text, title, filed,
                    f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={key}', 'DART')

    for issue in report.body.get('issues', []):
        for source in issue.get('sources', []):
            url = source.get('url') or ''
            try:
                parsed = urlsplit(url)
            except ValueError:
                continue
            if parsed.scheme not in ('https', 'http') or not parsed.hostname:
                continue
            add('web', url, issue['text'], source['title'], parse_date(source.get('published_at') or ''),
                url, source.get('publisher'))

    return chunks


def sector_names(market: Report) -> list[str]:
    return [s['sector_name'] for s in market.body.get('sectors', [])]


def parse_sectors(raw, names: list[str]) -> list[str]:
    '''분류 결과 중 시장 리포트에 있는 산업군만 인정'''
    if not isinstance(raw, list):
        return []
    found = [name.strip() for name in raw if isinstance(name, str) and name.strip() in names]
    return list(dict.fromkeys(found))[:MAX_SECTORS]


def default_chunks(db: Session, market: Report, sectors: list[str], user_id: int) -> list[Chunk]:
    '''리포트를 열지 않은 질문의 근거. 산업군 리포트를 앞에 두고, 없는 산업군은 시장 리포트의 순위로 답함'''
    today = today_kst()
    reports = [report for name in sectors if (report := latest_report(db, today, name))]
    return [chunk for report in [*reports, market]
            for chunk in report_chunks(*load_report(db, report.report_id, user_id))]


def number_values(text: str) -> set[tuple]:
    '''날짜는 한 항목으로 묶고 수치의 부호와 단위를 유지. 연도 없는 날짜는 월·일만, 회사 수의 '곳'은 '개'로 비교'''
    dates = set()
    for value in DATE.finditer(text):
        year, month, day = (int(part) for part in value.groups())
        dates |= {(year, month, day), (month, day)}
    rest = DATE.sub(' ', text)
    dates.update((int(month), int(day)) for month, day in MONTH_DAY.findall(rest))
    values = set()
    for digits, unit in NUMBER.findall(MONTH_DAY.sub(' ', rest)):
        value = Decimal(digits.replace(',', '').replace('−', '-'))
        values.add((value, '개' if unit == '곳' else unit))
    return dates | values


def directed_values(text: str) -> set[tuple]:
    '''부호 없이 하락으로 적은 비율은 음수로 바꾼 수치. 나머지는 number_values와 같음'''
    rates = [m for m in NUMBER.finditer(text) if m.group(2) in ('%', '%p')]
    falling = [False] * len(rates)
    for i in reversed(range(len(rates))):
        rate, following = rates[i], rates[i + 1] if i + 1 < len(rates) else None
        if rate.group(1)[0] in '+-−':
            continue
        if FALL.match(text, rate.end()):
            falling[i] = True
        elif following and following.group(2) == rate.group(2):
            falling[i] = falling[i + 1] and bool(LISTED.fullmatch(text, rate.end(), following.start()))
    for rate, falls in reversed(list(zip(rates, falling))):
        if falls:
            text = f'{text[:rate.start()]}-{text[rate.start():]}'
    return number_values(text)


def numbers_supported(answer: str, chunks: list[Chunk]) -> bool:
    '''인용한 근거에 있는 수치만 허용. 하락으로 적은 비율은 근거에서도 하락이어야 함'''
    allowed = set()
    for chunk in chunks:
        published = chunk.published_at or ''
        text = f'{published}\n{chunk.title}\n{chunk.content}'
        allowed |= number_values(text) | directed_values(text)
    return directed_values(answer) <= allowed
