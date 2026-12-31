'''리포트의 분석 문장 묶기, 문장 작성, 자동 검사, 저장 (시장·산업군 리포트 공통)

- 내용 선정(`report_market.py`, `report_sector.py`)이 만든 draft를 받아 처리. 형식은 `docs/spec/data_specification.md` 7장
- 기본 문장: 규칙마다 코드가 만드는 문장. LLM 없이도 리포트를 만들 수 있고, LLM 문장의 대조 기준으로도 사용
- `write`: LLM은 기본 문장과 값만 보고 제목, 요약, 분석 문장을 씀. 검사에 실패하면 이유를 알려 주고 1회 다시 작성,
  다시 실패하면 기본 문장 사용 (`data_only`)
- `check`: 규칙과 근거 존재, 금지 표현, 아래 값 대조
  - 숫자: 반올림과 만·억·조 표기 허용. 개수와 날짜는 그대로여야 함
  - 이름: 사실에 없는 회사, 다른 회사의 값
  - 기간: 제목에 강세·약세나 수익률을 쓰면 하루인지 1개월인지 함께 표시
  - 조건: 재무 부담 회사는 부채비율과 자금 조달 공시 조건을 모두 만족한 회사이므로 두 조건을 함께 표시
  - 비교 기간: 분기·반기보고서로 판단한 실적 전환은 어느 기간의 영업이익인지 함께 표시
  - 감사와 상장 위험: 회사와 함께 쓴 사유가 그 회사의 저장된 사유와 같아야 함. 상장폐지는 결정된 회사에만 결정으로 쓰고, 횡령·배임 혐의는 혐의로 표시
  - 방향: 음수를 상승으로 쓰거나 부호를 빠뜨림, 산업군과 같은 방향인데 반대로 씀
- `save`: 여러 산업군을 묶은 분석 문장은 문장에 나온 산업군과 사건 종류의 근거만 저장 (`match_evidence`)
- 애널리스트 의견 목록과 이슈는 LLM에 보내지 않고 `body`에 그대로 저장
'''
import json
import re
from collections import Counter
from datetime import datetime

from psycopg.types.json import Jsonb

from analyst_summary import BANNED as ADVICE
from load_raw import log
from news_brief import KST, parse_json
from sector_rules import BURDEN_MONTHS, BURDEN_TOP, CRITERIA, ONTOLOGY, RULE_VERSION, RULES, SECTOR_MOVE

# v2: 재무 부담의 두 조건과 제목의 기간을 빠뜨리지 않게 함, v3: 다가온 일정과 일정 전 움직임 추가, v4: 실적 전환의 비교 기간을 빠뜨리지 않게 함,
# v5: 상장 위험의 단계를 그대로 쓰게 함
PROMPT_VERSION = 'report-v5'
HEADLINE_MAX = 60  # reports.headline VARCHAR(60)
LINE_MAX = 160
MAX_TOKENS = 6000
MAX_CLAIMS, MAX_ITEMS, MAX_EVIDENCE, NAME_COUNT = 7, 5, 5, 3
CLAIM_ORDER = ('sector_move', 'stock_move', 'event_surge', 'opinion_gap', 'financial_burden', 'earnings_turn', 'audit_risk',
               'listing_risk')
SECTOR_RULES = ('sector_move', 'event_surge')  # 판단 대상이 회사가 아닌 산업군인 규칙
RISK_RULES = {key for key, rule in ONTOLOGY['rules'].items() if rule.get('risk')}

# 권유·전망, 원인 단정. 의견 비교 문장은 사실에 있는 표현만 예외. '확인해야'가 걸리지 않도록 '인해'는 앞의 띄어쓰기까지 확인
UNCERTAIN = ['예상', '전망', '때문', ' 인해', '영향으로', '덕분']
BANNED = [*ADVICE, *UNCERTAIN, '선반영']  # 일정 전 움직임은 값만 알리고 일정이 반영된 결과라고 해석하지 않음
UP = re.compile('상승|높|올라|올랐|오른|오름|웃|증가|강세|강한|강했')
FALL = re.compile('하락|내림|내려|내렸|내린|감소|떨어')
LOWER = re.compile('낮|밑|약세|약한|약했')  # 양수끼리 비교할 때도 쓰므로 %p(차이 값)에서만 방향으로 봄
TREND_WORD = re.compile('강세|약세|부진|선방|수익률|낙폭|마이너스|플러스')
PERIOD_WORD = re.compile('하루|오늘|개월|한 달')
PROFIT_TURN = re.compile('영업이익.*(흑자|적자)|(흑자|적자).*영업이익|(흑자|적자) ?전환')
INTERIM = re.compile('분기|상반기')
DECIDED = re.compile(r'상장폐지(?:가|이)?\s?(?:결정|확정)')
OPPOSITE = re.compile('반대|다른 방향')
NUMBER = re.compile(r'(\d[\d,]*(?:\.\d+)?)\s*(만|억|조)?\s*(개월|개|건|곳|종목|년|월|일|-)?')
PERCENT = re.compile(r'(?P<sign>[+-]?)(?P<value>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>%p?)(?=(?P<tail>[^\d.,+-]{0,12}))')
WORD_COUNT = re.compile(r'(?<![가-힣])(한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s?(곳|개|건|배|회사|종목|산업군)|절반')
# 감사 사유. 뒤에 회사 수가 붙으면 회사별 설명이 아니므로 제외. '한정된', '한정돼'는 일반 단어
AUDIT_WORD = re.compile(r'(한정(?![된될됩되돼됐적하해했할])|부적정|거절|계속기업)(?![^<]*\d\s*(?:개(?!월)|곳))')
# 상장 위험 사유. 사유별 회사 수를 적은 말은 제외
LISTING_WORD = re.compile(r'(상장폐지(?:가|이)?\s?(?:결정|확정)|상장폐지|회생|횡령|배임|벌점|불성실공시)(?![^<]*\d\s*(?:개(?!월)|곳))')
CLAUSE = re.compile(r';|\.\s|(?<!>),|,(?!\s*<)|[고며]\s|지만\s')  # <이름>, <이름>처럼 이름을 나열한 쉼표에서는 나누지 않음
EXAMPLE = re.compile(r'>\s?등|이나\s|또는')  # 'A 등 7개', '의견거절이나 계속기업 불확실성'은 이름을 쓰지 않은 회사의 사유도 포함
PERIODS = {'개월', '년', '월', '일'}  # '3개월'의 3을 '3건'과 같은 값으로 보지 않도록 구분
UNITS = {'만': 1e4, '억': 1e8, '조': 1e12, '': 1}

GUIDE = {
    'market': '국내 주식시장 전체의 하루를 정리하는 리포트야. 지수와 산업군 순위를 먼저 다루고, 산업군 사이의 차이를 설명해.',
    'sector': '산업군 1개의 리포트야. 산업군 전체의 변화인지 일부 회사의 변화인지 구분하고, 긍정적 근거와 부정적 근거를 함께 다뤄.',
}
SYSTEM = '''너는 주식 초보에게 산업 분석 리포트를 쓰는 작성자야. {guide}
입력의 facts는 코드가 계산한 값이고, claims는 분석할 항목이야. 여기에 있는 내용만 사용해.
작성할 것:
- headline: 가장 중요한 내용 1줄, 50자 이하
- summary: 핵심 요약 1~3개, 항목마다 1문장. facts와 claims를 모두 사용할 수 있어
- claims: 입력의 claims마다 분석 문장 1개. no를 그대로 적고, 그 항목의 lines에 있는 내용만 사용해
규칙:
- 숫자는 적힌 그대로 옮겨. 새로 계산하거나 개수를 세지 마. 음수는 -를 붙여 그대로 써
- 이름을 여럿 쓸 때는 이름마다 바로 뒤에 그 값을 붙여. 예: 'A 3%, B 5%'. 'A와 B는 각각 3%, 5%'처럼 묶지 마
- 강세·약세·부진처럼 흐름을 말할 때는 '하루', '최근 1개월'처럼 기간을 함께 써. 하루 값과 1개월 값은 서로 다른 내용이니 섞지 마
- 의견과 흐름을 비교하는 항목에는 증권사의 의견이 무엇이었는지 꼭 써
- 재무 부담 항목의 회사 수는 두 조건을 모두 만족한 회사의 수야. summary에 쓸 때도 '부채비율이 산업군 {burden_top}이고 최근 {burden_months}개월에 자금 조달 공시를 낸 회사'처럼 두 조건을 꼭 함께 써
- 실적 전환 항목은 항목에 적힌 기간(예: '2026년 1~3분기')을 그대로 쓰고 전년 같은 기간과 비교했다고 써. 한 해 전체의 실적처럼 쓰지 마
- 상장 위험 항목은 회사마다 적힌 단계를 그대로 써. '상장폐지 사유 발생'이나 '심사 대상 결정'을 상장폐지가 결정된 것처럼 쓰지 말고, 횡령·배임 '혐의'는 꼭 혐의라고 써
- 숫자만 나열하지 마. 먼저 무엇이 어떻다는 뜻을 쓰고, 근거가 되는 숫자를 1~3개만 붙여
  - 나쁜 예: 'A 바이 의견, 최근 1개월 -4.70%, 시장 +2.41%로 달랐어요'
  - 좋은 예: 'A는 증권사의 바이 의견과 달리 최근 1개월 동안 -4.70%로 시장보다 약했어요'
- 개수를 '두 곳', '세 개', '절반'처럼 한글로 쓰지 마
- 같은 시기의 일을 원인으로 단정하지 마. '때문', '인해', '영향으로', '덕분'은 쓰지 마
- 매수·매도 의견, 추천, 목표주가, '예상'·'전망' 같은 미래 예측은 쓰지 마
- '예정된 일정' 줄은 일정이 다가오는 동안 이미 나타난 움직임이야. 이 줄이 있으면 summary 1개에 가장 가까운 주요 일정의 이름, 날짜와 움직임을 함께 써
  - 좋은 예: '1월 14일 한국 기준금리 결정을 앞두고 KOSPI는 12월 29일부터 +1.20% 움직였어요'
  - 일정이 움직임의 이유라고 쓰거나, 일정의 결과와 그 뒤의 움직임을 짐작하지 마
- 해요체로 짧고 쉽게 써. 문장마다 160자 이하
응답은 JSON 객체 하나:
{{"headline": "...", "summary": ["..."], "claims": [{{"no": 1, "text": "..."}}]}}'''


def signed(value, unit='%', digits=2):
    return '자료 없음' if value is None else f'{value:+.{digits}f}{unit}'


def stock_table(conn, base_date):
    '''기준일의 종목 {종목코드: {'stock_name', 'sector_name', 'market_cap'}}'''
    return {code: {'stock_name': name, 'sector_name': sector, 'market_cap': cap or 0} for code, name, sector, cap in conn.execute(
        """SELECT s.stock_code, s.stock_name, s.sector_name, p.market_cap::float8 FROM stock_sectors s
           LEFT JOIN raw_prices p ON p.stock_code = s.stock_code AND p.source = 'krx' AND p.trade_date = %s
           WHERE s.base_date = (SELECT coalesce(max(base_date) FILTER (WHERE base_date <= %s), min(base_date)) FROM stock_sectors)""",
        (base_date, base_date))}


def group_claims(findings, stocks):
    '''판단을 규칙별로 묶어 분석 문장 목록으로 만듦 (문장은 비어 있음). findings의 항목마다 sector_name 필요'''
    claims = []
    for rule in CLAIM_ORDER:
        found = [f for f in findings if f['rule'] == rule]
        if not found:
            continue
        found.sort(key=lambda f: (-stocks.get(f.get('stock_code'), {}).get('market_cap', 0), -f['values'].get('recent', 0)))
        # 경로 검증에 쓰는 입력값은 rule_findings에만 유지
        proof_fields = {'debt_inputs', 'rank_fraction', 'funding_months', 'rank_threshold'}
        items = [{**{k: f[k] for k in ('stock_code', 'stock_name', 'sector_name') if k in f},
                  **{k: v for k, v in f['values'].items() if k not in proof_fields}} for f in found]
        values = {'rule_name': RULES[rule], 'criteria': CRITERIA[rule], 'count': len(found), 'items': items[:MAX_ITEMS]}
        tone = 'negative' if rule in RISK_RULES else 'neutral'
        if rule in ('sector_move', 'stock_move'):
            ups = {i['sector_median' if rule == 'sector_move' else 'change'] > 0 for i in items}
            tone = 'neutral' if len(ups) > 1 else 'positive' if True in ups else 'negative'
        elif rule == 'earnings_turn':
            turns = Counter(i['turn'] for i in items)
            values |= {'to_profit': turns['흑자 전환'], 'to_loss': turns['적자 전환'],
                       'reclassified': [i['stock_name'] for i in items if i.get('reclassified')]}  # 화면의 안내 문구에 표시할 회사
        elif rule == 'audit_risk':
            values['reasons'] = dict(Counter(reason for i in items for reason in audit_reasons(i)))
        elif rule == 'listing_risk':
            values |= {'reasons': dict(Counter(reason['kind'] for i in items for reason in i['reasons']).most_common()),
                       'not_traded': sum(i['not_traded'] for i in items)}
        claims.append({'rule': rule, 'rule_name': RULES[rule], 'tone': tone, 'values': values, 'evidence': pick_evidence(found)})
        if rule in SECTOR_RULES:
            claims[-1]['found'] = found  # 문장을 쓴 뒤 근거를 다시 고를 때 사용. 저장하지 않음
    if len(claims) > MAX_CLAIMS:  # 8종이 모두 있으면 산업 동반 움직임과 겹치는 종목 고유 움직임 제외
        claims = [c for c in claims if c['rule'] != 'stock_move']
    return claims


def pick_evidence(found):
    '''대상마다 번갈아 근거를 골라 최대 MAX_EVIDENCE개. 공시를 시세보다 먼저 사용. 근거마다 회사와 산업군 이름 추가'''
    queues = [sorted(({**e, **{k: f[k] for k in ('stock_code', 'stock_name', 'sector_name') if k in f}} for e in f['evidence']),
                     key=lambda e: e['type'] == 'price') for f in found]
    longest = max(map(len, queues))
    return [q[n] for n in range(longest) for q in queues if n < len(q)][:MAX_EVIDENCE]


def match_evidence(claim, text, pattern, subject=None):
    '''문장에 나온 산업군과 사건 종류의 근거만 다시 고름. 문장에서 대상을 찾지 못하면 처음 고른 근거 유지

    - 산업군과 사건 종류는 문장에 나온 순서로 짝지음 ('A 유상증자, B 전환사채'). 종류가 먼저 나오면 뒤에서부터 ('유상증자는 A, 전환사채는 B')
    - subject: 산업군 리포트의 대상. 문장에 이름이 없어도 나온 것으로 봄
    '''
    found = claim.get('found', [])
    if len(found) < 2:
        return claim['evidence']
    sectors = {f['sector_name'] for f in found}
    kinds = {f['values']['event_type'] for f in found if 'event_type' in f['values']}
    tokens = []
    for part in pattern.split(text):  # 회사 이름에 든 산업군 이름을 따로 세지 않도록 이름을 먼저 나눔
        if part in sectors:
            tokens.append(part)
        elif kinds and not pattern.fullmatch(part):
            tokens += re.findall('|'.join(sorted(kinds)), re.sub(r'\s', '', part))
    used = [t for t in tokens if t in kinds]
    if subject:
        pairs = {(subject, kind) for kind in used}
    else:
        pairs, waiting, closed = set(), [], False
        for token in reversed(tokens) if tokens and tokens[0] in kinds else tokens:
            if token in kinds:
                pairs |= {(sector, token) for sector in waiting}
                closed = True
            else:
                waiting, closed = [*([] if closed else waiting), token], False
        alone = set(tokens) - set(used) - {sector for sector, _ in pairs}  # 종류와 짝짓지 못한 산업군
        pairs |= {(sector, kind) for sector in alone for kind in used or [*kinds, None]}
    matched = [f for f in found if (f['sector_name'], f['values'].get('event_type')) in pairs]
    return pick_evidence(matched) if matched else claim['evidence']


def fill_titles(conn, claims):
    '''공시 근거에 제목이 없으면 `raw_disclosures`에서 채움'''
    empty = [e for c in claims for e in c['evidence'] if e['type'] == 'disclosure' and not e.get('title')]
    if not empty:
        return
    titles = dict(conn.execute('SELECT rcept_no, report_nm FROM raw_disclosures WHERE rcept_no = ANY(%s)',
                               ([e['rcept_no'] for e in empty],)).fetchall())
    for e in empty:
        e['title'] = (titles.get(e['rcept_no']) or '').strip() or None


def audit_reasons(item):
    return [f'감사의견 {o}' for o in item['opinions']] + ['계속기업 불확실성'] * item['going_concern']


def item_line(rule, i):
    '''분석 항목의 대상 1개를 설명하는 줄'''
    if rule == 'sector_move':
        return (f'{i["sector_name"]} 하루 등락률 중앙값 {signed(i["sector_median"])}, 시장 중앙값 {signed(i["market_median"])}, '
                f'종목 {i["stock_count"]}개 중 {i["same_direction"]}개가 {SECTOR_MOVE}% 이상 함께 움직임')
    if rule == 'stock_move':
        side = '같은' if i['change'] * i['sector_median'] > 0 else '반대' if i['change'] * i['sector_median'] < 0 else ''
        return (f'{i["stock_name"]} 하루 {signed(i["change"])}, {i["sector_name"]} 중앙값 {signed(i["sector_median"])}'
                + (f' (산업군과 {side} 방향)' if side else ''))
    if rule == 'event_surge':
        return f'{i["sector_name"]} {i["event_type"]} 공시 최근 1개월 {i["recent"]}건, 월평균 {i["monthly_average"]}건'
    if rule == 'opinion_gap':
        return (f'{i.get("stock_name", i["sector_name"])} {i["opinion"]} 의견, 최근 1개월 수익률 {signed(i["return_1m"])}, '
                f'시장 {signed(i["market_return_1m"])}')
    if rule == 'financial_burden':
        return f'{i["stock_name"]} ' + ('자본잠식' if i['capital_impaired'] else f'부채비율 {i["debt_ratio"]:.2f}%')
    if rule == 'earnings_turn':
        return f'{i["stock_name"]} 영업이익 {i["turn"]}' + (' (손익 재분류 영향 있음)' if i.get('reclassified') else '')
    if rule == 'listing_risk':
        return f'{i["stock_name"]} {", ".join(r["stage"] for r in i["reasons"])}' + (' (거래 없음)' if i['not_traded'] else '')
    return f'{i["stock_name"]} {", ".join(audit_reasons(i))}'


def profit_period(item):
    '''실적 전환 문장의 앞부분. 기간 이름이 없는 값은 사업연도로 표시'''
    period = item.get('period') or f'{item["fiscal_year"]}년'
    return f'{period} 영업이익이' + (' 전년 같은 기간과 비교해' if INTERIM.search(period) else '')


def claim_text(claim):
    '''분석 요지는 유지하고 160자 안에 들어가는 예시만 순서대로 표시'''
    rule, v = claim['rule'], claim['values']
    items = v['items']
    if rule == 'sector_move':
        lead = '산업군 전체가 같은 방향으로 움직였어요'
    elif rule == 'stock_move':
        lead = f'산업군보다 크게 움직인 종목이 {v["count"]}개 있어요'
    elif rule == 'event_surge':
        lead = '평소보다 늘어난 공시가 있어요'
    elif rule == 'opinion_gap':
        lead = f'증권사 의견과 최근 1개월 흐름이 다른 대상이 {v["count"]}개 있어요'
    elif rule == 'listing_risk':
        reasons = ', '.join(f'{kind} {count}개' for kind, count in v['reasons'].items())
        halted = f'. 시세 기준일에 거래가 없던 회사는 {v["not_traded"]}개예요' if v['not_traded'] else ''
        return f'공시로 볼 때 상장 유지 여부를 확인해야 하는 회사가 {v["count"]}개예요: {reasons}{halted}'
    else:
        year = items[0]['fiscal_year']
        if rule == 'earnings_turn':
            return f'{profit_period(items[0])} 흑자로 바뀐 회사는 {v["to_profit"]}개, 적자로 바뀐 회사는 {v["to_loss"]}개예요'
        if rule == 'audit_risk':
            reasons = ', '.join(f'{reason} {count}개' for reason, count in v['reasons'].items())
            return f'{year}년 감사보고서에 주의할 내용이 있는 회사가 {v["count"]}개예요: {reasons}'
        lead = (f'{items[0].get("balance_date") or f"{year}년"} 부채비율이 산업군 {BURDEN_TOP}이고 최근 {BURDEN_MONTHS}개월에 자금 조달 공시를 낸 '
                f'회사가 {v["count"]}개예요')

    text, separator = lead, ': '
    for item in items[:NAME_COUNT]:
        candidate = text + separator + item_line(rule, item)
        if len(candidate) > LINE_MAX:
            break
        text, separator = candidate, '; '
    return text

def claim_lines(claim):
    return [claim_text(claim), *(item_line(claim['rule'], i) for i in claim['values']['items'])]


def month_day(iso):
    _, month, day = iso.split('-')
    return f'{int(month)}월 {int(day)}일'


def calendar_line(event):
    '''예정된 일정 1건과 일정 10거래일 전부터 시세 기준일까지의 움직임. backend/app/financial_calendar.py와 같은 형식'''
    moves = ', '.join(f'{m["name"]} {signed(m["change"], m["unit"], 3 if m["unit"] == "%p" else 2)}' for m in event['moves'])
    return f'예정된 일정 {month_day(event["date"])} {event["title"]}: {month_day(event["since"])}부터 시세 기준일까지 {moves}'


def body_lines(draft):
    '''제목과 요약에 쓸 값. 중요한 순서'''
    body = draft['body']
    if draft['kind'] == 'market':
        ranked = [s for s in body['sectors'] if s['excess_1m'] is not None]
        lines = [f'{i["name"]} {i["value"]:,.2f}, 전 거래일 대비 {signed(i["change"])}' for i in body['market']['indices']]
        for label, group in (('강한', ranked[:3]), ('약한', ranked[-3:][::-1])):
            lines += [f'{s["sector_name"]} 최근 1개월 시장 대비 {signed(s["excess_1m"], "%p")}로 {label} 순서 {n}위, 하루 중앙값 {signed(s["median_1d"])}'
                      for n, s in enumerate(group, start=1)]
        lines += [f'{r["name"]} 금리 {r["value"]:.3f}%, 직전 발표일 대비 {signed(r["change"], "%p", 3)}' for r in body['market']['rates']]
        lines += [f'{e["stock_name"]} {e["title"]} 공시' for e in body['events'][:MAX_ITEMS]]
        return lines + [calendar_line(e) for e in body['calendar']]
    trend = body['trend']
    lines = [f'최근 {months}개월 수익률 {signed(trend[f"return_{months}m"])}, 시장 대비 {signed(trend[f"excess_{months}m"], "%p")}'
             for months in (1, 3, 6) if trend[f'return_{months}m'] is not None]
    lines += [f'{kind} 공시 최근 1개월 {v["recent"]}건, 월평균 {v["monthly_average"]}건' for kind, v in body['events'].items() if v['recent']]
    for leader in body['leaders']:
        parts = [f'{name} {leader[key]:.2f}%' for name, key in (('매출 성장률', 'revenue_growth'), ('영업이익률', 'op_margin'),
                                                                ('부채비율', 'debt_ratio')) if leader[key] is not None]
        if parts:
            lines.append(f'{leader["stock_name"]} {body["fiscal_year"]}년 {", ".join(parts)}')
    return lines + [calendar_line(e) for e in body['calendar']]


def default_written(draft):
    '''LLM 없이 쓰는 제목, 요약, 분석 문장'''
    lines = body_lines(draft)
    if draft['kind'] == 'market':
        headline = ', '.join(f'{i["name"]} {signed(i["change"])}' for i in draft['body']['market']['indices']) or '오늘의 시장 주요 지표'
    else:
        excess = draft['body']['trend']['excess_1m']
        headline = draft['sector_name'] + (' 주요 지표' if excess is None else f', 최근 1개월 시장 대비 {signed(excess, "%p")}')
    return {'headline': headline[:HEADLINE_MAX], 'summary': lines[:3], 'claims': [claim_text(c) for c in draft['claims']],
            'status': 'data_only', 'llm_model': None, 'usage': {}}


def name_pattern(names):
    '''이름 찾기 정규식. 긴 이름부터 찾아 '디스플레이' 속의 '레이' 같은 짧은 이름을 따로 세지 않음'''
    return re.compile(f'({"|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))})')


def numbers(text):
    '''[(값, 반올림 허용 폭, 뒤에 붙은 단위)]. 억·조 단위는 원으로 환산'''
    found = []
    for digits, unit, after in NUMBER.findall(text):
        scale, exact = UNITS[unit], bool(after) and '.' not in digits
        places = len(digits.partition('.')[2])
        found.append((float(digits.replace(',', '')) * scale, 0 if exact else 0.5 * 10 ** -places * scale, after))
    return found


def missing(text, source, pattern, skip=()):
    '''text의 숫자 중 source에 없는 값. 이름에 든 숫자(예: 3S)는 제외'''
    have = [(value, after if after in PERIODS else '') for value, _, after in numbers(pattern.sub(' ', source))]
    return [value for value, margin, after in numbers(pattern.sub(' ', text))
            if after not in skip and not any(abs(value - h) <= margin + 1e-9 and kind == (after if after in PERIODS else '') for h, kind in have)]


def check_text(text, lines, pattern, subject, limit, allow_source_words=False):
    '''문장 1개의 형식, 금지 표현, 값 대조. 문제가 있으면 ValueError. subject는 어디에나 쓸 수 있는 리포트 대상의 이름'''
    if not isinstance(text, str) or not text.strip() or '\n' in text.strip() or len(text.strip()) > limit:
        raise ValueError(f'문장 형식 오류 (1줄, {limit}자 이하): {text!r}')
    text, source = text.strip(), '\n'.join(lines)
    banned = [w for w in BANNED if w in text and not (allow_source_words and w in source)]
    if banned:
        raise ValueError(f'금지 표현 {banned}: {text}')
    found, known = set(pattern.findall(text)) - {subject}, set(pattern.findall(source))
    unknown = sorted(n for n in found - known if len(n) > 2)  # 2자 이하는 일반 단어와 구분할 수 없어 제외
    if unknown:
        raise ValueError(f'항목에 없는 이름 {unknown}: {text}')
    if absent := missing(text, source, pattern):
        raise ValueError(f'항목에 없는 숫자 {absent}: {text}')
    if WORD_COUNT.search(text):
        raise ValueError(f'한글로 쓴 개수: {text}')
    segments = [(part, set(pattern.findall(part))) for line in lines for part in re.split('; |: ', line)]  # 기본 문장을 대상별로 나눔
    parts = pattern.split(text)
    for name, tail in zip(parts[1::2], parts[2::2]):  # 이름 바로 뒤의 숫자는 그 이름이 있는 줄에서 나와야 함. '등 5개', 연도, 기간은 제외
        own = '\n'.join(part for part, inside in segments if name in inside or not inside)
        if name in found & known and missing(tail, own, pattern, skip=('개', '년', '개월')):
            raise ValueError(f'{name}의 값이 아닌 숫자 (이름마다 바로 뒤에 그 값을 쓸 것): {text}')
    if OPPOSITE.search(text) and '같은 방향' not in text and any(
            line.startswith(f'{n} 하루') and '(산업군과 같은 방향)' in line for line in lines for n in found):
        raise ValueError(f'산업군과 같은 방향인 종목을 반대로 설명: {text}')
    percents = [(float(m['value'].replace(',', '')), m['sign'] == '-') for m in PERCENT.finditer(source)]
    for m in PERCENT.finditer(text):
        value, margin = float(m['value'].replace(',', '')), 0.5 * 10 ** -len(m['value'].partition('.')[2]) + 1e-9
        negative = {minus for other, minus in percents if abs(value - other) <= margin}
        minus, fall, lower = m['sign'] == '-', FALL.search(m['tail']), LOWER.search(m['tail'])
        wrong_down = minus or fall or (m['unit'] == '%p' and lower)
        missing_down = not minus and (UP.search(m['tail']) or not (fall or lower))
        if (negative == {False} and wrong_down) or (negative == {True} and missing_down):
            raise ValueError(f'등락 방향이 다름 ({m[0].strip()}): {text}')


def check_burden(text, count=None):
    '''재무 부담 회사를 설명하는 문장에 두 조건이 모두 있는지 검사. count를 주면 그 회사 수를 쓴 문장만 검사'''
    if count and not (re.search(rf'(?<!\d){count}\s*(개|곳)(?!월)', text) and re.search('자금 조달|부채비율', text)):
        return
    if BURDEN_TOP not in text or '자금 조달' not in text:
        raise ValueError(f'재무 부담 회사의 조건(부채비율 {BURDEN_TOP}, 자금 조달 공시)이 빠짐: {text}')


def check_profit_period(text, items):
    '''분기·반기보고서로 판단한 실적 전환을 한 해 전체의 실적처럼 쓰지 않았는지 검사'''
    if INTERIM.search(items[0].get('period') or '') and PROFIT_TURN.search(text) and not INTERIM.search(text):
        raise ValueError(f'실적 전환에 비교한 기간({items[0]["period"]})이 빠짐: {text}')


def check_reasons(text, reasons, word, label, pattern, subject):
    '''회사와 함께 쓴 사유가 저장된 사유와 같은지 구절마다 검사. 이름이 없는 구절은 앞 구절의 회사와 대조

    reasons: {회사 이름: 저장된 사유}. word: 사유를 찾는 정규식
    '''
    marked = pattern.sub(lambda m: f'<{m[0]}>' if m[0] in reasons or (len(m[0]) > 2 and m[0] != subject) else m[0], text)
    names = []
    for part in CLAUSE.split(marked):
        names = re.findall('<(.+?)>', part) or ([] if '회사' in part else names)  # '의견거절을 받은 회사'는 앞 구절과 다른 회사
        own, words = {n: reasons.get(n, '없음') for n in names}, [DECIDED.sub('상장폐지 결정', w) for w in word.findall(part)]
        if not own or not words:
            continue
        wrong_name = any(not any(w in r for w in words) for r in own.values())
        wrong_word = any(not any(w in r for r in own.values()) for w in words)
        if wrong_name or (wrong_word and not EXAMPLE.search(part)):
            raise ValueError(f'회사의 {label} 사유가 다름 (저장된 사유 {own}): {text}')


def check_audit(text, items, pattern, subject):
    check_reasons(text, {i['stock_name']: ', '.join(audit_reasons(i)) for i in items}, AUDIT_WORD, '감사', pattern, subject)


def check_listing(text, items, pattern, subject):
    '''상장 위험의 사유와 단계 검사. 혐의만 있는 횡령·배임을 사실로 쓰지 않았는지도 확인'''
    reasons = {i['stock_name']: ', '.join(r['stage'] for r in i['reasons']) for i in items}
    check_reasons(text, reasons, LISTING_WORD, '상장 위험', pattern, subject)
    if '혐의' not in text and {'횡령', '배임'} & set(LISTING_WORD.findall(text)) and not any('횡령·배임 확인' in r for r in reasons.values()):
        raise ValueError(f'횡령·배임이 혐의라는 표시가 빠짐: {text}')


def check(draft, written):
    '''제목, 요약, 분석 문장 검사. 규칙 위반이면 ValueError'''
    pattern, subject = name_pattern(draft['names']), draft['sector_name']
    claims, texts = draft['claims'], written['claims']
    everything = body_lines(draft) + [line for c in claims for line in claim_lines(c)]
    check_text(written['headline'], everything, pattern, subject, HEADLINE_MAX)
    if TREND_WORD.search(written['headline']) and not PERIOD_WORD.search(written['headline']):
        raise ValueError(f'제목의 흐름에 기간(하루, 최근 1개월 등)이 없음: {written["headline"]}')
    if not isinstance(written['summary'], list) or not 1 <= len(written['summary']) <= 3:
        raise ValueError('summary는 1~3개')
    for text in written['summary']:
        check_text(text, everything, pattern, subject, LINE_MAX)
    for count in (c['values']['count'] for c in claims if c['rule'] == 'financial_burden'):
        for text in (written['headline'], *written['summary']):
            check_burden(text, count)
    if len(texts) != len(claims):
        raise ValueError(f'분석 문장은 {len(claims)}개')
    for claim, text in zip(claims, texts):
        if claim['rule'] not in RULES or not claim['evidence']:
            raise ValueError(f'규칙 또는 근거가 없는 분석 문장: {text}')
        check_text(text, claim_lines(claim), pattern, subject, LINE_MAX, allow_source_words=claim['rule'] == 'opinion_gap')
        if claim['rule'] == 'opinion_gap' and '의견' not in text:
            raise ValueError(f'의견 비교 문장에 증권사 의견이 없음: {text}')
        if claim['rule'] == 'financial_burden':
            check_burden(text)
    for items in (c['values']['items'] for c in claims if c['rule'] == 'earnings_turn'):
        for text in (written['headline'], *written['summary'], *texts):
            check_profit_period(text, items)
    for items in (c['values']['items'] for c in claims if c['rule'] == 'audit_risk'):
        for text in (written['headline'], *written['summary'], *texts):
            check_audit(text, items, pattern, subject)
    for items in (c['values']['items'] for c in claims if c['rule'] == 'listing_risk'):
        for text in (written['headline'], *written['summary'], *texts):
            check_listing(text, items, pattern, subject)


def read_answer(content, model, count):
    '''LLM 응답을 written 형식으로 변환'''
    answer = parse_json(content)
    items = answer.get('claims') if isinstance(answer, dict) else None
    if not isinstance(items, list) or [i.get('no') if isinstance(i, dict) else None for i in items] != list(range(1, count + 1)):
        raise ValueError(f'claims는 no 1~{count}를 순서대로 1개씩')
    return {'headline': answer.get('headline'), 'summary': answer.get('summary'), 'claims': [i.get('text') for i in items],
            'status': 'generated', 'llm_model': model}


def write(client, model, draft):
    '''LLM으로 작성. 2회 모두 실패하면 기본 문장 (status = 'data_only'). usage는 실패한 호출까지 합한 토큰 수'''
    subject = draft['sector_name'] or '국내 주식시장'
    request = {'subject': subject, 'facts': body_lines(draft),
               'claims': [{'no': n, 'rule': c['rule_name'], 'lines': claim_lines(c)} for n, c in enumerate(draft['claims'], start=1)]}
    first = [{'role': 'system', 'content': SYSTEM.format(guide=GUIDE[draft['kind']], burden_top=BURDEN_TOP, burden_months=BURDEN_MONTHS)},
             {'role': 'user', 'content': json.dumps(request, ensure_ascii=False)}]
    messages, usage = first, {'input_tokens': 0, 'output_tokens': 0}
    for _ in range(2):
        content = ''
        try:
            response = client.chat.completions.create(model=model, messages=messages, response_format={'type': 'json_object'},
                                                      max_completion_tokens=MAX_TOKENS)
            usage['input_tokens'] += response.usage.prompt_tokens
            usage['output_tokens'] += response.usage.completion_tokens
            content = response.choices[0].message.content or ''
            written = read_answer(content, model, len(draft['claims']))
            check(draft, written)
            return {**written, 'usage': usage}
        except Exception as error:  # noqa: BLE001 - 호출 오류도 검사 실패와 같이 1회 다시 시도 후 기본 문장 사용
            log(f'  {subject} 작성 실패: {error}')
            if content:
                messages = [*first, {'role': 'assistant', 'content': content},
                            {'role': 'user', 'content': f'검사에서 다음 문제가 나왔어. 고쳐서 전체 JSON을 다시 써 줘: {error}'}]
    return {**default_written(draft), 'llm_model': model, 'usage': usage}


def change_lines(changes):
    '''직전 리포트와 달라진 회사. 비교하지 않은 리포트는 빈 목록 (`report_changes.py`)'''
    if changes is None or changes['rule_changed']:
        return []
    count = len({i['stock_code'] for i in changes['items']})
    lines = [f'직전 리포트의 공시 기준일({changes["since"]}) 뒤에 새 공시로 달라진 회사 {count}곳']
    for i in changes['items']:
        text = {'new': f'새로 해당, {i["after"]}', 'stage': f'{i["before"]} → {i["after"]}', 'solved': f'{i["before"]} → 해소'}[i['change']]
        lines.append(f'달라진 회사: {i["stock_name"]} {i["rule_name"]} {text}, {i["date"]} 공시')
    if changes['skipped']:
        lines.append(f'{", ".join(changes["skipped"])}은 기준 보고서가 바뀌어 직전 리포트와 비교하지 않음')
    return lines


def report_facts(draft):
    '''리포트에 저장할 챗봇 근거. 기존 계산 결과와 순위 사용'''
    body = draft['body']
    facts = body_lines(draft)
    if draft['kind'] == 'market':
        for key, label, unit in (('median_1d', '하루 중앙값', '%'), ('excess_1m', '1개월 시장 대비', '%p')):
            ranked = sorted((s for s in body['sectors'] if s[key] is not None), key=lambda s: -s[key])
            facts.extend(f'{label} {n}위 {s["sector_name"]} {signed(s[key], unit)}'
                         for n, s in enumerate(ranked, start=1))
    else:
        count = sum(event['recent'] for event in body['events'].values())
        facts += [f'최근 1개월 사건 공시 {count}건',
                  f'시세 기준일({draft["base_date"]}) 뒤부터 공시 기준일({body["filing_date"]})까지 새로 접수된 사건 공시 {len(body["new_events"])}건',
                  *(f'새로 접수된 사건 공시: {e["stock_name"]} {e["event_type"]}, {e["event_date"]} 접수' for e in body['new_events']),
                  f'{body["fiscal_year"]}년 사업연도 감사의견을 확인할 수 없는 회사 {body["audit_unknown"]}개',
                  *(f'확인할 점: {text}' for text in body['watch'])]
    facts += change_lines(body.get('changes'))
    return facts + [line for claim in draft['claims'] for line in claim_lines(claim)]


def save(conn, draft, written=None, report_date=None):
    '''리포트 1건 저장 → report_id. 같은 날짜의 같은 리포트는 번호를 유지하고 내용만 교체. written이 없으면 기본 문장'''
    written = written or default_written(draft)
    report_id = conn.execute(
        '''INSERT INTO reports (report_date, base_date, kind, sector_name, headline, summary, body, status, rule_version, prompt_version,
                                llm_model, usage)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT ON CONSTRAINT uq_reports_day DO UPDATE SET
               base_date = EXCLUDED.base_date, headline = EXCLUDED.headline, summary = EXCLUDED.summary, body = EXCLUDED.body,
               status = EXCLUDED.status, rule_version = EXCLUDED.rule_version, prompt_version = EXCLUDED.prompt_version,
               llm_model = EXCLUDED.llm_model, usage = EXCLUDED.usage, generated_at = now()
           RETURNING report_id''',
        (report_date or datetime.now(KST).date(), draft['base_date'], draft['kind'], draft['sector_name'], written['headline'].strip(),
         Jsonb(written['summary']), Jsonb({**draft['body'], 'facts': report_facts(draft)}), written['status'], RULE_VERSION,
         PROMPT_VERSION if written['llm_model'] else None, written['llm_model'], Jsonb(written['usage']))).fetchone()[0]
    pattern = name_pattern(draft['names'])
    claims = [{**c, 'text': text.strip(), 'evidence': match_evidence(c, text, pattern, draft['sector_name'])}
              for c, text in zip(draft['claims'], written['claims'])]
    fill_titles(conn, claims)
    conn.execute('DELETE FROM report_claims WHERE report_id = %s', (report_id,))
    with conn.cursor() as cur:
        cur.executemany(
            'INSERT INTO report_claims (report_id, seq, text, tone, rule, values, evidence) VALUES (%s, %s, %s, %s, %s, %s, %s)',
            [(report_id, n, c['text'], c['tone'], c['rule'], Jsonb(c['values']), Jsonb(c['evidence']))
             for n, c in enumerate(claims, start=1)])
    conn.commit()
    return report_id
