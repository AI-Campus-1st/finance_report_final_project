'''오늘의 뉴스 카드·업종 선택·업종 신호 테스트 (HOM-02·ACC-03, docs/spec/technical_spec.md 10장)'''

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, text

from app.activity import today_kst
from app.chat.service import record_chat_signals
from app.models import NewsBrief, RawCorpCode, StockSector, UserSectorSignal
from app.sectors import add_signals, personal_sector
from tests.conftest import user_id_of
from tests.test_accounts import web  # noqa: F401 (web은 픽스처)

TODAY = today_kst()


@pytest.fixture
def news(db_session):
    '''일반 시황 카드(어제·오늘·내일)와 반도체 업종 카드(오늘), 업종표'''
    with db_session() as db:
        for code, name, sector in [('005930', '삼성전자', '반도체'), ('105560', 'KB금융', '은행'),
                                   ('000660', 'SK하이닉스', '반도체')]:
            db.add(StockSector(base_date=date(2026, 12, 17), stock_code=code, stock_name=name, market='KOSPI',
                               sector_name=sector))
        db.add(StockSector(base_date=date(2026, 12, 1), stock_code='999999', stock_name='옛종목', market='KOSPI',
                           sector_name='옛업종'))  # 최신 기준일이 아니라 목록에서 빠짐
        cards = {}
        for kind, sector, day in [('market', None, TODAY - timedelta(days=1)), ('market', None, TODAY),
                                  ('sector', '반도체', TODAY), ('market', None, TODAY + timedelta(days=1))]:
            brief = NewsBrief(brief_date=day, kind=kind, sector_name=sector, headline=f'{sector or "시황"} {day}',
                              summary='첫 줄\n둘째 줄', body='심화 내용', sources=[{'url': 'https://a.kr/1'}],
                              llm_model='gpt-test', prompt_version='news-v3')
            db.add(brief)
            db.flush()
            cards[(kind, day)] = brief.brief_id
        db.commit()
    return {'market': cards[('market', TODAY)], 'sector': cards[('sector', TODAY)]}


def test_today_shows_latest_market_card_up_to_today(web, news):  # noqa: F811
    body = web.get('/api/news/today').json()
    market = body['market']
    assert market['brief_id'] == news['market'] and market['brief_date'] == TODAY.isoformat()
    assert market['summary'] == ['첫 줄', '둘째 줄']
    assert body['sector'] is None  # 비로그인은 업종 카드 없음


def test_detail(web, news):  # noqa: F811
    detail = web.get(f"/api/news/{news['market']}").json()
    assert detail['body'] == '심화 내용' and detail['sources'] == [{'url': 'https://a.kr/1'}]
    assert web.get('/api/news/999999').json()['error']['code'] == 'BRIEF_NOT_FOUND'


def test_guest_cannot_open_sector_card(web, client, news):  # noqa: F811
    assert web.get(f"/api/news/{news['sector']}").status_code == 401
    assert client.get(f"/api/news/{news['sector']}").status_code == 200


def test_sector_list_and_choice(client, news):
    assert client.get('/api/sectors').json() == ['반도체', '은행']
    assert client.get('/api/me/account').json()['sector_required'] is True
    assert client.get('/api/me/sector').json() == {'sector_name': None, 'personal_sector': None}
    assert client.put('/api/me/sector', json={'sector_name': '옛업종'}).json()['error']['code'] == 'SECTOR_NOT_FOUND'
    assert client.put('/api/me/sector', json={'sector_name': '은행'}).json() == {'sector_name': '은행',
                                                                                 'personal_sector': '은행'}
    assert client.get('/api/me/account').json()['sector_required'] is False
    assert client.get('/api/news/today').json()['sector'] is None  # 오늘 은행 카드 없음
    assert client.put('/api/me/sector', json={'sector_name': '반도체'}).json()['sector_name'] == '반도체'
    sector = client.get('/api/news/today').json()['sector']
    assert sector['kind'] == 'sector' and sector['sector_name'] == '반도체' and sector['brief_id'] == news['sector']


def test_personal_sector_follows_recent_signals(client, news, db_session):
    uid = user_id_of(client, db_session)
    client.put('/api/me/sector', json={'sector_name': '은행'})
    now = datetime.now(timezone.utc)
    with db_session() as db:
        db.add_all([UserSectorSignal(user_id=uid, sector_name='반도체', source='chat', ref_key='old1',
                                     created_at=now - timedelta(days=31)),  # 30일 지난 신호는 세지 않음
                    UserSectorSignal(user_id=uid, sector_name='반도체', source='chat', ref_key='old2',
                                     created_at=now - timedelta(days=31))])
        db.commit()
        assert personal_sector(db, uid, TODAY) == '은행'  # 최근 신호가 없으면 선택 업종
        assert add_signals(db, uid, 'chat', 'chat:1', {'반도체'}) == 1
        assert add_signals(db, uid, 'chat', 'chat:1', {'반도체'}) == 0  # 같은 신호는 한 번만
        assert personal_sector(db, uid, TODAY) == '반도체'
        db.add(UserSectorSignal(user_id=uid, sector_name='은행', source='chat', ref_key='new',
                                created_at=datetime.now(timezone.utc) + timedelta(seconds=1)))
        db.commit()
        assert personal_sector(db, uid, TODAY) == '은행'  # 1건씩 같으면 마지막 신호가 최근인 업종
    assert client.get('/api/me/sector').json() == {'sector_name': '은행', 'personal_sector': '은행'}


def test_chat_signal_from_cited_document(client, news, db_session):
    uid = user_id_of(client, db_session)
    with db_session() as db:
        db.execute(text('CREATE TABLE public_docs (source_key TEXT, corp_code TEXT)'))
        db.execute(text("INSERT INTO public_docs VALUES ('20261218000001', '00126380'), ('glossary:PER:a', NULL)"))
        db.add_all([RawCorpCode(corp_code='00126380', corp_name='삼성전자', stock_code='005930')])
        db.commit()
        record_chat_signals(db, uid, 'chat:2026-12-21T00:00:00', ['20261218000001', 'glossary:PER:a'])
        rows = db.execute(select(UserSectorSignal.sector_name, UserSectorSignal.source, UserSectorSignal.ref_key)).all()
        assert rows == [('반도체', 'chat', 'chat:2026-12-21T00:00:00')]


def test_chat_signal_failure_is_swallowed(client, news, db_session):
    uid = user_id_of(client, db_session)
    with db_session() as db:  # public_docs 테이블이 없어 조회가 실패해도 예외 없이 넘어감
        record_chat_signals(db, uid, 'chat:x', ['20261218000001'])
        assert db.scalar(select(func.count()).select_from(UserSectorSignal)) == 0
