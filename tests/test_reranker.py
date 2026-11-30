"""`search_chunks` 의 리랭커 단계 (설계 §4·§8-3).

**CLOVA 리랭커는 순수 리랭커가 아니다** (NCP `clovastudio-reranker`). 후보를
재배열하는 게 아니라 관련 있는 것을 **골라서 답변을 생성한다** — 순위도 점수도
`top_n` 도 없다. 그래서 이 단계는 정렬이 아니라 **필터**이고, 이 파일이 지키는 것도
순위 품질이 아니라 세 가지다.

    폴백      무엇이 어떻게 죽어도 BM25 상위 M 이 그대로 나간다 (§4 "없어도 도는 구조")
    0건 구분  "리랭커가 못 골랐다" 와 "검색이 0건" 은 다른 사실이다. 뭉치면
              모델이 "해당 내용이 없습니다" 로 답한다
    승격      cited 를 앞으로 올리되 **거르지 않는다.** 나머지를 BM25 순서로 뒤에
              채워 `top_k` 를 유지한다 — 실측상 인용이 0~2건이고 "인용 안 됨" 이
              "관련 없음" 을 뜻하지 않는다 (같은 내용의 중복쌍에서 앞에 온 쪽만 인용됐다)

리랭커는 지금 한 번도 못 탄다 — `ClovaClient.rerank` 가 아직 없다(B 파일).
**대부분은 인덱스 없이 돈다.** 헬퍼 두 개가 분기를 전부 갖고 있어서다.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "preprocessing"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from app.tools import call  # noqa: E402
from app.tools.search_chunks import (  # noqa: E402
    _MAX_SUGGESTED, _SUGGESTED_CHARS, PREVIEW_CHARS, RERANK_CHARS, RERANK_N,
    _clip, _rerank, _reranker,
)
from lib.paths import BM25_INDEX_PATH, DB_PATH  # noqa: E402


class _Rerank:
    """`ClovaClient.rerank` 자리를 대신한다. `fn(documents)` 가 그대로 응답이 된다."""

    def __init__(self, fn):
        self._fn = fn
        self.seen: list = []

    def rerank(self, query, documents):
        self.seen.append((query, list(documents)))
        return self._fn(list(documents))


def _cited(*idx, suggested=None):
    return _Rerank(lambda d: {"cited": list(idx), "answer": "생성된 답변 <doc1>…</doc1>",
                              "suggested": suggested or []})


def _boom(exc):
    return _Rerank(lambda d: (_ for _ in ()).throw(exc))


# ------------------------------------------------------------------ 절단
def test_clip_folds_whitespace_before_cutting():
    """**공백을 접고 나서 자른다.** 앞 1,000자의 23.3%(실측 평균)가 표 패딩이라,
    그대로 자르면 같은 돈으로 4분의 1을 공백에 쓴다."""
    text = "가" + "\n \t " * 300 + "나" * 2000
    assert _clip(text, 10) == "가 " + "나" * 8


def test_preview_and_rerank_lengths_are_separate():
    """**한 값으로 합칠 수 없다.** preview 는 `retrieved_context` 예산이고
    후보 절단은 리랭커 입력 토큰(=돈) 예산이다."""
    from app.tools.search_chunks import _preview
    assert PREVIEW_CHARS == 300 and RERANK_CHARS == 1000
    long = "가" * 5000
    assert len(_clip(long, RERANK_CHARS)) == 1000
    assert len(_preview(long)) == PREVIEW_CHARS + 1 and _preview(long).endswith("…")


# ------------------------------------------------------- 리랭커를 못 부르는 경우
@pytest.mark.parametrize("client,mark", [
    (None, "전달되지 않아"),
    (object(), "ClovaClient.rerank"),
])
def test_reranker_absent_is_not_an_error(client, mark):
    """**부를 게 없는 것은 실패가 아니다.** 지금 배포가 항상 이 상태다."""
    fn, why = _reranker(client)
    assert fn is None and mark in why
    assert "검색은 정상적으로 돌았습니다" in why, \
        "모델이 '검색이 안 돌았다' 로 읽으면 '내용이 없다' 로 답한다"


def test_reranker_found_when_callable():
    fn, why = _reranker(_cited(0))
    assert callable(fn) and why == ""


# ---------------------------------------------------------------- 폴백 갈래
@pytest.mark.parametrize("client,mark", [
    # 설계 §4 가 요구하는 "죽거나 한도에 걸리면" 두 갈래
    (_boom(TimeoutError("timed out")), "TimeoutError"),
    (_boom(RuntimeError("CLOVA 호출 실패 — HTTP 429")), "429"),
    # 응답 모양. `_post` 는 HTTP 200 만 보므로 status.code 가 틀린 200 도 여기로 온다
    (_Rerank(lambda d: ["0", "1"]), "cited 목록이 없어"),
    (_Rerank(lambda d: {"result": "답변만 있고 citedDocuments 가 없다"}), "cited 목록이 없어"),
    (_Rerank(lambda d: {"cited": "0,1"}), "cited 목록이 없어"),
])
def test_rerank_failures_all_fall_back(client, mark):
    """**갈래마다 다른 값이 나가면 안 된다.** 전부 `None` 이어야 호출자가 BM25 로 되돌린다."""
    fn, _ = _reranker(client)
    picked, suggested, why = _rerank(fn, "탄소중립", ["가", "나", "다"])
    assert picked is None, f"{mark}: 폴백해야 하는데 인덱스를 줬다"
    assert mark in why and "검색은 정상적으로 돌았습니다" in why
    assert suggested == []


def test_empty_cited_is_a_verdict_not_a_failure():
    """**`[]` 와 `None` 을 가르는 것이 이 단계의 핵심이다.**

    `[]` 는 "후보 중에 질의에 답하는 것이 없다" 는 정상 판정이고, 설계 §5 의
    구제율 측정(#33 #1)이 모으는 실패 집합이 바로 이 값이다. 폴백으로 덮으면
    그 신호가 사라져 임베딩 판정 자체가 불가능해진다.
    """
    fn, _ = _reranker(_cited(suggested=["재생에너지 투자", "RE100"]))
    picked, suggested, why = _rerank(fn, "탄소중립", ["가", "나"])
    assert picked == [] and why == ""
    assert suggested == ["재생에너지 투자", "RE100"]


def test_rerank_dedupes_and_drops_out_of_range():
    """범위 밖·중복 인덱스를 그대로 쓰면 엉뚱한 청크가 근거로 나가거나 IndexError 다."""
    fn, _ = _reranker(_cited(2, 2, 99, -1, 0))
    picked, _, why = _rerank(fn, "q", ["가", "나", "다"])
    assert picked == [2, 0] and why == ""


def test_rerank_rejects_bool_indices():
    """`bool` 은 `int` 하위라 True 가 1번 후보로 조용히 통과한다 (#50 과 같은 함정)."""
    fn, _ = _reranker(_cited(True, False, 2))
    picked, _, _ = _rerank(fn, "q", ["가", "나", "다"])
    assert picked == [2]


def test_suggested_queries_are_bounded():
    """재검색어는 모델 컨텍스트로 나가는 남의 산출물이다. 개수와 길이를 묶는다."""
    fn, _ = _reranker(_cited(suggested=["가" * 500] + [f"q{i}" for i in range(20)] + ["", None, 3]))
    _, suggested, _ = _rerank(fn, "q", ["가"])
    assert len(suggested) == _MAX_SUGGESTED
    assert all(isinstance(x, str) and 0 < len(x) <= _SUGGESTED_CHARS for x in suggested)


def test_rerank_sends_query_and_docs_only():
    """`top_n` 은 이 API 에 없다. 넘기면 400 이다."""
    spy = _cited(0)
    fn, _ = _reranker(spy)
    _rerank(fn, "탄소중립", ["가" * 5000])
    q, docs = spy.seen[0]
    assert q == "탄소중립"
    assert len(docs[0]) == 5000, "절단은 호출자(_clip)가 한다 — 여기서 두 번 자르면 안 된다"


# ------------------------------------------------------------------- 배선
@pytest.fixture(scope="module")
def con():
    if not Path(DB_PATH).is_file():
        pytest.skip("data/agent.db 가 없습니다")
    if not BM25_INDEX_PATH.is_file():
        pytest.skip("BM25 인덱스가 없습니다. preprocessing/11_build_index.py 를 먼저 실행")
    c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    yield c
    c.close()


def test_fallback_returns_exactly_bm25_top_m(con):
    """**폴백이 BM25 상위 M 과 글자 그대로 같아야 한다.**

    순서가 조금이라도 달라지면 리랭커가 죽은 날의 답이 평소와 달라지는데,
    그건 재현이 안 된다.
    """
    base = call("search_chunks", query="탄소중립", con=con)
    assert base["ok"] and base["rerank"]["used"] is False
    want = [h["chunk_id"] for h in base["hits"]]

    for client in (None, object(), _boom(TimeoutError()), _Rerank(lambda d: {"cited": None})):
        r = call("search_chunks", query="탄소중립", client=client, con=con)
        assert r["rerank"]["used"] is False
        assert [h["chunk_id"] for h in r["hits"]] == want


def _pool(con, q="탄소중립"):
    return [h["chunk_id"] for h in
            call("search_chunks", query=q, top_k=RERANK_N, con=con)["hits"]]


def test_pool_widens_only_when_reranker_can_run(con):
    """**못 탈 때 후보 풀을 넓히지 않는다.** 25개를 뽑아 5개만 쓰면 `chunks` 조회가
    5배가 되는데, 지금은 못 타는 쪽이 기본 경로다."""
    got = _cited(*range(5))
    r = call("search_chunks", query="탄소중립", client=got, con=con)
    assert r["rerank"] == {"used": True, "n": RERANK_N, "cited": 5, "promoted": 0}
    assert len(got.seen[0][1]) == RERANK_N, "N=25 후보가 넘어가야 한다"
    assert all(len(d) <= RERANK_CHARS for d in got.seen[0][1]), "후보는 1,000자로 잘라 보낸다"

    assert "n" not in call("search_chunks", query="탄소중립", con=con)["rerank"]


def test_cited_is_promoted_not_filtered(con):
    """**승격이지 필터가 아니다.** 상위 5 밖의 cited 가 앞으로 오고, 나머지는
    BM25 순서로 뒤를 채워 `top_k` 가 유지돼야 한다.

    실측한 리랭커는 인용을 0~2건만 준다. 거르면 5건짜리 결과가 1~2건이 되고,
    그 근거인 "인용 안 됨 = 관련 없음" 은 실측으로 무너졌다 — 같은 내용의 중복쌍에서
    **앞에 온 쪽만** 인용됐다.
    """
    pool = _pool(con)
    r = call("search_chunks", query="탄소중립", top_k=5, client=_cited(13, 16), con=con)
    assert [h["chunk_id"] for h in r["hits"]] == [pool[13], pool[16],
                                                 pool[0], pool[1], pool[2]]
    assert r["returned"] == 5, "top_k 가 유지돼야 한다"
    assert r["rerank"]["cited"] == 2
    assert r["rerank"]["promoted"] == 2, "BM25 상위 5 밖 2건이 들어왔다"


def test_cited_inside_top_k_counts_as_no_promotion(con):
    """**승격 0건이 기본값이다.** 실측 3질의(자연 순서) 전부 인용이 이미 BM25 상위 5
    안이었다 — 이 숫자가 "리랭커가 값을 했나" 를 세는 근거다."""
    pool = _pool(con)
    r = call("search_chunks", query="탄소중립", top_k=5, client=_cited(0, 4), con=con)
    assert r["rerank"]["promoted"] == 0
    assert [h["chunk_id"] for h in r["hits"]] == [pool[0], pool[4],
                                                 pool[1], pool[2], pool[3]]
    assert {h["chunk_id"] for h in r["hits"]} == set(pool[:5]),         "상위 5 안의 자리 이동만 있었다면 구성은 BM25 상위 5 그대로다"


def test_cited_keeps_bm25_order_among_themselves(con):
    """cited 끼리도 BM25 순서다 — `cited` 순서는 보낸 순서일 뿐이라 정보가 없다."""
    pool = _pool(con)
    r = call("search_chunks", query="탄소중립", top_k=3, client=_cited(7, 0, 3), con=con)
    assert [h["chunk_id"] for h in r["hits"]] == [pool[0], pool[3], pool[7]]


def test_zero_cited_falls_through_to_bm25_but_says_so(con):
    """**폴백과 구분된다.** hits 는 BM25 상위 5 그대로지만 `used:true` 이고,
    리랭커가 후보 안에서 답을 못 찾았다는 사실이 남는다.

    거르던 시절엔 여기서 hits 가 0건이었다 — '사이버 침해' 가 BM25 328건 위에서
    빈 결과로 나가 모델이 "확인할 수 없습니다" 로 갈 자리였다 (지표 ④·⑦).
    """
    base = call("search_chunks", query="탄소중립", con=con)
    r = call("search_chunks", query="탄소중립",
             client=_cited(suggested=["RE100 가입"]), con=con)
    assert r["ok"] is True
    assert [h["chunk_id"] for h in r["hits"]] == [h["chunk_id"] for h in base["hits"]],         "0건이면 BM25 상위 5와 글자 그대로 같아야 한다"
    assert r["rerank"] == {"used": True, "n": RERANK_N, "cited": 0, "promoted": 0,
                           "suggested_queries": ["RE100 가입"]}
    assert r["rerank"]["used"] is True, "폴백(used:false)과 섞이면 안 된다"
    assert "해당 내용이 없다는 뜻도 아닙니다" in r["note"]
    assert "검색 순위 그대로" in r["note"], "hits 가 리랭커 산물이 아님을 밝혀야 한다"
    assert "하나도 고르지 않았습니다" not in r["note"], "채워 나가는데 옛 문구가 남았다"
    assert "suggested_queries" in r["note"]


def test_zero_hits_from_bm25_keeps_its_own_note(con):
    """검색 자체가 0건인 경로는 종전 문구 그대로여야 한다 — 두 사유가 섞이면 안 된다."""
    r = call("search_chunks", query="쥬라기공룡티라노사우루스", con=con)
    assert r["ok"] and r["total"] == 0
    assert "검색은 돌았고 걸린 청크가 없습니다" in r["note"]


def test_rerank_n_is_not_in_the_spec():
    """**N 은 모델이 만질 값이 아니다.** SPEC 에 열면 아무 질의에나 붙여 비용이 5배가 된다.
    그래도 인자로는 열어 둔다 — §8-3 이 "N=25·M=5 는 초기값" 이라 측정 때 쓸어봐야 한다."""
    import inspect

    from app.tools.search_chunks import SPEC, search_chunks
    props = SPEC["function"]["parameters"]["properties"]
    assert "rerank_n" not in props and "client" not in props
    sig = inspect.signature(search_chunks)
    assert sig.parameters["rerank_n"].default == RERANK_N
    assert sig.parameters["rerank_n"].kind is inspect.Parameter.KEYWORD_ONLY
