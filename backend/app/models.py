'''ORM 모델 (migrations의 테이블과 같은 구조. 백엔드가 읽고 쓰는 테이블만 정의)'''

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (BigInteger, Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, JSON, Numeric, SmallInteger, String, Text, UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

# SQLite는 INTEGER PRIMARY KEY만 자동 증가하므로 테스트·로컬 실행용으로 타입 대체
BigId = BigInteger().with_variant(Integer, 'sqlite')
JsonData = JSON().with_variant(JSONB, 'postgresql')


def _now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = 'users'

    user_id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    nickname: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default='active', nullable=False)  # active / suspended (관리자 정지)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # 임시 비밀번호 발급 후 TRUE
    temp_password_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# 영문 대소문자를 구분하지 않는 닉네임 중복 방지 (마이그레이션 0013)
Index('uq_users_nickname_lower', func.lower(User.nickname), unique=True)


class LoginAttempt(Base):
    '''로그인 실패 기록: 최근 실패 수로 닉네임·IP별 로그인 차단 (app/accounts.py)'''

    __tablename__ = 'login_attempts'
    __table_args__ = (Index('idx_login_attempts_nickname', 'nickname_key', 'attempted_at'),
                      Index('idx_login_attempts_ip', 'ip', 'attempted_at'))

    attempt_id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    nickname_key: Mapped[str] = mapped_column(String(30), nullable=False)  # 입력한 닉네임의 소문자
    ip: Mapped[str] = mapped_column(String(45), nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class ServerSession(Base):
    '''서버 세션: 로그인 상태(user_id, app/auth.py)와 챗봇 대화 맥락(data.chat) 보관'''

    __tablename__ = 'sessions'

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)  # 토큰의 SHA-256 해시
    user_id: Mapped[int | None] = mapped_column(BigId, ForeignKey('users.user_id', ondelete='CASCADE'))
    data: Mapped[dict] = mapped_column(JsonData, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LlmUsage(Base):
    '''하루 횟수: 회원과 서비스 전체의 챗봇 질문 수, IP별 가입 수 (app/usage.py)'''

    __tablename__ = 'llm_usage'

    usage_key: Mapped[str] = mapped_column(String(80), primary_key=True)  # user:<user_id>, all, ip:<주소>
    usage_date: Mapped[date] = mapped_column(Date, primary_key=True)       # 한국 시간 날짜
    request_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class RawPrice(Base):
    '''일별 종목 시세 (파이프라인 적재, 백엔드는 데이터 기준일 조회만)'''

    __tablename__ = 'raw_prices'

    stock_code: Mapped[str] = mapped_column(String(12), primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True, index=True)
    source: Mapped[str] = mapped_column(Text, primary_key=True)
    open: Mapped[float | None] = mapped_column(Numeric(14, 2))
    high: Mapped[float | None] = mapped_column(Numeric(14, 2))
    low: Mapped[float | None] = mapped_column(Numeric(14, 2))
    close: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    reference_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    source_change_pct: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    volume: Mapped[int | None] = mapped_column(BigInteger)
    trading_value: Mapped[int | None] = mapped_column(BigInteger)
    market_cap: Mapped[int | None] = mapped_column(BigInteger)
    listed_shares: Mapped[int | None] = mapped_column(BigInteger)
    market: Mapped[str | None] = mapped_column(String(10))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class PipelineRun(Base):
    '''파이프라인 단계별 실행 기록 (pipeline/run_all.py가 기록, 백엔드는 마지막 성공 시각 조회만)'''

    __tablename__ = 'pipeline_runs'
    __table_args__ = (
        CheckConstraint("schedule IN ('daily', 'weekly', 'news', 'local')", name='ck_pipeline_runs_schedule'),
        CheckConstraint("status IN ('running', 'success', 'failed')", name='ck_pipeline_runs_status'),
    )

    run_id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    schedule: Mapped[str] = mapped_column(String(10), nullable=False)
    step: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default='running', nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class RawAnalystOpinion(Base):
    '''애널리스트 의견 (파이프라인 적재, 백엔드는 조회만. WAT-02)'''

    __tablename__ = 'raw_analyst_opinions'

    broker: Mapped[str] = mapped_column(String(20), primary_key=True)
    post_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    published_at: Mapped[date] = mapped_column(Date, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str] = mapped_column(String(10), nullable=False)
    stock_code: Mapped[str | None] = mapped_column(String(12))
    sector: Mapped[str | None] = mapped_column(Text)
    opinion_raw: Mapped[str] = mapped_column(Text, nullable=False)
    opinion: Mapped[str] = mapped_column(String(10), nullable=False)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class MartAnalystSummary(Base):
    '''애널리스트 업계 분석 LLM 요약본 (파이프라인 생성, 백엔드는 조회만. DAT-05)'''

    __tablename__ = 'mart_analyst_summaries'

    summary_date: Mapped[date] = mapped_column(Date, primary_key=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    headline: Mapped[str | None] = mapped_column(String(60))  # 한 줄 요약. 검사 실패면 NULL
    sectors: Mapped[list] = mapped_column(JsonData, nullable=False)
    source_start: Mapped[date] = mapped_column(Date, nullable=False)
    llm_model: Mapped[str] = mapped_column(String(50), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(20), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class UserWatchlist(Base):
    '''관심 종목 (업종 대장주 비교와 애널리스트 종목 의견 조회 대상)'''

    __tablename__ = 'user_watchlist'

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey('users.user_id', ondelete='CASCADE'), primary_key=True)
    stock_code: Mapped[str] = mapped_column(String(12), primary_key=True)
    added_on: Mapped[date] = mapped_column(Date, nullable=False)


class UserWatchlistReport(Base):
    '''관심 종목 종합 리포트 (WAT-03). 회원마다 가장 최근 1건'''

    __tablename__ = 'user_watchlist_reports'

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey('users.user_id', ondelete='CASCADE'), primary_key=True)
    report_date: Mapped[date] = mapped_column(Date, nullable=False)  # 함께 사용한 오늘의 리포트의 날짜 3개
    base_date: Mapped[date] = mapped_column(Date, nullable=False)
    filing_date: Mapped[date] = mapped_column(Date, nullable=False)
    headline: Mapped[str] = mapped_column(String(60), nullable=False)
    summary: Mapped[list] = mapped_column(JsonData, nullable=False)
    body: Mapped[dict] = mapped_column(JsonData, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class StockSector(Base):
    '''종목 → (시장, 업종) 대응표 (파이프라인 sector_trend 적재, 백엔드는 종목명·업종 조회만)'''

    __tablename__ = 'stock_sectors'

    base_date: Mapped[date] = mapped_column(Date, primary_key=True)
    stock_code: Mapped[str] = mapped_column(String(12), primary_key=True)
    stock_name: Mapped[str] = mapped_column(Text, nullable=False)
    market: Mapped[str] = mapped_column(String(10), nullable=False)
    sector_name: Mapped[str] = mapped_column(Text, nullable=False)
    market_cap: Mapped[int | None] = mapped_column(Numeric(20, 0))


class MartPriceAdjustEvent(Base):
    '''분할·병합·권리락일 (파이프라인 price_adjust_events 적재, 백엔드는 종목 차트용으로 필요한 열만 매핑)'''

    __tablename__ = 'mart_price_adjust_events'

    stock_code: Mapped[str] = mapped_column(String(12), primary_key=True)
    event_date: Mapped[date] = mapped_column(Date, primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)


class MartSectorTrend(Base):
    '''업종 트렌드 지표 (파이프라인 sector_trend 적재, 백엔드는 조회만). 수익률은 비율(0.128 = 12.8%)'''

    __tablename__ = 'mart_sector_trend'

    base_date: Mapped[date] = mapped_column(Date, primary_key=True)
    market: Mapped[str] = mapped_column(String(10), primary_key=True)
    sector_name: Mapped[str] = mapped_column(Text, primary_key=True)
    sector_size: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    leader_return_1m: Mapped[float | None] = mapped_column(Float)
    market_return_1m: Mapped[float | None] = mapped_column(Float)
    excess_return_1m: Mapped[float | None] = mapped_column(Float)
    leader_return_3m: Mapped[float | None] = mapped_column(Float)
    market_return_3m: Mapped[float | None] = mapped_column(Float)
    excess_return_3m: Mapped[float | None] = mapped_column(Float)
    leader_return_6m: Mapped[float | None] = mapped_column(Float)
    market_return_6m: Mapped[float | None] = mapped_column(Float)
    excess_return_6m: Mapped[float | None] = mapped_column(Float)
    trend_1m: Mapped[str | None] = mapped_column(String(10))
    trend_3m: Mapped[str | None] = mapped_column(String(10))
    trend_6m: Mapped[str | None] = mapped_column(String(10))


class RawCorpCode(Base):
    '''DART 고유번호 ↔ 종목코드 (파이프라인 적재, 백엔드는 재무비율 조회용으로 필요한 열만 매핑)'''

    __tablename__ = 'raw_corp_codes'

    corp_code: Mapped[str] = mapped_column(String(8), primary_key=True)
    corp_name: Mapped[str] = mapped_column(Text, nullable=False)
    stock_code: Mapped[str | None] = mapped_column(String(12))


class RawFinancial(Base):
    '''DART 재무제표 계정 1행 (파이프라인 적재, 백엔드는 대장주 비교 재무비율 계산에 필요한 열만 매핑)'''

    __tablename__ = 'raw_financials'

    corp_code: Mapped[str] = mapped_column(String(8), primary_key=True)
    bsns_year: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    reprt_code: Mapped[str] = mapped_column(String(5), primary_key=True)
    fs_div: Mapped[str] = mapped_column(String(3), primary_key=True)
    sj_div: Mapped[str] = mapped_column(String(5), primary_key=True)
    row_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[str | None] = mapped_column(Text)
    account_nm: Mapped[str] = mapped_column(Text, nullable=False)
    thstrm_amount: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    frmtrm_amount: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    # 분기·반기보고서의 손익만 있음: 연초부터 누적, 전년 같은 기간의 3개월과 누적
    thstrm_add_amount: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    frmtrm_q_amount: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    frmtrm_add_amount: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    currency: Mapped[str | None] = mapped_column(String(5))
    rcept_no: Mapped[str] = mapped_column(String(14), nullable=False)


class RawAuditOpinion(Base):
    '''DART 사업보고서 감사의견 표시용 열'''

    __tablename__ = 'raw_audit_opinions'

    corp_code: Mapped[str] = mapped_column(String(8), primary_key=True)
    bsns_year: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    reprt_code: Mapped[str] = mapped_column(String(5), primary_key=True)
    row_no: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    term: Mapped[str | None] = mapped_column(String(5))
    auditor: Mapped[str | None] = mapped_column(Text)
    opinion_group: Mapped[str | None] = mapped_column(String(10))
    emphasis: Mapped[str | None] = mapped_column(Text)
    rcept_no: Mapped[str | None] = mapped_column(String(14))


class Glossary(Base):
    '''용어 사전 (load_raw.py glossary가 작성, 백엔드는 조회만). 같은 용어가 분류마다 따로 있을 수 있어 (용어, 분류)가 기본 키'''

    __tablename__ = 'glossary'

    term: Mapped[str] = mapped_column(Text, primary_key=True)
    category: Mapped[str] = mapped_column(String(20), primary_key=True)
    subcategory: Mapped[str | None] = mapped_column(String(30))
    english: Mapped[str | None] = mapped_column(String(120))
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source_hint: Mapped[str | None] = mapped_column(Text)
    frequency: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str | None] = mapped_column(Text)  # 쉬운 풀이의 출처 ('; '로 병기)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class UserActivityDay(Base):
    '''회원별 활동일 (한국 시간 날짜). 로그인 상태의 API 요청마다 기록, 이용자 통계(DAU·이탈 등)의 기준'''

    __tablename__ = 'user_activity_days'

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey('users.user_id', ondelete='CASCADE'), primary_key=True)
    activity_date: Mapped[date] = mapped_column(Date, primary_key=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class NewsBrief(Base):
    '''오늘의 뉴스 카드 (파이프라인 news_brief 적재, 백엔드는 조회만). 일반 시황(market)은 sector_name NULL'''

    __tablename__ = 'news_briefs'
    __table_args__ = (UniqueConstraint('brief_date', 'kind', 'sector_name', name='uq_news_briefs_day'),)

    brief_id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    brief_date: Mapped[date] = mapped_column(Date, nullable=False)  # 카드 날짜 = 배치 실행일 (한국 시간)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # market / sector
    sector_name: Mapped[str | None] = mapped_column(Text)
    headline: Mapped[str] = mapped_column(String(60), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)  # 1~3줄 (줄바꿈 구분)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    sources: Mapped[list] = mapped_column(JsonData, nullable=False)  # [{title, url, publisher, published_at}]
    llm_model: Mapped[str] = mapped_column(String(50), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(20), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class Report(Base):
    '''시장·산업군·종목 리포트. 종목 리포트는 기준 거래일별 공유'''

    __tablename__ = 'reports'
    __table_args__ = (
        UniqueConstraint('report_date', 'kind', 'sector_name', 'stock_code', name='uq_reports_day',
                         postgresql_nulls_not_distinct=True),
        UniqueConstraint('stock_code', 'base_date', name='uq_reports_stock_day'),
    )

    report_id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    report_date: Mapped[date] = mapped_column(Date, nullable=False)  # 만든 날 (한국 시간)
    base_date: Mapped[date] = mapped_column(Date, nullable=False)  # 계산에 쓴 마지막 거래일
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # market / sector / stock
    sector_name: Mapped[str | None] = mapped_column(Text)
    stock_code: Mapped[str | None] = mapped_column(String(12))
    headline: Mapped[str] = mapped_column(String(60), nullable=False)
    summary: Mapped[list] = mapped_column(JsonData, nullable=False)  # 요약 문장 목록 (3개 이하)
    body: Mapped[dict] = mapped_column(JsonData, nullable=False)  # 항목별 계산 값
    status: Mapped[str] = mapped_column(String(10), nullable=False)  # generated / data_only
    rule_version: Mapped[str] = mapped_column(String(20), nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(String(20))
    llm_model: Mapped[str | None] = mapped_column(String(50))
    usage: Mapped[dict] = mapped_column(JsonData, nullable=False, default=dict)  # 토큰 수
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class EventLink(Base):
    '''같은 시기에 나온 종목 공시·이슈 연결'''

    __tablename__ = 'event_links'

    link_id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    stock_code: Mapped[str] = mapped_column(String(12), nullable=False)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False)
    change: Mapped[float] = mapped_column(Numeric(8, 4), nullable=False)
    rcept_no: Mapped[str | None] = mapped_column(String(14))
    report_id: Mapped[int | None] = mapped_column(BigId, ForeignKey('reports.report_id', ondelete='CASCADE'))
    issue_idx: Mapped[int | None] = mapped_column(Integer)
    evidence: Mapped[dict] = mapped_column(JsonData, nullable=False)


class CalendarEvent(Base):
    '''금융 캘린더의 일정 (파이프라인 financial_calendar 적재, 백엔드는 조회만)'''

    __tablename__ = 'calendar_events'

    event_id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    event_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    stock_code: Mapped[str | None] = mapped_column(String(12))
    rcept_no: Mapped[str | None] = mapped_column(String(14))
    run_up_from: Mapped[date] = mapped_column(Date, nullable=False)


class ReportClaim(Base):
    '''리포트의 분석 문장. 적용 규칙, 계산 값, 근거 목록 포함'''

    __tablename__ = 'report_claims'
    __table_args__ = (UniqueConstraint('report_id', 'seq', name='uq_report_claims_seq'),)

    claim_id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(BigId, ForeignKey('reports.report_id', ondelete='CASCADE'), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    tone: Mapped[str] = mapped_column(String(10), nullable=False)  # positive / negative / neutral
    rule: Mapped[str] = mapped_column(String(30), nullable=False)  # sector_rules.py의 규칙 이름
    values: Mapped[dict] = mapped_column(JsonData, nullable=False)  # {count, items: [대상별 계산 값]}
    evidence: Mapped[list] = mapped_column(JsonData, nullable=False)


class RuleFinding(Base):
    '''분석 규칙의 판단 1건. 파이프라인이 저장하고 챗봇이 조회'''

    __tablename__ = 'rule_findings'

    base_date: Mapped[date] = mapped_column(Date, primary_key=True)
    filing_date: Mapped[date] = mapped_column(Date, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    rule: Mapped[str] = mapped_column(String(30), nullable=False)
    sector_name: Mapped[str] = mapped_column(Text, nullable=False)
    stock_code: Mapped[str | None] = mapped_column(String(12))  # 대상이 산업군이면 NULL
    stock_name: Mapped[str | None] = mapped_column(Text)
    values: Mapped[dict] = mapped_column(JsonData, nullable=False)
    evidence: Mapped[list] = mapped_column(JsonData, nullable=False)
    criteria: Mapped[str] = mapped_column(Text, nullable=False)  # 판단할 때의 기준 문장
    rule_version: Mapped[str] = mapped_column(String(20), nullable=False)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class UserSectorPref(Base):
    '''가입 직후 고른 관심 업종 1개 (계정 화면에서 변경)'''

    __tablename__ = 'user_sector_prefs'

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey('users.user_id', ondelete='CASCADE'), primary_key=True)
    sector_name: Mapped[str] = mapped_column(Text, nullable=False)
    chosen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class UserSectorFolder(Base):
    '''산업군 화면에서 즐겨찾기에 추가한 산업군 1개 (RPT-04). 홈 카드의 관심 업종과 별개'''

    __tablename__ = 'user_sector_folder'

    user_id: Mapped[int] = mapped_column(BigId, ForeignKey('users.user_id', ondelete='CASCADE'), primary_key=True)
    sector_name: Mapped[str] = mapped_column(Text, primary_key=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class UserSectorSignal(Base):
    '''업종 관심 신호 1건 (챗봇 답변 출처 종목). 같은 출처·참조·업종은 한 번만'''

    __tablename__ = 'user_sector_signals'
    __table_args__ = (UniqueConstraint('user_id', 'source', 'ref_key', 'sector_name', name='uq_user_sector_signals'),
                      CheckConstraint("source IN ('chat')", name='ck_user_sector_signals_source'),
                      Index('idx_user_sector_signals_recent', 'user_id', 'created_at'))

    signal_id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigId, ForeignKey('users.user_id', ondelete='CASCADE'), nullable=False)
    sector_name: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # chat
    ref_key: Mapped[str] = mapped_column(String(80), nullable=False)  # 챗봇 답변 식별자
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
