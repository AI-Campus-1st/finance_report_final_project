'''저장된 재무 부담 판단에서 근거 경로와 부채비율을 검증'''

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analyst import months_before
from app.chat.events import EventAnswer, disclosure_source, pick_sector
from app.chat.findings import DETAIL_LIMIT_BURDEN, TITLES, details
from app.chat.guard import is_advice_text
from app.models import Report, RuleFinding

BURDEN_MONTHS = 6
BURDEN_TOP = 25
BURDEN_RANK = 0.75
# 산업군 이름에 들어 있지만 그 말만으로는 산업군을 뜻하지 않는 말
COMMON_WORDS = {'및', '기업', '서비스', '제품', '장비', '부품', '전기', '기초', '복합'}
WORD_END = r'(?=$|[^가-힣A-Za-z0-9]|에|의|은|는|이|가|과|와|나|도|랑|주|사|쪽|산업|업종|업계|섹터|분야|회사|기업|종목|관련)'
SECTOR_WORD = re.compile(r'([가-힣A-Za-z0-9]{2,})\s*(?:산업군|산업|업종|업계|섹터)')
# '산업군' 앞에 있어도 산업군 이름이 아닌 말: 열어 둔 산업군을 가리키는 말과 '냈고 산업군 상위 25%'의 '냈고' 같은 말
NOT_SECTOR = re.compile(r'해당|현재|동일|동종|소속|최근|오늘|리포트|공시|유상증자|부채비율|재무부담|부담|.*(?:고|며|은|는|을|를|의|에서|으로|면서)')


def iso_date(value) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def receipt_date(receipt) -> date | None:
    return iso_date(receipt[:8]) if isinstance(receipt, str) and re.fullmatch(r'\d{14}', receipt) else None


def verified_sources(row: RuleFinding, rights: list[dict]) -> list[dict]:
    '''동일 회사의 공시 두 경로, 공개일, 재무 입력과 비율 일치 확인'''
    values = row.values
    if (values.get('funding_months') != BURDEN_MONTHS or values.get('rank_threshold') != BURDEN_RANK
            or not BURDEN_RANK < values.get('rank_fraction', 0) <= 1):
        return []
    inputs = values.get('debt_inputs', {})
    if inputs.keys() != {'liabilities', 'equity'}:
        return []
    liabilities, equity = inputs['liabilities'], inputs['equity']
    if (not liabilities.get('currency') or liabilities['currency'] != equity.get('currency')
            or liabilities.get('fs_div') not in ('CFS', 'OFS') or liabilities['fs_div'] != equity.get('fs_div')):
        return []

    usable = {e['rcept_no']: e for e in row.evidence if e.get('type') == 'disclosure'
              and e.get('role') == 'financial' and e.get('stock_code') == row.stock_code
              and (published := receipt_date(e.get('rcept_no'))) and published <= row.base_date}
    receipts = list(dict.fromkeys(item.get('rcept_no') for item in (liabilities, equity)))
    if any(receipt not in usable for receipt in receipts):
        return []
    try:
        liability_amount, equity_amount = (Decimal(item['amount']) for item in (liabilities, equity))
        if not (liability_amount.is_finite() and equity_amount.is_finite()):
            return []
        if equity_amount <= 0:
            if not values.get('capital_impaired') or values.get('debt_ratio') is not None:
                return []
        elif (values.get('capital_impaired') or values.get('debt_ratio') is None
                or abs(liability_amount * 100 / equity_amount - Decimal(str(values['debt_ratio']))) > Decimal('0.005000001')):
            return []
    except (InvalidOperation, TypeError, KeyError):
        return []

    start = months_before(row.filing_date, BURDEN_MONTHS)
    funding = [e for e in rights if e.get('type') == 'disclosure' and e.get('role') == 'funding'
               and e.get('stock_code') == row.stock_code
               and (day := iso_date(e.get('event_date'))) and start < day <= row.filing_date
               and (published := receipt_date(e.get('rcept_no'))) and published <= row.filing_date]
    if not funding:
        return []
    return [max(funding, key=lambda e: (e['event_date'], e['rcept_no'])), *(usable[key] for key in receipts)]


def rights_burden_snapshot(db: Session, report: Report) -> dict | None:
    '''챗봇·관계 보기에서 같은 시세일·공시일의 검증된 경로 조회'''
    raw_date = report.body.get('filing_date')
    filing = iso_date(raw_date) if raw_date is not None else report.base_date
    if filing is None or filing > report.report_date:
        return None
    rows = db.scalars(select(RuleFinding).where(
        RuleFinding.rule == 'financial_burden', RuleFinding.base_date == report.base_date,
        RuleFinding.filing_date == filing, RuleFinding.sector_name == report.sector_name,
        RuleFinding.stock_code.is_not(None),
    ).order_by(RuleFinding.seq)).all()
    if not rows:
        return None
    matches, incomplete = [], 0
    for row in rows:
        rights = [e for e in row.evidence if e.get('event_type') == '유상증자']
        if not rights:
            continue
        evidence = verified_sources(row, rights)
        if not evidence:
            incomplete += 1
            continue
        matches.append({'stock_code': row.stock_code, 'stock_name': row.stock_name,
                        'fiscal_year': row.values['fiscal_year'], 'balance_date': row.values.get('balance_date'),
                        'debt_ratio': row.values['debt_ratio'],
                        'capital_impaired': row.values['capital_impaired'], 'debt_inputs': row.values['debt_inputs'],
                        'evidence': evidence})

    keys = list(dict.fromkeys(e['rcept_no'] for item in matches for e in item['evidence']))
    titles = dict(db.execute(TITLES, {'keys': keys}).all()) if keys else {}
    for item in matches:
        item['evidence'] = [{**e, 'title': (titles.get(e['rcept_no']) or '').strip() or (
            '유상증자 공시' if e['role'] == 'funding' else '재무제표 근거')} for e in item['evidence']]
    return {'filing_date': filing.isoformat(), 'matches': matches, 'incomplete_count': incomplete}


def asked_sectors(question: str, names: list[str]) -> list[str] | None:
    '''질문에 적은 산업군. 적지 않았으면 빈 목록, 적었지만 하나로 정할 수 없으면 None'''
    found, rest = [], question
    for name in names:
        rest, count = re.subn(r'\s*'.join(map(re.escape, ''.join(name.split()))), ' ', rest)
        if count:
            found.append(name)
    for word in {w for name in names for w in name.split()} - COMMON_WORDS:
        if re.search(rf'(?<![가-힣A-Za-z0-9]){re.escape(word)}{WORD_END}', rest, re.IGNORECASE):
            matched = [name for name in names if word in name.split()]
            if len(matched) > 1:
                return None
            found += matched
    if not found:
        for word in SECTOR_WORD.findall(rest):
            if not NOT_SECTOR.fullmatch(word):
                name = pick_sector(names, word)
                if name is None:
                    return None
                found.append(name)
    return list(dict.fromkeys(found))


def answer_rights_burden(db: Session, report: Report | None, question: str) -> EventAnswer | None:
    compact = ''.join(question.split())
    if ('유상증자' not in compact or not re.search('재무부담|부채비율', compact)
            or not re.search('회사|기업|종목|어디|몇곳|몇개', compact)
            or re.search('전환사채|무상증자|대신|제외|때문|이유|왜|이회사|이종목', compact)
            or is_advice_text(question)):
        return None
    if re.search(r'유상증자(?:공시)?(?:이후|후|이전|전)|부채비율(?:의)?(?:변화|증가|감소|추이)', compact):
        return EventAnswer('이 조회는 유상증자 공시 여부와 최근 정기보고서의 부채비율 조건을 함께 확인해요. 유상증자 전후의 부채비율 변화는 확인할 수 없어요.', [], [])
    if report is None or report.kind == 'stock':
        return EventAnswer('이 질문은 산업군 리포트에서 확인할 수 있어요. 산업군을 선택해 주세요.', [], [])

    market = report if report.kind == 'market' else db.scalar(
        select(Report).where(Report.kind == 'market', Report.report_date == report.report_date,
                             Report.base_date == report.base_date))
    names = [s['sector_name'] for s in market.body.get('sectors', [])] if market else []
    if report.sector_name and report.sector_name not in names:
        names.append(report.sector_name)
    matched = asked_sectors(question, names)
    if matched is None:
        return EventAnswer('어느 산업군인지 확인하지 못했어요. 산업군 하나를 화면에 나온 이름으로 적어 주세요.', [], [])
    if len(matched) > 1:
        return EventAnswer('한 번에 산업군 하나만 확인할 수 있어요.', [], [])
    sector = matched[0] if matched else report.sector_name
    if not sector:
        return EventAnswer('비교할 산업군 이름을 적거나 해당 산업군 리포트에서 물어봐 주세요.', [], [])
    if report.kind != 'sector' or report.sector_name != sector:
        report = db.scalar(select(Report).where(
            Report.kind == 'sector', Report.sector_name == sector,
            Report.report_date == report.report_date, Report.base_date == report.base_date,
        ))
    snapshot = rights_burden_snapshot(db, report) if report else None
    if sector == '금융':
        return EventAnswer(f'{sector}에는 현재 부채비율 기반 재무 부담 규칙을 적용하지 않아요.', [], [])
    if snapshot is None:
        return EventAnswer(f'{sector}의 해당 기준일 리포트에 연결된 유상증자·재무 부담 근거가 없어요.', [], [])
    if re.search(
        r'\d+년|\d+주|\d+일(?:간|전|후)?|\d+개월(?:전|후)|올해|작년|지난달|지난분기'
        r'|부채비율(?:이|은)?[+-]?\d+(?:\.\d+)?%|하위', compact,
    ):
        return EventAnswer('저장된 리포트 기준일과 재무 부담 규칙의 조건으로만 확인할 수 있어요.', [], [])
    months = re.findall(r'(\d+)개월', compact)
    ranks = re.findall(r'상위(\d+(?:\.\d+)?)(?:%|퍼센트)', compact)
    if (any(int(n) != BURDEN_MONTHS for n in months)
            or any(float(n) != BURDEN_TOP for n in ranks)):
        return EventAnswer(
            f'이 리포트에서 확인할 수 있는 조건은 최근 {BURDEN_MONTHS}개월 유상증자와 '
            f'산업군 부채비율 상위 {BURDEN_TOP}%예요.', [], [],
        )

    matches = snapshot['matches']
    lines = [
        f'{sector}에서 공시 기준일 {snapshot["filing_date"]}까지 최근 {BURDEN_MONTHS}개월에 '
        f'유상증자 공시가 있고 산업군 부채비율 상위 {BURDEN_TOP}% 기준에 해당하는 '
        f'회사는 {len(matches)}곳이에요.',
    ]
    if any(item['capital_impaired'] for item in matches):
        lines.append('자본총계가 0 이하인 회사는 기존 재무 부담 규칙에 따라 자본잠식으로 따로 표시해요.')
    if snapshot['incomplete_count']:
        lines.append(f'재무 근거를 연결하지 못한 {snapshot["incomplete_count"]}곳은 집계에서 제외했어요.')
    if len(matches) > DETAIL_LIMIT_BURDEN:
        lines.append(f'먼저 {DETAIL_LIMIT_BURDEN}곳의 근거를 표시했어요. 전체 근거는 리포트 관계 보기에서 확인할 수 있어요.')

    sources, keys = [], []
    for item in matches[:DETAIL_LIMIT_BURDEN]:
        [debt] = details('financial_burden', item)
        lines.append(f'- {item["stock_name"]} · {item["balance_date"] or f'{item["fiscal_year"]}년'} {debt}')
        for evidence in item['evidence']:
            receipt = evidence['rcept_no']
            if receipt in keys:
                continue
            keys.append(receipt)
            label = '유상증자 공시' if evidence['role'] == 'funding' else '재무제표 근거'
            card = disclosure_source(len(keys), receipt, evidence['title'], receipt_date(receipt).isoformat())
            sources.append({**card, 'label': label})
    return EventAnswer('\n'.join(lines), sources, keys)
