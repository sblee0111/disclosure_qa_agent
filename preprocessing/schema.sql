-- 공시 Agent 데이터 스키마 (SQLite)
--
-- **이 파일은 A·B 사이의 계약이다.** 변경은 단독 PR 로 분리하고 양쪽 확인 후 머지한다.
--
-- 경계:
--   documents    A 의 list_filings 가 읽는다. B 가 쓴다.
--   corrections  is_latest 의 단일 정의처. B 가 쓴다.
--   events       B 의 query_events 가 읽는다. (exchange + major)
--   holdings     지분공시. 행 지향이라 events 와 구조가 달라 분리했다.
--   chunks       A 가 쓰고 A 의 read_section / search_chunks 가 읽는다.
--
-- 생성: python preprocessing/10_build_db.py

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------- 기업
CREATE TABLE IF NOT EXISTS companies (
    corp_code      TEXT PRIMARY KEY,
    corp_name      TEXT NOT NULL,          -- DART 공식 법인명. raw/ 폴더명과 같다
    listed_name    TEXT,                   -- 통용명. 현대차 / KT / 엔씨소프트 등
    corp_eng_name  TEXT,
    stock_code     TEXT,
    market         TEXT,                   -- KOSPI / KOSDAQ
    industry       TEXT,
    sector         TEXT,
    note           TEXT                    -- universe.csv 의 수집 예외 메모
);

-- resolve_company 용. **현재 202 표기 / 충돌 0건.**
-- 분석 단계에서 410 표기를 뽑았지만 적재하는 것은 universe.csv 유래 둘뿐이다.
-- 문서 표지·발행회사명 유래 별칭은 아직 적재하지 않는다 (미구현).
CREATE TABLE IF NOT EXISTS company_aliases (
    alias      TEXT NOT NULL,
    alias_key  TEXT NOT NULL,              -- lib.text.alias_key(alias). 소문자 정규화 포함
                                           -- 사용자가 'naver' 로 물어도 'NAVER' 를 찾아야 한다
    corp_code  TEXT NOT NULL REFERENCES companies(corp_code),
    source     TEXT,                       -- universe(76) / eng(126). 나머지는 미구현
    PRIMARY KEY (alias_key, corp_code)
);
CREATE INDEX IF NOT EXISTS idx_alias_key ON company_aliases(alias_key);

-- ---------------------------------------------------------------- 문서
-- manifest.jsonl 4,204건 전부. A 의 list_filings 가 읽는 테이블이다.
CREATE TABLE IF NOT EXISTS documents (
    doc_id        TEXT PRIMARY KEY,
    rcept_no      TEXT NOT NULL UNIQUE,
    rcept_dt      TEXT NOT NULL,           -- YYYYMMDD (접수일)
    corp_code     TEXT NOT NULL REFERENCES companies(corp_code),
    corp_name     TEXT NOT NULL,
    doc_group     TEXT NOT NULL,           -- periodic / major / exchange / holding
    doc_subtype   TEXT,                    -- major 는 manifest 가 비어 있어 report_nm 에서 파싱
    report_nm     TEXT NOT NULL,
    is_correction INTEGER NOT NULL DEFAULT 0,
    base_year     INTEGER,                 -- 회계연도. 기간 질의는 rcept_dt 가 아니라 이걸로
    base_month    INTEGER,
    flr_nm        TEXT,                    -- 제출인 (holding 에서 의미 있음)
    n_files       INTEGER,
    file_path     TEXT NOT NULL,

    -- 본문을 어떤 형식으로 읽을 수 있는가. manifest.file_format 에서 유도한다.
    -- 'xml'  4,201건
    -- 'html'    1건  한화에어로 20260513000860 (viewer.html 503,667자 전문)
    -- 'pdf'     2건  KB금융 20260619000667 / 한화오션 20240514001522
    -- 'none'    없음
    body_source   TEXT NOT NULL CHECK (body_source IN ('xml','html','pdf','none')),

    -- **정정 체인 기준.** 자기 체인(원본 + 그 정정들)의 최신 접수본만 1.
    -- 정정된 적 없는 문서는 항상 1.
    --
    -- 기수(base_year, base_month) 기준으로 잡으면 안 된다. base_* 는 periodic 에만
    -- 채워져 있고(1,054/1,054) major·exchange·holding 은 전부 NULL 이라,
    -- 한 기업의 모든 계약 공시가 한 버킷으로 묶여 최근 1건만 남는다. 실측 손실:
    --   exchange 1,469 -> 52   major 598 -> 55   holding 1,083 -> 70
    -- 정형 3,150건 중 2,973건이 query_events 조회에서 사라진다.
    --
    -- periodic 은 결과적으로 기수 내 최신 접수본과 일치한다 — 기수 버킷 897개 중
    -- 원본이 2건 이상인(체인이 둘인) 버킷은 0개다.
    --
    -- **corrections 빌더가 유일하게 쓴다.** 다른 코드는 읽기만 한다.
    -- body_source 가 pdf 여도 반드시 판정에 포함한다 — 빼면 KB금융 2025 사업보고서
    -- 최신본(2026-06-19)이 빠져 3월본을 최신으로 오판한다.
    is_latest     INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_doc_corp_group ON documents(corp_code, doc_group);
CREATE INDEX IF NOT EXISTS idx_doc_period     ON documents(corp_code, doc_group, base_year, base_month);
CREATE INDEX IF NOT EXISTS idx_doc_rcept_dt   ON documents(rcept_dt);

-- ---------------------------------------------------------------- 정정 체인
-- 정정공시 1,004건. is_latest 계산의 근거가 되는 테이블이다.
CREATE TABLE IF NOT EXISTS corrections (
    rcept_no             TEXT PRIMARY KEY REFERENCES documents(rcept_no),

    -- 정정 대상. 본문의 '정정관련 공시서류제출일' / '정정대상 공시서류의 최초제출일'
    -- 에서 뽑은 날짜로 (corp_code, doc_group) 안에서 찾는다.
    -- 접수번호로는 못 찾는다 — 본문 텍스트에 있는 건 전수 1,004건 중 1건뿐이다.
    corrects_rcept_dt    TEXT,             -- YYYYMMDD
    corrects_rcept_no    TEXT,             -- 확정된 경우만. 원본 또는 이전 정정본
    chain_root_rcept_no  TEXT,             -- 체인 최상위. 코퍼스 밖이면 NULL
    chain_depth          INTEGER,          -- 원본까지 몇 단계. 18% 가 2단계 이상이다

    -- 체인 최상위(원본)가 코퍼스에 있는가. **0 이 478건(47.6%)** 이다.
    --
    -- 이전 주석의 '31%' 는 틀린 말은 아니지만 이 컬럼의 값이 아니다. 그건
    -- '정정 대상 제출일이 수집 시작일 이전' 313건(31%)을 가리킨다. 478 의 내역:
    --   331건 = 313(대상이 수집 시작일 이전) + 18(그 날짜에 문서 없음)
    --           대상을 아예 못 이어 자기가 루트다 (corrects_rcept_no IS NULL)
    --   147건   체인은 이었으나 루트가 또 다른 정정본이다
    --
    -- get_history 는 이 값이 0 이면 '전체 이력이 아닐 수 있음' 을 고지한다.
    -- 31% 로 알고 있으면 고지 빈도를 3분의 2로 낮춰 잡게 된다.
    chain_root_available INTEGER NOT NULL DEFAULT 0,

    correction_date      TEXT,             -- 정정일자
    correction_reason    TEXT,             -- 정정사유 원문

    -- 정정전/정정후 대비표를 뽑을 수 있는가. 전수 1,001/1,004 (99.7%) 가 가능하다.
    diff_available       INTEGER NOT NULL DEFAULT 0,
    -- diff_available = 0 일 때만 채운다.
    --   'source_format'       본문이 PDF 라 읽을 수 없음 (2건)
    --   'no_comparison_table' 대비표에서 정정전/정정후를 특정할 수 없음 (1건)
    --                         LIG 20250409001932 — 헤더는 5열인데 데이터 행이 2열이라
    --                         값 칸이 아예 없다. 항목과 사유는 있다.
    diff_missing_reason  TEXT CHECK (diff_missing_reason IN ('source_format','no_comparison_table'))
);
CREATE INDEX IF NOT EXISTS idx_corr_target ON corrections(corrects_rcept_no);
CREATE INDEX IF NOT EXISTS idx_corr_root   ON corrections(chain_root_rcept_no);

-- 정정전/정정후 항목. get_history 의 diff 가 여기서 나온다.
CREATE TABLE IF NOT EXISTS correction_items (
    rcept_no  TEXT NOT NULL REFERENCES corrections(rcept_no),
    seq       INTEGER NOT NULL,
    item      TEXT,                        -- 정정항목
    before    TEXT,                        -- 정정전
    after     TEXT,                        -- 정정후
    reason    TEXT,                        -- 항목별 정정사유. 열 수로 위치가 갈린다
                                           -- periodic 98.7% / holding 86.3% / major 63.2%
                                           -- exchange 는 3열이라 없다 (0%)
    PRIMARY KEY (rcept_no, seq)
);

-- ---------------------------------------------------------------- 정형 이벤트
-- exchange 1,469 + major 598. query_events 가 읽는다.
-- holding 은 행 지향이라 구조가 달라 별도 holdings 테이블에 넣는다.
CREATE TABLE IF NOT EXISTS events (
    event_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id         TEXT NOT NULL REFERENCES documents(doc_id),
    rcept_no       TEXT NOT NULL,
    rcept_dt       TEXT NOT NULL,
    corp_code      TEXT NOT NULL REFERENCES companies(corp_code),
    corp_name      TEXT NOT NULL,
    sector         TEXT,
    doc_group      TEXT NOT NULL,          -- exchange / major
    doc_subtype    TEXT NOT NULL,

    -- 질의는 subtype 28+4 종을 다 알지 못한다. 카테고리로 묶어 조회한다.
    -- 자금조달 / 자기주식 / 지배구조 / 자산거래 / 계약 / 투자 / 기타
    event_category TEXT NOT NULL,
    event_date     TEXT,                   -- 계약일·결정일·해지일 등 대표 일자

    title          TEXT,
    counterparty   TEXT,
    region         TEXT,
    reason         TEXT,
    note           TEXT,

    -- 금액은 반드시 원 단위로 환산해 저장한다. 원문 단위는 amount_unit 에 남긴다.
    -- 단위 표기가 394종이고 원화 배율만 다섯 가지다. 환산 없이 비교하면 오답이다.
    amount         INTEGER,
    amount_unit    TEXT,                   -- 원문 표기 (백만원 / 천원 / 억원 / USD ...)
    amount_label   TEXT,                   -- 어느 필드에서 왔는가 (계약금액 / 취득예정금액 ...)
    base_amount    INTEGER,                -- 최근매출액 / 자기자본
    ratio          REAL,
    ratio_base     TEXT,                   -- '매출액' / '자기자본'. subtype 마다 분모가 다르다

    period_start   TEXT,                   -- YYYY-MM-DD
    period_end     TEXT,
    reserved_until TEXT,
    reserved_reason TEXT,

    is_correction  INTEGER NOT NULL DEFAULT 0,
    -- documents.is_latest 를 그대로 반영한다. query_events 는 기본으로 1만 조회한다.
    -- get_history 만 이 조건을 무시한다.
    is_latest      INTEGER NOT NULL DEFAULT 1,

    -- 원문 라벨 → 값 전체. 유형별 필드가 제각각이라 typed 컬럼으로 다 못 담는다.
    fields_json    TEXT
);
CREATE INDEX IF NOT EXISTS idx_ev_corp_cat  ON events(corp_code, event_category, is_latest);
CREATE INDEX IF NOT EXISTS idx_ev_date      ON events(event_date);
CREATE INDEX IF NOT EXISTS idx_ev_subtype   ON events(doc_subtype, is_latest);
CREATE INDEX IF NOT EXISTS idx_ev_amount    ON events(amount);

-- ---------------------------------------------------------------- 지분공시
-- holding 1,083건. 행 지향(보고자별 레코드)이라 events 구조에 맞지 않아 별도 테이블로 둔다.
-- 핵심은 요약정보 표 하나에 다 들어 있다 — 직전/이번 보유비율이 같은 표에 있어
-- 증감 계산이 코드로 끝난다. 별도 문서를 대조할 필요가 없다.
--
-- **개인정보를 지우지 않는다. 저장은 전부 하고 검색 인덱스에서만 뺀다.**
-- 코퍼스에 고유식별정보는 한 건도 없다. 보고자(`장병규`)를 답하면서
-- 담당자(`양재성`)만 가릴 근거가 없다.
--
-- 처음엔 마스킹했는데 데이터가 상했다. `주소` 를 라벨로 잘라내다가 같은 행의
-- `발행회사와의 관계`(최대주주)와 `직업`(이사회 의장)까지 날아갔다.
-- 지배구조 질의의 핵심이 사라진다.
--
-- 담당자 이름을 인덱스에서 빼는 이유는 개인정보가 아니라 노이즈다 — BM25 에
-- 걸려 엉뚱한 문서가 올라온다. 답변 단계 규칙은 docs/agent-policy.md §6.
CREATE TABLE IF NOT EXISTS holdings (
    rcept_no       TEXT PRIMARY KEY REFERENCES documents(rcept_no),
    doc_id         TEXT NOT NULL REFERENCES documents(doc_id),
    rcept_dt       TEXT NOT NULL,

    corp_code      TEXT NOT NULL REFERENCES companies(corp_code),  -- 발행회사
    corp_name      TEXT NOT NULL,
    filer_name     TEXT NOT NULL,          -- 보고자. 국민연금공단 290 / 삼성물산 80 / 에코프로 79
    filer_type     TEXT,                   -- 보고자 구분 (연기금등 전문투자자 등)

    report_type    TEXT,                   -- 보고구분: 신규 / 변경 / 변동  (@RPT_DST1)
    purpose        TEXT,                   -- 보유목적: 단순투자 / 일반투자 / 경영참가  (@PUR_OWN)
    reason         TEXT,                   -- 보고사유 원문

    -- 직전 / 이번이 같은 표에 있어 증감은 코드로 계산한다
    prev_shares    INTEGER,
    prev_ratio     REAL,                   -- %
    curr_shares    INTEGER,
    curr_ratio     REAL,
    shares_delta   INTEGER,                -- curr - prev
    ratio_delta    REAL,

    total_shares   INTEGER,                -- 의결권있는 발행주식 총수
    duty_date      TEXT,                   -- 보고의무발생일  (@RPT_RSP_DT, YYYYMMDD)
    base_date      TEXT,                   -- 보고서작성기준일 (@RPT_REF_DT, YYYYMMDD)

    is_correction  INTEGER NOT NULL DEFAULT 0,
    is_latest      INTEGER NOT NULL DEFAULT 1,   -- documents.is_latest 반영
    fields_json    TEXT                     -- 특별관계자 등 나머지 (개인정보 제외)
);
CREATE INDEX IF NOT EXISTS idx_hold_corp   ON holdings(corp_code, base_date);
CREATE INDEX IF NOT EXISTS idx_hold_filer  ON holdings(filer_name);
CREATE INDEX IF NOT EXISTS idx_hold_ratio  ON holdings(corp_code, curr_ratio);

-- ---------------------------------------------------------------- 정기공시 청크
-- A 가 쓴다. 여기 정의는 경계 합의용이고 세부는 A 가 확정한다.
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id    TEXT PRIMARY KEY,          -- {doc_id}#{assoc}#{sub_index}
    doc_id      TEXT NOT NULL REFERENCES documents(doc_id),
    corp_code   TEXT NOT NULL,
    base_year   INTEGER,
    base_month  INTEGER,

    -- 표준 서식 ID (58종). 절대 경로는 문서마다 흔들려 키로 못 쓴다.
    -- 요약재무정보를 절대경로 완전일치로 찾으면 문서의 54%, assoc 으로는 100%.
    assoc       TEXT,
    sub_index   INTEGER NOT NULL DEFAULT 0,
    title       TEXT,
    path        TEXT,                      -- 사람이 읽는 용도. 조회 키로 쓰지 않는다
    n_chars     INTEGER,
    n_tables    INTEGER,
    text        TEXT
);
CREATE INDEX IF NOT EXISTS idx_chunk_doc   ON chunks(doc_id);
CREATE INDEX IF NOT EXISTS idx_chunk_assoc ON chunks(corp_code, assoc, base_year);
