'''관심 종목 종합 리포트 (WAT-03, docs/spec/functions.md 4-4)

POST /api/me/watchlist/report
- 회원이 열 때 생성하고, 가장 최근 오늘의 리포트가 바뀔 때까지 저장한 1건을 응답. 본인의 리포트만 조회
- 시세 기준일, 공시 기준일, 지수, 산업군 중앙값, 이슈는 가장 최근 시장·산업군 리포트의 값을 그대로 사용
- 숫자, 목록, 제목, 고른 이유는 이 파일이 작성. LLM을 사용하지 않음
'''

import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import Date, bindparam, select, text
from sqlalchemy.orm import Session

from app.activity import today_kst
from app.auth import get_current_user_id
from app.chat.events import EVENT_LABELS
from app.db import get_db
from app.errors import AppError
from app.models import Report, RuleFinding, UserWatchlist, UserWatchlistReport
from app.reports import latest_report
from app.stock_prices import price_facts, price_query
from app.watchlist import WatchItem, get_watchlist_entries, watch_items

BIG_MOVE = 5  # 크게 움직인 종목의 하루 등락률(%)
SECTOR_GAP = 3  # 산업군과 다르게 움직인 종목의 중앙값과의 차이(%p)
MAX_FIRST, MAX_FILINGS, MAX_NEWS = 3, 3, 3
MAX_DAYS = 7  # 새 공시와 보도자료를 찾는 최대 기간
HEADLINE_MAX = 60
NOTABLE = re.compile('상장폐지|상장적격성|관리종목|회생절차|횡령|배임|부도|불성실공시')
EVENT_TEXT = {'유상증자': '유상증자 결정', '전환사채': '전환사채 발행 결정', '최대주주변경': '최대주주 변경',
              '감자': '감자 결정', '회사분할': '회사 분할 결정'}
RISK_RULES = {'listing_risk': '상장 위험', 'audit_risk': '감사 위험', 'financial_burden': '재무 부담'}
FILINGS = text('''
    SELECT c.stock_code, d.rcept_no, d.report_nm, d.rcept_dt, e.event_type
    FROM raw_corp_codes c JOIN raw_disclosures d ON d.corp_code = c.corp_code
    LEFT JOIN events e ON e.rcept_no = d.rcept_no AND e.withdrawn_on IS NULL
    WHERE c.stock_code IN :codes AND d.rcept_dt BETWEEN :start AND :end
    ORDER BY d.rcept_dt DESC, d.rcept_no DESC
''').bindparams(bindparam('codes', expanding=True), bindparam('start', type_=Date), bindparam('end', type_=Date)).columns(
    rcept_dt=Date)
PRESS = text('''
    SELECT title, publisher, published_at, url FROM raw_press_releases
    WHERE published_at BETWEEN :start AND :end ORDER BY published_at DESC, source, source_key
''').bindparams(bindparam('start', type_=Date), bindparam('end', type_=Date)).columns(published_at=Date)

router = APIRouter(prefix='/api/me/watchlist')


class WatchlistReport(BaseModel):
    report_date: date
    base_date: date
    filing_date: date
    headline: str
    summary: list[str]
    body: dict


class WatchlistReportResult(BaseModel):
    report: WatchlistReport | None  # 등록한 종목이 없으면 null
    changed: bool  # 리포트를 만든 뒤 관심 종목이 바뀌었는지 여부


def title_pattern(name: str) -> re.Pattern:
    '''제목에서 회사 이름을 한 단어로 찾는 식. 뒤에 조사가 붙은 경우까지 인정
    - '대상', '원', '선진'처럼 두 글자 이하인 이름은 일반 낱말과 겹쳐 ㈜나 (주)가 붙은 경우만 인정'''
    word, corp = re.escape(name), r'(?:㈜|\(주\))'
    end = r'(?:은|는|이|가|을|를|의|에|에서|에게|과|와|도)?(?![가-힣A-Za-z0-9])'
    if len(name) <= 2:
        return re.compile(rf'{corp}\s*{word}{end}|(?<![가-힣A-Za-z0-9]){word}\s*{corp}')
    return re.compile(rf'(?<![가-힣A-Za-z0-9]){word}{end}')


def title_key(title: str) -> str:
    '''여러 기관이 함께 낸 같은 보도자료를 찾기 위해 기호와 공백, 부제를 뺀 제목'''
    return re.sub(r'\(주\)|[^가-힣A-Za-z0-9]', '', re.split(r'\s-\s', title)[0])


def clean_title(title: str) -> str:
    return ' '.join(title.split())


def short_title(title: str) -> str:
    '''제목 줄에 쓰는 공시 이름. 정정 표시와 '주요사항보고서' 생략'''
    return re.sub(r'주요사항보고서\((.+?)\)', r'\1', re.sub(r'^\[[^\]]*\]', '', title))


def day_change(db: Session, stock: WatchItem, base_date: date) -> tuple[str, float | None]:
    '''종목 리포트와 같은 방법의 하루 등락률. 상태는 ok / no_trade / unknown'''
    prices = db.scalars(price_query(stock.code, base_date).limit(2)).all()
    if not prices or prices[0].trade_date != base_date:
        return 'no_trade', None
    _, claims, _ = price_facts(prices, stock.name, stock.code)
    return ('ok', round(claims[0].values['change'], 2)) if claims else ('unknown', None)


def movements(db: Session, stocks: list[WatchItem], market: Report) -> list[dict]:
    indices = {i['name']: i['change'] for i in market.body.get('market', {}).get('indices', [])}
    medians = {s['sector_name']: s.get('median_1d') for s in market.body.get('sectors', [])}
    rows = []
    for stock in stocks:
        status, change = day_change(db, stock, market.base_date)
        index, median = indices.get(stock.market), medians.get(stock.sector)
        rows.append({
            'stock_code': stock.code, 'stock_name': stock.name, 'market': stock.market, 'sector_name': stock.sector,
            'status': status, 'change': change,
            'index_gap': round(change - index, 2) if change is not None and index is not None else None,
            'sector_median': median,
            'sector_gap': round(change - median, 2) if change is not None and median is not None else None,
        })
    return sorted(rows, key=lambda r: (r['change'] is None, -abs(r['change'] or 0), r['stock_code']))


def new_filings(db: Session, codes: list[str], start: date, end: date) -> dict[str, list[dict]]:
    '''종목별 새 공시. 확인할 말이 든 공시, 사건 공시, 나머지 순서이고 같은 순서에서는 최신순'''
    found = defaultdict(list)
    for r in db.execute(FILINGS, {'codes': codes, 'start': start, 'end': end}).mappings():
        title = clean_title(r['report_nm'])
        found[r['stock_code']].append({'rcept_no': r['rcept_no'], 'title': title, 'date': r['rcept_dt'].isoformat(),
                                       'event_type': r['event_type'], 'notable': bool(NOTABLE.search(title))})
    return {code: sorted(rows, key=lambda f: (not f['notable'], f['event_type'] is None)) for code, rows in found.items()}


def press_releases(db: Session, stocks: list[WatchItem], end: date) -> dict[str, list[dict]]:
    '''제목에 회사 이름이 나온 최근 보도자료'''
    rows = db.execute(PRESS, {'start': end - timedelta(days=MAX_DAYS - 1), 'end': end}).mappings().all()
    found = {}
    for stock in stocks:
        pattern, items, keys = title_pattern(stock.name), [], []
        for r in rows:
            key = title_key(r['title'])
            if not pattern.search(r['title']) or key in keys:
                continue
            keys.append(key)
            items.append({'kind': 'press', 'title': clean_title(r['title']), 'publisher': r['publisher'],
                          'date': r['published_at'].isoformat(), 'url': r['url']})
        if items:
            found[stock.code] = items
    return found


def latest_issues(db: Session, market: Report) -> list[dict]:
    '''가장 최근 시장·산업군 리포트의 이슈. 같은 기사를 쓴 이슈는 1건만'''
    sectors = db.scalars(select(Report).where(
        Report.kind == 'sector', Report.report_date == market.report_date, Report.base_date == market.base_date,
    ).order_by(Report.sector_name))
    issues, seen = [], set()
    for issue in (i for report in [market, *sectors] for i in report.body.get('issues') or []):
        urls = {s['url'] for s in issue['sources']}
        if urls and not urls & seen:
            seen |= urls
            issues.append(issue)
    return issues


def related_news(stocks: list[WatchItem], press: dict[str, list[dict]], issues: list[dict]) -> tuple[list[dict], set[str]]:
    '''보도자료와 이슈를 종목별로 묶음. 회사 소식이 없는 종목은 산업군 소식을 산업군마다 1건. 뒤의 값은 회사 소식이 있는 종목'''
    groups, direct = [], set()
    for stock in stocks:
        news = [{'kind': 'news', 'text': i['text'], 'sources': i['sources']} for i in issues if stock.name in i['companies']]
        items = [*press.get(stock.code, []), *news][:MAX_NEWS]
        if items:
            direct.add(stock.code)
            groups.append({'kind': 'company', 'names': [stock.name], 'items': items})
    by_sector = defaultdict(list)
    for stock in stocks:
        if stock.code not in direct:
            by_sector[stock.sector].append(stock.name)
    for sector, names in by_sector.items():
        issue = next((i for i in issues if sector in i['sectors']), None)
        if issue:
            groups.append({'kind': 'sector', 'names': names, 'sector_name': sector,
                           'items': [{'kind': 'news', 'text': issue['text'], 'sources': issue['sources']}]})
    return groups, direct


def risk_text(finding: RuleFinding) -> str:
    values = finding.values
    if finding.rule == 'listing_risk':
        stages = ', '.join(f"{r['stage']}({date.fromisoformat(r['date']):%Y-%m-%d} 공시)" for r in values['reasons'])
        return stages + ('. 시세 기준일에 거래가 없었어요' if values['not_traded'] else '')
    year = f"{values['fiscal_year']}년"
    if finding.rule == 'audit_risk':
        reasons = [f"감사의견이 {'·'.join(values['opinions'])}"] if values['opinions'] else []
        return f"{year} " + ('이고 '.join([*reasons, '감사보고서에 계속기업 불확실성이 적혀 있어요'])
                             if values['going_concern'] else f'{reasons[0]}이에요')
    events = '·'.join(dict.fromkeys(EVENT_LABELS.get(e['event_type'], e['event_type'])
                                    for e in finding.evidence if e.get('event_type')))
    debt = '자본잠식 상태' if values['capital_impaired'] else f"부채비율 {values['debt_ratio']:.2f}%"
    top = round((1 - values['rank_threshold']) * 100)
    return f"{values.get('balance_date') or year} {debt}로 산업군 상위 {top}%이고, 최근 {values['funding_months']}개월에 {events} 공시가 있어요"


def won(amount: float) -> str:
    '''부호를 뺀 금액. 1억원 미만은 만원 단위'''
    amount = abs(amount)
    return f'{amount / 1e8:,.0f}억원' if amount >= 1e8 else f'{amount / 1e4:,.0f}만원'


def earnings(db: Session, stocks: list[WatchItem], market: Report, filing_date: date) -> list[dict]:
    '''같은 기준일에 저장된 실적 전환 판단. 기간이 없는 이전 판단은 사업연도로 표시'''
    rows = db.scalars(select(RuleFinding).where(
        RuleFinding.base_date == market.base_date, RuleFinding.filing_date == filing_date,
        RuleFinding.stock_code.in_([s.code for s in stocks]), RuleFinding.rule == 'earnings_turn').order_by(RuleFinding.seq))
    items = []
    for row in rows:
        values, year = row.values, row.values['fiscal_year']
        period, previous = values.get('period') or f'{year}년', values.get('previous_period') or f'{year - 1}년'
        before, now = ('손실', '이익') if values['operating_income'] > 0 else ('이익', '손실')
        items.append({
            'stock_code': row.stock_code, 'stock_name': row.stock_name, 'turn': values['turn'],
            'short': f"{period} 영업이익이 {values['turn'].split()[0]}로 바뀌었어요",
            'text': f"{previous} 영업{before} {won(values['previous_operating_income'])}에서 "
                    f"{period} 영업{now} {won(values['operating_income'])}으로 바뀌었어요",
            'reclassified': bool(values.get('reclassified')),
            'report_name': values.get('report_name') or f'{year}년 사업보고서',
            'rcept_no': next((e['rcept_no'] for e in row.evidence if e.get('rcept_no')), None)})
    return items


def risks(db: Session, stocks: list[WatchItem], market: Report, filing_date: date) -> dict:
    '''같은 기준일의 저장된 판단. 판단 자체가 없으면 checked가 거짓'''
    snapshot = (RuleFinding.base_date == market.base_date, RuleFinding.filing_date == filing_date)
    checked = db.scalar(select(RuleFinding.seq).where(*snapshot).limit(1)) is not None
    codes = [s.code for s in stocks]
    rows = db.scalars(select(RuleFinding).where(*snapshot, RuleFinding.stock_code.in_(codes), RuleFinding.rule.in_(RISK_RULES))
                      .order_by(RuleFinding.seq))
    items = [{'stock_code': r.stock_code, 'stock_name': r.stock_name, 'name': RISK_RULES[r.rule], 'text': risk_text(r)}
             for r in rows]
    unknown = set()
    for report in db.scalars(select(Report).where(
            Report.kind == 'sector', Report.report_date == market.report_date, Report.base_date == market.base_date,
            Report.sector_name.in_({s.sector for s in stocks}))):
        unknown |= {c['stock_code'] for c in report.body.get('audit_unknown_companies') or []}
    return {'checked': checked, 'items': items, 'audit_unknown': [s.name for s in stocks if s.code in unknown]}


def first_checks(moves: list[dict], filings: dict, press: dict, risk_names: dict[str, list[str]],
                 turns: dict[str, dict]) -> list[dict]:
    '''먼저 확인할 종목. 새로운 일이 있는 종목만 고르고 순서는 기능 명세서 WAT-03의 표
    - 실적 전환은 고른 이유에만 덧붙이고, 고르거나 순서를 정할 때는 사용하지 않음'''
    found = []
    for move in moves:
        code, change = move['stock_code'], move['change']
        rows = filings.get(code, [])
        notable = next((f for f in rows if f['notable']), None)
        event = next((f for f in rows if f['event_type']), None)
        big = change is not None and abs(change) >= BIG_MOVE
        moved = f'시세 기준일에 {change:+.2f}% 움직였어요' if big else None
        if notable:
            title = short_title(notable['title'])
            order, label, short, reasons = 1, '주요 공시', title, [f"'{title}' 공시가 나왔어요", moved]
        elif event:
            kind = EVENT_TEXT.get(event['event_type'], event['event_type'])
            order, label, short, reasons = 2, '사건 공시', kind, [f'{kind} 공시가 나왔어요', moved]
        elif code in press:
            org = (press[code][0]['publisher'] or '기관').split()[0]
            order, label, short, reasons = 3, '보도자료', f'{org} 보도자료', [f'{org} 보도자료 제목에 회사 이름이 나왔어요', moved]
        elif big:
            order, label, short, reasons = 4, '큰 움직임', f'하루 {change:+.2f}%', [moved]
        elif rows:
            order, label, short, reasons = 5, '새 공시', f'새 공시 {len(rows)}건', [f'새 공시가 {len(rows)}건 나왔어요']
        else:
            continue
        if turn := turns.get(code):
            reasons.append(turn['short'] + (' (손익 재분류 영향 있음)' if turn['reclassified'] else ''))
        names = risk_names.get(code, [])
        if names:
            reasons.append(f"{'·'.join(names)}에도 해당해요")
        found.append(((order, not names, -abs(change or 0), code), {
            'stock_code': code, 'stock_name': move['stock_name'], 'label': label, 'short': short,
            'reason': '. '.join(r for r in reasons if r)}))
    return [item for _, item in sorted(found, key=lambda pair: pair[0])[:MAX_FIRST]]


def headline_of(first: list[dict]) -> str:
    if not first:
        return '내 종목에 새 공시와 큰 움직임이 없어요'
    parts = [f"{f['stock_name']} {f['short']}" for f in first[:2]]
    line = ', '.join(parts)
    if len(line) > HEADLINE_MAX:
        line = parts[0]
    return line if len(line) <= HEADLINE_MAX else line[:HEADLINE_MAX - 1] + '…'


def summary_lines(moves, first, filing_count, news_count) -> list[str]:
    '''요약 3줄: 오르고 내린 종목 수, 먼저 확인할 종목, 새 공시와 소식 건수'''
    changes = [m['change'] for m in moves if m['change'] is not None]
    up, down = sum(c > 0 for c in changes), sum(c < 0 for c in changes)
    moved = (f'{up}개가 오르고 {down}개가 내렸어요' if up and down else f'{up}개가 올랐어요' if up
             else f'{down}개가 내렸어요' if down else '')
    counts = [(sum(c == 0 for c in changes), '등락률이 0%예요'),
              (sum(m['status'] == 'no_trade' for m in moves), '기준일에 거래가 없었어요'),
              (sum(m['status'] == 'unknown' for m in moves), '등락률을 확인할 수 없어요')]
    lines = [f'{len(moves)}종목 중 ' + '. '.join(filter(None, [moved, *(f'{n}개는 {word}' for n, word in counts if n)])),
             '먼저 확인할 종목: ' + ', '.join(f['stock_name'] for f in first) if first else '먼저 확인할 종목이 없어요']
    news = [f'{name} {n}건' for name, n in (('새 공시', filing_count), ('관련 소식', news_count)) if n]
    lines.append(', '.join(news) + '이 있어요' if news else '새 공시와 관련 소식이 없어요')
    return lines


def filing_start(previous: UserWatchlistReport | None, base_date: date, filing_date: date) -> date:
    '''새 공시를 찾는 첫날: 직전 리포트의 공시 기준일 다음 날. 최대 7일
    - 첫 리포트는 시세 기준일 다음 날. 두 기준일이 같으면 그날'''
    if previous is None:
        start = min(base_date + timedelta(days=1), filing_date)
    elif previous.filing_date < filing_date:
        start = previous.filing_date + timedelta(days=1)
    else:
        start = date.fromisoformat(previous.body['filing_start'])
    return max(start, filing_date - timedelta(days=MAX_DAYS - 1))


def build(db: Session, user_id: int, entries: list[UserWatchlist], market: Report, filing_date: date,
          previous: UserWatchlistReport | None) -> UserWatchlistReport:
    stocks = watch_items(db, entries)
    codes = [e.stock_code for e in entries]
    start = filing_start(previous, market.base_date, filing_date)
    moves = movements(db, stocks, market)
    filings = new_filings(db, codes, start, filing_date)
    press = press_releases(db, stocks, market.report_date)
    news, direct = related_news(stocks, press, latest_issues(db, market))
    risk = risks(db, stocks, market, filing_date)
    risk_names = defaultdict(list)
    for item in risk['items']:
        risk_names[item['stock_code']].append(item['name'])
    turned = earnings(db, stocks, market, filing_date)
    first = first_checks(moves, filings, press, risk_names, {t['stock_code']: t for t in turned})
    different = [m for m in moves if m['sector_gap'] is not None and m['change'] * m['sector_median'] < 0
                 and abs(m['sector_gap']) >= SECTOR_GAP]
    unchanged = [m['stock_name'] for m in moves if m['change'] is not None and abs(m['change']) < BIG_MOVE
                 and m['stock_code'] not in filings and m['stock_code'] not in direct]
    summary = summary_lines(moves, first, sum(map(len, filings.values())), sum(len(g['items']) for g in news))
    return UserWatchlistReport(
        user_id=user_id, report_date=market.report_date, base_date=market.base_date, filing_date=filing_date,
        headline=headline_of(first), summary=summary,
        generated_at=datetime.now(timezone.utc),
        body={
            'stock_codes': codes, 'filing_start': start.isoformat(), 'first': first, 'moves': moves,
            'indices': [{'name': i['name'], 'change': i['change']} for i in market.body.get('market', {}).get('indices', [])],
            'filings': [{'stock_name': m['stock_name'], 'total': len(filings[m['stock_code']]),
                         'items': filings[m['stock_code']][:MAX_FILINGS]} for m in moves if m['stock_code'] in filings],
            'news': news, 'different': different, 'earnings': turned, 'risks': risk, 'unchanged': unchanged,
        })


def lock_user(db: Session, user_id: int) -> None:
    '''같은 회원이 동시에 연 요청은 차례로 처리해 한 번만 생성. 트랜잭션이 끝나면 해제'''
    if db.get_bind().dialect.name == 'postgresql':
        db.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))'), {'key': f'watchlist-report:{user_id}'})


def saved_report(db: Session, user_id: int) -> UserWatchlistReport | None:
    # 잠금을 기다리는 동안 다른 요청이 저장한 값을 다시 읽음
    return db.get(UserWatchlistReport, user_id, populate_existing=True)


@router.post('/report')
def open_watchlist_report(user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db)) -> WatchlistReportResult:
    entries = get_watchlist_entries(db, user_id)
    if not entries:
        return WatchlistReportResult(report=None, changed=False)
    market = latest_report(db, today_kst())
    if market is None:
        raise AppError(404, 'REPORT_NOT_READY', '오늘의 리포트를 준비 중이에요')
    filing_date = date.fromisoformat(market.body.get('filing_date') or market.base_date.isoformat())
    dates = (market.report_date, market.base_date, filing_date)

    def current(report):
        return report is not None and (report.report_date, report.base_date, report.filing_date) == dates

    report = saved_report(db, user_id)
    if not current(report):
        lock_user(db, user_id)
        report = saved_report(db, user_id)
        if not current(report):
            report = db.merge(build(db, user_id, entries, market, filing_date, report))
            db.commit()
    return WatchlistReportResult(
        report=WatchlistReport.model_validate(report, from_attributes=True),
        changed={e.stock_code for e in entries} != set(report.body['stock_codes']))
