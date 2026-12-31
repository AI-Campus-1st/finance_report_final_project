'''저장된 판단(`rule_findings`)에서 조건에 맞는 회사를 찾아 답변 작성

- 질문 분류 LLM은 조건만 고르고, 회사 수와 목록은 이 파일이 작성
- 같은 규칙의 조건은 하나라도 해당하면 포함 (의견거절 또는 한정), 다른 규칙의 조건은 모두 해당해야 포함 (감사 위험 + 재무 부담)
- 리포트에 대상이 최대 5개만 저장되는 규칙 중 회사가 많은 4개만 사용
'''

from collections import Counter
from dataclasses import dataclass
from datetime import date

from sqlalchemy import bindparam, func, select, text
from sqlalchemy.orm import Session

from app.chat.events import NEXT_PAGE, WATCHED, EventAnswer, disclosure_source, match_sector, rest_line, scope_name
from app.models import Report, RuleFinding

WHOLE = '전체'


def has_reason(kind):
    return lambda values: any(reason['kind'] == kind for reason in values['reasons'])


# 조건 이름: (규칙, 계산 값의 조건). 값의 조건이 없으면 규칙에 해당하는 회사 전체
CONDITIONS = {
    '재무 부담': ('financial_burden', None),
    '감사 위험': ('audit_risk', None),
    '의견거절': ('audit_risk', lambda v: '의견거절' in v['opinions']),
    '부적정': ('audit_risk', lambda v: '부적정' in v['opinions']),
    '한정': ('audit_risk', lambda v: '한정' in v['opinions']),
    '계속기업 불확실성': ('audit_risk', lambda v: v['going_concern']),
    '실적 전환': ('earnings_turn', None),
    '흑자 전환': ('earnings_turn', lambda v: v['turn'] == '흑자 전환'),
    '적자 전환': ('earnings_turn', lambda v: v['turn'] == '적자 전환'),
    '상장 위험': ('listing_risk', None),
    **{kind: ('listing_risk', has_reason(kind)) for kind in ('상장폐지', '회생절차', '횡령·배임', '불성실공시')},
}
RULE_NAMES = {rule: name for name, (rule, test) in CONDITIONS.items() if test is None}
DETAIL_LIMIT, DETAIL_LIMIT_BURDEN = 10, 5  # 값과 출처를 표시할 회사 수. 재무 부담은 회사마다 출처가 2개라 줄임
NAME_LIMIT = 60  # 전체 산업군에서 회사 이름을 모두 적는 최대 수. 넘으면 산업군별 회사 수로 대신함
TITLES = text('SELECT rcept_no, report_nm FROM raw_disclosures WHERE rcept_no IN :keys').bindparams(
    bindparam('keys', expanding=True))


@dataclass(frozen=True)
class FindingFilter:
    sector: str | None  # None이면 열어 본 리포트의 산업군
    conditions: tuple[str, ...]

    def raw(self) -> dict:
        return {'sector': self.sector, 'conditions': list(self.conditions)}


def parse_finding_filter(raw) -> FindingFilter | None:
    '''허용한 항목만 읽고 형식이 맞지 않으면 사용하지 않음'''
    if not isinstance(raw, dict) or raw.keys() - {'sector', 'conditions'}:
        return None
    sector, names = raw.get('sector'), raw.get('conditions')
    if (sector is not None and not isinstance(sector, str)) or not isinstance(names, list) or not names:
        return None
    if any(not isinstance(name, str) or name.strip() not in CONDITIONS for name in names):
        return None
    return FindingFilter((sector or '').strip() or None, tuple(dict.fromkeys(name.strip() for name in names)))


def snapshot_filing_date(db: Session, report: Report) -> date | None:
    '''리포트와 같은 계산으로 저장한 판단의 공시 기준일. 공시 기준일이 없는 리포트는 시세 기준일이 같은 마지막 판단'''
    query = select(func.max(RuleFinding.filing_date)).where(RuleFinding.base_date == report.base_date)
    if filing := report.body.get('filing_date'):
        try:
            query = query.where(RuleFinding.filing_date == date.fromisoformat(filing))
        except (TypeError, ValueError):
            return None
    return db.scalar(query)


def details(rule: str, values: dict) -> list[str]:
    if rule == 'audit_risk':
        return [*values['opinions'], *(['계속기업 불확실성'] if values['going_concern'] else [])]
    if rule == 'earnings_turn':
        return [f'영업이익 {values["turn"]}']
    if rule == 'listing_risk':
        return [*(reason['stage'] for reason in values['reasons']), *(['거래 없음'] if values['not_traded'] else [])]
    return ['자본잠식' if values['capital_impaired'] else f'부채비율 {values["debt_ratio"]:,.2f}%']


def labels(rule: str, values: dict) -> list[str]:
    '''회사 수를 셀 구분. 상장 위험은 단계나 비율 대신 사유의 종류로 셈'''
    return [reason['kind'] for reason in values['reasons']] if rule == 'listing_risk' else details(rule, values)


def receipts(finding: RuleFinding) -> list[tuple[str, str]]:
    '''(접수번호, 제목이 없을 때 쓸 이름). 재무 부담은 정기보고서와 가장 늦은 자금 조달 공시, 상장 위험은 사유마다 1건'''
    filed = [e for e in finding.evidence if e.get('type') == 'disclosure' and e.get('rcept_no')]
    if finding.rule == 'listing_risk':
        return [(e['rcept_no'], e.get('title') or '공시') for e in filed]
    found = [(e['rcept_no'], finding.values.get('report_name') or '사업보고서') for e in filed if not e.get('event_type')][:1]
    funding = max((e for e in filed if e.get('event_type')), key=lambda e: e['rcept_no'], default=None)
    return found + ([(funding['rcept_no'], f'{funding["event_type"]} 공시')] if funding else [])


def answer_findings(db: Session, report: Report, filters: FindingFilter, offset: int = 0,
                    codes: list[str] | None = None, group: str = WATCHED) -> EventAnswer | None:
    '''조건에 맞는 회사의 수, 목록, 출처. 리포트 기준일의 판단이 저장돼 있지 않으면 None

    offset은 이어 보기의 시작 위치, codes는 관심 종목이나 앞 답변의 회사로 좁힐 때만 사용'''
    filing = snapshot_filing_date(db, report)
    if filing is None:
        return None
    sector = None if filters.sector == WHOLE else filters.sector or (report.sector_name if codes is None else None)
    if sector is not None and (sector := match_sector(db, report.base_date, sector)) is None:
        return None

    asked: dict[str, list[str]] = {}  # 규칙별 조건 이름
    for name in filters.conditions:
        asked.setdefault(CONDITIONS[name][0], []).append(name)
    query = select(RuleFinding).where(RuleFinding.base_date == report.base_date, RuleFinding.filing_date == filing,
                                      RuleFinding.rule.in_(asked), RuleFinding.stock_code.is_not(None))
    snapshot = db.scalars(query.order_by(RuleFinding.seq)).all()
    companies: dict[str, dict[str, RuleFinding]] = {}
    for row in snapshot:
        tests = [CONDITIONS[name][1] for name in asked[row.rule]]
        if codes is not None and row.stock_code not in codes:
            continue
        if (sector is None or row.sector_name == sector) and any(test is None or test(row.values) for test in tests):
            companies.setdefault(row.stock_code, {})[row.rule] = row
    matched = [rows for rows in companies.values() if len(rows) == len(asked)]
    stocks = [code for code, rows in companies.items() if len(rows) == len(asked)]

    every = ' 모두' if len(asked) > 1 else ''
    lines = [f'{scope_name(sector, codes, group)}에서 아래 조건에{every} 해당하는 회사는 {len(matched)}곳이에요.']
    for rule, names in asked.items():
        part = '' if RULE_NAMES[rule] in names else f' 중 {" 또는 ".join(names)}'
        criteria = next((row.criteria for row in snapshot if row.rule == rule), None)
        lines.append(f'조건: {RULE_NAMES[rule]}{part}' + (f' ({criteria})' if criteria else ''))
    used = dict.fromkeys(row.values.get('report_name') or f'{row.values["fiscal_year"]}년 사업보고서'
                         for row in snapshot if row.values.get('fiscal_year'))  # 규칙마다 사용한 보고서가 다를 수 있음
    lines.append(f'기준: {"".join(f"{name}, " for name in used)}시세 {report.base_date}, 공시 {filing}')
    if 'audit_risk' in asked:
        lines.append('감사의견을 확인할 수 없는 회사는 세지 않았어요.')
    if not matched:
        return EventAnswer('\n'.join(lines), [], [], stocks=[])

    if len(asked) == 1 and not offset:
        [rule] = asked
        counts = Counter(label for rows in matched for label in labels(rule, rows[rule].values)) if rule != 'financial_burden' else {}
        if len(counts) > 1:
            overlap = ' (한 회사가 여러 항목에 해당할 수 있어요)' if sum(counts.values()) > len(matched) else ''
            lines.append('구분: ' + ', '.join(f'{label} {n}곳' for label, n in counts.most_common()) + overlap)

    halted = sum(bool(rows['listing_risk'].values['not_traded']) for rows in matched if 'listing_risk' in rows)
    if halted and not offset:
        lines.append(('모두' if halted == len(matched) else f'이 중 {halted}곳은') + ' 시세 기준일에 거래가 없었어요. 거래가 정지됐을 수 있어요.')

    changed = [rows['earnings_turn'].stock_name for rows in matched
               if 'earnings_turn' in rows and rows['earnings_turn'].values.get('reclassified')]
    if changed and not offset:
        lines.append(f'손익 재분류 영향이 있는 {len(changed)}곳: {", ".join(changed)}. 비용이나 사업을 다시 분류하면서 '
                     '흑자와 적자가 달라졌을 수 있어 공시 원문을 함께 확인해 주세요.')

    limit = NEXT_PAGE if offset else DETAIL_LIMIT_BURDEN if 'financial_burden' in asked else DETAIL_LIMIT
    shown = min(offset + limit, len(matched))
    if offset:
        lines.append(f'이 중 {offset + 1}~{shown}번째 회사예요.')
    cited: dict[str, tuple[str, str]] = {}  # 접수번호: (회사 이름, 제목이 없을 때 쓸 이름)
    for rows in matched[offset:shown]:
        first = next(iter(rows.values()))
        place = [first.sector_name] if sector is None else []
        lines.append('- ' + ' · '.join([first.stock_name, *place, *(d for rule in asked for d in details(rule, rows[rule].values))]))
        for rule in asked:
            for receipt, title in receipts(rows[rule]):
                cited.setdefault(receipt, (first.stock_name, title))
    rest = [next(iter(rows.values())) for rows in matched[shown:]]
    if offset:
        pass  # 이름 목록과 산업군별 회사 수는 첫 답변에 표시
    elif rest and (sector is not None or len(matched) <= NAME_LIMIT):
        lines.append(f'그 밖의 {len(rest)}곳: ' + ', '.join(row.stock_name for row in rest))
    elif rest:
        by_sector = Counter(next(iter(rows.values())).sector_name for rows in matched)
        lines.append('산업군별 회사 수: ' + ', '.join(f'{name} {n}곳' for name, n in by_sector.most_common()))
        lines.append('산업군을 지정하면 회사 이름을 모두 볼 수 있어요.')
    if rest:
        named = not offset and (sector is not None or len(matched) <= NAME_LIMIT)
        lines.append('이름만 적은 회사의 자세한 값은 "나머지 보여 줘"라고 물으면 이어서 볼 수 있어요.' if named else rest_line(len(rest), '곳'))
    if asked.keys() & {'audit_risk', 'financial_burden', 'listing_risk'}:
        lines.append('조건에 해당하는지만 확인한 결과이고, 매매 판단은 아니에요.')

    titles = {row.rcept_no: row.report_nm for row in db.execute(TITLES, {'keys': list(cited)})} if cited else {}
    sources = [disclosure_source(n, key, f'{name} · {(titles.get(key) or title).strip()}', f'{key[:4]}-{key[4:6]}-{key[6:8]}')
               for n, (key, (name, title)) in enumerate(cited.items(), start=1)]
    more = {'kind': 'findings', 'offset': shown, 'filter': filters.raw(), 'codes': codes, 'group': group} if rest else None
    return EventAnswer('\n'.join(lines), sources, list(cited), more, stocks)
