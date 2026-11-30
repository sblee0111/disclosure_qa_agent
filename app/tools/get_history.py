"""`get_history` — 접수번호 하나를 정정 체인 전체로 펼친다.

**툴 중 유일하게 `is_latest` 를 무시한다.** 다른 툴은 정정된 옛 접수본을 빼야
맞고, 이 툴은 그 옛 접수본이 답이다. "계약 금액이 언제 얼마에서 얼마로
바뀌었나" 는 최신본만 봐서는 답할 수 없다.

체인은 **줄이 아니라 나무다.** 같은 원본을 두 정정이 각각 고치는 경우가 있어
위로 한 줄 타고 올라가는 것만으로는 형제 정정을 놓친다. 루트까지 올라간 뒤
아래로 전부 훑는다. 실측 최장 깊이는 13단계다 (현대건설 20230626800002 계약,
2년 반 동안 13번 정정).

체인 연결 키는 접수번호가 아니라 **정정 대상 제출일**이다. 본문에 원 접수번호가
적힌 문서는 전수 1,004건 중 1건뿐이다 (docs/analysis-corrections.md).

못 하는 것은 못 한다고 말한다 — 대비표가 없거나 원본이 수집 범위 밖이면
`limitations` 에 담아 돌려준다. 평가지표 ⑦ 이 그걸 본다.
"""

from __future__ import annotations

from typing import Any

from ._common import CORPUS_BOUNDS, compact, connect, corpus_range, fail

SPEC = {
    "type": "function",
    "function": {
        "name": "get_history",
        "description": (
            "접수번호가 속한 정정 체인 전체를 시간순으로 돌려준다. "
            "원본과 모든 정정본, 각 정정의 정정전/정정후 항목이 들어 있다. "
            "'언제 무엇이 왜 바뀌었나', '이후 정정·해지됐나' 류 질의에 쓴다."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "rcept_no": {"type": "string", "description": "접수번호 14자리. 체인의 어느 문서든 된다"},
                "max_items": {
                    "type": "integer",
                    "description": "정정본 하나당 돌려줄 항목 수 상한. 기본 30",
                },
            },
            "required": ["rcept_no"],
        },
    },
}

MAX_ITEMS = 30

_DOC = ("rcept_no", "rcept_dt", "corp_code", "corp_name", "doc_group", "doc_subtype",
        "report_nm", "is_correction", "is_latest", "body_source", "base_year", "base_month")


def _node(con, rcept_no: str, max_items: int) -> dict[str, Any]:
    d = dict(con.execute(
        f"SELECT {', '.join(_DOC)} FROM documents WHERE rcept_no = ?", (rcept_no,)).fetchone())
    d["is_correction"] = bool(d["is_correction"])
    d["is_latest"] = bool(d["is_latest"])

    cr = con.execute(
        "SELECT corrects_rcept_no, corrects_rcept_dt, correction_date, correction_reason, "
        "       diff_available, diff_missing_reason, chain_depth "
        "FROM corrections WHERE rcept_no = ?", (rcept_no,)).fetchone()
    if cr:
        d.update({k: cr[k] for k in cr.keys() if k not in ("diff_available",)})
        d["diff_available"] = bool(cr["diff_available"])
        n = con.execute("SELECT count(*) FROM correction_items WHERE rcept_no = ?",
                        (rcept_no,)).fetchone()[0]
        d["n_items"] = n
        if n:
            rows = con.execute(
                "SELECT item, before, after, reason FROM correction_items "
                "WHERE rcept_no = ? ORDER BY seq LIMIT ?", (rcept_no, max_items)).fetchall()
            d["items"] = [compact(dict(r)) for r in rows]
            if n > max_items:
                d["items_truncated"] = True
    return compact(d)


def get_history(rcept_no: str, max_items: int = MAX_ITEMS, *, db=None, con=None) -> dict[str, Any]:
    # `resolve_company` 와 같은 이유로 **인자 검사가 connect 보다 먼저다.**
    # 빈 접수번호는 DB 를 볼 이유가 없고, 순서가 반대면 `data/` 없는 환경에서
    # "접수번호가 비어 있습니다" 대신 sqlite3 오류가 올라간다.
    rc = "".join(ch for ch in str(rcept_no or "") if ch.isdigit())
    if not rc:
        return fail("접수번호가 비어 있습니다.")

    own = con is None
    con = con or connect(db)
    try:
        if not con.execute("SELECT 1 FROM documents WHERE rcept_no = ?", (rc,)).fetchone():
            # **하한만 말하면 안 된다.** 접수번호로는 종류를 알 수 없고, 구간은
            # 종류마다 다르다. 하한 하나만 주면 상한 밖(2026-05 계약 같은)을
            # 모델이 "범위 안인데 없다" 로 읽는다 — 그 반대편이 정기공시 하한이다.
            return fail(f"접수번호 {rc} 는 코퍼스에 없습니다. 수집 구간은 종류마다 "
                        f"다릅니다: " + " · ".join(
                            f"{g} {lo}~{hi}" for g, (lo, hi) in CORPUS_BOUNDS.items()),
                        rcept_no=rc)
        max_items = max(1, min(int(max_items), 200))

        # ---------------------------------------------------------- 위로
        cur, guard = rc, 0
        while guard < 100:
            guard += 1
            row = con.execute("SELECT corrects_rcept_no FROM corrections WHERE rcept_no = ?",
                              (cur,)).fetchone()
            nxt = row["corrects_rcept_no"] if row else None
            if not nxt or not con.execute(
                    "SELECT 1 FROM documents WHERE rcept_no = ?", (nxt,)).fetchone():
                break
            cur = nxt
        root = cur

        # ------------------------------------------------------- 아래로
        seen, queue = {root}, [root]
        i = 0
        while i < len(queue):
            node = queue[i]
            i += 1
            for r in con.execute("SELECT rcept_no FROM corrections WHERE corrects_rcept_no = ?",
                                 (node,)).fetchall():
                if r[0] not in seen:
                    seen.add(r[0])
                    queue.append(r[0])

        timeline = sorted((_node(con, n, max_items) for n in seen),
                          key=lambda d: (d["rcept_dt"], d["rcept_no"]))

        root_row = con.execute(
            "SELECT chain_root_available FROM corrections WHERE rcept_no = ?", (rc,)).fetchone()
        root_available = bool(root_row["chain_root_available"]) if root_row else True

        # 한 부모를 두 정정이 각각 고쳤는가
        parents = [d.get("corrects_rcept_no") for d in timeline if d.get("corrects_rcept_no")]
        branched = len(parents) != len(set(parents))

        limits: list[str] = []
        no_diff = [d["rcept_no"] for d in timeline
                   if d.get("is_correction") and not d.get("diff_available", True)]
        for n in no_diff:
            why = next((d.get("diff_missing_reason") for d in timeline if d["rcept_no"] == n), None)
            if why == "source_format":
                limits.append(f"{n}: 본문이 PDF 로 제출돼 정정 내역을 표로 읽을 수 없음")
            else:
                limits.append(f"{n}: 정정 내역 대비표가 공시에 포함되지 않아 변경 사항을 특정할 수 없음")
        if not root_available:
            # **이 체인의 종류로 좁힌다.** 합집합 하한(20230102)을 쓰면 정기공시
            # 체인에서 **거짓말이 된다** — 원본이 2023-03 접수면 20230102 이후인데도
            # "수집 시작일 이전이라 없다" 고 말한다. 정기공시 하한은 20230512 다.
            lo = corpus_range(timeline[0]["doc_group"])[0]
            limits.append(
                f"체인 최상위 원본이 {timeline[0]['doc_group']} 수집 시작일"
                f"({lo[:4]}-{lo[4:6]}-{lo[6:]}) 이전이라 포함돼 있지 않음. "
                f"여기 보이는 것이 전체 이력이 아닐 수 있음")

        latest = [d for d in timeline if d["is_latest"]]
        return compact({
            "ok": True,
            "rcept_no": rc,
            "corp_name": timeline[0]["corp_name"],
            "corp_code": timeline[0]["corp_code"],
            "doc_group": timeline[0]["doc_group"],
            "chain": {
                "root_rcept_no": root,
                "root_available": root_available,
                "size": len(timeline),
                "n_corrections": sum(1 for d in timeline if d["is_correction"]),
                "branched": branched,
            },
            "latest_rcept_no": latest[-1]["rcept_no"] if latest else timeline[-1]["rcept_no"],
            "timeline": timeline,
            "limitations": limits,
        })
    finally:
        if own:
            con.close()
