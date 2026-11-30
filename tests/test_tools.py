"""툴 3개 테스트.

DB 가 필요한 것과 아닌 것을 나눴다. 코퍼스를 아직 안 푼 사람도 스키마·인자
처리는 검증되게 하려는 것이다 — DB 가 없으면 그 테스트만 건너뛴다.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
# preprocessing 도 명시적으로 넣는다. app.tools._common 이 넣어주긴 하지만
# 그건 임포트 순서에 기대는 것이라, 아래 줄 순서가 바뀌면 깨진다.
for p in (ROOT, ROOT / "preprocessing"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from app.tools import REGISTRY, TOOL_SPECS, call  # noqa: E402
from app.tools._common import as_ymd, compact, money  # noqa: E402
from lib.paths import DB_PATH  # noqa: E402

pytestmark = pytest.mark.filterwarnings("ignore")


@pytest.fixture(scope="module")
def con():
    if not Path(DB_PATH).is_file():
        pytest.skip("data/agent.db 가 없습니다. python preprocessing/10_build_db.py 먼저 실행")
    c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    if not c.execute("SELECT count(*) FROM events").fetchone()[0]:
        pytest.skip("events 가 비어 있습니다. 02·03 파서를 먼저 실행")
    yield c
    c.close()


# ------------------------------------------------------------------ DB 없이
def test_specs_match_registry():
    names = {s["function"]["name"] for s in TOOL_SPECS}
    assert names == set(REGISTRY) - {"resolve_company"}
    assert "resolve_company" in REGISTRY, "내부 기업명 해석 경로까지 끊었다"


def test_specs_are_valid_function_schemas():
    for s in TOOL_SPECS:
        assert s["type"] == "function"
        f = s["function"]
        assert f["description"].strip()
        p = f["parameters"]
        assert p["type"] == "object"
        for key, prop in p["properties"].items():
            assert "description" in prop, f"{f['name']}.{key} 설명 누락"
        for req in p.get("required", []):
            assert req in p["properties"], f"{f['name']}: required {req} 가 정의에 없다"


def test_unknown_tool_does_not_raise():
    r = call("search_the_web")
    assert r["ok"] is False
    assert "search_the_web" in r["reason"]
    assert sorted(REGISTRY) == r["available"]


def test_bad_arguments_do_not_raise():
    assert call("resolve_company", 회사="현대차")["ok"] is False


def test_call_first_arg_is_positional_only():
    """resolve_company 의 인자가 name 이라 키워드로 두면 충돌한다.

    **이 테스트가 'DB 없이' 절에 있는 게 맞다.** 빈 이름은 DB 를 볼 이유가 없다.
    한동안 `resolve_company` 가 인자 검사보다 `connect` 를 먼저 해서, `data/`
    가 없는 환경에서 sqlite3 OperationalError 로 깨졌다. 그때 skip 가드를
    붙이자는 얘기가 나왔는데 그건 증상을 덮는 쪽이다 — 테스트가 맞았고
    코드가 안 따라간 것이다.
    """
    r = call("resolve_company", name="")
    assert r["ok"] is False


# ---------------------------------------------- 인자 오류는 DB 없이도 제 이유를 낸다
#
# **툴이 늘면 여기 한 줄씩 추가한다.** A 의 툴 4개가 붙으면 그쪽도 마찬가지다.
# 이 표가 규칙이고, 검증이 `connect` 아래 있으면 그 줄이 먼저 빨개진다 —
# 개별 뮤테이션을 손으로 만들 필요가 없어진다.
#
# 같은 형태를 이 저장소에서 네 번 찾았다. 넷 다 "인자 검사를 DB 연결 뒤에 했다" 다.
ARG_ERRORS = [
    ("resolve_company", {"name": ""}, "기업명"),
    ("resolve_company", {"name": "   "}, "기업명"),
    ("get_history", {"rcept_no": ""}, "접수번호"),
    ("get_history", {"rcept_no": "abc"}, "접수번호"),
    ("query_events", {"category": "없는것"}, "category"),
    ("query_events", {"order": "이상"}, "order"),
    ("query_events", {"date_from": "7월"}, "date_from"),
    ("query_events", {"date_to": "언제"}, "date_to"),
    ("list_filings", {"doc_subtype": "사업보고서"}, "doc_subtype"),
    ("list_filings", {"base_year": "작년"}, "base_year"),
    ("list_sections", {"doc_id": "periodic_123"}, "doc_id"),
    ("read_section", {"doc_id": "periodic_20260310002820", "assoc": ""}, "assoc"),
    ("read_section", {"doc_id": "periodic_20260310002820", "assoc": "D-0-3-1-0", "sub": -1}, "sub"),
    ("search_chunks", {"query": "   "}, "query"),
    ("search_chunks", {"query": "소송", "corp_code": "삼성전자"}, "corp_code"),
    # --- CodeRabbit PR #50 ---
    # **빈 문자열은 '필터 없음' 이 아니다.** 셋 다 조용히 통과해서 좁히려던 질의가
    # 전체를 훑고, 모델은 좁혀진 결과로 읽는다. 안 좁히려면 인자를 안 넘기면 된다.
    ("list_filings", {"company": ""}, "기업명"),
    ("list_filings", {"company": "   "}, "기업명"),
    ("list_filings", {"doc_subtype": ""}, "doc_subtype"),
    ("search_chunks", {"query": "소송", "corp_code": ""}, "corp_code"),
    ("search_chunks", {"query": "소송", "base_year": ""}, "base_year"),
    # **`int()` 가 조용히 삼키는 것들.** `sub` 은 위치라 1.5 -> 1 이면 다른 페이지를
    # 읽고도 성공으로 답한다. bool 은 int 하위라 `int()` 로는 안 걸리고,
    # `float("inf")` 는 OverflowError 라 (TypeError, ValueError) except 를 빠져나간다.
    ("read_section", {"doc_id": "periodic_20260310002820", "assoc": "D-0-3-1-0", "sub": 1.5}, "sub"),
    ("read_section", {"doc_id": "periodic_20260310002820", "assoc": "D-0-3-1-0", "sub": True}, "sub"),
    ("read_section", {"doc_id": "periodic_20260310002820", "assoc": "D-0-3-1-0",
                      "sub": float("inf")}, "sub"),
    # top_k 는 **건수**라 소수는 클램프한다(설계 §4). 불리언만 타입 혼동으로 본다.
    ("search_chunks", {"query": "소송", "top_k": True}, "top_k"),
    # `int(float("inf"))` 는 OverflowError 다. except 에서 빠뜨리면 call() 이 잡아
    # "search_chunks 실행 중 오류" 가 되고 모델은 top_k 를 고칠 생각을 못 한다.
    ("search_chunks", {"query": "소송", "top_k": float("inf")}, "top_k"),
    # `include_superseded` 는 여기 없다. **거절이 아니라 `_common.as_bool` 로 읽는다**
    # (#52). `'false'`·`'0'`·`'no'` 는 오류가 아니라 False 다 — 그 계약은
    # `test_tool_contract.py::test_boolean_params_reject_truthy_strings` 가 본다.
]

# ------------------------------------------------- 응답이 표준 JSON 인가
#
# `json.dumps` 는 기본값으로 `Infinity`·`NaN` 을 찍는다. **파이썬 확장이지 JSON 이
# 아니다.** 그 문자열이 `role:tool` 로 HCX 에 나가고 `retrieved_context` 에도 남는다.
# 모델이 준 값을 되돌려주는 자리(`given=`)가 정확히 그 경로다 — `top_k=1e400` 을
# 보내면 `json.loads` 가 `inf` 로 읽어 우리 손에 들어온다.
#
# 아래는 전수 조사에서 실제로 깨지던 자리다. **전부 `connect` 위에서 거절되므로
# DB 도 BM25 인덱스도 안 탄다** (search_chunks 의 query 는 검색이 실제로 돌아 뺐다).
NON_FINITE_ARGS = [
    ("list_filings", {"doc_subtype": float("inf")}),
    ("list_filings", {"base_year": float("nan")}),
    ("list_sections", {"doc_id": float("inf")}),
    ("read_section", {"doc_id": float("nan"), "assoc": "D-0-3-1-0"}),
    ("read_section", {"doc_id": "periodic_20260310002820", "assoc": "D-0-3-1-0",
                      "sub": float("inf")}),
    ("read_section", {"doc_id": "periodic_20260310002820", "assoc": "D-0-3-1-0",
                      "sub": float("nan")}),
    ("search_chunks", {"query": "소송", "corp_code": float("nan")}),
    ("search_chunks", {"query": "소송", "doc_subtype": float("inf")}),
    ("search_chunks", {"query": "소송", "base_year": float("-inf")}),
    ("search_chunks", {"query": "소송", "top_k": float("inf")}),
    ("search_chunks", {"query": "소송", "top_k": float("nan")}),
]


@pytest.mark.parametrize("tool,kwargs", NON_FINITE_ARGS)
def test_results_are_standard_json(tool, kwargs):
    """**응답은 `allow_nan=False` 로 직렬화돼야 한다.**

    안 그러면 `{"given": Infinity}` 가 나가는데, 그건 어떤 표준 JSON 파서도 못 읽는다.
    루프가 죽지는 않아서(파이썬 `json` 은 관대하다) **테스트가 없으면 안 보인다.**
    """
    r = call(tool, db="no/such/dir/agent.db", **kwargs)
    assert r["ok"] is False
    json.dumps(r, ensure_ascii=False, allow_nan=False)


@pytest.mark.parametrize("tool,kwargs,expect", ARG_ERRORS)
def test_arg_errors_do_not_need_db(tool, kwargs, expect):
    """**DB 가 필요 없는 인자 오류는 DB 없이도 제 이유를 낸다.**

    검증이 `connect` 아래에 있으면 sqlite 오류가 진짜 이유를 덮는다.

        기대  "category 는 ['계약', ...] 중 하나여야 합니다"
        실제  "OperationalError: unable to open database file"

    `call()` 이 예외를 잡게 된 뒤로 루프가 죽지는 않는다. 다만 **모델이 받는
    reason 이 틀린다** — 카테고리를 고쳐 다시 부르면 될 것을 DB 장애로 읽고
    포기한다. 지표 ⑦ 이 그 한계 고지를 본다.
    """
    r = call(tool, db="no/such/dir/agent.db", **kwargs)
    assert r["ok"] is False
    assert expect in r["reason"], f"DB 오류가 진짜 이유를 덮었다: {r['reason']}"


def test_valid_args_still_reach_the_database(con):
    """**위 규칙을 지키다 정상 경로를 끊으면 안 된다.**

    검증을 위로 올리면서 조회까지 같이 올려버리면 이 테스트가 잡는다.

    `con` 을 받는 이유는 DB 가 없을 때 skip 하기 위해서다. 없이 두면
    `sqlite3.connect` 가 **빈 `data/agent.db` 를 새로 만들고**, 뒤따르는
    테스트 18건이 skip 대신 "no such table" 에러가 된다. 실제로 밟았다.
    """
    r = call("query_events", company="LG에너지솔루션", category="계약", limit=2)
    assert r["ok"] is True and r["total"] > 0, r


def test_tool_exception_becomes_ok_false():
    """**툴은 예외를 던지지 않는다** (`docs/architecture.md`).

    계약이 문서에만 있고 코드는 `TypeError` 만 잡고 있었다. 그걸 확인하는
    테스트도 없었다.

    예외가 올라가면 `answer()` 바깥 try/except 가 받아 NO_ANSWER 를 내고
    **그 문항을 통째로 잃는다.** SQLite 잠김·디스크 이슈처럼 평가 중에 물릴
    자리가 실제로 있다.
    """
    def boom(**kwargs):
        return 1 / 0

    REGISTRY["_boom"] = boom
    try:
        r = call("_boom")
    finally:
        REGISTRY.pop("_boom")
    assert r["ok"] is False, "예외가 그대로 올라왔다"
    assert "ZeroDivisionError" in r["reason"], r["reason"]
    assert "_boom" in r["reason"], "어느 툴이 터졌는지 안 적혔다"


def test_argument_error_keeps_its_own_message():
    """`TypeError` 는 인자 문제라 문구가 다르다. 새 except 가 이걸 삼키면 안 된다."""
    r = call("resolve_company", nosuchparam=1)
    assert r["ok"] is False
    assert "인자가 맞지 않습니다" in r["reason"], r["reason"]


@pytest.mark.parametrize("value,expected", [
    ("2025", "20250101"), ("2025-07", "20250701"), ("2025-07-28", "20250728"),
    ("20250728", "20250728"), (None, None), ("", None), ("7월", None),
])
def test_as_ymd(value, expected):
    assert as_ymd(value) == expected


def test_as_ymd_end_fills_period_end():
    """date_to='2025' 를 20250101 로 읽으면 그 해가 통째로 빠진다."""
    assert as_ymd("2025", end=True) == "20251231"
    assert as_ymd("2025-07", end=True) == "20250731"


def test_money_carries_both_forms():
    assert money(333_605_938_000_000) == {"won": 333605938000000, "text": "333조 6,059억원"}
    assert money(None) is None


def test_compact_drops_empty():
    assert compact({"a": 1, "b": None, "c": "", "d": [], "e": 0}) == {"a": 1, "e": 0}


# ------------------------------------------------------------- resolve (DB)
def test_resolve_listed_name(con):
    r = call("resolve_company", name="현대차")
    assert r["ok"] and r["corp_name"] == "현대자동차"
    assert r["matched_by"] == "exact"


def test_resolve_is_case_insensitive(con):
    assert call("resolve_company", name="naver")["corp_name"] == "NAVER"


def test_resolve_ambiguous_returns_candidates(con):
    """'삼성' 으로 하나를 고르면 조용히 틀린다. 되물어야 한다."""
    r = call("resolve_company", name="삼성")
    assert r["ok"] is False and r["ambiguous"] is True
    assert len(r["candidates"]) > 1


def test_resolve_outside_corpus_says_so(con):
    r = call("resolve_company", name="쿠팡")
    assert r["ok"] is False
    assert "코퍼스" in r["reason"]
    assert r["corpus_company_count"] == 70


# -------------------------------------------------------------- events (DB)
def test_events_amount_order_and_unit(con):
    r = call("query_events", category="계약", order="amount_desc", limit=5)
    assert r["ok"]
    amounts = [e["amount"]["won"] for e in r["events"]]
    assert amounts == sorted(amounts, reverse=True)
    assert r["events"][0]["amount"]["text"].endswith("원")


def test_events_default_excludes_superseded(con):
    a = call("query_events", category="계약")["total"]
    b = call("query_events", category="계약", include_superseded=True)["total"]
    assert b > a, "정정된 옛 접수본이 기본으로 빠져야 한다"


def test_events_period_filter_is_by_filing_date(con):
    """**★날짜 필터는 접수일(공시일) 기준이다★** (외부 채점 2026-08-28).

    예전엔 `event_date` 를 우선했고 이 테스트가 그 의미를 고정했다. 그래서
    이렇게 났다.

        질문   "대우건설이 2025년에 ★공시한★ 계약 관련 공시는 몇 건인가"
        도구   2025년에 ★체결한★ 것만 센다  ->  13건
        실제   접수일 기준 ★27건★. 빠진 14건은 2024년 체결 · 2025년 공시

    **모델은 도구가 준 값을 정확히 옮겼다.** 도구가 다른 질문에 답하고 있었고,
    **SPEC 은 이미 "접수일 기준" 이라고 적고 있었다** — 코드가 문서를 안 지켰다.

    체결일로 걸러야 하는 질의는 응답의 `event_date` 를 보면 된다.
    """
    r = call("query_events", date_from="2025", date_to="2025", limit=100)
    assert r["ok"]
    for e in r["events"]:
        assert e["rcept_dt"].startswith("2025"), f"{e['rcept_no']} 가 기간 밖이다"

    # **2024년 체결 · 2025년 공시가 들어와야 한다.** 그게 이 수정의 전부다.
    late = [e for e in r["events"]
            if (e.get("event_date") or "").startswith("2024")]
    assert late, "접수일 기준인데 이월 건이 하나도 없다 — 사건일로 걸리고 있다"


def test_events_amount_min(con):
    r = call("query_events", category="계약", amount_min=10 ** 12, limit=50)
    assert all(e["amount"]["won"] >= 10 ** 12 for e in r["events"])


def test_events_unresolvable_company_fails_loudly(con):
    """빈 결과를 주면 에이전트가 '그런 공시가 없다' 로 잘못 답한다."""
    r = call("query_events", company="없는회사이름")
    assert r["ok"] is False
    assert r["company_lookup"]["ok"] is False


def test_events_bad_category_lists_valid_ones(con):
    r = call("query_events", category="계약해지")
    assert r["ok"] is False and "계약" in r["reason"]


def test_events_zero_hits_explains_scope(con):
    r = call("query_events", company="삼성전자", category="계약", date_from="1999", date_to="1999")
    assert r["ok"] and r["total"] == 0 and "수집 범위" in r["note"]
    assert "available_subtypes" not in r, "subtype 을 안 줬는데 어휘 목록이 붙었다"


def test_subtype_match_ignores_whitespace(con):
    """저장된 `doc_subtype` 에는 공백이 하나도 없다(전수 2,067건).

    모델이 '유상증자 결정' 처럼 띄어 쓰면 `instr` 이 0건을 내고, 그 0건이
    '그런 공시가 없습니다' 로 읽힌다. **툴을 잘못 부른 것을 사실로 답하게 된다.**
    """
    spaced = call("query_events", subtype="유상증자 결정")
    tight = call("query_events", subtype="유상증자결정")
    assert tight["total"] > 0, "이 표본은 붙여 쓰면 잡혀야 의미가 있다"
    assert spaced["total"] == tight["total"], "공백 하나로 결과가 갈렸다"


def test_unknown_subtype_is_not_reported_as_absence(con):
    """**어휘에 없는 표기와 '정말 없다' 를 갈라야 한다.**

    `영업양도` 는 0건이지만 코퍼스에 `영업양수결정` 이 있다. `주식소각` 은
    `감자결정` 으로 들어 있다. 둘을 같은 문장으로 내보내면 모델이 분류 이름이
    다를 뿐인 것을 '그런 공시가 없다' 로 답한다 — 지표 ④·⑦ 을 같이 깎는다.
    """
    r = call("query_events", subtype="영업양도")
    assert r["ok"] and r["total"] == 0
    assert "분류 이름이 다르다" in r["note"], "어휘 문제라는 신호가 없다"
    assert r["available_subtypes"], "고를 값을 안 줬다 — 모델이 추측을 반복한다"
    assert "영업양수결정" in r["available_subtypes"]

    # category 를 주면 그 안에서만 고르게 한다. 32종을 다 주면 엉뚱한 걸 고른다.
    r = call("query_events", subtype="주식소각", category="지배구조")
    assert r["available_subtypes"] == sorted(r["available_subtypes"])
    assert "감자결정" in r["available_subtypes"]
    assert "단일판매공급계약체결" not in r["available_subtypes"], "category 밖 값이 섞였다"


def test_known_subtype_with_zero_hits_keeps_the_plain_note(con):
    """어휘에는 있는데 다른 조건과 겹쳐 0건인 경우는 **정말 없는 것**이다.

    여기까지 어휘 안내를 붙이면 모델이 있지도 않은 재시도를 반복한다.
    """
    r = call("query_events", subtype="유상증자", company="NAVER")
    assert r["ok"] and r["total"] == 0
    assert "수집 범위" in r["note"]
    assert "available_subtypes" not in r


# ------------------------------------------------------------- history (DB)
def test_history_walks_full_chain(con):
    """현대건설 계약 — 2년 반 동안 13번 정정된 최장 체인."""
    r = call("get_history", rcept_no="20260120800597")
    assert r["ok"]
    assert r["chain"]["root_rcept_no"] == "20230626800002"
    assert r["chain"]["size"] >= 14
    dates = [n["rcept_dt"] for n in r["timeline"]]
    assert dates == sorted(dates)


def test_history_same_chain_from_either_end(con):
    a = call("get_history", rcept_no="20260120800597")
    b = call("get_history", rcept_no="20230626800002")
    assert {n["rcept_no"] for n in a["timeline"]} == {n["rcept_no"] for n in b["timeline"]}


def test_history_finds_sibling_corrections(con):
    """체인은 줄이 아니라 나무다. 위로만 타면 형제 정정을 놓친다."""
    r = call("get_history", rcept_no="20260120800597")
    assert r["chain"]["branched"] is True


def test_history_ignores_is_latest(con):
    r = call("get_history", rcept_no="20260120800597")
    assert sum(1 for n in r["timeline"] if not n["is_latest"]) > 1


def test_history_reports_missing_diff(con):
    """대비표가 없으면 '없다' 고 말해야 한다 (평가지표 ⑦)."""
    r = call("get_history", rcept_no="20260619000667")
    assert r["ok"] and r["limitations"]
    assert any("20260619000667" in x for x in r["limitations"])


def test_history_truncates_items(con):
    r = call("get_history", rcept_no="20240329003141", max_items=5)
    node = next(n for n in r["timeline"] if n["rcept_no"] == "20240329003141")
    assert node["n_items"] > 5
    assert len(node["items"]) == 5 and node["items_truncated"] is True


def test_history_unknown_rcept_no(con):
    assert call("get_history", rcept_no="99999999999999")["ok"] is False


# ------------------------------------------- 금액 조건은 금액 없는 행을 조용히 버린다
def test_amount_filter_reports_rows_dropped_for_having_no_amount(con):
    """**`amount >= ?` 는 금액이 없는 행을 조용히 버린다.**

    SQL 에서 `NULL >= 2025` 는 참도 거짓도 아니라 그 행이 그냥 빠진다. 모델은
    `total` 만 보므로 **"금액이 작아서 빠졌다" 로 읽는다.**

    실측이 그 반대다 — LG에너지솔루션에 `amount_min` 을 걸면 17 -> 6 인데
    **빠진 11건이 전부 금액이 없는 행**이고 금액이 작아서 빠진 건 **0건**이다.
    코퍼스 전체로는 `events` 2,067건 중 483건(23.4%)이 금액 없는 행이다 —
    해지·정정처럼 금액이 원래 안 실리는 공시가 있다.

    **안 알리면 "해지된 계약 중 금액이 큰 것" 류 질의에서 해지 건이 통째로
    사라진 채 답이 나간다.** 지표 ⑦ 이 보는 자리다.
    """
    from app.tools import call

    plain = call("query_events", company="LG에너지솔루션", con=con)
    filtered = call("query_events", company="LG에너지솔루션", amount_min=2025, con=con)
    assert plain["ok"] and filtered["ok"]
    assert filtered["total"] < plain["total"], "이 표적이 더는 줄지 않는다 — 표적을 바꿔야 한다"

    lim = " ".join(filtered.get("limitations") or [])
    assert "금액이 기재되지 않은" in lim, (
        f"금액 없는 행이 빠졌는데 고지가 없다 — {filtered.get('limitations')}")
    dropped = plain["total"] - filtered["total"]
    assert str(dropped) in lim, f"빠진 건수({dropped})가 고지에 없다 — {lim}"


def test_no_amount_filter_means_no_such_notice(con):
    """**고지를 아무 때나 붙이면 안 된다.** 금액 조건이 없으면 빠진 것도 없다."""
    from app.tools import call

    r = call("query_events", company="LG에너지솔루션", con=con)
    lim = " ".join(r.get("limitations") or [])
    assert "금액이 기재되지 않은" not in lim, lim


def test_amount_notice_counts_within_the_other_filters(con):
    """**금액 절만 빼고 세야 한다.** 뒤에 오는 절까지 같이 떨어뜨리면 개수가 틀린다.

    처음에 `where[:금액자리]` 로 잘랐다가 `is_latest = 1` 까지 날아가 11 대신
    **15** 가 나왔다. 그 15 는 `include_superseded=True` 일 때의 값이라
    **그럴듯해서 더 위험했다** — 두 경우를 같이 보지 않으면 안 걸린다.
    """
    from app.tools import call
    import re

    def dropped(**kw):
        r = call("query_events", company="LG에너지솔루션", amount_min=2025, con=con, **kw)
        m = re.search(r"(\d+)건", " ".join(r.get("limitations") or []))
        return int(m.group(1)) if m else None

    latest_only = dropped()
    with_superseded = dropped(include_superseded=True)
    assert latest_only is not None and with_superseded is not None
    assert latest_only < with_superseded, (
        f"is_latest 를 무시하면 대상이 늘어야 한다 — {latest_only} vs {with_superseded}")


def test_amount_spec_states_scale_and_direction():
    """**`SPEC` 은 모델이 인자를 채우기 전에 읽는 유일한 자리다.**

    설명이 `"최소 금액(원)"` 한 줄이었을 때 실측에서 셋이 틀렸다.

        '1조원 이상'      -> amount_min: 10000            자릿수 8자리 부족
        '1000조원 넘는'   -> amount_min: 1000000000000    1조로 읽었다
        '… 이상인 것'     -> amount_max 를 썼다           방향이 반대

    셋 다 답변이 "조건을 만족합니다" 로 단정돼 나갔다 — 지표 ④ 다.

    자릿수 예시와 방향을 넣은 뒤 다시 재니 `'1조원 이상'` 이 정확해졌고 방향
    오류가 4회 중 0건이다. `'1000조원'` 은 아직 틀리지만 그 규모의 계약은
    코퍼스에 없다.

    **이 테스트는 문구를 고정하지 않는다** — 자릿수 예시와 방향 단어가 살아
    있는지만 본다. 문장을 다듬는 것은 막지 않고, 그 둘을 지우는 것만 막는다.
    """
    from app.tools.query_events import SPEC

    props = SPEC["function"]["parameters"]["properties"]
    lo, hi = props["amount_min"]["description"], props["amount_max"]["description"]

    assert "1000000000000" in lo, f"조 단위 자릿수 예시가 없다 — {lo}"
    assert "원 단위" in lo, f"단위를 안 밝힌다 — {lo}"
    assert "이상" in lo and "이하" in hi, f"방향이 안 적혀 있다 — {lo} / {hi}"
    assert "이상" in hi or "초과" in hi, (
        f"amount_max 에 '이상 질의에는 쓰지 마라' 가 없다 — {hi}")


def test_query_events_gives_amount_sum_not_the_model():
    """**★합계는 코드가 낸다 — `agent-policy §4`★** (`v7`, 2026-08-31).

    정책이 **"LLM 은 계산하지 않는다 — 합계·비중·대소 비교 전부 코드"** 인데
    **이 도구가 그걸 안 지키고 있었다.** `total` 만 주고 합계를 안 줘서 모델이
    직접 더했고 틀렸다.

        M09  DB 실측 ★현대건설 31.6조 · 한화오션 19.9조★
             모델 r1 ★64조 · 34조★    r2 ★33조 · 10조★     둘 다 틀렸다
        S08  2,910 + 1,100 = 4,010 인데 **"3,410억"** 이라고 답했다

    **★잘림 때문이 아니다★** — `limit` 기본 20이라 *"잘린 20건을 더했다"* 는
    가설이 있었는데 **상위 20 합이 `28.1조`** 라 `64조` 가 안 나온다.
    **`S08` 과 같은 순수 덧셈 오류**다.

    **★`total` 전체의 합이어야 한다★** — 돌려준 `events` 20건의 합이 아니다.
    그래야 `truncated:true` 일 때도 맞는 수가 나간다.
    """
    from app.tools.query_events import query_events
    r = query_events(company="현대건설", category="계약",
                     date_from="2025", date_to="2025")
    assert r["ok"] and r["total"] > r["returned"], "잘린 회차라야 이 검사가 뜻이 있다"
    assert "amount_sum" in r, "합계를 안 준다 — 모델이 직접 더하게 된다"

    # ★돌려준 20건의 합이 아니라 total 전체의 합이어야 한다★
    shown = sum(e["amount"]["won"] for e in r["events"]
                if e.get("amount") and e["amount"].get("won"))
    assert r["amount_sum"]["won"] > shown, (
        f"amount_sum 이 돌려준 {r['returned']}건의 합이다 — total {r['total']}건이어야 한다")

    # 표기가 _record 와 같아야 한다. SYSTEM 이 "도구가 준 표기를 그대로 쓰라" 고 시킨다.
    assert "원" in r["amount_sum"]["text"]


def test_query_events_omits_amount_sum_when_nothing_to_sum():
    """**더할 게 없으면 필드를 안 낸다.** `0원` 을 주면 "합계가 0" 으로 읽힌다."""
    from app.tools.query_events import query_events
    r = query_events(company="삼성전자", category="계약",
                     date_from="1999", date_to="1999")
    assert r["ok"] and r["total"] == 0
    assert "amount_sum" not in r, "0건인데 합계 필드가 나갔다"
