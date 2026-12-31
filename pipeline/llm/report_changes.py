'''직전 리포트와 달라진 회사 (LLM 없음). 저장된 직전 판단(`rule_findings`)과 이번 판단을 비교

- 회사의 상태를 나타내는 규칙 4종만 비교. 하루 움직임, 사건 집중, 의견 비교는 매일 바뀌는 값이라 제외
- 새 공시로 바뀐 것만 목록에 넣음
  - 새로 해당(new), 단계나 내용이 바뀜(stage), 해소 공시가 나옴(solved)
  - 부채비율 순위만 바뀌어 재무 부담에 들어온 회사와, 조회 기간이 지나 단계가 바뀐 상장 위험은 제외
- 해소 공시 없이 빠진 회사는 수(dropped)만 셈. 대부분 조회 기간이 지난 것이라 문제가 해결됐다고 볼 수 없음
- 비교하지 않는 경우: 규칙 버전이 바뀌면 전체, 기준 보고서나 사업연도가 바뀌면 그 규칙만
- 결과는 리포트 `body.changes`에 저장하고 챗봇 근거로 사용. 문장을 쓰는 LLM에는 보내지 않음
'''
from datetime import date

from report_common import audit_reasons
from sector_rules import RULES

STATE_RULES = ('listing_risk', 'audit_risk', 'financial_burden', 'earnings_turn')  # 표시 순서
BASIS = {'audit_risk': 'fiscal_year', 'financial_burden': 'report_name', 'earnings_turn': 'report_name'}  # 같아야 비교할 수 있는 값


def previous_findings(conn, base_date, filing_date):
    '''시세 기준일과 공시 기준일이 모두 앞선 마지막 판단 → (시세 기준일, 공시 기준일, 규칙 버전, 판단 목록). 없으면 None'''
    rows = conn.execute(
        '''SELECT base_date, filing_date, rule_version, rule, sector_name, stock_code, stock_name, values, evidence FROM rule_findings
           WHERE (base_date, filing_date) = (
               SELECT base_date, filing_date FROM rule_findings WHERE base_date < %s AND filing_date < %s
               ORDER BY base_date DESC, filing_date DESC LIMIT 1)
           ORDER BY seq''', (base_date, filing_date)).fetchall()
    if not rows:
        return None
    keys = ('rule', 'sector_name', 'stock_code', 'stock_name', 'values', 'evidence')
    return (*rows[0][:3], [dict(zip(keys, row[3:])) for row in rows])


def by_company(findings, rule):
    return {f['stock_code']: f for f in findings if f['rule'] == rule}


def received(evidence):
    '''근거 공시의 접수일. 접수번호 앞 8자리'''
    no = evidence['rcept_no']
    return f'{no[:4]}-{no[4:6]}-{no[6:8]}'


def describe(rule, values):
    if rule == 'audit_risk':
        return ', '.join(audit_reasons(values))
    if rule == 'earnings_turn':
        return f'{values["period"]} 영업이익 {values["turn"]}'
    return '자본잠식' if values['capital_impaired'] else f'부채비율 {values["debt_ratio"]:,.2f}%'


def listing_changes(old, new, solved, since):
    '''상장 위험 회사 1곳의 사유별 변화. old와 new는 판단이 없으면 None. solved: {종류: 해소 공시}'''
    before = {r['kind']: r['stage'] for r in old['values']['reasons']} if old else {}
    now = {r['kind']: r for r in new['values']['reasons']} if new else {}
    titles = {e['rcept_no']: e.get('title') for e in new['evidence']} if new else {}
    for kind, reason in now.items():
        if before.get(kind) != reason['stage'] and reason['date'] > since:
            yield {'change': 'stage' if kind in before else 'new', 'before': before.get(kind), 'after': reason['stage'],
                   'date': reason['date'], 'rcept_no': reason['rcept_no'], 'title': titles.get(reason['rcept_no'])}
    for kind, reason in solved.items():
        if kind in before and kind not in now and reason['date'] > since:
            yield {'change': 'solved', 'before': before[kind], 'after': None, 'date': reason['date'],
                   'rcept_no': reason['rcept_no'], 'title': reason['title']}


def report_change(rule, old, new, base_since, since):
    '''재무와 감사 규칙의 변화. 바뀌지 않았거나 새 공시 때문이 아니면 None'''
    if new is None:
        return None
    before, after = old and describe(rule, old['values']), describe(rule, new['values'])
    evidence = max(new['evidence'], key=lambda e: e['rcept_no'], default=None)
    if evidence is None:
        return None
    if rule == 'financial_burden':
        if old:
            return None  # 계속 해당하는 회사의 부채비율이나 추가 자금 조달은 새 사건 공시에서 표시
        fresh = [e for e in new['evidence'] if received(e) > (since if e.get('role') == 'funding' else base_since)]
        if not fresh:
            return None
        evidence = max(fresh, key=lambda e: e['rcept_no'])
        kinds = list(dict.fromkeys(e['event_type'] for e in new['evidence'] if e.get('role') == 'funding'))
        after += f', {"·".join(kinds)} 공시'
    elif before == after:
        return None
    return {'change': 'stage' if old else 'new', 'before': before, 'after': after, 'date': received(evidence),
            'rcept_no': evidence['rcept_no'], 'title': evidence.get('title')}


def compare(previous, result):
    '''직전 판단과 `sector_rules.compute()` 결과의 비교. 직전 판단이 없으면 None'''
    if previous is None:
        return None
    base_since, since, version, before = previous
    base_since, since = str(base_since), str(since)
    changes = {'since': since, 'rule_changed': version != result['rule_version'], 'skipped': [], 'items': [], 'dropped': []}
    if changes['rule_changed']:
        return changes
    now = [{**f, 'sector_name': sector} for sector, v in result['sectors'].items() for f in v['findings']]
    for rule in STATE_RULES:
        old, new = by_company(before, rule), by_company(now, rule)
        basis = [{f['values'][BASIS[rule]] for f in found.values()} for found in (old, new)] if rule in BASIS else []
        if basis and all(basis) and basis[0] != basis[1]:
            changes['skipped'].append(RULES[rule])
            continue
        for code in dict.fromkeys([*new, *old]):
            a, b = old.get(code), new.get(code)
            solved = result.get('listing_solved', {}).get(code, {})
            found = (list(listing_changes(a, b, solved, since)) if rule == 'listing_risk'
                     else [c for c in [report_change(rule, a, b, base_since, since)] if c])
            company = {k: (b or a)[k] for k in ('stock_code', 'stock_name', 'sector_name')}
            changes['items'] += [{'rule': rule, 'rule_name': RULES[rule], **company, **c} for c in found]
            if b is None and not found:
                changes['dropped'].append((company['sector_name'], code))
    return changes


def load(conn, result):
    '''이번 판단과 직전 판단의 비교. 저장 전후 어느 때 호출해도 같은 결과'''
    filing_date = result['filing_date'] or date.fromisoformat(result['base_date'])
    changes = compare(previous_findings(conn, result['base_date'], filing_date), result)
    if empty := [i for i in changes['items'] if not i['title']] if changes else []:
        titles = dict(conn.execute('SELECT rcept_no, report_nm FROM raw_disclosures WHERE rcept_no = ANY(%s)',
                                   ([i['rcept_no'] for i in empty],)).fetchall())
        for i in empty:
            i['title'] = (titles.get(i['rcept_no']) or '').strip() or None
    return changes


def select(changes, stocks, sector=None):
    '''리포트에 저장할 비교 결과. 규칙 순서, 시가총액이 큰 순서. sector가 있으면 그 산업군만'''
    if changes is None:
        return None
    items = [i for i in changes['items'] if sector in (None, i['sector_name'])]
    items.sort(key=lambda i: (STATE_RULES.index(i['rule']), -stocks.get(i['stock_code'], {}).get('market_cap', 0)))
    return {**changes, 'items': items, 'dropped': len({code for name, code in changes['dropped'] if sector in (None, name)})}
