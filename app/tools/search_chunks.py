"""`search_chunks` — 목차로 못 찾는 주제를 본문에서 찾는다.

이슈 #32 3단계. 설계 `docs/design-periodic-tools.md` §4.

**인덱스는 여기서 만들지 않는다.** `preprocessing/11_build_index.py` 가 pickle 로
만들어 두고 이 툴은 로드만 한다 — 기동마다 빌드하면(실측 40초) 재부팅 자동 기동
요건과 충돌한다.

**목차가 1차이고 이 툴이 폴백이다.** 기업·기수·항목이 특정되는 질의(재무 수치)는
`list_filings` → `list_sections` → `read_section` 이 맡는다. 골드셋 Q1 의 정답
청크에는 '삼성전자' 가 본문에 없어 검색으로는 못 찾는다.

**기업명은 질의어가 아니라 필터다.** `resolve_company` 로 corp_code 를 얻어
필터로 넘기고 질의어에서는 기업명을 뺀다.

**기본은 기수 내 최신 접수본만이다** (`documents.is_latest`). `query_events` ·
`list_filings` 와 같은 규약이라, 같은 기업 질의에서 세 툴이 같은 문서 집합을 본다.
"""

from __future__ import annotations

import pickle
import re
from typing import Any

from ._common import as_bool, compact, connect, fail
from .list_filings import check_filters

# `._common` 이 sys.path 에 `preprocessing/` 을 붙인 뒤라야 `lib` 이 보인다.
# **이 두 줄의 순서를 바꾸면 깨진다.** 같은 패키지의 `app/tools/__main__.py` 도
# `app.tools` 를 먼저 import 한 뒤 `lib.paths` 를 부르는 같은 순서에 기대고 있다.
from lib.paths import BM25_INDEX_PATH

SPEC = {
    "type": "function",
    "function": {
        "name": "search_chunks",
        "description": (
            "정기공시 본문을 주제어로 검색한다. 목차로 특정되지 않는 질의에 쓴다 "
            "('신재생에너지 언급', '소송 현황' 등). "
            "**기업명은 query 에 넣지 말고 corp_code 필터로 넘긴다** — "
            "resolve_company 로 corp_code 를 먼저 얻는다. "
            "매출액·영업이익처럼 기업과 기수가 특정되는 질의는 이 툴이 아니라 "
            "list_filings → read_section 경로가 맞다. "
            "기본은 기수 내 최신 접수본만 검색한다 — 정정 전 옛 접수본의 내용을 "
            "찾을 때만 include_superseded 를 켠다."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "찾을 주제어. 기업명은 넣지 않는다"},
                "corp_code": {
                    "type": "string",
                    "description": "기업 필터. 8자리 숫자. resolve_company 가 준 값",
                },
                "doc_subtype": {
                    "type": "string",
                    "description": "정기공시 종류 필터. 생략하면 전체",
                    "enum": ["annual", "half", "quarter"],
                },
                "base_year": {"type": "integer", "description": "회계연도 4자리 필터"},
                "top_k": {"type": "integer", "description": "최대 건수. 기본 5, 최대 25"},
                "include_superseded": {
                    "type": "boolean",
                    "description": "정정 전 옛 접수본까지 검색할지. 기본 false",
                },
            },
            "required": ["query"],
        },
    },
}

# BM25 후보 풀이 25(§8-3)다. 그보다 큰 top_k 는 후보보다 많은 결과를 요구하는
# 것이라 의미가 없고, 리랭커 뒤 최종은 5다. `query_events.limit` 과 같은 규약으로
# 거절이 아니라 잘라 맞춘다 — 건수는 모델이 고쳐 다시 부를 이유가 없는 값이다.
MAX_TOP_K = 25

# `preprocessing/11_build_index.py` 가 만든 pickle 과 짝이 맞아야 한다. **그쪽이 정본이고
# 여기 값은 복제다** — 숫자로 시작하는 모듈명이라 import 이 안 된다. 한쪽만 올리면
# 아래 로더가 거부하므로 짝이 어긋난 채로는 안 돈다.
INDEX_VERSION = 2

# 인덱스를 만든 토큰화 규칙의 이름. `version` 은 pickle 의 **구조**를 지키고 이 값은
# **어휘**를 지킨다 — 구조를 안 바꾸고 토크나이저만 바꾼 인덱스는 version 으로 못
# 가른다. 그런 인덱스는 적중률만 떨어뜨리며 조용히 돈다.
TOKENIZER = "Ap"

# 질의도 인덱스와 같은 규칙으로 깎는다. 근거(기호별 전수 실측, `~`·`_` 를 남기는
# 이유)는 정본인 `preprocessing/11_build_index.py` 의 `MD_STRIP` 주석에 있다.
MD_STRIP = "*#>`"

# 한 건에 보여줄 본문 길이. **`retrieved_context` 예산에서 역산한 값이다** —
# 전체 32,000자(agent.CONTEXT_BUDGET)를 툴들이 나눠 쓴다. top_k 상한 25건에
# 메타(chunk_id·doc_id·assoc·path·score, 실측 120자 안팎)까지 붙으면
#
#     25 × (300 + 120) ≈ 10,500자   예산의 33%
#     기본 top_k 5 면      ≈ 2,100자   예산의 7%
#
# 500자로 잡으면 최악이 15,500자라 이 툴 하나가 예산의 절반을 먹고, 200자면
# 표가 섞인 청크에서 무슨 내용인지 판단이 안 선다. 전문은 `read_section` 이 준다 —
# preview 는 **그걸 부를지 고르는 데만** 쓰는 값이다.
PREVIEW_CHARS = 300

# 리랭커에 넘길 후보 하나의 길이 (설계 §4 "전문이 아니라 앞 1,000자"). **`preview`
# 300자와 다른 값이고, 예산이 다르기 때문이다.**
#
#     preview 300자   `retrieved_context` 32,000자 예산.   모델이 읽는다
#     후보  1,000자   리랭커 입력 토큰 = 돈.               모델은 안 읽는다
#
# 한 값으로 합칠 수 없다. 300 으로 보내면 표 청크는 헤더와 첫 행만 가고, 1,000 을
# 컨텍스트에 실으면 25건에 25,000자라 예산의 78%를 이 툴이 먹는다.
#
# **공백을 접은 뒤에 자른다** (`_clip`). 실측으로 앞 1,000자의 **평균 23.3% ·
# 최대 35.2% 가 공백**이다 — 표 패딩과 줄바꿈이다. 접고 자르면 같은 1,000자에
# 원문 기준 약 1,300자가 들어간다. **비용은 그대로고 담기는 내용만 늘어난다.**
RERANK_CHARS = 1_000

# BM25 후보 풀 N (설계 §8-3). 최종 M 은 `top_k` 다.
RERANK_N = 25

_WS = re.compile(r"\s+")

# 인덱스 없음. **`ok: false` 다.** 0건과 같은 모양으로 주면 모델이 '언급이 없다' 로
# 읽는다 — 검색이 돌지 않은 것과 돌아서 0건인 것은 다른 사실이다. #48 이 배포에서
# 이 단계를 건너뛰면 경고만 찍으므로 실제로 물릴 수 있는 자리다.
_NO_INDEX = (
    "검색 인덱스가 없어 본문 검색을 하지 못했습니다. "
    "**해당 내용이 없다는 뜻이 아닙니다** — 검색 자체가 돌지 않았습니다. "
    "list_filings → list_sections → read_section 목차 경로는 그대로 쓸 수 있습니다.")

_INDEX: dict[str, Any] | None = None


def _load_index() -> tuple[dict[str, Any] | None, str]:
    """첫 호출에 로드하고 캐시한다. **실패는 캐시하지 않는다.**

    로드 시점 선택 (설계에 없어 여기서 정한다):

        모듈 임포트 시   `app.tools` 를 import 하는 모든 경로가 5.2초·3.36GB 를 문다.
                        테스트·`python -m app.tools`·CLI 는 검색을 한 번도 안 한다
        매 호출          질의마다 5.2초. 8스텝 루프에서 두 번만 불러도 예산이 샌다
        첫 호출 (채택)   검색을 실제로 쓰는 질의 하나만 5.2초를 낸다. 평가는
                        sequential 이라 그 뒤 질의는 전부 캐시(39ms)를 탄다

    실패를 캐시하면 인덱스를 나중에 만들어 둬도 재기동 전까지 계속 실패한다.
    파일 존재 확인은 stat 한 번이라 매번 해도 싸다.
    """
    global _INDEX
    if _INDEX is not None:
        return _INDEX, ""
    if not BM25_INDEX_PATH.is_file():
        return None, _NO_INDEX
    try:
        import numpy as np

        with BM25_INDEX_PATH.open("rb") as f:
            idx = pickle.load(f)
        if idx.get("version") != INDEX_VERSION:
            return None, (f"검색 인덱스 형식이 맞지 않습니다(version={idx.get('version')}, "
                          f"기대 {INDEX_VERSION}). preprocessing/11_build_index.py 를 다시 돌려야 합니다. "
                          "해당 내용이 없다는 뜻이 아닙니다.")
        # **구조가 같아도 어휘가 다를 수 있다.** version 이 못 잡는 자리라 따로 본다 —
        # 질의는 새 규칙으로 깎는데 인덱스가 옛 규칙이면 어휘가 어긋난 채로 돌고,
        # 그 사고는 적중률로만 나타나 아무도 원인을 모른다.
        if idx.get("tokenizer") != TOKENIZER:
            return None, (f"검색 인덱스의 토큰화 규칙이 맞지 않습니다(tokenizer={idx.get('tokenizer')!r}, "
                          f"기대 {TOKENIZER!r}). preprocessing/11_build_index.py 를 다시 돌려야 합니다. "
                          "해당 내용이 없다는 뜻이 아닙니다.")
        # 위치 -> 문서 번호. **필터가 전부 문서 단위라 여기서 한 번만 만든다.**
        # `chunk_id` 는 `{doc_id}#{assoc}#{sub}` 이고 `doc_id` 에는 `#` 이 없다
        # (전량 78,801개 확인). 그래서 첫 `#` 앞이 곧 doc_id 다 — 인덱스에 문서
        # 메타를 복사해 두지 않아도 되고, 그래서 06 이 is_latest 를 고쳐도 낡지 않는다.
        doc_index: dict[str, int] = {}
        doc_at = np.empty(len(idx["chunk_ids"]), dtype=np.int32)
        for i, cid in enumerate(idx["chunk_ids"]):
            d = cid.split("#", 1)[0]
            k = doc_index.get(d)
            if k is None:
                k = doc_index[d] = len(doc_index)
            doc_at[i] = k
        idx["doc_index"] = doc_index
        idx["doc_at"] = doc_at
    except Exception as e:
        return None, (f"검색 인덱스를 읽지 못했습니다: {type(e).__name__}: {e}. "
                      "해당 내용이 없다는 뜻이 아닙니다.")
    _INDEX = idx
    return idx, ""


def _clip(text: str, limit: int) -> str:
    """공백을 접고 자른다. 청크 본문은 표 패딩과 줄바꿈이 많아 그대로 자르면
    앞 1,000자의 23.3%(실측 평균)가 공백이 된다.

    **파이프는 남긴다** — 표라는 사실 자체가 모델이 `read_section` 을 부를지 고르는
    정보이고, 리랭커에게도 파이프를 벗긴 숫자 나열은 뜻이 없다. (BM25 인덱스는
    반대로 벗긴다 — 거기서는 검색 신호가 아니라 어휘만 키운다.)
    """
    return _WS.sub(" ", text or "").strip()[:limit]


def _preview(text: str) -> str:
    """모델이 읽는 요약. 잘렸다는 사실을 말줄임표로 표시한다."""
    s = _clip(text, PREVIEW_CHARS + 1)
    return s if len(s) <= PREVIEW_CHARS else s[:PREVIEW_CHARS] + "…"


def _reranker(client) -> tuple[Any, str]:
    """부를 수 있는 리랭커가 있으면 그 함수를, 없으면 `(None, 사유)`.

    **CLOVA 리랭커는 순수 리랭커가 아니다** (NCP 문서 `clovastudio-reranker`).
    후보를 재배열해 돌려주는 게 아니라 **관련 있는 것을 골라 그걸로 답변을 생성한다.**
    순위도 점수도 `top_n` 도 없다.

        POST /v1/api-tools/reranker
        요청  {"documents": [{"id", "doc"}, ...], "query", "maxTokens"}
        응답  result.result           생성된 답변. 인용이 <docN> 태그로 박힌다
              result.citedDocuments   실제로 인용한 문서 [{id, doc}] — 입력의 부분집합
              result.suggestedQueries 답을 못 찾았을 때의 재검색어. **cited 0건일 때만 왔다**
              result.usage            promptTokens / completionTokens

    **인용이 매우 적다** (2026-08-18 실측 N=25): 탄소중립 1건 · 소송 2건 ·
    사이버 침해 **0건**. 상위 5를 고르는 도구가 아니라 **답에 실제로 쓴 것만 대는**
    도구다. `X-NCP-CLOVASTUDIO-REQUEST-ID` 는 **없어도 200 이다**(실측).

    그래서 이 단계는 **정렬이 아니라 필터**다. "BM25 상위 25 중 실제로 질의에 답하는
    것" 이라 점수보다 강한 신호지만, **몇 건이 올지 우리가 못 정한다** — `top_k` 로
    자른다.

    **HTTP 호출은 여기 두지 않는다.** `app/clova.py` 가 `embed()` 처럼 `usage` 집계를
    거쳐 부르는 자리를 만들어야 한다 — 여기서 직접 부르면 리랭커 토큰이 `Usage` 밖으로
    새서 비용이 0원으로 찍힌다. 리랭커는 **출력이 5원/1K** 라 임베딩보다 새기 쉽다.

    기대하는 계약 (`app/clova.py` 에 제안):

        client.rerank(query: str, documents: list[str]) -> dict
            {"cited": list[int],      # documents 의 인덱스. **순서는 안 믿는다** (아래)
             "answer": str,           # result.result. 이 툴은 안 쓴다
             "suggested": list[str]}  # result.suggestedQueries

    이 함수는 그 메서드가 **생기기 전에도 툴이 돌게** 한다 (설계 §4 "없어도 도는 구조").
    """
    if client is None:
        return None, ("리랭커 클라이언트가 전달되지 않아 BM25 순위를 그대로 썼습니다. "
                      "검색은 정상적으로 돌았습니다.")
    fn = getattr(client, "rerank", None)
    if not callable(fn):
        return None, ("리랭커 호출부(ClovaClient.rerank)가 아직 없어 BM25 순위를 "
                      "그대로 썼습니다. 검색은 정상적으로 돌았습니다.")
    return fn, ""


# 재검색어는 모델 컨텍스트로 나가는 남의 코드 산출물이다. 개수와 길이를 묶는다.
_MAX_SUGGESTED = 5
_SUGGESTED_CHARS = 100


def _rerank(fn, query: str, texts: list[str]) -> tuple[list[int] | None, list[str], str]:
    """`(고른 인덱스, 재검색어, 사유)`.

    **`[]` 와 `None` 이 다르다. 이 구분이 이 함수의 존재 이유다.**

        []    리랭커가 정상으로 답했고 **"후보 중에 질의에 답하는 것이 없다"** 는 판정이다.
              설계 §5 의 구제율 측정(#33 #1)이 모으는 실패 집합이 바로 이 값이다 —
              BM25 상위 5로 덮으면 그 신호가 사라지고 판정 자체가 불가능해진다
        None  리랭커를 **못 탔다.** 호출자가 BM25 상위 M 으로 되돌린다
              (§4 "죽거나 한도에 걸리면 BM25 상위 5 직행")

    **`cited` 는 관련도 순이 아니다 — 보낸 순서다** (2026-08-18 실측, 4회 호출).
    같은 질의·같은 후보 25건을 BM25 순서와 그 역순으로 두 번 보내 갈랐다.

        BM25 순서로 전송   cited id = [0]          전송 위치 1
        역순으로 전송      cited id = [16, 13]     전송 위치 9, 12   <- 위치 오름차순

    생성 답변의 `<docN>` 태그도 **보낸 위치(1-based)** 를 가리킨다. 점수 필드는
    응답에 아예 없다. 그래서 호출자는 **BM25 순서를 유지한 채 걸러내기만** 한다 —
    이 API 에서 가져올 순서 정보가 없다.

    **더 중요한 것: 인용 집합 자체가 순서에 흔들린다.** 위 두 호출의 id 0 과 id 13 은
    **같은 기업·같은 assoc 의 다른 기수**(현대모비스 D-0-11-4-0)였다 — 내용이 같은데
    앞에 온 쪽이 인용됐다. 즉 **"인용 안 됨" 이 "관련 없음" 을 뜻하지 않는다.**
    **그래서 호출자는 인용된 것을 거르지 않고 앞으로 올리기만 한다** — 안 뽑힌
    후보를 버릴 근거가 없다.

    **응답을 검증한다.** 남이 곧 쓸 코드가 줄 값이고, 범위 밖 인덱스를 그대로 쓰면
    엉뚱한 청크가 근거로 나간다.
    """
    try:
        got = fn(query, texts)
    except Exception as e:
        return None, [], (f"리랭커 호출이 실패해({type(e).__name__}: {e}) "
                          f"BM25 순위를 그대로 썼습니다. 검색은 정상적으로 돌았습니다.")

    cited = got.get("cited") if isinstance(got, dict) else None
    if not isinstance(cited, list):
        return None, [], ("리랭커 응답에 cited 목록이 없어 BM25 순위를 "
                          "그대로 썼습니다. 검색은 정상적으로 돌았습니다.")

    seen: set[int] = set()
    picked: list[int] = []
    for i in cited:
        # `bool` 은 `int` 하위라 True 가 1번 후보로 통과한다 (#50 과 같은 함정).
        if isinstance(i, bool) or not isinstance(i, int):
            continue
        if 0 <= i < len(texts) and i not in seen:
            seen.add(i)
            picked.append(i)

    raw = got.get("suggested") if isinstance(got, dict) else None
    suggested = [x.strip()[:_SUGGESTED_CHARS] for x in (raw or [])
                 if isinstance(x, str) and x.strip()][:_MAX_SUGGESTED]
    return picked, suggested, ""


def _allowed_docs(con, corp_code, doc_subtype, base_year, include_superseded) -> list[str]:
    """필터를 통과하는 **문서** id. `chunks` 가 아니라 `documents` 를 본다.

    네 필터가 전부 문서 속성이다 — `corp_code`·`base_year` 는 `chunks` 에도 있지만
    문서 값을 그대로 복사한 것이고(인덱스 대상 78,801건 전수 불일치 0건),
    `doc_subtype`·`is_latest` 는 `documents` 에만 있다. 문서 쪽이 단일 소스다.
    """
    where = ["doc_group = 'periodic'"]
    params: list[Any] = []
    if not include_superseded:
        where.append("is_latest = 1")
    if corp_code:
        where.append("corp_code = ?")
        params.append(corp_code)
    if doc_subtype:
        where.append("doc_subtype = ?")
        params.append(doc_subtype)
    if base_year is not None:
        where.append("base_year = ?")
        params.append(base_year)
    return [r[0] for r in con.execute(
        f"SELECT doc_id FROM documents WHERE {' AND '.join(where)}", params)]


def search_chunks(
    query: str,
    corp_code: str | None = None,
    doc_subtype: str | None = None,
    base_year: int | None = None,
    top_k: int = 5,
    # `list_filings` 와 같은 자리(맨 뒤)에 둔다. 위치인자로 부르는 곳이 생겨도
    # 두 툴의 인자 순서가 어긋나지 않는다.
    include_superseded: bool = False,
    *,
    db=None,
    con=None,
    # **`SPEC` 에는 안 넣는다.** 모델이 만질 값이 아니다.
    #
    #   N 을 SPEC 에 열면   모델이 rerank_n=25 를 아무 질의에나 붙여 리랭커 비용이
    #                      질의당 5배가 된다. 후보 수는 검색 품질 손잡이지 질의 조건이
    #                      아니라, 모델이 고를 근거도 없다
    #   상수로 닫으면       N 을 쓸어보는 측정마다 소스를 고쳐야 한다. §8-3 이
    #                      "N=25·M=5 는 초기값이고 골드셋 확장 측정으로 조정한다"
    #                      고 적어둔 값이라 반드시 쓸어본다
    #
    # 그래서 **키워드 전용 인자로 열되 SPEC 에서 뺀다** — `db`·`con` 과 같은 자리다.
    # 측정 코드는 그냥 넘기고 모델은 존재를 모른다.
    #
    # **M 은 새로 만들지 않는다.** 이미 `top_k` 가 그 값이고(기본 5·상한 25),
    # 최종 건수를 두 인자가 각각 정하면 어느 쪽이 이기는지가 규약이 된다.
    rerank_n: int = RERANK_N,
    client=None,
) -> dict[str, Any]:
    # **인자 검증은 전부 connect 위다** (#23 규약).
    q = str(query or "").strip()
    if not q:
        return fail("query 가 비어 있습니다. 찾을 주제어를 주세요. "
                    "기업명은 query 가 아니라 corp_code 필터로 넘깁니다.")

    bad, base_year = check_filters(doc_subtype, base_year)
    if bad:
        return bad

    # **빈 문자열은 '필터 없음' 이 아니다** (CodeRabbit, PR #50). 모델이 기업을
    # 지정하려다 빈 값을 보낸 것이고, 필터 없음으로 넘기면 **다른 기업의 본문**이
    # 답의 근거가 된다. `list_filings.company` 와 같은 판단이다.
    if corp_code is not None:
        # **`given` 에는 모델이 준 값을 그대로 준다.** 정규화한 값을 덮어쓰면
        # `corp_code=nan` 이 `given="nan"` 으로, `" 00126380 "` 이 공백 없이
        # 돌아간다 — 모델은 자기가 뭘 보냈는지 못 본다. `doc_id`·`assoc`·`sub`·
        # `top_k` 는 원값을 주는데 여기만 달랐다. JSON 안전성은 `json_safe` 몫이다.
        code = str(corp_code).strip()
        if not (code.isdigit() and len(code) == 8):
            return fail("corp_code 는 8자리 숫자입니다. 기업명이 아니라 "
                        "resolve_company 가 돌려준 corp_code 를 넘기세요. "
                        "전체 기업을 대상으로 하려면 corp_code 를 아예 넘기지 마세요.",
                        given=corp_code)
        corp_code = code

    # **불리언만 거절한다.** `int(True)` 가 1 이라 조용히 통과하는데, top_k 에 true 를
    # 넣었다면 인자를 잘못 이해한 것이라 잘라 맞출 값이 아니다.
    # 소수는 반대로 **클램프를 유지한다** — `query_events.limit` 과 같은 규약이고(설계 §4),
    # 건수는 5.5 를 5 로 읽어도 답이 틀리지 않아 모델이 고쳐 다시 부를 이유가 없다.
    if isinstance(top_k, bool):
        return fail("top_k 는 참거짓이 아니라 최대 건수(정수)입니다. 기본 5, 최대 25 입니다.",
                    given=top_k)
    try:
        top_k = max(1, min(int(top_k), MAX_TOP_K))
    except (TypeError, ValueError, OverflowError):
        # OverflowError 는 float('inf'). 빠뜨리면 call() 까지 올라가 "실행 중 오류" 가 된다.
        return fail("top_k 는 정수여야 합니다.", given=top_k)

    idx, why = _load_index()
    if idx is None:
        # **인프라 실패다.** `company_lookup` 자리에 넣지 않는다 — 기업 문제로 위장된다.
        return fail(why, limitations=[why])

    # 인덱스와 같은 토크나이저여야 한다. 질의만 다르게 쪼개면 어휘가 어긋난다.
    # (`11_build_index.tokenize` 와 같은 규칙 — 표 문법을 벗기고 공백으로 나눈 뒤
    #  낱말 앞뒤의 마크다운 기호를 깎고 빈 토큰을 버린다. 질의에는 표 구분행이 없어
    #  파이프 치환만으로 문서 쪽과 같아진다.)
    tokens = [s for s in (w.strip(MD_STRIP) for w in q.replace("|", " ").split()) if s]
    if not tokens:
        return fail("query 에서 검색어를 뽑지 못했습니다. 주제어를 한 단어 이상 주세요.",
                    given=query)

    import numpy as np  # rank_bm25 가 이미 쓰는 것. **모듈 임포트 시로 올리지 않는다** —
                        # 없을 때 app.tools 전체가 죽는 것보다 이 툴만 죽는 게 낫다

    own = con is None
    con = con or connect(db)
    try:
        scores = idx["bm25"].get_scores(tokens)

        # **필터는 점수 계산 뒤 · 상위 N 선정 전에, 문서 단위로 건다.**
        #
        #   앞에 걸면   BM25 인덱스는 전량 하나뿐이라 질의마다 다시 만들어야 한다(40초)
        #   뒤에 걸면   상위 25가 전부 필터에 걸려 0건이 되는 경우가 생긴다. 실측 상
        #               'LG에너지솔루션 / 소송' 은 그 기업 안의 총 매칭이 12건이라
        #               전체 상위 25에는 한 건도 못 든다
        #
        # `get_scores` 는 어차피 전량 점수 배열을 만든다. 그 배열을 마스킹하고 나서
        # 상위를 고르면 **필터 안에서의 진짜 상위**가 나온다.
        #
        # 단위가 chunk 가 아니라 **문서**인 이유는 실측이다. is_latest 가 기본 필터라
        # 이 경로는 이제 매 질의마다 돈다.
        #
        #     chunk 단위  n_chars>=100 + is_latest=1 -> 63,456행  192.9ms
        #     문서 단위   periodic + is_latest=1     ->    897행    0.0ms
        #
        # 짧은 질의 자체가 39ms 라 chunk 단위면 검색이 6배 느려진다.
        #
        # **`as_bool` 로 읽는다** (#52). `bool("false") is True` 라 모델이 문자열로
        # 보내면 필터가 꺼지고, 걸러낸 정정 전 접수본 19.5%가 최신 사실처럼 돌아온다.
        # `query_events`·`list_filings` 와 **같은 함수**를 쓴다 — 툴마다 다르게
        # 처리하면 같은 인자가 툴마다 다르게 동작한다.
        include_superseded = as_bool(include_superseded)
        docs = _allowed_docs(con, corp_code, doc_subtype, base_year, include_superseded)
        ok_doc = np.zeros(len(idx["doc_index"]), dtype=bool)
        for d in docs:
            k = idx["doc_index"].get(d)
            if k is not None:
                ok_doc[k] = True
        scores = np.where(ok_doc[idx["doc_at"]], scores, 0.0)

        applied = compact({"corp_code": corp_code, "doc_subtype": doc_subtype,
                           "base_year": base_year})
        applied["include_superseded"] = include_superseded

        total = int((scores > 0).sum())

        # 리랭커 단계 (설계 §4·§8-3): BM25 상위 N -> 리랭커 -> 상위 M(=top_k).
        #
        # **탈 수 있을 때만 풀을 넓힌다.** 리랭커가 없으면 N 개를 뽑아 M 개만 쓰는
        # 셈이라 `chunks` 조회가 5배가 된다 — 지금은 항상 없는 상태(위 `_reranker`)라
        # 그 낭비가 기본 경로가 된다. 못 타면 여기가 종전과 완전히 같은 경로다.
        rr, why_no_rr = _reranker(client)
        try:
            rerank_n = max(1, min(int(rerank_n), MAX_TOP_K))
        except (TypeError, ValueError, OverflowError):
            rerank_n = RERANK_N
        k = min(max(top_k, rerank_n) if rr else top_k, total)
        if k:
            part = np.argpartition(-scores, k - 1)[:k]
            order = [int(i) for i in part[np.argsort(-scores[part])]]
        else:
            order = []

        ids = [idx["chunk_ids"][i] for i in order]
        rows = {}
        if ids:
            ph = ",".join("?" * len(ids))
            rows = {r["chunk_id"]: r for r in con.execute(
                f"SELECT c.chunk_id, c.doc_id, c.assoc, c.sub_index, c.path, c.text, "
                f"d.corp_name FROM chunks c JOIN documents d ON d.doc_id = c.doc_id "
                f"WHERE c.chunk_id IN ({ph})", ids)}

        # **여기서 후보를 확정한다.** `rows` 에 없는 chunk_id 를 먼저 떨어뜨려야
        # 리랭커에 넘기는 리스트와 돌려받는 인덱스가 어긋나지 않는다.
        cand = [(i, cid, rows[cid]) for i, cid in zip(order, ids) if cid in rows]

        rerank: dict[str, Any] = {"used": False, "reason": why_no_rr}
        if rr and cand:
            picked, suggested, why = _rerank(
                rr, q, [_clip(r["text"], RERANK_CHARS) for _, _, r in cand])
            if picked is None:
                rerank = {"used": False, "n": len(cand), "reason": why}
            else:
                # **승격이지 필터가 아니다.** cited 를 앞으로 올리고 나머지를 BM25
                # 순서로 뒤에 채워 `top_k` 를 유지한다. 처음엔 cited 만 남겼는데
                # **실측이 그 근거를 무너뜨렸다** (2026-08-18, 4회 호출).
                #
                #   ① "인용 안 됨" 이 "관련 없음" 이 아니다. 같은 기업·같은 assoc 의
                #      중복쌍(현대모비스 D-0-11-4-0)에서 **앞에 온 쪽만** 인용됐다 —
                #      순서를 뒤집으니 인용되는 쪽이 바뀌었다. 안 뽑힌 23건을 버릴
                #      근거가 없다
                #   ② 인용이 0~2건이다(탄소중립 1 · 소송 2 · 사이버 침해 0). 거르면
                #      '사이버 침해' 가 BM25 328건 위에서 **hits 0건**으로 나가고,
                #      모델이 "확인할 수 없습니다" 로 간다 (지표 ④·⑦)
                #
                # 순서 안에서 cited 를 앞세우는 것까지가 이 API 에서 얻을 수 있는
                # 전부다 — 점수도 순위도 안 준다(`_rerank`).
                keep = set(picked)
                # 승격 건수의 기준 — 리랭커가 없었으면 나갔을 BM25 상위 M.
                was = {cid for _, cid, _ in cand[:top_k]}
                n_pool = len(cand)
                cand = ([c for j, c in enumerate(cand) if j in keep]
                        + [c for j, c in enumerate(cand) if j not in keep])[:top_k]
                rerank = compact({
                    "used": True,
                    "n": n_pool,
                    "cited": len(picked),
                    # **BM25 상위 M 밖이었는데 최종에 든 건수.** 리랭커가 실제로
                    # 결과를 바꾼 양이라, 나중에 "이 돈을 낼 값을 했나" 를 이걸로 센다.
                    # 상위 M 안에서의 자리 이동은 안 센다 — 모델은 M 건을 다 본다.
                    "promoted": sum(1 for _, cid, _ in cand if cid not in was),
                    "suggested_queries": suggested})
        cand = cand[:top_k]

        hits = []
        for i, cid, r in cand:
            hits.append(compact({
                "chunk_id": cid,
                "doc_id": r["doc_id"],
                # **기업을 안 물어봤을 때 어느 기업 문서인지 알 수 없다.** `list_filings`
                # 가 corp_name 을 같이 주는 것과 같은 이유다 (설계 §1).
                "corp_name": r["corp_name"],
                "assoc": r["assoc"],
                "sub": r["sub_index"],
                "path": r["path"],
                "score": round(float(scores[i]), 2),
                "preview": _preview(r["text"]),
            }))

        out: dict[str, Any] = {"ok": True, "total": total, "returned": len(hits),
                               "filters": applied, "rerank": rerank, "hits": hits}
        if total and rerank.get("used") and not rerank.get("cited"):
            # **0건이 두 가지로 갈린다.** 검색이 0건인 것과, 검색은 걸렸는데 리랭커가
            # 그중에 답이 없다고 본 것. 뭉치면 모델이 "해당 내용이 없습니다" 로 답한다.
            out["note"] = (
                f"본문 검색은 {total:,}건이 걸렸고 상위 {rerank['n']}건을 리랭커에 넘겼는데, "
                f"리랭커가 그 안에서 질의에 답할 근거를 찾지 못했습니다. "
                f"**검색이 실패한 것도, 해당 내용이 없다는 뜻도 아닙니다.** "
                f"아래 결과는 리랭커가 고른 것이 아니라 검색 순위 그대로이므로, "
                f"내용을 확정하려면 read_section 으로 원문을 확인하세요. "
                + ("suggested_queries 의 표현으로 다시 찾아보는 것도 방법입니다."
                   if rerank.get("suggested_queries") else
                   "다른 표현으로 다시 찾아보거나, 기업·기수가 특정되면 "
                   "list_filings → list_sections → read_section 을 쓰세요."))
        elif total == 0:
            # **0건은 ok:true 다** (#40 규약). 다만 이 툴의 0건은 '본문에 그 표기가
            # 없다' 는 뜻이지 '그런 사실이 없다' 가 아니다 — 토크나이저가 공백
            # 분리라 조사가 붙은 표기는 다른 토큰이 된다.
            out["note"] = (
                "검색은 돌았고 걸린 청크가 없습니다. 이 검색은 공백으로 끊은 표기가 "
                "본문에 그대로 있어야 걸립니다 — 다른 표기로 다시 찾아보거나, "
                "기업·기수가 특정되면 list_filings → list_sections → read_section 을 쓰세요.")
        return out
    finally:
        if own:
            con.close()
