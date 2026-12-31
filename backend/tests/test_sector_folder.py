'''산업군 즐겨찾기 API 테스트 (RPT-04)'''

from datetime import date

import pytest

from app.models import StockSector
from tests.test_accounts import signup, web  # noqa: F401 (web은 픽스처)

URL = '/api/me/sector-folder'


@pytest.fixture
def sectors(db_session):
    with db_session() as db:
        for day, code, name in [(date(2026, 12, 2), 'A1', '소재'), (date(2026, 12, 2), 'B1', '반도체 및 디스플레이'),
                                (date(2026, 11, 2), 'C1', '옛 산업군')]:
            db.add(StockSector(base_date=day, stock_code=code, stock_name=code, market='KOSPI', sector_name=name))
        db.commit()


def test_add_list_remove(client, sectors):
    assert client.get(URL).json() == []
    for name in ('소재', '반도체 및 디스플레이', '소재'):  # 다시 담아도 같은 결과
        assert client.put(f'{URL}/{name}').status_code == 204
    assert client.get(URL).json() == ['소재', '반도체 및 디스플레이']  # 담은 순서
    for _ in range(2):  # 이미 뺀 뒤에도 같은 결과
        assert client.delete(f'{URL}/소재').status_code == 204
    assert client.get(URL).json() == ['반도체 및 디스플레이']


@pytest.mark.parametrize('name', ['없는 산업군', '옛 산업군'])
def test_unknown_sector(client, sectors, name):
    response = client.put(f'{URL}/{name}')
    assert response.status_code == 404 and response.json()['error']['code'] == 'SECTOR_NOT_FOUND'
    assert client.get(URL).json() == []


def test_folder_does_not_change_home_sector(client, sectors):
    client.put('/api/me/sector', json={'sector_name': '소재'})
    client.put(f'{URL}/반도체 및 디스플레이')
    assert client.get('/api/me/sector').json() == {'sector_name': '소재', 'personal_sector': '소재'}


def test_folder_per_user(web, sectors):  # noqa: F811
    assert web.get(URL).status_code == 401
    assert web.put(f'{URL}/소재').status_code == 401
    signup(web, '회원1')
    web.put(f'{URL}/소재')
    web.post('/api/auth/logout')
    signup(web, '회원2')
    assert web.get(URL).json() == []
