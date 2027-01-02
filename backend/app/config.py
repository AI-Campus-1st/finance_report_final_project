'''환경변수 기반 설정

- 값은 실행 환경의 환경변수에서 읽음. `.env`(커밋 금지)는 로컬에서는 uvicorn `--env-file .env`, Docker에서는 compose `env_file`로 전달
- DATABASE_URL이 없으면 POSTGRES_* 값으로 PostgreSQL 주소 구성
'''

import ipaddress
import os
import socket
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    app_env: str              # development / production
    database_url: str
    auth_mode: str            # dev: 개발용 헤더 인증(헤더가 없으면 세션 쿠키), session: 세션 쿠키 인증만
    allowed_origins: frozenset[str]  # 변경 요청(POST 등)을 허용할 화면 주소 (요청 위조 방어, app/auth.py)
    trusted_proxies: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]  # X-Forwarded-For를 믿을 프록시 (app/accounts.py)
    create_tables: bool       # 개발용 SQLite 등에서 시작 시 테이블 자동 생성
    openai_api_key: str       # 챗봇 답변·질문 임베딩 (비어 있으면 챗봇은 503)
    llm_chat_model: str       # 챗봇 답변 모델 (예: gpt-6-luna)
    embed_model: str          # 질문 임베딩 모델. public_docs 적재 모델과 같아야 함
    llm_daily_limit: int      # 회원별 하루 챗봇 요청 수
    llm_total_daily_limit: int  # 서비스 전체의 하루 챗봇 요청 수 (하루 LLM 비용의 상한)
    signup_daily_limit: int   # 한 IP에서 하루에 만들 수 있는 계정 수
    llm_timeout_seconds: float
    rag_min_score: float      # 근거로 인정하는 최소 코사인 유사도 (0~1)


def _resolvable(host: str) -> bool:
    try:
        socket.gethostbyname(host)
        return True
    except OSError:
        return False


def _db_host() -> str:
    '''접속할 DB 호스트 (migrations/env.py, pipeline/collect/load_raw.py와 같은 규칙)

    - Compose 내부 이름 `db`를 로컬 PC에서 찾지 못하면 127.0.0.1
    - `localhost`도 127.0.0.1. Windows에서 IPv6(::1)를 먼저 시도해 접속이 오래 멈추는 것을 막음
    - 운영 환경(APP_ENV=production)은 바꾸지 않음. DB가 잠시 꺼져 이름을 못 찾은 결과가 설정에 남지 않도록
    '''
    host = os.getenv('POSTGRES_HOST') or 'db'
    if os.getenv('APP_ENV', 'development') == 'production':
        return host
    if host == 'localhost' or (host == 'db' and not _resolvable(host)):
        return '127.0.0.1'
    return host


def _database_url() -> str:
    url = os.getenv('DATABASE_URL')
    if url:
        return url
    user = os.getenv('POSTGRES_USER', '')
    password = os.getenv('POSTGRES_PASSWORD', '')
    host = _db_host()
    port = os.getenv('POSTGRES_PORT', '5432')
    name = os.getenv('POSTGRES_DB', 'finance')
    return f'postgresql+psycopg://{user}:{password}@{host}:{port}/{name}'


def _allowed_origins() -> frozenset[str]:
    '''ALLOWED_ORIGINS(쉼표 구분). 비우면 개발 환경에서만 Vite 개발 서버 주소 허용'''
    raw = os.getenv('ALLOWED_ORIGINS', '')
    if not raw and os.getenv('APP_ENV', 'development') != 'production':
        raw = 'http://localhost:5173,http://127.0.0.1:5173'
    return frozenset(o.strip().rstrip('/') for o in raw.split(',') if o.strip())


def _trusted_proxies() -> tuple:
    '''TRUSTED_PROXIES(쉼표 구분 IP 또는 CIDR, 예: 172.18.0.0/16). 비우면 프록시를 믿지 않음

    - 형식이 틀리면 시작 시 ValueError (잘못된 값으로 조용히 동작하지 않도록)
    '''
    raw = os.getenv('TRUSTED_PROXIES', '')
    return tuple(ipaddress.ip_network(p.strip(), strict=False) for p in raw.split(',') if p.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings(
        app_env=os.getenv('APP_ENV', 'development'),
        database_url=_database_url(),
        auth_mode=os.getenv('AUTH_MODE', 'dev'),
        allowed_origins=_allowed_origins(),
        trusted_proxies=_trusted_proxies(),
        create_tables=os.getenv('CREATE_TABLES', 'false').lower() == 'true',
        openai_api_key=os.getenv('OPENAI_API_KEY', ''),
        llm_chat_model=os.getenv('LLM_CHAT_MODEL', ''),
        embed_model=os.getenv('RAG_EMBED_MODEL', 'text-embedding-3-small'),
        llm_daily_limit=int(os.getenv('LLM_DAILY_REQUEST_LIMIT', '20')),
        llm_total_daily_limit=int(os.getenv('LLM_TOTAL_DAILY_REQUEST_LIMIT', '500')),
        signup_daily_limit=int(os.getenv('SIGNUP_DAILY_LIMIT', '30')),
        llm_timeout_seconds=float(os.getenv('LLM_TIMEOUT_SECONDS', '30')),
        rag_min_score=float(os.getenv('RAG_MIN_SCORE', '0.35')),
    )
