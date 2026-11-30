"""`read_section` — 섹션 원문을 마크다운으로 준다.

이슈 #32 2단계. 설계 `docs/design-periodic-tools.md` §3.

**페이지네이션이 핵심이다.** assoc 통째로는 최대 **714,007자**(이 툴이 `total_chars`
로 돌려주는 기준. 청크를 `\\n\\n` 로 이어붙인 실길이는 714,151자)라 한 번에 못 준다.
`sub` 부터 청크를 순서대로 이어붙이다 `PAGE_LIMIT` 을 넘기 직전에 끊고
`has_more` 와 `next_sub` 를 준다. (doc, assoc) 의 75%가 청크 1개라 대부분
한 번에 끝난다.

**이어붙이는 구분자는 빈 줄 하나(`\\n\\n`)다.** 이 청크들은 원래 한 섹션이었고
`05_parse_periodic.emit()` 이 `"\\n\\n".join(parts)` 로 만든 것을 크기 때문에
쪼갠 것이다. 같은 구분자로 이으면 원문 그대로 복원된다. 눈에 보이는 구분선을
넣으면 원문에 없던 표시가 본문으로 인용된다.

**청크 하나가 상한을 넘으면**(잔존 **407건**, 최대 115,812자) 잘라서 준다. 잘린
꼬리는 이 설계로는 못 읽는다 — 근본 수정은 이슈 #27 후속이다. 그렇게 사라지는
양이 3,566,982자로 **본문의 0.67%** 다 (설계 §3-1 전수 실측).

**`has_more` 면 `subs` 로 하위 목차를 얹는다** (설계 §3·§3-1). 이 툴은 `sub` 로
바로 점프하는데 **모델이 어느 sub 에 무엇이 있는지 알 길이 없었다** — 그래서
본문의 48.7%가 `search_chunks` 가 `hits[].sub` 를 짚어줄 때만 닿았다.
"""

from __future__ import annotations

import re
from typing import Any

from ._common import compact, connect, fail
from .list_sections import check_doc_id, load_doc, no_body, no_doc, section_title

SPEC = {
    "type": "function",
    "function": {
        "name": "read_section",
        "description": (
            "정기공시 문서의 한 섹션 원문을 읽는다. 표는 단위 표기와 캡션이 붙은 마크다운이다. "
            "doc_id 는 list_filings, assoc 은 list_sections 로 먼저 얻는다. "
            "한 번에 다 못 주는 섹션이면 subs 에 그 섹션의 하위 목차가 붙는다 — "
            "next_sub 로 이어 읽거나, subs 에서 필요한 sub 를 골라 바로 그 자리를 읽는다. "
            "sub 가 범위 밖이라 거절될 때도 subs 를 같이 주니 거기서 다시 고른다."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "doc_id": {
                    "type": "string",
                    "description": "문서 ID. '{그룹}_{접수번호14자리}' 형식. 예 periodic_20260310002820",
                },
                "assoc": {
                    "type": "string",
                    "description": "섹션 ID. list_sections 가 준 값. 예 'D-0-3-1-0'(요약재무정보)",
                },
                "sub": {
                    "type": "integer",
                    "description": ("읽기 시작 위치. 기본 0. 직전 응답의 next_sub 또는 "
                                    "subs 목록의 sub 값을 넣는다 — 순서대로 읽지 않고 "
                                    "필요한 자리로 바로 갈 수 있다. "
                                    "subs 행의 heading_no 는 원문 소제목에 적힌 번호이지 "
                                    "sub 가 아니다 — 반드시 sub 값을 쓴다"),
                },
            },
            "required": ["doc_id", "assoc"],
        },
    },
}

# assoc 은 `AASSOCNOTE` 표준 서식 ID(58종)와 잔여 콘텐츠 묶음 `_root` 다.
# 실측 표기는 'D-0-3-1-0' · 'L-0-2-1-L1' 형태라 자리수를 못 박으면 뒤 자리가
# 문자인 것들이 걸린다. **모양을 좁히는 대신 문자 집합과 길이만 본다** —
# 공백·따옴표·경로 같은 잘못된 주소는 여기서 걸리고, 실재 여부는 조회가 판정한다.
ASSOC_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# 한 번에 돌려주는 본문 상한 (설계 §8-2 확정). #35 로 retrieved_context 가
# 툴당 4,000 에서 전체 32,000자 배분으로 바뀌어, read_section 두 번(24,000)에
# 다른 툴 몫이 남는다.
PAGE_LIMIT = 12_000

# 청크 하나가 상한을 넘을 때 어디서 자르는가. **줄 경계로 자른다** — 표가
# 마크다운이라 행 중간에서 끊으면 파이프 개수가 어긋나 표 전체가 깨져 읽힌다.
# 다만 줄 경계가 너무 앞이면(셀 하나가 수만 자인 갇힌 표) 멀쩡한 본문을 크게
# 버리므로, 상한의 이 비율 뒤에 줄바꿈이 있을 때만 줄 경계를 쓴다.
_CUT_FLOOR = 0.8
_ELLIPSIS = "\n\n…(이하 {:,}자 생략)"


def _sub_title(section: str, path: str | None) -> str:
    """`chunks.path` 에서 **섹션 제목 접두를 뗀다.**

    `path` 는 `'3. 연결재무제표 주석 > 29. 공정가치 측정 (연결)'` 꼴이고 앞부분이
    **모든 행에 똑같이 반복된다.** 그 앞부분은 응답의 `title` 에 이미 있으므로,
    76행짜리 목차에서는 같은 문자열을 76번 싣는 셈이다.

    실측 — **`path` 의 글자 수 분포**다. 모집단은 **청크 2개 이상인 assoc 8,691개에
    속한 청크 53,061개** 전수이고 `is_latest` 를 안 가린다.

        path 전체   평균 26자  중앙 25  95% 61  최대 150
        접두 제거   평균 12자  중앙 12  95% 44  최대 124   행당 평균 14자 절약
        접두가 섹션 제목과 일치       99.27%
        불일치 386건은 전부 `_root` — `path` 가 `'> I. 회사의 개요'` 꼴인 것 201건,
        아예 빈 것 185건이다

    접두 제거 행이 전에 `평균 21 · 중앙 16 · 95% 57` 로 적혀 있었는데 **같은 줄의
    "행당 평균 14자 절약" 과 안 맞았다** — `26 - 21 = 5` 다. `26 - 12 = 14` 라야
    맞고, 실측이 12다. 자기모순이 옛 값이 틀렸다는 증거였다.

    **41.2%는 떼고 나면 빈 문자열이다** (`path == title`, 원문에 소제목이 없다).
    `subs` 가 실제로 붙는 다페이지 assoc 만으로 좁혀 재면 38.9%다 (설계 §3).
    그 행은 `compact` 가 `title` 을 떨어뜨려 `{"sub": 6, "n_chars": 9605}` 만 남는다 —
    **섹션 제목을 도로 채우지 않는다.** 그러면 정보가 있는 것처럼 보이는데 실제로는
    모든 행이 같은 값이라 고를 근거가 안 된다.
    """
    t = (path or "").strip()
    if section and t.startswith(section):
        t = t[len(section):]
    return t.lstrip("> ").strip()


# 소제목 맨 앞의 번호. `'29. 공정가치 측정 (연결)'` 의 `29`, `'1) 개요'` 의 `1`.
_HEADING_NO = re.compile(r"^\s*(\d+)\s*[.)]\s*")


def _subs(section: str, rows) -> list[dict[str, Any]]:
    """그 assoc 의 하위 목차. **번호를 제목에서 떼어 별도 키로 낸다.**

    **모델이 제목 앞 번호를 `sub` 로 착각했다** (`#63` 검증, 10회 중 1회). `subs` 에
    `'29. 공정가치 측정 (연결)'` 이 `sub=14` 로 실려 있는데 `sub=29` 를 불렀다.
    한 문자열 안에 성격이 다른 두 숫자가 있으면 그렇게 된다.

    **왜 그 착각이 흔한가** — 다페이지 assoc 7,277개 · 행 50,233개 전수 실측:

        제목 앞에 번호가 있는 행   21,625 = 43.0%   (번호가 있는 assoc 27.7%)
        번호를 sub 로 넣었을 때
            번호 == sub  우연히 맞음               1,255 =  5.8%
            범위 안이라 **조용히 틀림**            10,311 = 47.7%
            범위 밖이라 ok:false                  10,059 = 46.5%

    절반이 `ok:true` 로 엉뚱한 페이지를 받는다. 그래서 걸리는 쪽(46.5%)은
    거절에 이 목록을 동봉해 회복시키고(아래 `read_section`), 조용한 쪽(47.7%)은
    애초에 두 숫자를 갈라 놓는 이 함수가 줄인다.

    **키 이름을 `no` 로 안 쓴다.** 두 글자라 싸지만 JSON 안의 `"no"` 는 영어 부정과
    겹쳐 읽힌다 — 모호함을 없애려는 변경이 새 모호함을 만든다. `heading_no` 는
    "원문 소제목에 적힌 번호" 라는 뜻을 이름이 진다. 이 키를 더해 늘어난 양은
    assoc 하나당 **중앙 0자 · 95% 279자 · 최대 848자**다(전수 실측.
    `no` 였다면 중앙 0자 · 95% 143자 · 최대 424자).

    **크기는 단위를 박아 적는다.** `subs` 배열 전체는 **최대 5,461자 = 7,440바이트**
    인데, 같은 값을 A 는 자로 B 는 바이트로 내서 어긋난 것처럼 보인 적이 있다
    (설계 §3). 자는 `agent.CONTEXT_BUDGET`(32,000자)과 같은 단위라 판단에 쓰고,
    바이트는 실제로 나가는 양이다. **최대 자리는 단위마다 다르다** — 자 최대는
    신한지주 73행이고 바이트 최대는 하나금융지주 47행이다(한글 제목이 길면 적은
    행이 이긴다).

    **번호는 크기를 안 가리고 뗀다.** `'910. 상각후원가측정금융자산'`(9·10 병합)
    처럼 파싱에서 붙어버린 값이 36건(0.17%) 있는데, 문턱을 두면 "언제 떼는지" 규칙이
    모델에게 예측 불가가 된다. `heading_no` 는 주소가 아니라 **원문에 적힌 그대로의
    라벨**이라 `'910'` 을 그대로 실어도 거짓이 아니다.

    떼고 나서 `title` 이 비는 행은 없다 (전수 0건).
    """
    out: list[dict[str, Any]] = []
    for r in rows:
        t = _sub_title(section, r["path"])
        row: dict[str, Any] = {"sub": r["sub_index"]}
        mt = _HEADING_NO.match(t)
        if mt:
            # **번호가 없으면 키를 아예 뺀다.** 빈 문자열을 넣으면 `compact` 가
            # 떨어뜨리기는 하지만, 빈 라벨을 안 채운 것과 같은 이유로 처음부터 안 만든다.
            row["heading_no"] = mt.group(1)
            t = t[mt.end():]
        row["title"] = t
        row["n_chars"] = r["n_chars"]
        out.append(compact(row))
    return out


def _cut(text: str, limit: int) -> tuple[str, int]:
    head = text[:limit]
    nl = head.rfind("\n")
    if nl >= int(limit * _CUT_FLOOR):
        head = head[:nl]
    return head, len(text) - len(head)


def read_section(doc_id: str, assoc: str, sub: int = 0, *, db=None, con=None) -> dict[str, Any]:
    # **인자 검증은 connect 위다** (#23 규약). 조회만 아래에 있다.
    bad, doc_id = check_doc_id(doc_id)
    if bad:
        return bad

    a = str(assoc or "").strip()
    if not ASSOC_RE.match(a):
        return fail("assoc 은 섹션 ID 입니다. 예: 'D-0-3-1-0'. "
                    "list_sections 로 먼저 목차를 확인하세요.", given=assoc)

    # **`int()` 에 바로 넘기면 셋이 조용히 통과한다** (CodeRabbit, PR #50).
    #
    #   1.5           -> 1 로 잘린다. 모델이 뜻한 것과 다른 청크를 읽고도 성공으로 답한다
    #   True          -> 1. 파이썬에서 bool 이 int 하위라 아래 int() 로는 못 거른다
    #   float("inf")  -> OverflowError. 아래 except 가 (TypeError, ValueError) 라 못 잡고
    #                    call() 까지 올라가 "read_section 실행 중 오류" 로 뭉개진다
    #
    # **`top_k` 와 달리 잘라 맞추지 않는다.** `top_k` 는 건수라 25 를 30 으로 줘도
    # 답이 안 틀리지만, `sub` 은 **위치**다 — 1.5 를 1 로 읽으면 다른 페이지를 읽고
    # 그것을 그 섹션이라고 답한다. 조용히 틀리는 쪽이라 고쳐 부르게 한다.
    if isinstance(sub, bool) or not isinstance(sub, (int, str)):
        return fail("sub 은 0 이상 정수여야 합니다 — 이어읽기 시작 위치입니다. "
                    "소수·참거짓은 받지 않습니다. 처음부터 읽으려면 0 을, 이어 읽으려면 "
                    "직전 응답의 next_sub 값을 그대로 넣으세요.", given=sub)
    try:
        n = int(sub)
    except (TypeError, ValueError):
        n = -1
    if n < 0:
        # `given` 에는 변환값이 아니라 모델이 준 값을 그대로 돌려준다.
        return fail("sub 은 0 이상 정수여야 합니다. 이어읽기 시작 위치입니다.", given=sub)
    sub = n

    own = con is None
    con = con or connect(db)
    try:
        doc = load_doc(con, doc_id)
        if doc is None:
            return no_doc(con, doc_id)

        rows = con.execute(
            "SELECT sub_index, title, path, n_chars, text FROM chunks "
            "WHERE doc_id = ? AND assoc = ? ORDER BY sub_index", (doc_id, a)).fetchall()
        if not rows:
            # **본문이 통째로 없는 문서와, 그 섹션만 없는 경우를 가른다.**
            if not con.execute("SELECT 1 FROM chunks WHERE doc_id = ? LIMIT 1",
                               (doc_id,)).fetchone():
                return no_body(doc, doc_id)
            # **거절이 다음 행동을 줘야 한다.** "list_sections 로 확인하세요" 만으로는
            # 모델이 멈춘다 — 골드셋 Q3 실측이 그 형태였다.
            #
            #   [2] read_section({"assoc": "D-0-1-0-0"}) ok=False   목차를 안 보고 지어냄
            #   [3] 도구 호출 없음 stop — "찾을 수 없습니다"
            #
            # `#40` 의 `available_subtypes` 와 같은 축으로 **고를 대상을 응답에 얹는다.**
            # 다만 거기 docstring 이 적어둔 조건이 여기서도 걸린다 — 후보가 많으면
            # "아무거나 고를 위험" 이 생긴다. assoc 은 문서당 17~57종(중앙값 46)이라
            # 많은 쪽이고, **코드만 주면 고를 근거가 없어 지어내기가 자리만 옮긴다.**
            # 그래서 제목을 같이 준다. 크기는 실측으로 정당화된다 (JSON UTF-8 바이트).
            #
            #     종전 거절(힌트 없음)              215   모델이 멈춘다 (Q3 1/6)
            #     종전 거절 + list_sections 한 번 더  6,288   215 + 6,073, 스텝도 하나 더
            #     assoc 코드만                최대 1,075   고를 근거가 없다
            #     assoc + 제목                최대 4,419   중앙값 3,504. 아래가 이것
            #
            # 즉 제대로 회복하는 경로보다 **작고**, 스텝을 하나 아낀다. `n_chars`·
            # `n_chunks` 는 뺀다 — 섹션을 고르는 데 안 쓰이고 `list_sections` 에 있다.
            avail = [compact({"assoc": r["assoc"],
                              "title": section_title(r["assoc"], r["title"])})
                     for r in con.execute(
                         "SELECT assoc, title, min(rowid) AS ord FROM chunks "
                         "WHERE doc_id = ? GROUP BY assoc ORDER BY ord", (doc_id,)).fetchall()]
            return fail(f"'{a}' 섹션이 {doc_id} 에 없습니다. assoc 은 지어내지 말고 "
                        f"아래 available_assocs 에 있는 값을 그대로 쓰세요. "
                        f"섹션별 분량은 list_sections 로 볼 수 있습니다.",
                        doc_id=doc_id, assoc=a, available_assocs=avail)

        total_chars = sum(r["n_chars"] or 0 for r in rows)
        max_sub = rows[-1]["sub_index"]
        page = [r for r in rows if r["sub_index"] >= sub]
        if not page:
            # **인자 오류와 같은 축이라 ok:false 다.** 빈 본문을 ok:true 로 주면
            # 모델이 '내용이 없다' 로 읽는다. 고쳐 다시 부를 수 있게 범위를 알린다.
            #
            # **범위만으로는 회복이 안 된다.** 위 `available_assocs` 와 같은 축으로
            # **고를 대상을 응답에 얹는다** — `0~16` 만 주면 모델은 자기가 방금 본
            # 목록을 기억해 다시 골라야 하고, 같은 인자로 재호출하면 `agent.py` 의
            # 중복 차단에 걸려 이 안내조차 못 받는다.
            #
            # 이 자리로 오는 실패의 46.5%가 `heading_no` 를 `sub` 로 넣은 것이다
            # (`_subs` 실측). 그래서 **번호가 sub 가 아니라는 말을 사유에 박는다** —
            # 범위만 알려주면 모델이 "29 가 크니 16 으로" 같은 엉뚱한 보정을 한다.
            #
            # **`limitations` 가 아니라 `reason` 이다** (`#65` 규약). `limitations`
            # 는 사용자 답변에 실리는 정보의 한계이고, 이건 모델이 고쳐 부르라는
            # 지시라 사용자에게 나갈 문장이 아니다.
            return fail(f"sub={sub} 은 범위 밖입니다. '{a}' 섹션의 sub 는 0~{max_sub} 입니다. "
                        f"제목 앞 번호(heading_no)는 sub 가 아닙니다 — 아래 subs 에서 "
                        f"필요한 항목의 sub 값을 그대로 쓰세요.",
                        doc_id=doc_id, assoc=a, sub=sub, max_sub=max_sub,
                        subs=_subs(section_title(a, rows[0]["title"]), rows))

        parts: list[str] = []
        used: list[Any] = []
        size = 0
        limits: list[str] = []
        for r in page:
            t = r["text"] or ""
            if not parts:
                # 첫 청크는 상한을 넘어도 넣는다 — 안 그러면 이 섹션을 영영 못 읽는다.
                if len(t) > PAGE_LIMIT:
                    t, dropped = _cut(t, PAGE_LIMIT)
                    t += _ELLIPSIS.format(dropped)
                    limits.append(
                        f"{doc_id} {a} 의 sub {r['sub_index']} 청크가 {r['n_chars']:,}자로 "
                        f"한 번에 줄 수 있는 {PAGE_LIMIT:,}자를 넘어 뒤 {dropped:,}자를 잘랐습니다. "
                        f"잘린 부분은 현재 도구로는 읽을 수 없습니다.")
            elif size + 2 + len(t) > PAGE_LIMIT:
                break
            parts.append(t)
            used.append(r)
            size = sum(len(p) for p in parts) + 2 * (len(parts) - 1)

        sub_to = used[-1]["sub_index"]
        has_more = sub_to < max_sub
        out: dict[str, Any] = {
            "ok": True,
            "doc_id": doc_id,
            "assoc": a,
            "title": section_title(a, rows[0]["title"]),
            "text": "\n\n".join(parts),
            "sub_from": used[0]["sub_index"],
            "sub_to": sub_to,
            "has_more": has_more,
            "next_sub": sub_to + 1 if has_more else None,
            "total_chars": total_chars,
        }
        # **하위 목차를 붙일지 — 이 페이지 밖에 청크가 남아 있으면 붙인다.**
        #
        #   sub_from=0 · has_more=False   1페이지로 끝나는 assoc  안 붙인다 (84.9%)
        #   sub_from=0 · has_more=True    첫 페이지               붙인다
        #   sub_from>0 · has_more=True    중간 페이지             붙인다
        #   sub_from>0 · has_more=False   마지막 페이지           붙인다
        #
        # **마지막 페이지가 나중에 넓힌 자리다.** `has_more` 만 보면 `search_chunks`
        # 힌트로 마지막 sub 에 바로 들어온 호출이 이웃을 못 본다. 게다가 같은 소절이
        # 여러 청크로 쪼개진 (doc, assoc) 이 **75.8%** 라(실측), `sub=16` 에서
        # 시작했는데 그 소절이 `sub=15` 부터면 **앞쪽을 영영 못 읽는다** — 뒤로는
        # `next_sub` 가 안내하지만 앞으로 가는 길은 이 목록뿐이다.
        if out["sub_from"] > 0 or has_more:
            # **하위 목차. 이 툴이 sub 로 바로 점프하는데 모델이 그 sub 를 모른다.**
            #
            # 실측(2026-08-19 전수): 본문 530,950,900자 중 **48.7%가 4페이지째 이후**에
            # 있다. `read_section` 은 `sub` 를 주면 그 자리를 한 번에 읽는데
            # (`sub_index >= sub` 필터), **어느 sub 에 무엇이 있는지를 알려주는 곳이
            # 없었다** — `list_sections` 는 `n_chunks` 만 주고 `MAX_STEPS` 가 8이라
            # 순차 이어읽기로는 4페이지쯤에서 예산이 끊긴다. 그래서 그 48.7%가
            # `search_chunks` 가 `hits[].sub` 를 짚어줄 때만 닿았다.
            #
            # **`list_sections` 가 아니라 여기에 붙인다.** 설계 §2 가 assoc 단위를
            # 택한 이유(청크 단위면 문서당 최대 263행)가 그대로 유효하고, 여기서는
            # **이미 고른 assoc 하나** 의 목차라 최대 76행이다.
            #
            # 1페이지로 끝나는 assoc(84.9%)에는 안 붙는다 — 그때는 이 페이지가 곧
            # 섹션 전체라 목차가 같은 말의 반복이다. 위 조건이 그것만 걸러낸다.
            #
            # 읽은 페이지를 행마다 표시하지는 않는다 — `sub_from`·`sub_to` 가 같은
            # 응답에 있어 범위 비교로 알 수 있고, 행마다 플래그를 달면 76행에
            # 같은 정보가 한 번 더 실린다.
            # **조립은 `_subs` 한 곳이다.** 범위 밖 거절도 같은 목록을 동봉하는데,
            # 두 곳에서 만들면 한쪽만 고쳐져 같은 섹션이 호출마다 다르게 보인다.
            out["subs"] = _subs(section_title(a, rows[0]["title"]), rows)
            # **한계 고지도 같은 조건이다.** 전에는 `has_more` 일 때만 붙었는데,
            # 마지막 페이지로 바로 들어온 호출이야말로 **앞쪽을 안 읽고도 다 봤다고
            # 답하기 쉬운 자리**다(지표 ②·⑦).
            #
            # **문구는 갈라야 한다.** 마지막 페이지에서는 `next_sub` 가 `None` 이라
            # "next_sub 로 이어 읽으세요" 가 **거짓 안내**가 된다. 남은 방향이
            # 뒤가 아니라 앞이므로, 안 읽은 범위를 그대로 짚어 준다.
            more = (f"next_sub={out['next_sub']} 로 이어 읽거나, subs 목록에서 "
                    f"필요한 sub 를 골라 그 자리를 바로 읽으세요."
                    if has_more else
                    f"앞쪽 sub 0~{out['sub_from'] - 1} 은 아직 읽지 않았습니다. "
                    f"subs 목록에서 필요한 sub 를 골라 그 자리를 바로 읽으세요.")
            limits.append(
                f"'{a}' 섹션 전체는 {total_chars:,}자입니다. 지금 준 것은 sub "
                f"{out['sub_from']}~{sub_to} 뿐이므로, 이 응답만으로 섹션 전체를 "
                f"봤다고 답하면 안 됩니다. " + more)
        if limits:
            out["limitations"] = limits
        return out
    finally:
        if own:
            con.close()
