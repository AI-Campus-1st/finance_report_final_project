'''오류 응답 형식 테스트 (app/errors.py)'''

import socket
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db import CONNECT_TIMEOUT_SECONDS, get_db, make_engine
from app.main import app


def test_validation_error_uses_service_format(client):
    '''요청 형식 검사 실패도 {"error": ...} 형식, 잘못된 필드 이름만 응답하고 입력 값은 돌려주지 않음'''
    res = client.post('/api/auth/signup', json={'password': {'값': '비밀-입력값'}, 'nickname': '냥이'})
    assert res.status_code == 422
    body = res.json()
    assert set(body) == {'error'}
    assert body['error']['code'] == 'VALIDATION_ERROR' and body['error']['message'] == '입력 값을 확인해 주세요'
    assert 'password' in body['error']['fields']
    assert '비밀-입력값' not in res.text


def test_missing_field_and_query_error(client):
    res = client.put('/api/me/sector', json={})
    assert res.json()['error'] == {'code': 'VALIDATION_ERROR', 'message': '입력 값을 확인해 주세요', 'fields': ['sector_name']}
    res = client.get('/api/news/abc')
    assert res.status_code == 422 and res.json()['error']['fields'] == ['brief_id']


@pytest.mark.parametrize('raw', [
    b'{"question": "\xff"}',  # UTF-8이 아닌 문자 (FastAPI 400)
    b'{not json',  # JSON 문법 오류 (FastAPI 검사 오류 json_invalid)
])
def test_unparsable_body(client, raw):
    res = client.post('/api/chat', content=raw, headers={'Content-Type': 'application/json'})
    assert res.status_code == 400
    assert res.json() == {'error': {'code': 'INVALID_BODY', 'message': '요청 형식이 올바르지 않아요'}}


def test_unknown_path_keeps_default_format(client):
    '''없는 경로 404는 기본 형식 유지 (화면의 개발용 준비 중 판별)'''
    res = client.get('/api/no-such-path')
    assert res.status_code == 404 and 'error' not in res.json()


@pytest.fixture
def broken_db():
    '''열린 포트가 응답하지 않아 PostgreSQL 연결이 끝나지 않는 상황. 실제 엔진 설정(make_engine)을 그대로 사용'''
    with socket.create_server(('127.0.0.1', 0)) as server:
        engine = make_engine(f'postgresql+psycopg://user:db-secret@127.0.0.1:{server.getsockname()[1]}/finance')

        def _get_db():
            with Session(engine) as db:
                yield db

        app.dependency_overrides[get_db] = _get_db
        yield
        app.dependency_overrides.clear()
        engine.dispose()


def test_db_connection_failure(broken_db, caplog):
    '''연결이 끝나지 않아도 제한 시간 안에 503. 상태 확인도 실패로 응답하고 비밀번호는 응답·로그에 없음'''
    client = TestClient(app)
    for path in ('/api/health', '/api/reports/today'):
        started = time.monotonic()
        res = client.get(path)
        assert res.status_code == 503, path
        assert res.json() == {'error': {'code': 'DB_UNAVAILABLE',
                                        'message': '지금은 요청을 처리할 수 없어요. 잠시 후 다시 시도해 주세요'}}
        assert time.monotonic() - started < CONNECT_TIMEOUT_SECONDS * 2 + 2, path
    assert 'DB 오류 GET /api/health' in caplog.text and 'db-secret' not in caplog.text


def test_db_error_log_has_no_input_values(client, caplog):
    '''쿼리 실행 중 끊겨도 503. 로그에 쿼리의 입력 값을 남기지 않음'''
    def _get_db():
        raise OperationalError('SELECT :nickname', {'nickname': '입력한-닉네임'}, Exception('server closed the connection'))
        yield

    app.dependency_overrides[get_db] = _get_db
    assert client.get('/api/health').json()['error']['code'] == 'DB_UNAVAILABLE'
    assert 'server closed the connection' in caplog.text and '입력한-닉네임' not in caplog.text


def test_health_ok(client):
    res = client.get('/api/health')
    assert res.status_code == 200 and res.json() == {'status': 'ok'}
