"""`tests/retrieval_probes.yaml` 의 형식과 **DB 와의 일치**를 검증한다.

`test_goldset_schema.py` 와 같은 자리다 — 형식만 본다. 이름에 `_schema` 를 붙인 것은
**이 파일이 BM25 인덱스를 안 탄다는 약속**이다. 인덱스 pickle 은 555MB·상주 3.5GB 라
전체 스위트에 얹으면 시간과 메모리를 다 문다. 적중률 판정은 `analysis/` 쪽 몫이고
여기서는 `search_chunks` 를 부르지 않는다.

**두 파일은 서로 참조하지 않는다.** `goldset.yaml` 에는 `chunk_id` 가 하나도 없어
(`cite_rcept_no` + `cite_section` 까지다) 같은 id 를 다르게 적을 자리가 없다.
대신 **각 파일이 DB 와 갈리는지**를 본다 — 그게 여기서 하는 일이다.
"""

from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "preprocessing"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from lib.paths import DB_PATH  # noqa: E402
from lib.text import alias_key  # noqa: E402

PROBES = Path(__file__).parent / "retrieval_probes.yaml"
STATUSES = {"ready", "example"}

# 판정 분모 목표 (파일 머리 ⑦). `ready` 이고 `out_of_index` 가 아닌 케이스 수다.
# **지금은 0이라 안 건다** — 2단계-B 에서 케이스가 들어오면 그때 상한선을 켠다.
TARGET_DENOMINATOR = 40

# 케이스를 고를 때의 인덱스 문턱. **정본이 아니라 스냅샷이다** — 정본은
# `preprocessing/11_build_index.MIN_CHARS` 이고 `_min_chars()` 가 그걸 읽는다.
# 여기 적힌 값은 "우리가 이 값으로 케이스를 골랐다" 는 기록이라, 정본이 움직이면
# 아래 대조가 그 사실을 드러낸다. 문턱을 바꾸는 PR 이 이 줄도 같이 고치는 것이 의도다.
FLOOR_WHEN_PICKED = 100


def _min_chars() -> int:
    """`preprocessing/11_build_index.MIN_CHARS` 를 **소스에서 읽는다.**

    그 파일은 숫자로 시작해 평범한 import 가 안 되고, `importlib` 로 파일 경로 로드를
    하면 모듈 최상위의 `sys.path.insert`·`setup_stdout()`·`rank_bm25` import 가 같이
    돈다. 상수 하나 때문에 낼 값이 아니다. pickle 의 `min_chars` 를 읽는 길도 있지만
    **이 파일은 인덱스를 안 여는 게 약속**이라 못 쓴다.

    텍스트로 읽으면 부작용이 없고, 상수가 사라지거나 이름이 바뀌면 여기서 죽는다.
    """
    src = (ROOT / "preprocessing" / "11_build_index.py").read_text(encoding="utf-8")
    m = re.search(r"^MIN_CHARS\s*=\s*(\d+)", src, re.M)
    assert m, "11_build_index.py 에서 MIN_CHARS 를 못 찾았다 — 인덱스 문턱이 바뀌었나"
    return int(m.group(1))


def _flag(value, where: str) -> bool:
    """★불리언 필드는 네이티브 `true`/`false` 만 받는다.★

    `bool("false") is True` 라 따옴표가 붙으면 **조용히 반대로 읽힌다** —
    `include_superseded: "false"` 는 `is_latest` 검사를 통째로 건너뛰고,
    `out_of_index: "false"` 는 `ready` 케이스를 판정 분모에서 뺀다. 둘 다 실패가 아니라
    **검사가 사라지는** 형태라 아무도 모른다.

    **`app/tools/_common.as_bool` 을 쓰지 않는다.** 거기는 모델이 주는 값을 구제하는
    자리이고(`search_chunks.py:429` · `list_filings.py:214`) 여기는 사람이 쓰는 파일이다.
    `as_bool` 은 `_FALSY` 에 없는 문자열을 전부 참으로 읽어 **오타까지 삼킨다** —
    `ture` 가 True 가 되어 필터가 꺼진다. 네이티브만 받으면 `as_bool` 이 읽어도 같은
    값이라(네이티브는 `as_bool` 의 부분집합) 두 판정이 갈릴 자리가 없다.
    """
    assert value is None or isinstance(value, bool), (
        f"{where}={value!r} ({type(value).__name__}) — 네이티브 true/false 로 적는다. "
        f"따옴표를 씌우면 문자열이 되고 'false' 도 참으로 읽혀 검사가 사라진다")
    return bool(value)


@pytest.fixture(scope="module")
def cases():
    data = yaml.safe_load(PROBES.read_text(encoding="utf-8"))
    assert isinstance(data, list) and data, "retrieval_probes.yaml 이 비어 있습니다"
    return data


@pytest.fixture(scope="module")
def con():
    """실제 `data/agent.db`. 없으면 skip — 다른 코퍼스 테스트와 같은 규약."""
    if not Path(DB_PATH).is_file():
        pytest.skip("data/agent.db 가 없습니다. python preprocessing/10_build_db.py 먼저 실행")
    c = sqlite3.connect(f"file:{Path(DB_PATH).as_posix()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    yield c
    c.close()


@pytest.fixture(scope="module")
def aliases(con):
    """`resolve_company` 가 쓰는 것과 **같은 매처**다.

    거기(`resolve_company`)는 `length(alias_key) >= 3 AND instr(?, alias_key) > 0` 로
    사용자 입력 안에 기업 표기가 들어 있는지를 본다. 여기서 기업명 목록을 새로 만들면
    두 판정이 갈린다 — 툴이 기업으로 읽는 문자열이 곧 "질의에 들어가면 안 되는" 것이다.
    """
    return [(r["alias"], r["alias_key"]) for r in con.execute(
        "SELECT DISTINCT alias, alias_key FROM company_aliases "
        "WHERE length(alias_key) >= 3")]


# ------------------------------------------------------------------ 형식
def test_ids_unique(cases):
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), f"중복 id: {[i for i in ids if ids.count(i) > 1]}"


def test_required_fields_and_types(cases):
    for c in cases:
        for key in ("id", "status", "question", "search", "answer_chunks"):
            assert key in c, f"{c.get('id', '?')}: {key} 누락"
        assert c["status"] in STATUSES, f"{c['id']}: 알 수 없는 status={c['status']}"
        assert isinstance(c["question"], str) and c["question"].strip(), \
            f"{c['id']}: question 이 비어 있음"
        assert isinstance(c["search"], dict), f"{c['id']}: search 는 dict 여야 한다"
        q = c["search"].get("query")
        assert isinstance(q, str) and q.strip(), f"{c['id']}: search.query 가 비어 있음"
        code = c["search"].get("corp_code")
        if code is not None:
            assert isinstance(code, str) and code.isdigit() and len(code) == 8, \
                f"{c['id']}: corp_code={code!r} 는 8자리 숫자 문자열이어야 한다"


def test_answer_chunks_is_a_nonempty_set(cases):
    """**정답이 없는 케이스는 판정할 수 없다.** 빈 채로 들어오면 조용히 실패로 센다."""
    for c in cases:
        ac = c["answer_chunks"]
        assert isinstance(ac, list) and ac, f"{c['id']}: answer_chunks 가 비어 있다"
        ids = [x["chunk_id"] for x in ac]
        assert len(ids) == len(set(ids)), f"{c['id']}: answer_chunks 에 중복 chunk_id"
        for x in ac:
            for key in ("chunk_id", "assoc", "sub_index", "n_chars", "assoc_total_chars"):
                assert key in x, f"{c['id']}: answer_chunks 원소에 {key} 누락"


# ------------------------------------------------------------------ DB 대조
def test_chunk_ids_exist(cases, con):
    """**DB 가 단일 진실이다.** 없는 chunk_id 를 박아두면 판정이 통째로 헛돈다."""
    for c in cases:
        for x in c["answer_chunks"]:
            row = con.execute("SELECT 1 FROM chunks WHERE chunk_id = ?",
                              (x["chunk_id"],)).fetchone()
            assert row, f"{c['id']}: {x['chunk_id']} 가 chunks 에 없다"


def test_derived_fields_match_the_db(cases, con):
    """파생 필드는 **DB 에서 계산되는 값**이다. 손으로 적은 값이 낡으면 여기서 죽는다."""
    for c in cases:
        for x in c["answer_chunks"]:
            row = con.execute(
                "SELECT doc_id, assoc, sub_index, n_chars FROM chunks WHERE chunk_id = ?",
                (x["chunk_id"],)).fetchone()
            assert row["assoc"] == x["assoc"], f"{c['id']} {x['chunk_id']}: assoc 불일치"
            assert row["sub_index"] == x["sub_index"], \
                f"{c['id']} {x['chunk_id']}: sub_index 불일치"
            assert row["n_chars"] == x["n_chars"], \
                f"{c['id']} {x['chunk_id']}: n_chars 불일치"
            total = con.execute(
                "SELECT sum(n_chars) FROM chunks WHERE doc_id = ? AND assoc = ?",
                (row["doc_id"], row["assoc"])).fetchone()[0]
            assert total == x["assoc_total_chars"], \
                (f"{c['id']} {x['chunk_id']}: assoc_total_chars 가 {x['assoc_total_chars']} "
                 f"인데 DB 는 {total}")


def test_search_filters_match_the_answer_documents(cases, con):
    """**필터가 정답을 걸러내면 그 케이스는 원리적으로 실패한다.**

    `corp_code`·`base_year`·`doc_subtype` 는 `search_chunks._allowed_docs` 가 문서
    단위로 거는 값이라, 정답 청크의 문서가 그 필터를 통과해야 상위 5에 들 기회가 생긴다.
    질의를 쓰기 전에 여기서 잡아야 "검색이 못 찾았다" 와 "필터가 지웠다" 가 안 섞인다.
    """
    for c in cases:
        s = c["search"]
        for x in c["answer_chunks"]:
            d = con.execute(
                "SELECT d.corp_code, d.base_year, d.doc_subtype, d.is_latest "
                "FROM chunks c JOIN documents d ON d.doc_id = c.doc_id "
                "WHERE c.chunk_id = ?", (x["chunk_id"],)).fetchone()
            for key in ("corp_code", "base_year", "doc_subtype"):
                if s.get(key) is not None:
                    assert d[key] == s[key], \
                        (f"{c['id']}: search.{key}={s[key]!r} 인데 정답 문서는 "
                         f"{d[key]!r} 다 — 필터가 정답을 거른다")
            if not _flag(s.get("include_superseded"), f"{c['id']}: search.include_superseded"):
                assert d["is_latest"] == 1, \
                    (f"{c['id']}: 정답 문서가 정정 전 접수본인데 include_superseded 가 "
                     f"꺼져 있다 — 기본 필터가 정답을 거른다")


# ------------------------------------------------- ★검색 질의에 기업명이 없는가★
def test_search_query_has_no_company_name(cases, aliases):
    """**기업명은 질의어가 아니라 필터다** (설계 §0, `search_chunks` SPEC).

    판정은 `resolve_company` 와 **같은 매처**를 쓴다 — 거기가
    `length(alias_key) >= 3 AND instr(?, alias_key) > 0` 로 사용자 입력 안의 기업 표기를
    찾으므로, **툴이 기업으로 읽을 문자열이 곧 질의에 들어가면 안 되는 것**이다.
    목록을 새로 만들면 두 판정이 갈린다.

    `question` 은 검사하지 않는다 — 거기는 사람 질의라 기업명이 들어가는 게 맞고,
    그것을 필터로 옮기는 것이 에이전트의 일이다.
    """
    for c in cases:
        key = alias_key(c["search"]["query"])
        hit = [a for a, ak in aliases if ak in key]
        assert not hit, (f"{c['id']}: search.query 에 기업 표기가 있다 {hit} — "
                         f"corp_code 필터로 옮겨라. query={c['search']['query']!r}")


def test_question_and_query_are_not_the_same(cases):
    """둘이 같으면 기업명을 필터로 옮기는 단계를 안 거친 것이다."""
    for c in cases:
        assert c["question"].strip() != c["search"]["query"].strip(), \
            f"{c['id']}: question 과 search.query 가 같다"


# --------------------------------------------------------- 인덱스 밖 선언 대조
def test_out_of_index_declaration_matches_n_chars(cases):
    """**선언과 실제가 맞는가.** 이건 파생 boolean 이 아니라 저자의 의도 선언이다.

    판정 코드는 `n_chars >= MIN_CHARS` 로 계산한다 — 이 표시를 쓰지 않는다.
    여기서는 "인덱스 밖 케이스를 넣었다" 는 선언이 사실과 어긋나지 않는지만 본다.
    어긋나면 구제율 분모에서 엉뚱한 케이스가 빠지거나 남는다.

    `out_of_index` 는 **정답 전부**가 인덱스 밖일 때만 참이다. 하나라도 인덱스 안에
    있으면 BM25 가 그것을 찾을 수 있어 구제 불가가 아니다.
    """
    floor = _min_chars()
    for c in cases:
        sizes = [x["n_chars"] for x in c["answer_chunks"]]
        declared = _flag(c.get("out_of_index"), f"{c['id']}: out_of_index")
        actual = all(n < floor for n in sizes)
        assert declared == actual, (
            f"{c['id']}: out_of_index={declared} 인데 n_chars={sizes} "
            f"(MIN_CHARS={floor}). 전부 미만일 때만 참이다")


def test_index_floor_has_not_moved_since_cases_were_picked():
    """★위 대조가 못 잡는 자리를 여기서 잡는다.★ 값 계약이 아니라 **스냅샷 대조**다.

    `_min_chars()` 가 정본을 읽으므로 문턱값을 여기 복제할 이유는 없다. 그런데도
    `FLOOR_WHEN_PICKED` 를 두는 것은 **위 대조가 문턱 이동을 거의 못 잡기 때문**이다.
    현재 케이스 2건으로 `_min_chars()` 를 갈아끼워 실측한 결과 —

        50    잡는다 (87자 케이스의 선언이 뒤집힌다)
        120   못 잡는다
        150   못 잡는다
        500   못 잡는다
        9000  잡는다 (8,403자 케이스의 선언이 뒤집힌다)

    즉 **정답 크기의 두 극값 사이(87~8,403)에서는 문턱이 어디로 움직여도 조용하다.**
    실제로 위험한 방향이 그 구간이다 — 문턱이 100 에서 150 으로 오르면 100~149자
    청크가 인덱스에서 빠지고, 그런 청크가 정답인 `ready` 케이스는 사실상 인덱스
    밖인데도 구제율 분모에 남아 실패율이 틀리게 나온다.

    **빨개지면 할 일**: 케이스의 `n_chars` 를 새 문턱으로 재검토해 `out_of_index`
    선언을 고치고, 그 뒤에 `FLOOR_WHEN_PICKED` 를 새 값으로 갱신한다.
    """
    assert _min_chars() == FLOOR_WHEN_PICKED, (
        f"인덱스 문턱이 {FLOOR_WHEN_PICKED} 에서 {_min_chars()} 로 움직였다 — "
        f"인덱스 밖 케이스를 다시 고른 뒤 FLOOR_WHEN_PICKED 를 갱신해라")


# ------------------------------------------------------------------ 모집단
def test_denominator_is_reported(cases):
    """**판정 분모를 눈에 보이게 둔다.**

    `ready` 이고 `out_of_index` 가 아닌 케이스가 판정 분모다. 38~39로 줄면 실패율
    Wilson 95% 상한이 20%p 문턱을 넘어 종결 갈래(A) 경계가 무너진다
    (n=40 F=3 → 19.9%p / n=39 → 20.3%p / n=38 → 20.8%p).

    **지금은 상한선을 안 건다** — 케이스가 아직 없다(`status: example` 둘뿐).
    2단계-B 에서 채우면 `== TARGET_DENOMINATOR` 로 조인다.
    """
    # `.get` 으로 읽는다 — status 가 빠진 케이스는 위 필수 필드 테스트가 이유를 대고
    # 죽어야지, 여기서 KeyError 로 먼저 터지면 원인이 엉뚱한 이름으로 뜬다
    ready = [c for c in cases if c.get("status") == "ready"
             and not _flag(c.get("out_of_index"), f"{c['id']}: out_of_index")]
    print(f"\n판정 분모 {len(ready)} / 목표 {TARGET_DENOMINATOR}  "
          f"(전체 {len(cases)}건, example {sum(1 for c in cases if c.get('status') == 'example')}건)")
    assert len(ready) <= TARGET_DENOMINATOR, \
        f"판정 분모가 {len(ready)} 로 목표 {TARGET_DENOMINATOR} 를 넘었다"
