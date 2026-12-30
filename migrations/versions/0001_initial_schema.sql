-- 산업·종목 분석 리포트 서비스 초기 스키마 (PostgreSQL 16 + pgvector)
-- - 계층: raw(원본) → mart(가공·산출) → 사용자·세션 → 벡터 → 파이프라인 운영
-- - 모든 raw 테이블에 source, collected_at 컬럼과 중복 방지용 기본 키(또는 UNIQUE) 포함
-- - 식별자: DART 고유번호 corp_code(8자리), 종목코드 stock_code(6자리, 신규 영문 혼합 코드 대비 VARCHAR)
-- - 재실행 시 INSERT ... ON CONFLICT (기본 키) DO UPDATE로 upsert
CREATE EXTENSION IF NOT EXISTS vector;

-- =========================================================
-- 1. raw: 외부 원본
-- =========================================================

-- DART 고유번호 목록 (corpCode.xml)
CREATE TABLE raw_corp_codes (
    corp_code       CHAR(8)      PRIMARY KEY,
    corp_name       TEXT         NOT NULL,
    stock_code      VARCHAR(12),                      -- 비상장사는 NULL
    modify_date     DATE,
    source          TEXT         NOT NULL DEFAULT 'dart',
    collected_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 기업 기본정보 (공공데이터포털 금융위원회_기업기본정보): 업종, 시장, 결산월
CREATE TABLE raw_corp_info (
    corp_code       CHAR(8)      PRIMARY KEY,
    stock_code      VARCHAR(12),
    market          VARCHAR(10),                      -- KOSPI / KOSDAQ / KONEX
    sector_code     VARCHAR(10),
    sector_name     TEXT,
    fiscal_month    SMALLINT,
    source          TEXT         NOT NULL DEFAULT 'data_go_kr',
    collected_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- DART 단일회사 전체 재무제표 (fnlttSinglAcntAll)
-- - 계정 1행 단위. 연결(CFS)이 없으면 별도(OFS)로 대체한 결과를 저장
-- - 같은 재무제표 안에서 ord(표시 순서)가 반복되므로 응답 안의 순서(row_no)를 키로 사용
-- - 금액은 주당 지표 등 소수 값이 있어 소수 4자리까지 저장. 빈 값·'-'는 NULL
CREATE TABLE raw_financials (
    corp_code        CHAR(8)      NOT NULL,
    bsns_year        SMALLINT     NOT NULL,
    reprt_code       CHAR(5)      NOT NULL,           -- 11011 사업보고서, 11012 반기보고서 등
    fs_div           VARCHAR(3)   NOT NULL,           -- CFS 연결 / OFS 별도
    sj_div           VARCHAR(5)   NOT NULL,           -- BS 재무상태표, IS 손익계산서, CIS, CF, SCE
    row_no           INTEGER      NOT NULL,           -- API 응답 list 안의 순서 (1부터)
    ord              INTEGER,                         -- 계정 표시 순서 (중복 가능)
    account_id       TEXT,
    account_nm       TEXT         NOT NULL,
    account_detail   TEXT,
    thstrm_amount    NUMERIC(24, 4),                  -- 당기
    frmtrm_amount    NUMERIC(24, 4),                  -- 전기
    bfefrmtrm_amount NUMERIC(24, 4),                  -- 전전기
    currency         VARCHAR(5),
    rcept_no         CHAR(14)     NOT NULL,           -- 앞 8자리가 제출일
    source           TEXT         NOT NULL DEFAULT 'dart',
    collected_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (corp_code, bsns_year, reprt_code, fs_div, sj_div, row_no)
);

-- DART 회계감사인·감사의견 (accnutAdtorNmNdAdtOpinion)
-- - 응답 행을 모두 저장. 보고서 1건에 당기 행이 없거나(기수 표기 없음) 연결·별도로 나뉘어 2행 이상인 경우가 있음
-- - 당기 의견은 term = '당기'인 행으로 조회
CREATE TABLE raw_audit_opinions (
    corp_code       CHAR(8)      NOT NULL,
    bsns_year       SMALLINT     NOT NULL,            -- 요청한 사업연도 (응답의 "제00기(당기)" 대신)
    reprt_code      CHAR(5)      NOT NULL,
    row_no          SMALLINT     NOT NULL,            -- API 응답 list 안의 순서 (1부터)
    term_raw        TEXT,                             -- 응답의 기수 표기 원문 ("제56기(당기)")
    term            VARCHAR(5),                       -- 당기 / 전기 / 전전기, 표기가 없으면 NULL
    auditor         TEXT,
    opinion_raw     TEXT,                             -- 원문 표기 ("적정", "적 정", "의견거절" 등)
    opinion_group   VARCHAR(10),                      -- 적정 / 한정 / 부적정 / 의견거절 / 확인 불가 (공백 제거 후 단어 기준 분류)
    emphasis        TEXT,                             -- 강조사항 (emphs_matter)
    key_audit_matters TEXT,                           -- 핵심감사사항 (core_adt_matter)
    special_matters TEXT,                             -- 특기사항 (adt_reprt_spcmnt_matter)
    settlement_date DATE,                             -- 결산일 (stlm_dt)
    rcept_no        CHAR(14),
    source          TEXT         NOT NULL DEFAULT 'dart',
    collected_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (corp_code, bsns_year, reprt_code, row_no)
);

-- DART 공시 목록·원문 (list.json, document.xml)
-- - 원문은 대상 공시(주요사항, 거래소 위험 공시)만 ZIP으로 받아 파일로 보관하고, body는 텍스트 추출 단계에서 채움
CREATE TABLE raw_disclosures (
    rcept_no        CHAR(14)     PRIMARY KEY,
    corp_code       CHAR(8)      NOT NULL,
    corp_name       TEXT         NOT NULL,            -- 공시 당시 응답의 회사명
    corp_cls        CHAR(1),                          -- 조회 시점 시장 구분 Y 유가 / K 코스닥 / N 코넥스 / E 기타(상장폐지 포함)
    stock_code      VARCHAR(12),
    report_nm       TEXT         NOT NULL,
    rcept_dt        DATE         NOT NULL,
    rcept_time      TIME,                             -- KIND 접수 시각 (분 단위, 급변일 구간 공시만. kind_disclosure_times.py)
    pblntf_ty       CHAR(1),                          -- 조회한 공시 유형 (A 정기, B 주요사항, I 거래소 등)
    flr_nm          TEXT,                             -- 공시 제출인
    rm              TEXT,                             -- 비고 (유: 유가증권 소관, 코: 코스닥 소관, 정: 정정 등)
    doc_status      VARCHAR(10),                      -- 원문 수집 상태: saved / API status 코드 / NULL(대상 아님)
    doc_path        TEXT,                             -- 원문 ZIP 경로 (data/raw/dart/disclosures/documents/YYYY/<rcept_no>.zip)
    body            TEXT,                             -- 원문 텍스트 (추출 후 채움)
    source          TEXT         NOT NULL DEFAULT 'dart',
    collected_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX idx_raw_disclosures_corp_date ON raw_disclosures (corp_code, rcept_dt);

-- KIND 관리종목 지정·사유추가·해제 공시 (공시 상세검색)
CREATE TABLE raw_kind_managed (
    acpt_no         VARCHAR(20)  PRIMARY KEY,         -- KIND 접수번호
    stock_code      VARCHAR(12)  NOT NULL,
    corp_name       TEXT         NOT NULL,
    disclosed_at    TIMESTAMP    NOT NULL,
    title           TEXT         NOT NULL,
    reason_title    TEXT,                             -- 제목 괄호 안 사유
    reason_body     TEXT,                             -- 제목에 사유가 없을 때 본문에서 추출
    source          TEXT         NOT NULL DEFAULT 'kind',
    collected_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 거래소 시장조치: 관리종목·투자주의환기·거래정지(현재 목록), 투자주의·경고·위험(이력)
CREATE TABLE raw_market_actions (
    stock_code      VARCHAR(12)  NOT NULL,
    action_type     VARCHAR(20)  NOT NULL,            -- managed / hwangi / halt / attention / warning / risk / overheat
    designated_on   DATE         NOT NULL,            -- 목록형 메뉴에서 지정일이 없으면 스냅샷일 사용
    released_on     DATE,
    reason_raw      TEXT,
    snapshot_on     DATE,                             -- 현재 목록형 메뉴의 수집일
    source          TEXT         NOT NULL DEFAULT 'kind',
    collected_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (stock_code, action_type, designated_on)
);

-- 상장폐지 목록·사유 (FinanceDataReader KRX-DELISTING)
CREATE TABLE raw_delisting (
    stock_code      VARCHAR(12)  NOT NULL,
    delisted_on     DATE         NOT NULL,
    corp_name       TEXT         NOT NULL,
    market          VARCHAR(10),
    security_type   VARCHAR(20),
    listed_on       DATE,
    reason_raw      TEXT,
    reason_code     VARCHAR(20),                      -- shared/ 사유 분류 매핑 결과
    source          TEXT         NOT NULL DEFAULT 'fdr',
    collected_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (stock_code, delisted_on)
);

-- 일별 종목 시세
-- - 한국거래소 일별 시세(source='krx', 2020-01-02부터 일 갱신. 2026-12-02까지 KRX Open API, 이후 공공데이터포털 금융위원회_주식시세정보)와
--   pykrx 수정주가(source='pykrx')를 출처별로 보관
--   (금융위 주식시세정보 source='fsc'는 KRX로 통일하며 삭제). krx는 수정주가 아님, 거래정지일은 시가·고가·저가·거래량 0
CREATE TABLE raw_prices (
    stock_code      VARCHAR(12)  NOT NULL,
    trade_date      DATE         NOT NULL,
    source          TEXT         NOT NULL,            -- krx / pykrx
    open            NUMERIC(14, 2),
    high            NUMERIC(14, 2),
    low             NUMERIC(14, 2),
    close           NUMERIC(14, 2) NOT NULL,
    volume          BIGINT,                           -- 0이면 거래정지일
    trading_value   BIGINT,
    market_cap      BIGINT,
    listed_shares   BIGINT,
    market          VARCHAR(10),
    collected_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (stock_code, trade_date, source)
);
CREATE INDEX idx_raw_prices_date ON raw_prices (trade_date);

-- 일별·월별 지표 시계열: KOSPI 지수, 금리, 경기 지표 등
CREATE TABLE raw_indicators (
    indicator_code  VARCHAR(40)  NOT NULL,            -- 예: KS11, KTB3Y, CALL
    obs_date        DATE         NOT NULL,
    value           NUMERIC(20, 6) NOT NULL,
    unit            VARCHAR(20),
    frequency       CHAR(1)      NOT NULL DEFAULT 'D', -- D 일 / M 월
    source          TEXT         NOT NULL,            -- ecos / pykrx
    collected_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (indicator_code, obs_date)
);

-- 보도자료·소비자경보: 금융위, 금감원(API), 정책브리핑, 한국거래소
CREATE TABLE raw_press_releases (
    source          VARCHAR(20)  NOT NULL,            -- fsc / fss / fss_alert / korea_kr / krx
    source_key      VARCHAR(40)  NOT NULL,            -- 게시물 번호, contentId, nttId, newsId, noti_no
    title           TEXT         NOT NULL,
    published_at    DATE         NOT NULL,
    publisher       TEXT,                             -- 발행 기관·담당 부서
    body            TEXT,
    url             TEXT         NOT NULL,
    attachments     JSONB,                            -- [{"name": ..., "url": ...}]
    collected_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (source, source_key)
);

-- 빅카인즈 뉴스: 과거 3년치 엑셀 다운로드 파일 1회 적재. 용어 출현 빈도 계산에 사용
-- - 본문은 빅카인즈가 제공하는 첫 200자만 보관. 기고자(기자 이름)는 적재하지 않음
CREATE TABLE raw_news (
    news_id         VARCHAR(40)  PRIMARY KEY,         -- 빅카인즈 뉴스 식별자 (문자열로 읽음)
    news_date       DATE         NOT NULL,            -- 일자
    press           TEXT         NOT NULL,            -- 언론사
    title           TEXT         NOT NULL,
    body_head       TEXT,                             -- 본문 첫 200자
    categories      TEXT[],                           -- 통합 분류1 ~ 3
    orgs            TEXT[],                           -- 기관 (쉼표 구분 → 배열)
    keywords        TEXT[],                           -- 키워드
    url             TEXT,
    excluded        VARCHAR(20),                      -- 분석제외 여부 (중복 / 예외 / 중복, 예외 / NULL)
    query           TEXT         NOT NULL,            -- 다운로드 검색어 (예: 코스피)
    source_file     TEXT         NOT NULL,            -- 원본 파일명 (NewsResult_YYYYMMDD-YYYYMMDD.xlsx)
    source          VARCHAR(20)  NOT NULL DEFAULT 'bigkinds',
    collected_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX idx_raw_news_date ON raw_news (news_date);

-- 애널리스트 의견 (WAT-02·DAT-05): 미래에셋증권 리서치 게시판 목록 제목에서 꺼낸 의견. 게시글 1건 = 1행
-- - 의견이 매핑된 글만 적재 (Not Rated·매핑에 없는 표현·해외 종목 제외). 목표주가 미저장
-- - 6개월 밖 의견도 지우지 않음. 표시 기간은 API에서 계산
CREATE TABLE raw_analyst_opinions (
    broker          VARCHAR(20)  NOT NULL,            -- 증권사 (미래에셋증권)
    post_id         VARCHAR(20)  NOT NULL,            -- 게시판 글 고유 번호
    published_at    DATE         NOT NULL,            -- 게시일 (= 발표일)
    title           TEXT         NOT NULL,            -- 목록의 굵은 제목 원문
    target_type     VARCHAR(10)  NOT NULL CONSTRAINT ck_raw_analyst_opinions_target CHECK (target_type IN ('stock', 'sector')),
    stock_code      VARCHAR(12),                      -- 종목일 때
    sector          TEXT,                             -- 업종일 때 (미래에셋증권 업종명 그대로)
    opinion_raw     TEXT         NOT NULL,            -- 원문 표현 (예: 매수, 비중확대)
    opinion         VARCHAR(10)  NOT NULL             -- 표시 단계
                    CONSTRAINT ck_raw_analyst_opinions_opinion CHECK (opinion IN ('바이', '홀드', '셀', '비중확대', '중립', '비중축소')),
    collected_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (broker, post_id),
    CONSTRAINT ck_raw_analyst_opinions_subject CHECK (
        (target_type = 'stock' AND stock_code IS NOT NULL) OR (target_type = 'sector' AND sector IS NOT NULL))
);
CREATE INDEX idx_raw_analyst_opinions_target ON raw_analyst_opinions (target_type, published_at DESC);

-- =========================================================
-- 2. mart: 가공·산출
-- =========================================================

-- 종목 기준 정보 (식별자 매핑): 서비스 계층의 기준 키
CREATE TABLE corp_master (
    corp_code       CHAR(8)      PRIMARY KEY,
    stock_code      VARCHAR(12)  UNIQUE,
    corp_name       TEXT         NOT NULL,
    market          VARCHAR(10),
    sector_code     VARCHAR(10),
    sector_name     TEXT,
    is_financial    BOOLEAN      NOT NULL DEFAULT FALSE, -- 금융업·SPAC·리츠 등 (대장주 재무비율 비교에서 제외)
    listed_on       DATE,
    delisted_on     DATE,
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 업종 대장주 비교 (DAT-02): sector_trend 단계가 매일 적재.
-- - 관심 종목 비교 화면의 대장주는 이 표가 아니라 stock_sectors의 시가총액으로 조회할 때 계산 (내 종목 제외)
CREATE TABLE mart_sector_leaders (
    base_date       DATE         NOT NULL,
    market          VARCHAR(10)  NOT NULL,            -- KOSPI / KOSDAQ (업종 분류는 두 시장 공통, 대장주는 시장별로 따로 묶음)
    sector_name     TEXT         NOT NULL,            -- 한국거래소 KRICS 중분류명
    rank            SMALLINT     NOT NULL,            -- 업종 내 시가총액 순위 (보통주)
    stock_code      VARCHAR(12)  NOT NULL,
    market_cap      NUMERIC(20, 0) NOT NULL,
    return_1m       REAL,
    return_6m       REAL,
    PRIMARY KEY (base_date, market, sector_name, rank)
);

-- 종목 -> 업종 대응표 (DAT-02): 한국거래소 KRICS 중분류 기준. 관심 종목(WAT-01)의 업종을 찾을 때 사용
CREATE TABLE stock_sectors (
    base_date       DATE         NOT NULL,
    stock_code      VARCHAR(12)  NOT NULL,
    stock_name      TEXT         NOT NULL,
    market          VARCHAR(10)  NOT NULL,
    sector_name     TEXT         NOT NULL,
    market_cap      NUMERIC(20, 0),
    PRIMARY KEY (base_date, stock_code)
);

-- 업종 트렌드 지표 (DAT-02): 대장주 3개 시가총액 합의 변화율과 같은 시장 전체 시가총액 변화율 비교
-- - 지난 기간 흐름 요약이며 예측이 아님. 계산: pipeline/process/sector_trend.py
CREATE TABLE mart_sector_trend (
    base_date       DATE         NOT NULL,
    market          VARCHAR(10)  NOT NULL,
    sector_name     TEXT         NOT NULL,
    sector_size     SMALLINT     NOT NULL,            -- 업종 보통주 종목 수
    leader_return_1m  REAL,
    market_return_1m  REAL,
    excess_return_1m  REAL,
    leader_return_3m  REAL,
    market_return_3m  REAL,
    excess_return_3m  REAL,
    leader_return_6m  REAL,
    market_return_6m  REAL,
    excess_return_6m  REAL,
    trend_1m        VARCHAR(10),                      -- 시장보다 강함 / 시장과 비슷 / 시장보다 약함 / 데이터 부족
    trend_3m        VARCHAR(10),
    trend_6m        VARCHAR(10),
    PRIMARY KEY (base_date, market, sector_name)
);

-- 공시 위험 유형 분류·요약 (docs/spec/data_specification.md 4-2)
CREATE TABLE mart_disclosure_labels (
    rcept_no        CHAR(14)     PRIMARY KEY REFERENCES raw_disclosures (rcept_no),
    risk_type       VARCHAR(20)  NOT NULL,            -- 자금조달 / 감사·회계 / 지배구조 / 영업·법적 / 해당 없음
    summary         TEXT,                             -- 3줄 쉬운 말 요약
    llm_model       VARCHAR(50)  NOT NULL,
    prompt_version  VARCHAR(20)  NOT NULL,
    classified_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    reviewed        BOOLEAN      NOT NULL DEFAULT FALSE, -- 사람 검수 완료 여부
    reviewed_by     VARCHAR(30),
    reviewed_at     TIMESTAMPTZ,
    -- 급변일 원인 후보·jump_cause 오답 보기 선정 구분 (규칙 판정 라벨만, LLM 라벨은 NULL)
    -- risk 원인 후보 / distractor 오답 가능 / no_distractor 오답 제외 / excluded 후속·반응 공시
    -- 규칙 라벨은 llm_model이 rule:keyword(보고서명) / rule:body(본문), disclosure_rule_labels.py
    use_type        VARCHAR(20),
    CONSTRAINT ck_mart_disclosure_labels_use_type
        CHECK (use_type IN ('risk', 'distractor', 'no_distractor', 'excluded'))
);

-- 수정주가 이벤트일 (분할·병합·권리락 등). 급변일 탐지 제외 조건
-- - pykrx 수정 시가 ÷ KRX 원 시가 비율이 바뀐 날 (price_adjust_events.py)
-- - factor: 이벤트 전후 비율 변화, shares_ratio: 상장주식수 변화 (분할·병합 구분)
CREATE TABLE mart_price_adjust_events (
    stock_code      VARCHAR(12)  NOT NULL,
    event_date      DATE         NOT NULL,
    kind            VARCHAR(10)  NOT NULL CHECK (kind IN ('split', 'merge', 'rights', 'other')),
    factor          NUMERIC(14, 6) NOT NULL,
    shares_ratio    NUMERIC(14, 6),
    raw_return      NUMERIC(10, 6),
    computed_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (stock_code, event_date)
);

-- 주가 급변일과 원인 후보 공시 (docs/spec/data_specification.md 4-2)
-- - 급변일: 일 수익률 절댓값이 120거래일 일 변동성의 3배 이상. 시장 전체 급변일·분할·병합일 제외
CREATE TABLE mart_price_jumps (
    stock_code      VARCHAR(12)  NOT NULL,
    jump_date       DATE         NOT NULL,
    daily_return    NUMERIC(8, 5) NOT NULL,
    vol_120         NUMERIC(8, 5) NOT NULL,
    cause_rcept_no  CHAR(14)     REFERENCES raw_disclosures (rcept_no), -- 원인 후보 위험 공시가 1건일 때만
    candidate_count SMALLINT     NOT NULL,            -- 급변일 당일·전 거래일 위험 공시 건수
    usable          BOOLEAN      NOT NULL,            -- 분석에 사용 가능 여부 (후보 1건, 제외 조건 미해당)
    rule_version    VARCHAR(20)  NOT NULL,
    PRIMARY KEY (stock_code, jump_date, rule_version)
);

-- 애널리스트 업계 분석 LLM 요약본 (DAT-05). 매일 배치로 하루 1행, 모든 사용자에게 같은 저장본 표시
CREATE TABLE mart_analyst_summaries (
    summary_date    DATE         PRIMARY KEY,          -- 요약일 (KST)
    summary         TEXT         NOT NULL,
    headline        VARCHAR(60),                       -- 한 줄 요약. 생성 실패·규칙 위반이면 NULL
    sectors         JSONB        NOT NULL,             -- 요약본에 넣은 업종 목록
    source_start    DATE         NOT NULL,             -- 입력 의견 기간 시작 (요약일 - 1개월)
    llm_model       VARCHAR(50)  NOT NULL,
    prompt_version  VARCHAR(20)  NOT NULL,
    generated_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 오늘의 뉴스 카드 (docs/spec/data_specification.md 4-2). 매일 배치가 LLM 웹 검색으로 생성, 같은 카드는 모든 사용자에게 같은 저장본 표시
-- - kind = 'market': 일반 시황 카드 (하루 1행, sector_name NULL)
-- - kind = 'sector': 업종별 카드 (그날 사용자의 선택 업종·개인화 업종인 KRICS 업종만)
-- - 헤드라인·요약·심화 내용은 LLM이 새로 쓴 문장
CREATE TABLE news_briefs (
    brief_id        BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    brief_date      DATE         NOT NULL,            -- 카드 날짜 (생성일, KST)
    kind            VARCHAR(10)  NOT NULL CHECK (kind IN ('market', 'sector')),
    sector_name     TEXT,                             -- KRICS 중분류 (kind = 'sector'만)
    headline        VARCHAR(60)  NOT NULL,            -- 큰 제목 1줄
    summary         TEXT         NOT NULL,            -- 요약 3줄 이하 (줄바꿈 구분)
    body            TEXT         NOT NULL,            -- 줄글 심화 내용
    sources         JSONB        NOT NULL,            -- 웹 검색 출처 목록 (제목, URL, 발행처, 일자). 화면에 링크 목록으로 표시
    llm_model       VARCHAR(50)  NOT NULL,
    prompt_version  VARCHAR(20)  NOT NULL,
    generated_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT ck_news_briefs_sector CHECK ((kind = 'market') = (sector_name IS NULL)),
    CONSTRAINT uq_news_briefs_day UNIQUE NULLS NOT DISTINCT (brief_date, kind, sector_name)
);

-- 용어 사전 (CHT-02): 화면 툴팁과 챗봇 답변에 사용
-- - 원본: shared/glossary_terms.csv (적재: pipeline/collect/load_raw.py glossary)
-- - 같은 용어가 여러 분류에 나올 수 있어 (용어, 분류)를 기본 키로 사용 (예: 거래정지는 주식·시장과 기업·공시에 모두 있음)
-- - 외부 사전(재정경제부 시사경제용어사전, 한국은행 경제금융용어 800선)에서 가져온 용어도 함께 관리
CREATE TABLE glossary (
    term            TEXT         NOT NULL,
    category        VARCHAR(20)  NOT NULL,            -- 주식·시장 / 금융·경제 / 기업·공시
    subcategory     VARCHAR(30),                      -- 하위 분류 (예: 매매·거래제도, 금리·통화정책, 자본 변동)
    english         VARCHAR(120),                     -- 영문·약어 (예: PER, Convertible Bond, CB)
    explanation     TEXT         NOT NULL,            -- 쉬운 풀이
    source_hint     TEXT,                             -- 주로 나오는 자료 예시 (시황 뉴스, 공시명 등)
    frequency       INTEGER,                          -- DB 자료(뉴스·공시·보도자료) 출현 빈도
    source          TEXT,                             -- 쉬운 풀이의 출처. 여러 곳이면 '; '로 병기, LLM이 고쳐 쓴 풀이는 출처 뒤에 '(LLM 수정)'. 유사한 출처가 없으면 NULL
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (term, category)
);

-- =========================================================
-- 3. 사용자·세션
-- =========================================================

-- 로그인 사용자 (닉네임 + 비밀번호 해시, 이메일·실명 미수집)
CREATE TABLE users (
    user_id         BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nickname        VARCHAR(30)  NOT NULL UNIQUE,
    password_hash   TEXT         NOT NULL,            -- Argon2id
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    status          VARCHAR(10)  NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')), -- 관리자 정지 시 로그인 불가
    must_change_password BOOLEAN NOT NULL DEFAULT FALSE, -- 관리자가 임시 비밀번호를 발급하면 TRUE, 다음 로그인 때 새 비밀번호 설정 강제
    temp_password_expires_at TIMESTAMPTZ               -- 임시 비밀번호 유효 시각 (지나면 로그인 불가, 새 비밀번호 설정 후 NULL)
);
-- 영문 대소문자를 구분하지 않는 닉네임 중복 방지 (Cat과 cat은 같은 닉네임)
CREATE UNIQUE INDEX uq_users_nickname_lower ON users (lower(nickname));

-- 로그인 실패 기록 (ACC-01): 실패 1건당 1행
-- - 최근 15분 실패가 닉네임 기준 5회 또는 IP 기준 20회면 15분 동안 로그인 차단
-- - nickname_key는 입력한 닉네임의 소문자 (없는 닉네임도 기록). 로그인 성공 시 그 닉네임의 기록 삭제
CREATE TABLE login_attempts (
    attempt_id      BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nickname_key    VARCHAR(30)  NOT NULL,
    ip              VARCHAR(45)  NOT NULL,
    attempted_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX idx_login_attempts_nickname ON login_attempts (nickname_key, attempted_at);
CREATE INDEX idx_login_attempts_ip ON login_attempts (ip, attempted_at);

-- 서버 세션 (챗봇 대화 맥락, 로그인 상태)
-- - 쿠키에는 무작위 토큰만 전달하고, DB에는 토큰의 해시를 저장
CREATE TABLE sessions (
    session_id      CHAR(64)     PRIMARY KEY,         -- 토큰의 SHA-256 해시
    user_id         BIGINT       REFERENCES users (user_id) ON DELETE CASCADE,
    data            JSONB        NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    last_seen_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    expires_at      TIMESTAMPTZ  NOT NULL
);
CREATE INDEX idx_sessions_expires ON sessions (expires_at);  -- 만료 세션 정리용

-- 사용자별 일일 LLM 요청 수 (LLM_DAILY_REQUEST_LIMIT)
CREATE TABLE llm_usage (
    usage_key       VARCHAR(80)  NOT NULL,            -- user:<user_id> 또는 ip:<주소>
    usage_date      DATE         NOT NULL,
    request_count   INTEGER      NOT NULL DEFAULT 0,
    PRIMARY KEY (usage_key, usage_date)
);

-- 관심 종목 (WAT-01): 수량·금액은 받지 않음. 업종 대장주 비교(WAT-01)와 애널리스트 의견(WAT-02) 대상
CREATE TABLE user_watchlist (
    user_id         BIGINT       NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    stock_code      VARCHAR(12)  NOT NULL,
    added_on        DATE         NOT NULL,
    PRIMARY KEY (user_id, stock_code)
);

-- 업종 관심 시작 선택 (ACC-03): 가입 직후 1개 선택, 계정 화면에서 변경. 행이 없으면 선택 전
CREATE TABLE user_sector_prefs (
    user_id         BIGINT       PRIMARY KEY REFERENCES users (user_id) ON DELETE CASCADE,
    sector_name     TEXT         NOT NULL,            -- KRICS 중분류 (stock_sectors.sector_name)
    chosen_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- 업종 관심 신호 (HOM-02): 개인화 카드 업종 = 최근 30일 신호가 가장 많은 업종 (없으면 user_sector_prefs)
-- - chat: 챗봇 답변 출처 문서(public_docs.corp_code → 종목 → 업종). 답변 1개에서 같은 업종은 1건
CREATE TABLE user_sector_signals (
    signal_id       BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id         BIGINT       NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    sector_name     TEXT         NOT NULL,
    source          VARCHAR(10)  NOT NULL CHECK (source IN ('chat')),
    ref_key         VARCHAR(80)  NOT NULL,            -- chat: 답변 식별자
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT uq_user_sector_signals UNIQUE (user_id, source, ref_key, sector_name)
);
CREATE INDEX idx_user_sector_signals_recent ON user_sector_signals (user_id, created_at DESC);

-- 회원 접속일 (하루 1행): 로그인하거나 앱을 사용한 날 backend가 upsert (last_seen_at만 갱신)
-- - 일·주·월 사용자 수(DAU·WAU·MAU), 가입 주별 잔존율, 이용 기간 계산에 사용
CREATE TABLE user_activity_days (
    user_id         BIGINT       NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    activity_date   DATE         NOT NULL,            -- 한국 시간 기준 날짜
    first_seen_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    last_seen_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, activity_date)
);
CREATE INDEX idx_user_activity_days_date ON user_activity_days (activity_date);

-- =========================================================
-- 4. 벡터 (pgvector, 임베딩 1536차원)
-- =========================================================

-- 용어 사전·공시·보도자료 청크 (DAT-04)
CREATE TABLE public_docs (
    doc_id          BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_type     VARCHAR(20)  NOT NULL CHECK (source_type IN ('glossary', 'disclosure', 'press')),
    source_key      VARCHAR(60)  NOT NULL,            -- 용어·분류, 공시 접수번호 또는 "<source>:<source_key>"
    chunk_index     INTEGER      NOT NULL,
    content         TEXT         NOT NULL,
    embedding       vector(1536) NOT NULL,
    corp_code       CHAR(8),                          -- 보도자료는 종목 직접 언급 시에만
    published_at    DATE         NOT NULL,
    title           TEXT         NOT NULL,
    url             TEXT         NOT NULL,
    publisher       TEXT,
    metadata        JSONB,                            -- 업종·시장·키워드 등
    embed_model     VARCHAR(50)  NOT NULL,
    UNIQUE (source_type, source_key, chunk_index)
);
CREATE INDEX idx_public_docs_embedding ON public_docs USING hnsw (embedding vector_cosine_ops);
CREATE INDEX idx_public_docs_filter ON public_docs (source_type, corp_code, published_at);

-- =========================================================
-- 5. 파이프라인 운영
-- =========================================================

-- 파이프라인 단계별 실행 기록: pipeline/run_all.py가 단계마다 1행 기록
-- - 단계별 마지막 성공 시각으로 데이터 갱신 지연 표시 (서비스 화면 기준 시각)
-- - running으로 남은 행은 실행 중이거나 비정상 종료된 단계
CREATE TABLE pipeline_runs (
    run_id          BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    schedule        VARCHAR(10)  NOT NULL CHECK (schedule IN ('daily', 'weekly', 'news', 'local')), -- run_all.py --schedule 값
    step            VARCHAR(40)  NOT NULL,            -- run_all.py STEPS 이름 (예: collect_prices)
    status          VARCHAR(10)  NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'success', 'failed')),
    started_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ,
    error           TEXT                              -- 실패 시 오류 요약 (앞 500자)
);
CREATE INDEX idx_pipeline_runs_step ON pipeline_runs (step, status, started_at DESC);
