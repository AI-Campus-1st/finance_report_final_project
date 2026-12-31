'''관심 종목 종합 리포트(WAT-03): 새 공시와 보도자료 연결, 먼저 확인할 종목의 순서, 저장과 다시 만들기'''

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from app import watchlist_report
from app.db import get_db
from app.main import app
from app.models import RawCorpCode, RawPrice, Report, RuleFinding, StockSector, UserWatchlistReport
from app.watchlist_report import filing_start, first_checks, headline_of, risk_text, summary_lines, title_key, title_pattern, won

URL = '/api/me/watchlist/report'
BASE, FILING, DAY = date(2026, 12, 29), date(2026, 12, 30), date(2026, 12, 31)
SECTOR = '제약 및 바이오'
TURN = {'fiscal_year': 2026, 'period': '2026년 1~3분기', 'previous_period': '2025년 1~3분기', 'report_name': '2026년 3분기보고서',
        'operating_income': 14_680_000_000.0, 'previous_operating_income': -4_710_000_000.0, 'turn': '흑자 전환',
        'reclassified': False}
STOCKS = {'000001': ('가나전자', 'KOSPI', SECTOR, 1.24), '000002': ('다라바이오', 'KOSDAQ', SECTOR, -6.82),
          '000003': ('마바유통', 'KOSPI', '필수소비재', 0.42), '000004': ('사아소재', 'KOSDAQ', '소재', None),
          '000005': ('자차금융', 'KOSPI', '금융', -0.31)}


@pytest.fixture
def factory(db_session):
    with db_session.begin() as db:
        db.execute(text('''CREATE TABLE raw_disclosures (rcept_no text PRIMARY KEY, corp_code text, report_nm text,
                           rcept_dt date)'''))
        db.execute(text('CREATE TABLE events (rcept_no text PRIMARY KEY, event_type text, withdrawn_on date)'))
        db.execute(text('''CREATE TABLE raw_press_releases (source text, source_key text, title text, publisher text,
                           published_at date, url text)'''))
        for code, (name, market, sector, change) in STOCKS.items():
            db.add(StockSector(base_date=BASE, stock_code=code, stock_name=name, market=market, sector_name=sector))
            db.add(RawCorpCode(corp_code=f'00{code}', corp_name=name, stock_code=code))
            # 등락률이 없는 종목은 기준일에 거래량 0
            db.add(RawPrice(stock_code=code, trade_date=BASE, source='krx', close=1000, reference_price=1000,
                            source_change_pct=change or 0, volume=0 if change is None else 10))
        add_market(db, DAY, BASE, FILING)
    return db_session


@pytest.fixture(autouse=True)
def builds(monkeypatch):
    calls, build = [], watchlist_report.build

    def counted(*args):
        calls.append(args)
        return build(*args)

    monkeypatch.setattr(watchlist_report, 'today_kst', lambda: DAY + timedelta(days=5))
    monkeypatch.setattr(watchlist_report, 'build', counted)
    return calls


def add_market(db, day, base, filing, issues=()):
    db.add(Report(report_date=day, base_date=base, kind='market', headline='오늘', summary=[], status='generated',
                  rule_version='v', body={
                      'filing_date': filing.isoformat(), 'issues': list(issues),
                      'market': {'indices': [{'name': 'KOSPI', 'change': 0.35}, {'name': 'KOSDAQ', 'change': -0.42}]},
                      'sectors': [{'sector_name': SECTOR, 'median_1d': 0.5}, {'sector_name': '금융', 'median_1d': None}]}))


def add_findings(factory, *rows):
    with factory.begin() as db:
        for seq, (code, rule, values) in enumerate(rows):
            db.add(RuleFinding(base_date=BASE, filing_date=FILING, seq=seq, rule=rule, sector_name=STOCKS[code][2], stock_code=code,
                               stock_name=STOCKS[code][0], values=values, evidence=[{'type': 'disclosure', 'rcept_no': f'20261114{code}'}],
                               criteria='기준', rule_version='v'))


def add_filing(factory, receipt, code, title, day, event=None, withdrawn=None):
    with factory.begin() as db:
        db.execute(text('INSERT INTO raw_disclosures VALUES (:r, :c, :t, :d)'),
                   {'r': receipt, 'c': f'00{code}', 't': title, 'd': day.isoformat()})
        if event:
            db.execute(text('INSERT INTO events VALUES (:r, :e, :w)'), {'r': receipt, 'e': event, 'w': withdrawn})


def add_press(factory, key, title, day=DAY, publisher='공정거래위원회 카르텔조사과', source='korea_kr'):
    with factory.begin() as db:
        db.execute(text("INSERT INTO raw_press_releases VALUES (:s, :k, :t, :p, :d, 'https://example.com')"),
                   {'s': source, 'k': key, 't': title, 'p': publisher, 'd': day.isoformat()})


def watch(client, *codes, headers=None):
    for code in codes or STOCKS:
        assert client.post('/api/me/watchlist', json={'stock_code': code}, headers=headers).status_code == 201


def opened(client, **options):
    response = client.post(URL, **options)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize('name,title,linked', [
    ('대상', '지원 대상 확대', False), ('대상', '대상㈜ 과징금 부과', True), ('대상', '(주)대상의 담합 제재', True),
    ('대상', '주식회사(주) 지원대상(주) 확대', False),
    ('선진', '선진 금융제도 도입', False), ('원', '1억 원 지원', False),
    ('효성', '실효성 있는 제도 마련', False), ('테스', '테스트 환경 확대', False),
    ('효성중공업', '효성중공업의 하도급법 위반 제재', True), ('효성중공업', '효성중공업㈜ 제재', True),
    ('삼성전자', '삼성전자·SK하이닉스 간담회', True), ('삼성전자', '삼성전자서비스 제재', False),
    ('삼성전자', '구삼성전자 부지', False), ('현대건설', '현대건설(주)와 협약', True), ('KT&G', 'KT&G 제재', True),
])
def test_company_name_in_press_title(name, title, linked):
    assert bool(title_pattern(name).search(title)) == linked


def test_same_press_release_from_two_agencies_shown_once(client, factory):
    add_press(factory, '1', '가나전자(주)의 거래상 지위 남용 제재 - 과징금 3억 원')
    add_press(factory, '2', '「가나전자의 거래상 지위 남용」 제재', source='fsc')
    add_press(factory, '3', '가나전자 오래된 제재', DAY - timedelta(days=7))
    add_press(factory, '4', '가나전자 앞으로 나올 자료', DAY + timedelta(days=1))
    watch(client, '000001')
    [group] = opened(client)['report']['body']['news']
    assert [i['title'] for i in group['items']] == ['「가나전자의 거래상 지위 남용」 제재']
    assert title_key('A(주) 제재 - 부제') == title_key('A 제재')


def test_report_content(client, factory):
    add_filing(factory, '20261230000001', '000002', '주요사항보고서(유상증자결정)', FILING, '유상증자')
    add_filing(factory, '20261230000002', '000002', '분기보고서', FILING)
    add_filing(factory, '20261230000003', '000003', '불성실공시법인지정예고       (공시번복)', FILING)
    add_filing(factory, '20261229000004', '000001', '기준일 이전 공시', BASE)
    add_press(factory, '1', '가나전자 하도급법 위반 제재')
    add_findings(factory, ('000003', 'listing_risk', {'not_traded': True, 'reasons': [
        {'kind': '상장폐지', 'stage': '상장폐지 사유 발생', 'date': '2026-12-01', 'rcept_no': '20261201000001'}]}),
                 ('000003', 'audit_risk', {'fiscal_year': 2025, 'opinions': [], 'going_concern': True}),
                 ('000003', 'earnings_turn', TURN))
    with factory.begin() as db:
        db.add(Report(report_date=DAY, base_date=BASE, kind='sector', sector_name='금융', headline='금융', summary=[],
                      status='generated', rule_version='v', body={
                          'issues': [{'text': '금융 소식이에요', 'sectors': ['금융'], 'companies': [], 'sources': [
                              {'title': '기사', 'url': 'https://example.com/a', 'publisher': '신문'}]}],
                          'audit_unknown_companies': [{'stock_code': '000005', 'stock_name': '자차금융'}]}))
    watch(client)
    report = opened(client)['report']
    body = report['body']

    assert (report['report_date'], report['base_date'], report['filing_date']) == ('2026-12-31', '2026-12-29', '2026-12-30')
    assert report['headline'] == '마바유통 불성실공시법인지정예고 (공시번복), 다라바이오 유상증자 결정'
    assert report['summary'] == ['5종목 중 2개가 오르고 2개가 내렸어요. 1개는 기준일에 거래가 없었어요',
                                 '먼저 확인할 종목: 마바유통, 다라바이오, 가나전자', '새 공시 3건, 관련 소식 2건이 있어요']
    assert [(f['stock_name'], f['label']) for f in body['first']] == [
        ('마바유통', '주요 공시'), ('다라바이오', '사건 공시'), ('가나전자', '보도자료')]
    assert body['first'][0]['reason'].endswith('2026년 1~3분기 영업이익이 흑자로 바뀌었어요. 상장 위험·감사 위험에도 해당해요')
    assert body['first'][1]['reason'] == '유상증자 결정 공시가 나왔어요. 시세 기준일에 -6.82% 움직였어요'
    # 등록한 종목은 모두 표시. 많이 움직인 순서이고 거래가 없던 종목은 마지막
    assert [(m['stock_code'], m['change'], m['index_gap']) for m in body['moves']] == [
        ('000002', -6.82, -6.4), ('000001', 1.24, 0.89), ('000003', 0.42, 0.07), ('000005', -0.31, -0.66), ('000004', None, None)]
    assert body['moves'][-1]['status'] == 'no_trade'
    assert [(f['stock_name'], f['total'], f['items'][0]['title']) for f in body['filings']] == [
        ('다라바이오', 2, '주요사항보고서(유상증자결정)'), ('마바유통', 1, '불성실공시법인지정예고 (공시번복)')]
    assert [(n['kind'], n['names']) for n in body['news']] == [('company', ['가나전자']), ('sector', ['자차금융'])]
    assert [d['stock_code'] for d in body['different']] == ['000002']
    assert [(r['stock_code'], r['name']) for r in body['risks']['items']] == [('000003', '상장 위험'), ('000003', '감사 위험')]
    assert body['risks']['checked'] and body['risks']['audit_unknown'] == ['자차금융']
    assert body['unchanged'] == ['자차금융']  # 산업군 소식만 있는 종목은 변화 없는 종목


def test_earnings_turn_listed_but_does_not_pick_stock(client, factory):
    old = {'fiscal_year': 2025, 'operating_income': -32_000_000.0, 'previous_operating_income': 210_000_000_000.0, 'turn': '적자 전환'}
    add_findings(factory, ('000001', 'earnings_turn', {**TURN, 'reclassified': True}), ('000005', 'earnings_turn', old))
    watch(client)
    report = opened(client)['report']
    assert [(e['stock_name'], e['turn'], e['text'], e['reclassified'], e['report_name']) for e in report['body']['earnings']] == [
        ('가나전자', '흑자 전환', '2025년 1~3분기 영업손실 47억원에서 2026년 1~3분기 영업이익 147억원으로 바뀌었어요', True, '2026년 3분기보고서'),
        ('자차금융', '적자 전환', '2024년 영업이익 2,100억원에서 2025년 영업손실 3,200만원으로 바뀌었어요', False, '2025년 사업보고서')]
    assert report['body']['earnings'][0]['rcept_no'].startswith('20261114')
    assert [f['stock_name'] for f in report['body']['first']] == ['다라바이오']  # 큰 움직임만 있고 실적 전환은 고르지 않음
    assert report['body']['risks']['items'] == [] and '가나전자' in report['body']['unchanged']


def test_withdrawn_event_is_ordinary_filing(client, factory):
    add_filing(factory, '20261230000001', '000001', '유상증자결정', FILING, '유상증자', '2026-12-30')
    watch(client, '000001')
    assert opened(client)['report']['body']['first'][0]['label'] == '새 공시'


def test_company_news_from_issues_and_same_article_once(client, factory):
    issue = {'text': '가나전자가 공장을 지어요', 'sectors': [SECTOR], 'companies': ['가나전자'],
             'sources': [{'title': '기사', 'url': 'https://example.com/a', 'publisher': '신문'}]}
    with factory.begin() as db:
        db.query(Report).delete()
        add_market(db, DAY, BASE, FILING, [issue])
        db.add(Report(report_date=DAY, base_date=BASE, kind='sector', sector_name=SECTOR, headline='산업군', summary=[],
                      status='generated', rule_version='v', body={'issues': [{**issue, 'text': '같은 기사의 다른 문장'}]}))
    watch(client, '000001', '000002')
    news = opened(client)['report']['body']['news']
    assert [(n['kind'], n['names'], [i['text'] for i in n['items']]) for n in news] == [
        ('company', ['가나전자'], ['가나전자가 공장을 지어요']), ('sector', ['다라바이오'], ['가나전자가 공장을 지어요'])]


def move(code, change=0.0):
    return {'stock_code': code, 'stock_name': f'회사{code}', 'change': change}


def filing(title='분기보고서', event=None, notable=False):
    return {'title': title, 'event_type': event, 'notable': notable}


def test_order_of_first_checks():
    moves = [move('a', 9.0), move('b'), move('c', -7.0), move('d', 1.0), move('e'), move('f', 4.99)]
    filings = {'b': [filing()], 'd': [filing(event='감자')], 'e': [filing('횡령ㆍ배임혐의발생', notable=True)]}
    order = [f['stock_code'] for f in first_checks(moves, filings, {}, {}, {})]
    assert order == ['e', 'd', 'a']
    # 같은 순서면 위험 판단이 있는 종목이 먼저. 판단만 있는 f는 선정하지 않음
    order = [f['stock_code'] for f in first_checks(moves, {}, {}, {'c': ['재무 부담'], 'f': ['감사 위험']}, {})]
    assert order == ['c', 'a']
    # 실적 전환은 이유에만 덧붙이고 순서와 선정에는 영향 없음
    turn = {'short': '2026년 1~3분기 영업이익이 적자로 바뀌었어요', 'reclassified': True}
    found = first_checks(moves, {}, {}, {}, {'c': turn, 'f': turn})
    assert [f['stock_code'] for f in found] == ['a', 'c']
    assert found[1]['reason'] == '시세 기준일에 -7.00% 움직였어요. 2026년 1~3분기 영업이익이 적자로 바뀌었어요 (손익 재분류 영향 있음)'
    assert first_checks([move('f', 4.99)], {}, {}, {}, {}) == []


def test_amount_unit():
    assert [won(x) for x in (-4_710_000_000, 100_000_000, -99_990_000, 1_234_500_000_000)] == [
        '47억원', '1억원', '9,999만원', '12,345억원']


def test_headline_length_and_empty():
    first = [{'stock_name': '가' * 20, 'short': '나' * 20}, {'stock_name': '다' * 20, 'short': '라' * 20}]
    assert headline_of(first) == '가' * 20 + ' ' + '나' * 20
    assert len(headline_of([{'stock_name': '가' * 20, 'short': '나' * 90}])) == 60
    assert headline_of([]) == '내 종목에 새 공시와 큰 움직임이 없어요'


def test_summary_when_nothing_happened():
    moves = [{**move('a'), 'status': 'ok'}, {**move('b', None), 'status': 'unknown'}]
    assert summary_lines(moves, [], 0, 0) == [
        '2종목 중 1개는 등락률이 0%예요. 1개는 등락률을 확인할 수 없어요', '먼저 확인할 종목이 없어요', '새 공시와 관련 소식이 없어요']


def test_risk_sentence():
    burden = RuleFinding(rule='financial_burden', evidence=[{'role': 'financial'}, {'event_type': '최대주주변경'}],
                         values={'fiscal_year': 2025, 'capital_impaired': False, 'debt_ratio': 312.4, 'rank_threshold': 0.75,
                                 'funding_months': 6})
    assert risk_text(burden) == '2025년 부채비율 312.40%로 산업군 상위 25%이고, 최근 6개월에 최대주주 변경 공시가 있어요'
    burden.values = {**burden.values, 'fiscal_year': 2026, 'balance_date': '2026년 9월 말'}
    assert risk_text(burden).startswith('2026년 9월 말 부채비율 312.40%로')
    audit = RuleFinding(rule='audit_risk', evidence=[], values={'fiscal_year': 2025, 'opinions': ['의견거절'], 'going_concern': True})
    assert risk_text(audit) == '2025년 감사의견이 의견거절이고 감사보고서에 계속기업 불확실성이 적혀 있어요'
    audit.values = {'fiscal_year': 2025, 'opinions': ['한정'], 'going_concern': False}
    assert risk_text(audit) == '2025년 감사의견이 한정이에요'
    listing = RuleFinding(rule='listing_risk', evidence=[], values={'not_traded': True, 'reasons': [
        {'kind': '상장폐지', 'stage': '상장폐지 개선기간 부여', 'date': '2026-10-02'}, {'kind': '회생절차', 'stage': '회생절차 개시 결정', 'date': '2026-11-03'}]})
    assert risk_text(listing) == ('상장폐지 개선기간 부여(2026-10-02 공시), 회생절차 개시 결정(2026-11-03 공시). '
                                  '시세 기준일에 거래가 없었어요')
    listing.values = {**listing.values, 'not_traded': False}
    assert not risk_text(listing).endswith('없었어요')


@pytest.mark.parametrize('previous,base,filing_day,expected', [
    (None, date(2026, 12, 29), date(2026, 12, 30), date(2026, 12, 30)),
    (None, date(2026, 12, 30), date(2026, 12, 30), date(2026, 12, 30)),  # 두 기준일이 같으면 그날
    (date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30), date(2026, 12, 29)),
    (date(2026, 12, 1), date(2026, 12, 29), date(2026, 12, 30), date(2026, 12, 24)),  # 최대 7일
    (date(2026, 12, 30), date(2026, 12, 30), date(2026, 12, 30), date(2026, 12, 29)),  # 공시 기준일이 그대로면 이전 기간
])
def test_period_of_new_filings(previous, base, filing_day, expected):
    saved = previous and UserWatchlistReport(filing_date=previous, body={'filing_start': '2026-12-29'})
    assert filing_start(saved, base, filing_day) == expected


def test_saved_until_market_report_changes(client, factory, builds):
    add_filing(factory, '20261230000001', '000001', '첫 공시', FILING)
    watch(client, '000001')
    first = opened(client)
    assert first['changed'] is False and opened(client) == first and len(builds) == 1

    watch(client, '000002')
    changed = opened(client)
    assert changed == {**first, 'changed': True} and len(builds) == 1

    add_filing(factory, '20261231000001', '000001', '다음 공시', DAY)
    with factory.begin() as db:
        add_market(db, DAY + timedelta(days=1), BASE, DAY)
    after = opened(client)
    assert after['changed'] is False and len(after['report']['body']['moves']) == 2 and len(builds) == 2
    assert [i['title'] for f in after['report']['body']['filings'] for i in f['items']] == ['다음 공시']
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(UserWatchlistReport)) == 1


def test_only_own_report(client, factory):
    other = {'X-Dev-User': 'otheruser'}
    watch(client, '000001')
    watch(client, '000002', headers=other)
    assert [m['stock_code'] for m in opened(client)['report']['body']['moves']] == ['000001']
    assert [m['stock_code'] for m in opened(client, headers=other)['report']['body']['moves']] == ['000002']
    assert client.post(URL, headers={'X-Dev-User': ''}).status_code == 401


def test_empty_watchlist_and_missing_market_report(client, factory):
    assert opened(client) == {'report': None, 'changed': False}
    watch(client, '000001')
    with factory.begin() as db:
        db.query(Report).delete()
    response = client.post(URL)
    assert response.status_code == 404 and response.json()['error']['code'] == 'REPORT_NOT_READY'


def test_postgres_creates_once_and_deletes_with_account(monkeypatch, builds):
    '''실제 표와 자료로 동시에 연 요청의 생성 횟수, 탈퇴 시 삭제 확인. 표와 시장 리포트가 있는 임시 DB 사용'''
    url = os.getenv('WATCHLIST_REPORT_TEST_DATABASE_URL')
    if not url:
        pytest.skip('임시 PostgreSQL 연결 필요')
    engine = create_engine(url)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def get_test_db():
        with factory() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, get_test_db)
    with factory() as db:
        base = db.scalar(select(func.max(StockSector.base_date)))
        codes = db.scalars(select(StockSector.stock_code).where(StockSector.base_date == base).limit(3)).all()
    try:
        with TestClient(app, headers={'X-Dev-User': 'watchreport'}) as client:
            watch(client, *codes)
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: client.post(URL).json(), range(4)))
            assert all(r == results[0] for r in results) and results[0]['report'] and len(builds) == 1
            with factory.begin() as db:
                assert db.scalar(select(func.count()).select_from(UserWatchlistReport)) >= 1
                before = db.scalar(select(func.count()).select_from(UserWatchlistReport))
                db.execute(text("DELETE FROM users WHERE nickname = 'watchreport'"))
                assert db.scalar(select(func.count()).select_from(UserWatchlistReport)) == before - 1
    finally:
        engine.dispose()
