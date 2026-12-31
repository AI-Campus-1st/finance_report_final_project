'''상장 위험 규칙에 쓰는 공시의 단계 판정 (기획안 3-3, 기준값은 `shared/ontology.json`의 `listing_risk`)

- 공시가 나왔는지가 아니라 회사의 지금 상태로 판단. 최근 12개월 공시를 접수 순서로 읽어 회사마다 마지막 단계만 사용
- 네 종류
  - 상장폐지: 사유 발생 → 심사 대상 결정 → 상장폐지 기준 해당 결정 → 이의신청·개선기간 → 상장폐지 결정. 해소하면 제외
  - 회생절차: 개시 신청 → 개시 결정 → 회생계획 인가 → 종결. 종결, 기각, 취하면 제외. 폐지는 회생에 실패한 단계라 포함
  - 횡령·배임: 본문의 금액이 자기자본의 기준 비율 이상. 무혐의 등으로 끝나면 제외. 금액을 확인할 수 없으면 판단하지 않음
  - 불성실공시: 불성실공시법인으로 지정되고 본문의 누계 벌점이 기준 이상. 지정 예고와 유예는 제외
- 상장폐지와 회생절차는 개선기간 등으로 1년 넘게 새 공시 없이 이어지기도 함. 오래 거래가 없는 회사(halted)는 더 오래된 공시까지 읽음
  - 거래 중인 회사는 해소 공시 없이 거래만 다시 시작한 경우가 있어 오래된 공시를 쓰지 않음
- 사용하지 않는 공시
  - 주가나 시가총액 미달에 따른 우려 안내, 신주인수권·우선주처럼 보통주가 아닌 증권의 상장폐지
  - 자진 상장폐지나 시장 이전. 제목이 `상장폐지결정`뿐이거나 이전상장이라고 적힌 공시
  - 자회사의 일을 모회사가 알린 공시. 정정 공시는 제목에 표시가 없는 경우가 있어 본문으로도 확인
- 사유가 추가되거나 절차 안내만 나온 공시는 이미 더 진행된 단계를 되돌리지 않음
'''
import re

import pandas as pd

# 제목으로 읽을 공시를 고르는 식 (DB 조회용)
TITLES = '상장폐지|상장적격성|개선기간|상장유지|정리매매|주권매매거래정지|불성실공시법인|횡령|배임|회생'
KINDS = ('상장폐지', '회생절차', '횡령·배임', '불성실공시')
RATIO_MAX = 10_000  # 비율 칸에 금액을 잘못 적은 공시 제외 (%)

SUBSIDIARY = re.compile('자회사의|종속회사의|출자법인|피보증')
SUBSIDIARY_BODY = re.compile(r'(?:자회사|종속회사)인 \|')
NOT_DELISTING = re.compile('신주인수권|우선주|WR|해외증권|우려|승인을위한|내부결산|변경상장|우회상장|이전상장')
UNFIT = re.compile('상장폐지 ?기준에 해당한다고 결정')  # 상장적격성 실질심사 결과. 이의신청 전이라 상장폐지 결정과 구분
CLEARED = re.compile('혐의 ?없음|불송치|불기소|무죄|각하')
NOT_CLEARED = re.compile(r'유죄|송 ?치\)|징역|기소되|구속|일부')

ADDED = '상장폐지 사유 발생'  # 이미 진행 중인 단계를 되돌리지 않는 단계
DECIDED = '상장폐지 결정'
SOLVED = '해소'


def delisting_stage(title, body=''):
    '''상장폐지 단계. title은 공백을 지운 제목. 단계와 관계없는 공시면 None'''
    if title == '주권매매거래정지':  # 사유를 제목에 적지 않은 공시
        return ADDED if re.search(r'정지사유 \| 상장폐지 사유', body) else None
    if NOT_DELISTING.search(title) or title == '상장폐지결정' or not re.search('상장폐지|상장적격성|상장유지|개선기간|정리매매', title):
        return None
    if '실질심사결과안내' in title:  # 제목에 결과를 적지 않은 공시
        return '상장폐지 기준 해당 결정' if UNFIT.search(body) else None
    if '가처분' in title:
        return DECIDED if re.search('취하|기각|각하', title) else '상장폐지 결정에 대한 가처분 신청'
    if re.search('정리매매(?:절차)?(?:개시|재개)|상장폐지결정|상장폐지및', title):
        return DECIDED
    if re.search(r'제외결정|상장유지|미해당|사유해소\)?$', title) and not re.search('사유추가|지속', title):
        return SOLVED
    if '매매거래정지해제' in title:
        return SOLVED
    if re.search('개선기간이?부여', title):
        return '상장폐지 개선기간 부여'
    if '이의신청' in title:
        return '상장폐지 이의신청'
    if re.search('대상결정(?!기한)|심사진행', title):
        return '상장폐지 심사 대상 결정'
    if re.search('사유(?:추가)?발생|사유추가|상장폐지기준해당|(?:상장폐지|실질심사)관련|기한안내|상장폐지절차.*미진행', title):
        return ADDED
    return None


def rehabilitation_stage(title):
    if '항고' not in title and re.search('신청기각|종결결정|취하|사유해소', title):
        return SOLVED
    if re.search('조회공시|채권자에의한|M&A|항고|관련시장안내|판결', title):
        return None
    for words, stage in (('폐지결정', '회생절차 폐지'), ('종결신청|계획인가', '회생계획 인가'), ('개시결정', '회생절차 개시 결정'),
                         ('개시신청', '회생절차 개시 신청')):
        if re.search(words, title):
            return stage
    return None


def amount(pattern, body):
    found = re.search(pattern + r'\s*\|\s*([\d.,]*\d)', body)
    return float(found[1].replace(',', '')) if found else None


def cleared(title, body):
    '''횡령·배임 혐의가 없다고 끝난 공시인지. 일부만 무혐의거나 재판이 이어지면 아님'''
    detail = re.sub(r'^.*?(?:진행사항|사실확인 내용)\s*\|', '', body)[:600]
    return '혐의발생' not in title and bool(CLEARED.search(detail)) and not NOT_CLEARED.search(detail)


def listing_states(filings, filing_date, months, halted_months, embezzlement_pct, penalty_points, halted=()):
    '''{종목코드: [사유]}. 해소 공시로 끝난 사유도 `stage`가 SOLVED인 상태로 포함. 사유는 `kind`, `stage`(화면에 쓰는 말), `date`, `rcept_no`, `title`과 횡령·배임의 `ratio`, 불성실공시의 `points`

    filings: rcept_no, rcept_dt, stock_code, report_nm, body. filing_date까지 최근 months개월만 사용
    halted: 오래 거래가 없는 종목코드. 상장폐지와 회생절차만 최근 halted_months개월까지 사용
    '''
    if filings.empty:
        return {}
    days = pd.to_datetime(filings['rcept_dt'])
    until = pd.Timestamp(filing_date)
    recent = days > until - pd.DateOffset(months=months)
    older = (days > until - pd.DateOffset(months=halted_months)) & filings['stock_code'].isin(list(halted))
    found = {}  # (종목코드, 종류): 마지막 사유
    ratios = {}
    for row in filings.assign(recent=recent)[(recent | older) & (days <= until)].sort_values('rcept_no').itertuples():
        title = re.sub(r'\s|\[[^\]]*\]', '', row.report_nm)
        body = re.sub(r'\s+', ' ', row.body) if isinstance(row.body, str) else ''
        if SUBSIDIARY.search(title) or SUBSIDIARY_BODY.search(body):
            continue
        base = {'date': f'{pd.Timestamp(row.rcept_dt):%Y-%m-%d}', 'rcept_no': row.rcept_no, 'title': row.report_nm.strip()}
        if stage := delisting_stage(title, body):
            key = row.stock_code, '상장폐지'
            if stage != ADDED or found.get(key, {}).get('stage', SOLVED) in (SOLVED, ADDED):
                found[key] = {'kind': '상장폐지', 'stage': stage, **base}
        if '회생' in title and (stage := rehabilitation_stage(title)):
            found[row.stock_code, '회생절차'] = {'kind': '회생절차', 'stage': stage, **base}
        if not row.recent:
            continue
        if re.match('횡령[ㆍ·]배임', title):
            key = row.stock_code, '횡령·배임'
            ratio = amount(r'자기자본대비\(%\)', body)
            if ratio is not None and ratio < RATIO_MAX:
                ratios[row.stock_code] = ratio
            ratio = ratios.get(row.stock_code)
            if cleared(title, body):
                found[key] = {'kind': '횡령·배임', 'stage': SOLVED, **base}
            elif ratio is None or ratio < embezzlement_pct:
                found.pop(key, None)
            else:
                word = '혐의' if '혐의' in title else '확인'
                found[key] = {'kind': '횡령·배임', 'stage': f'횡령·배임 {word} 금액 자기자본의 {ratio:g}%', 'ratio': ratio, **base}
        if re.match('불성실공시법인지정(?!예고|유예)', title):
            key = row.stock_code, '불성실공시'
            points = amount(r'부과벌점\(당해 부과벌점 포함\)', body)
            points = amount('누계벌점', body) if points is None else points
            if points is not None and points >= penalty_points:
                found[key] = {'kind': '불성실공시', 'stage': f'불성실공시 누계 벌점 {points:g}점', 'points': points, **base}
            elif points is not None:
                found.pop(key, None)
    states = {}
    for (code, _), reason in sorted(found.items(), key=lambda item: KINDS.index(item[0][1])):
        states.setdefault(code, []).append(reason)
    return states


def split_solved(states):
    '''listing_states() 결과를 (남은 사유, 해소된 사유)로 나눔. 해소된 사유는 {종목코드: {종류: 사유}}'''
    risks = {code: left for code, reasons in states.items() if (left := [r for r in reasons if r['stage'] != SOLVED])}
    solved = {code: done for code, reasons in states.items() if (done := {r['kind']: r for r in reasons if r['stage'] == SOLVED})}
    return risks, solved


def listing_risks(*args):
    '''남은 사유만. 인자는 listing_states()와 같음'''
    return split_solved(listing_states(*args))[0]
