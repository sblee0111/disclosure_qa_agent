"""`list_sections` — 문서 하나의 목차를 준다.

이슈 #32 2단계. 설계 `docs/design-periodic-tools.md` §2.

단위는 **청크가 아니라 assoc** 이다. 문서×assoc 은 1:1 이라(같은 assoc 재등장
0건, `emit()` 계측 48,331회 = 조합 수) assoc 이 곧 조회 주소가 된다. 청크
단위로 주면 문서당 최대 263행이 되고 `sub_index` 는 모델이 고를 근거가 없는
페이지 번호일 뿐이다.

**순서는 목차 순서다.** assoc 코드 사전순이 아니라 `rowid` 순으로 준다 —
`05_parse_periodic.chunk_document()` 가 문서 트리를 위에서 아래로 훑으며
`emit()` 한 순서 그대로 `executemany` 로 적재하기 때문에, doc_id 안의
`rowid` 오름차순이 곧 원문 목차 순서다.

**문서가 없는 것과 본문이 없는 것을 가른다.** `documents` 에는 있는데
`chunks` 가 없는 문서가 3건 있다 (PDF 2건 + viewer HTML 1건). 그걸 '없는
문서' 로 답하면 존재하는 공시를 부정하게 된다.
"""

from __future__ import annotations

import re
from typing import Any

from ._common import compact, connect, fail

SPEC = {
    "type": "function",
    "function": {
        "name": "list_sections",
        "description": (
            "정기공시 문서의 목차를 준다. 각 항목의 assoc 이 read_section 의 조회 주소다. "
            "doc_id 는 list_filings 로 먼저 얻는다. 순서는 원문 목차 순서다."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "doc_id": {
                    "type": "string",
                    "description": "문서 ID. '{그룹}_{접수번호14자리}' 형식. 예 periodic_20260310002820",
                },
            },
            "required": ["doc_id"],
        },
    },
}

# `agent._DOC_ID` 와 같은 형식이다 — 루프가 doc_id 에서 접수번호를 뽑아 인용을
# 만든다. **그룹까지 'periodic' 으로 좁히지는 않는다.** 정기공시가 아닌 doc_id 는
# 형식이 틀린 게 아니라 본문이 없는 것이라, 아래 조회에서 사유와 함께 갈린다.
DOC_ID_RE = re.compile(r"^[a-z]+_\d{14}$")

# 앵커 조상이 없는 잔여 콘텐츠 묶음 (`05_parse_periodic.ROOT_ASSOC`). 표지·대표이사
# 확인 같은 것이 들어 있고 heading 이 비어 있다. 이름 없는 행으로 내보내면 모델이
# 고를 근거가 없어 이름을 붙인다.
ROOT_ASSOC = "_root"
ROOT_TITLE = "(표지 등 목차 앵커가 없는 부분)"

# 본문이 왜 없는지. `documents.body_source` 가 그대로 사유가 된다.
_NO_BODY = {
    "pdf": "본문이 PDF 로 제출돼 텍스트를 수록하지 못했습니다",
    "html": "본문이 viewer HTML 로 제출돼 표준 XML 파싱 대상이 아니었습니다",
    "none": "본문 파일이 수집되지 않았습니다",
}

# 정기공시가 아닌 문서를 넣었을 때. **어느 도구로 가라고 말해 준다.**
# 두 번째 값은 실제로 그 내용을 돌려주는 도구 이름이라, 없으면 없다고 적는다 —
# `holdings` 테이블을 읽는 도구는 REGISTRY 에 아직 없다(전수 확인).
_OTHER_GROUP = {
    "exchange": ("거래소공시",
                 "계약 체결·해지, 신규시설투자 같은 내용은 query_events 로 조회하세요"),
    "major": ("주요사항보고서",
              "자기주식·유상증자·전환사채 같은 내용은 query_events 로 조회하세요"),
    "holding": ("대량보유상황보고서(지분공시)",
                "지분 보유 내역을 돌려주는 도구는 현재 없습니다"),
}


def check_doc_id(doc_id: Any) -> tuple[dict | None, str]:
    """**`connect` 위에서 부른다** (#23 규약). 통과하면 `(None, 정규화된 doc_id)`.

    `read_section` 도 같은 인자를 받으므로 여기 한 곳에만 둔다.
    """
    s = str(doc_id or "").strip()
    if not DOC_ID_RE.match(s):
        return fail("doc_id 는 '{그룹}_{접수번호14자리}' 형식입니다. 예: periodic_20260310002820. "
                    "list_filings 로 먼저 문서를 찾으세요.", given=doc_id), ""
    return None, s


def section_title(assoc: str, title: str | None) -> str:
    """`read_section` 도 같은 이름을 써야 목차와 본문의 제목이 어긋나지 않는다."""
    return title or (ROOT_TITLE if assoc == ROOT_ASSOC else "")


def load_doc(con, doc_id: str):
    """**정기공시 문서만** 돌려준다. 아니면 `None`. `read_section` 도 같은 판정을 쓴다.

    **여기서 그룹을 좁히는 이유** — 두 툴은 `chunks` 위에서 도는데 chunks 는 정기공시
    뿐이다(실측 92,701건 전부 periodic, 다른 그룹 0건). 안 좁히면 `exchange_*` 를 넣었을
    때 문서는 찾고 청크만 0건이라 `no_body()` 로 떨어져 **"본문이 수록되지 않았습니다"**
    라는 틀린 사유가 나간다. 그 문서의 본문은 XML 로 멀쩡히 있고 `02_parse_exchange`
    가 이미 `events` 로 파싱해 뒀다 — 모델이 그 말을 믿으면 `query_events` 로 갈 길을
    막는다.

    형식 검증(`check_doc_id`)은 그대로 그룹을 안 본다. 설계 §1 이 말한 것은 형식이고,
    **형식은 맞는데 대상이 아닌 것**은 조회 단계에서 갈라야 사유를 정확히 댈 수 있다.
    """
    return con.execute(
        "SELECT doc_id, corp_name, report_nm, body_source, doc_group FROM documents "
        "WHERE doc_id = ? AND doc_group = 'periodic'", (doc_id,)).fetchone()


def no_doc(con, doc_id: str) -> dict[str, Any]:
    """`load_doc` 이 `None` 을 준 이유를 **두 갈래로 가른다.**

        코퍼스에 아예 없다     -> list_filings 로 먼저 찾으라고 안내
        정기공시가 아니다      -> 어느 도구를 써야 하는지 안내

    한 문구로 뭉치면 존재하는 공시를 "없다" 로 답하게 된다(평가지표 ④·⑦).
    `limitations` 에는 **안 넣는다** — 이건 정보의 한계가 아니라 도구를 잘못 고른
    것이라, 모델이 `query_events` 로 옮겨 제대로 답해도 "※" 고지가 따라붙는다.
    `no_body()` 는 반대로 코퍼스에 그 내용이 실제로 없어서 `limitations` 에 넣는다.
    """
    row = con.execute(
        "SELECT doc_group, corp_name, report_nm FROM documents WHERE doc_id = ?",
        (doc_id,)).fetchone()
    if row is None:
        return fail(f"{doc_id} 는 코퍼스에 없는 문서입니다. "
                    f"list_filings 로 먼저 문서를 찾으세요.", doc_id=doc_id)

    label, guide = _OTHER_GROUP.get(
        row["doc_group"], (f"'{row['doc_group']}' 문서", "이 도구로는 읽을 수 없습니다"))
    return fail(
        f"{row['corp_name']} {row['report_nm']}({doc_id}) 는 정기공시가 아니라 {label}입니다. "
        f"이 도구는 사업보고서·반기보고서·분기보고서 본문만 다룹니다 — {guide}. "
        f"정정 이력은 get_history 로 볼 수 있습니다. "
        f"문서가 존재하지 않는다는 뜻이 아닙니다.",
        doc_id=doc_id, doc_group=row["doc_group"])


def no_body(doc, doc_id: str) -> dict[str, Any]:
    """`documents` 에는 있는데 `chunks` 가 없는 경우. **'없는 문서' 와 갈라야 한다.**

    설계 §2 대로 `ok:false` + 사유이고, 사유를 `limitations` 에도 넣는다 —
    루프가 `limitations` 만 모아 답변의 한계 고지를 만든다(`agent._limitations`).
    **`reason` 과 `limitations` 가 여기서 갈린다** (아래 주석).
    """
    why = _NO_BODY.get(doc["body_source"], "본문이 수록되지 않았습니다")
    msg = (f"{doc['corp_name']} {doc['report_nm']}({doc_id}) 는 코퍼스에 있으나 "
           f"{why}. 문서가 존재하지 않는다는 뜻이 아닙니다.")
    # **다음 행동을 `reason` 에만 붙인다.** `limitations` 는 `agent.answer()` 가
    # "※" 로 **사용자 답변에 그대로 싣는다** — 거기에 도구 이름이 섞이면 안 된다.
    #
    # 그리고 여기 다음 행동은 다른 거절들과 **방향이 반대다.** 없는 doc_id·타 그룹은
    # "다른 도구로 가라" 지만, 이건 갈 곳이 없다 — 이 문서의 본문은 `chunks` 에
    # 아예 없고 `search_chunks` 는 기본이 `is_latest = 1` 이라 같은 기수의 정정 전
    # 접수분도 안 잡는다(본문 없는 정기공시 3건 실측: KB금융·한화오션은 정정 전
    # 접수분에 본문이 있고 한화에어로스페이스는 그것도 없다). **그 접수분을 읽으라고
    # 안내하지 않는다** — 정정 전 수치를 최신인 양 답하게 된다.
    return fail(msg + " 다시 조회해도 같으니, 본문이 없다는 사실을 밝혀 답하세요.",
                doc_id=doc_id, body_source=doc["body_source"], limitations=[msg])


def _no_sections(res: dict[str, Any]) -> dict[str, Any]:
    """**실패에도 `total` 을 준다.** 성공만 주면 이 툴의 응답 스키마가 갈린다.

    `no_doc`·`no_body` 는 `read_section` 도 쓰는 공용 함수라 **거기에 넣으면 안 된다** —
    `total` 이 없는 툴의 응답에 섞인다. 그래서 이 툴의 반환 자리에서만 얹는다.

    `agent._force_next` 가 `last_ok` 와 `last_total` 을 둘 다 보는데, 이 값은 그
    조건의 결과를 **바꾸지 않는다** — `0` 도 `None` 도 거짓이라 `last_total` 이
    여전히 먼저 강제를 막는다. 실패에도 `total` 이 실린다는 것만 계약으로 굳힌다.
    """
    return {**res, "total": 0}


def list_sections(doc_id: str, *, db=None, con=None) -> dict[str, Any]:
    # **인자 검증은 connect 위다** (#23 규약). 조회만 아래에 있다.
    bad, doc_id = check_doc_id(doc_id)
    if bad:
        return _no_sections(bad)

    own = con is None
    con = con or connect(db)
    try:
        doc = load_doc(con, doc_id)
        if doc is None:
            return _no_sections(no_doc(con, doc_id))

        # `title` 은 bare column 이고 `min(rowid)` 가 이 쿼리의 유일한 min/max 라,
        # SQLite 는 그 최소 행의 값을 준다 (문서화된 동작). assoc 안에서 rowid 최소
        # = sub_index 0 이므로 설계 §2 의 'sub_index=0 청크의 title' 과 같다.
        rows = con.execute(
            "SELECT assoc, title, count(*) AS n_chunks, sum(n_chars) AS n_chars, "
            "       min(rowid) AS ord "
            "FROM chunks WHERE doc_id = ? GROUP BY assoc ORDER BY ord", (doc_id,)).fetchall()
        if not rows:
            return _no_sections(no_body(doc, doc_id))

        sections = [compact({"assoc": r["assoc"], "title": section_title(r["assoc"], r["title"]),
                             "n_chars": r["n_chars"], "n_chunks": r["n_chunks"]}) for r in rows]
        return {"ok": True, "doc_id": doc_id, "corp_name": doc["corp_name"],
                "title": doc["report_nm"], "total": len(sections), "sections": sections}
    finally:
        if own:
            con.close()
