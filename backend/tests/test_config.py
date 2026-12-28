'''DB 접속 호스트 결정 테스트 (DB 접속 없이 주소만 확인)'''

import pytest

from app import config


@pytest.fixture(autouse=True)
def db_env(monkeypatch):
    monkeypatch.delenv('DATABASE_URL', raising=False)
    monkeypatch.setenv('APP_ENV', 'development')
    monkeypatch.setenv('POSTGRES_HOST', 'db')


def test_compose_name_falls_back_on_local_pc(monkeypatch):
    monkeypatch.setattr(config, '_resolvable', lambda host: False)
    assert '@127.0.0.1:' in config._database_url()


def test_compose_name_kept_inside_compose(monkeypatch):
    monkeypatch.setattr(config, '_resolvable', lambda host: True)
    assert '@db:' in config._database_url()


def test_localhost_uses_ipv4(monkeypatch):
    monkeypatch.setenv('POSTGRES_HOST', 'localhost')
    assert '@127.0.0.1:' in config._database_url()


def test_production_keeps_host(monkeypatch):
    monkeypatch.setenv('APP_ENV', 'production')
    monkeypatch.setattr(config, '_resolvable', lambda host: False)
    assert '@db:' in config._database_url()


def test_other_host_kept(monkeypatch):
    monkeypatch.setenv('POSTGRES_HOST', '10.0.0.5')
    assert '@10.0.0.5:' in config._database_url()
