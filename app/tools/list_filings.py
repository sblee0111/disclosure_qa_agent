"""`list_filings` — 기업·문서유형·기수로 정기공시 문서를 찾는다.

목차 경로의 입구다 (설계 §0). `list_filings` 로 문서를 특정하고 `list_sections`
로 목차를 본 뒤 `read_section` 으로 읽는다. 골드셋 Q1(삼성전자 매출액)의 정답
청크에는 '삼성전자' 가 본문에 없어 검색으로는 못 찾는다.

**기간은 접수일이 아니라 회계연도다.** 2025 사업보고서는 2026-03 에 접수된다.
`rcept_dt` 로 거르면 2026년 1분기 정기공시가 통째로 날아간다 (data-notes.md).

스키마와 설계가 어긋난 자리 둘을 여기서 흡수한다.

    title            `documents` 에 title 컬럼이 없다 -> `report_nm` 이 그 자리다
    body_available   컬럼이 아니라 `chunks` 존재 여부 계산값이다

**문서가 "있다" 와 본문을 "읽을 수 있다" 는 다르다.** PDF 대체수집 2건과 viewer
HTML 1건은 `documents` 에 있는데 `chunks` 가 없다. KB금융 2025 사업보고서
최신본이 그중 하나고 골드셋 케이스다. 안 갈라 주면 모델이 '본문 미수록' 을
'존재하지 않는다' 로 답한다 (평가지표 ⑦).
"""

from __future__ import annotations

from typing import Any

from ._common import as_bool, compact, connect, corpus_range, fail
from .resolve_company import resolve_company

# **이 툴이 뒤지는 것은 정기공시 하나다** — SQL 이 `doc_group = 'periodic'` 을 박아 둔다.
# 전체 구간을 말하면 하한이 정형 3종의 것으로 넉 달 넓게 나가고, 모델은 2023년 1~4월
# 정기공시 질의를 "범위 안인데 0건" 으로 읽어 **"그런 보고서가 없다" 로 간다.**
_LF_LO, _LF_HI = corpus_range("periodic")

SPEC = {
    "type": "function",
    "function": {
        "name": "list_filings",
        "description": (
            "정기공시(사업보고서·반기보고서·분기보고서) 문서를 기업·유형·회계연도로 찾는다. "
            "여기서 얻은 doc_id 로 list_sections·read_section 을 이어 부른다. "
            "기간은 접수일이 아니라 회계연도(base_year)로 잡는다. "
            "기본은 기수 내 최신 접수본만 돌려준다. "
            "body_available 이 false 면 문서는 있으나 본문이 수록되지 않은 것이다 — "
            "**'그런 공시가 없다'가 아니다.**"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "company": {"type": "string", "description": "기업명. 생략하면 전체 기업"},
                "doc_subtype": {
                    "type": "string",
                    "description": "정기공시 종류. 생략하면 전체",
                    "enum": ["annual", "half", "quarter"],
                },
                "base_year": {
                    "type": "integer",
                    "description": "회계연도 4자리. 접수일이 아니다 — 2025 사업보고서는 2026년에 접수된다",
                },
                "include_superseded": {
                    "type": "boolean",
                    "description": "정정 전 옛 접수본까지 포함할지. 기본 false",
                },
            },
        },
    },
}

SUBTYPES = ("annual", "half", "quarter")

# **상한이 필요한 건 기업을 안 줬을 때다.** 기업+유형+기수를 다 주면 1~2건이고,
# 기업만 줘도 실측 상 최대 20건 안쪽이다 (기업당 정기공시 1,054/70 ≈ 15건,
# annual 4.1 · quarter 7.5 · half 3.3). 기업을 생략하면 1,054건이 대상이라
# 자르지 않으면 응답이 retrieved_context 배분(32,000자, §8-2)을 통째로 먹는다.
# 20행이면 실측 4.6KB 로 그 몫 안에 들어오고, 정상 질의는 잘리지 않는다.
# 잘린 경우 `total`·`truncated` 로 알리고 조건을 좁히게 한다.
MAX_ROWS = 20

_OUT = ("doc_id", "rcept_no", "rcept_dt", "corp_name", "doc_subtype",
        "base_year", "base_month", "is_latest")


def check_filters(doc_subtype: str | None, base_year: Any) -> tuple[dict | None, int | None]:
    """`doc_subtype`·`base_year` 를 본다. **`connect` 위에서 부른다** (#23 규약).

    통과하면 `(None, int|None)`, 틀리면 `(fail dict, None)`. `search_chunks` 가
    같은 두 인자를 받으므로 여기 한 곳에만 둔다 — 열거값이 두 SPEC 사이에서
    갈리면 조용히 틀린다.

    **`base_year` 의 범위는 안 본다.** 범위 밖이라 0건인 것과 조건이 겹쳐 0건인
    것은 조회 뒤에야 갈린다. 여기서 거절하면 `ok:false` 가 되고 모델은 그걸
    툴 장애로 읽는다 (#40). 0건 처리에서 사유와 `available_years` 로 답한다.
    """
    # **빈 문자열은 '필터 없음' 이 아니다** (CodeRabbit, PR #50). `doc_subtype=""` 를
    # 조용히 무시하면 유형을 좁히려던 질의가 전체 유형을 훑고, 모델은 좁혀진 결과로
    # 읽는다. 안 좁히려면 인자를 아예 안 넘기는 길이 이미 있다.
    if doc_subtype is not None and doc_subtype not in SUBTYPES:
        return fail(f"doc_subtype 은 {list(SUBTYPES)} 중 하나여야 합니다. "
                    "전체 유형을 보려면 아예 넘기지 마세요.", given=doc_subtype), None
    if base_year is None:
        return None, None
    s = str(base_year).strip()
    if not (s.isdigit() and len(s) == 4):
        return fail("base_year 는 'YYYY' 4자리 회계연도여야 합니다. 접수일이 아닙니다. "
                    "전체 연도를 보려면 아예 넘기지 마세요.", given=base_year), None
    return None, int(s)


def _record(row) -> dict[str, Any]:
    d = {k: row[k] for k in _OUT}
    # **`documents` 에 title 컬럼이 없다.** 정기공시의 사람이 읽는 제목은 report_nm 이다
    # (예: '사업보고서 (2025.12)').
    d["title"] = row["report_nm"]
    d["is_latest"] = bool(row["is_latest"])
    d["body_available"] = bool(row["body_available"])
    return compact(d)


def _empty_note(con, out: dict[str, Any], applied: dict[str, Any],
                corp_code: str | None, doc_subtype: str | None, base_year: int | None) -> None:
    """0건의 이유를 가른다 (#40 과 같은 축). **`ok` 는 true 로 둔다.**

        (A) 기수·유형이 수집 범위 밖이다   -> 다른 값으로 다시 부른다
        (B) 어휘엔 있는데 조건이 겹쳐 0건   -> 정말 없다고 답해도 된다

    (A) 를 (B) 로 읽으면 '2019년 사업보고서는 없습니다' 가 사실처럼 나간다.
    실제로는 정기공시 수집 시작일(`corpus_range("periodic")`) 이후만 담아서다.

    후보 목록은 `query_events` 와 달리 **0건이면 항상 붙인다.** 거기는 32종이라
    아무거나 고를 위험이 있었지만 여기는 유형 3종·연도 4~5개라 고를 여지가 좁고,
    모델이 한 번 더 부르는 것보다 싸다.
    """
    scope, sp = "", []
    if corp_code:
        scope, sp = " AND corp_code = ?", [corp_code]
    years = [r[0] for r in con.execute(
        "SELECT DISTINCT base_year FROM documents WHERE doc_group = 'periodic' "
        f"AND base_year IS NOT NULL{scope} ORDER BY 1", sp).fetchall()]
    subs = [r[0] for r in con.execute(
        "SELECT DISTINCT doc_subtype FROM documents WHERE doc_group = 'periodic' "
        f"AND doc_subtype IS NOT NULL{scope} ORDER BY 1", sp).fetchall()]
    who = applied.get("company") or "이 코퍼스"

    if base_year is not None and years and base_year not in years:
        out["note"] = (
            f"{who}의 정기공시는 {years[0]}~{years[-1]} 회계연도만 수집돼 있습니다. "
            f"{base_year} 회계연도는 수집 범위 밖이라 문서가 없는 것이지, "
            f"그 해에 공시가 존재하지 않는다는 뜻이 아닙니다.")
    elif doc_subtype and subs and doc_subtype not in subs:
        out["note"] = (
            f"{who}에는 '{doc_subtype}' 유형 정기공시가 수집돼 있지 않습니다. "
            f"공시가 없다는 뜻이 아니라 이 코퍼스에 그 유형이 없다는 뜻입니다.")
    else:
        out["note"] = (
            f"조건에 맞는 정기공시가 없습니다. 이 코퍼스의 정기공시 수집 범위는 "
            f"{_LF_LO}~{_LF_HI} 접수분이고, 아래 연도·유형만 담겨 있습니다.")
    if years:
        out["available_years"] = years
    if subs:
        out["available_subtypes"] = subs


def list_filings(
    company: str | None = None,
    doc_subtype: str | None = None,
    base_year: int | None = None,
    include_superseded: bool = False,
    *,
    db=None,
    con=None,
) -> dict[str, Any]:
    # **인자 검증은 connect 위다** (#23 규약). 조회만 아래에 있다.
    bad, base_year = check_filters(doc_subtype, base_year)
    if bad:
        return bad

    # `include_superseded` 는 거절하지 않고 `_common.as_bool` 로 읽는다 — 아래 조회부.
    # 한때 여기서 문자열을 거절했는데(내 check_flag) `query_events` 는 해석하는 쪽이라
    # **같은 인자가 툴마다 다르게 동작했다.** B 쪽으로 통일했다 (#52).

    # **빈 company 는 '전체 기업' 이 아니라 인자 오류다** (CodeRabbit, PR #50).
    # 모델이 기업을 지정하려다 빈 값을 보낸 것인데, 필터 없음으로 넘기면 1,054건
    # 전체에서 아무 기업의 문서나 골라 답의 근거가 된다 — "없다" 보다 나쁘다.
    # 문구는 `resolve_company` 가 만든 것을 그대로 쓴다. 같은 말이 두 벌이면 갈린다.
    # 빈 이름은 DB 를 볼 이유가 없으므로 `connect` 위다 (#23 규약).
    if company is not None and not str(company).strip():
        hit = resolve_company(company)
        return fail(hit["reason"], company_lookup=hit)

    own = con is None
    con = con or connect(db)
    try:
        where = ["doc_group = 'periodic'"]
        params: list[Any] = []
        applied: dict[str, Any] = {}
        corp_code = None

        # 빈 값은 위에서 이미 걸렀다. `is not None` 으로 두는 것은 그 판단을 여기서도
        # 드러내기 위해서다 — `if company:` 는 "빈 문자열 = 전체 기업" 으로 읽힌다.
        if company is not None:
            hit = resolve_company(company, con=con)
            if not hit.get("ok"):
                # **못 찾은 경우와 모호한 경우가 둘 다 여기로 온다.** 빈 결과를 주면
                # 에이전트가 '그런 공시가 없다' 로 잘못 답한다 (query_events 와 같은 규약).
                return fail("기업을 특정하지 못했습니다.", company_lookup=hit)
            corp_code = hit["corp_code"]
            where.append("corp_code = ?")
            params.append(corp_code)
            applied["company"] = hit["corp_name"]

        if doc_subtype:
            where.append("doc_subtype = ?")
            params.append(doc_subtype)
            applied["doc_subtype"] = doc_subtype
        if base_year is not None:
            where.append("base_year = ?")
            params.append(base_year)
            applied["base_year"] = base_year
        # 기본은 기수 내 최신 접수본만. is_latest 는 **정정 체인 기준**이다 —
        # 자기 체인(원본 + 그 정정들)의 최신 접수본만 1 이다 (06_corrections.py).
        include_superseded = as_bool(include_superseded)
        if not include_superseded:
            where.append("is_latest = 1")
        applied["include_superseded"] = include_superseded

        sql_where = " WHERE " + " AND ".join(where)
        total = con.execute(f"SELECT count(*) FROM documents{sql_where}", params).fetchone()[0]

        # **body_available 은 EXISTS 다.** 행마다 청크를 세면(count) 그 문서의 청크를
        # 전부 훑지만, EXISTS 는 `idx_chunk_doc` 에서 첫 행만 찾고 끝난다. 조인+GROUP BY
        # 는 LIMIT 전에 매칭 문서의 청크를 다 모아야 해서 더 나쁘다. 실측은 보고서에 있다.
        rows = con.execute(
            f"SELECT {', '.join(_OUT)}, report_nm, "
            "       EXISTS(SELECT 1 FROM chunks WHERE chunks.doc_id = documents.doc_id)"
            "       AS body_available "
            f"FROM documents{sql_where} "
            "ORDER BY base_year DESC, base_month DESC, rcept_dt DESC, rcept_no DESC "
            "LIMIT ?", [*params, MAX_ROWS]).fetchall()

        out: dict[str, Any] = {
            "ok": True,
            "total": total,
            "returned": len(rows),
            "truncated": total > len(rows),
            "filters": applied,
            "filings": [_record(r) for r in rows],
        }
        if total > len(rows):
            out["limitations"] = [
                f"조건에 맞는 문서가 {total}건인데 {len(rows)}건만 돌려줬습니다. "
                f"기업·유형·회계연도로 좁혀 다시 부르세요."]
        if total == 0:
            _empty_note(con, out, applied, corp_code, doc_subtype, base_year)
        return out
    finally:
        if own:
            con.close()
