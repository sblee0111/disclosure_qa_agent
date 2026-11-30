"""`resolve_company` — 사람이 부르는 이름을 corp_code 로 바꾼다.

**모든 툴의 입구다.** 여기서 틀리면 뒤가 전부 다른 회사 얘기가 된다.

세 단계로 좁힌다. 위에서 걸리면 아래는 보지 않는다.

    ① 정확일치   alias_key 로 조회          '현대차' -> 현대자동차
    ② 변형일치   자간·법인격을 떼고 재조회    '에 이 치 디 현 대' -> HD현대
    ③ 부분일치   포함 관계                  '하이닉스' -> SK하이닉스

**②까지는 답을 확정하고 ③은 후보를 돌려준다.** 부분일치는 여럿을 문다 —
'삼성' 은 5개 회사에 걸린다. 이때 하나를 고르면 조용히 틀린다. 후보를 주고
에이전트가 되묻게 한다 (Clarifier, docs/agent-policy.md).

**코퍼스는 70개 기업뿐이다.** 밖의 기업은 '없다' 가 아니라 '수집 범위 밖'
이라고 답해야 한다 — 상장은 돼 있는데 우리 데이터에 없는 것뿐이다.
"""

from __future__ import annotations

import difflib
from typing import Any

# _common 이 preprocessing/ 을 sys.path 에 넣는다. 아래 lib 임포트가 이것에 의존한다.
from ._common import compact, connect, fail
from lib.text import alias_key, despace_chars, nfc, strip_legal  # noqa: E402

SPEC = {
    "type": "function",
    "function": {
        "name": "resolve_company",
        "description": (
            "기업 통용명·영문명·약칭을 공식 법인명과 corp_code 로 바꾼다. "
            "다른 툴에 기업을 넘기기 전에 먼저 부른다. "
            "여러 기업이 걸리면 candidates 를 돌려주므로 사용자에게 되물어야 한다."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "기업명. '현대차', 'naver', 'SK하이닉스' 등"},
            },
            "required": ["name"],
        },
    },
}

_FIELDS = "corp_code, corp_name, listed_name, sector, industry, market, stock_code"


def _company(con, corp_code: str) -> dict[str, Any]:
    row = con.execute(f"SELECT {_FIELDS} FROM companies WHERE corp_code = ?", (corp_code,)).fetchone()
    d = dict(row)
    counts = dict(con.execute(
        "SELECT doc_group, count(*) FROM documents WHERE corp_code = ? GROUP BY 1", (corp_code,)
    ).fetchall())
    d["doc_counts"] = {k: counts.get(k, 0) for k in ("periodic", "major", "exchange", "holding")}
    d["aliases"] = [r[0] for r in con.execute(
        "SELECT DISTINCT alias FROM company_aliases WHERE corp_code = ? ORDER BY length(alias)",
        (corp_code,)).fetchall()]
    return compact(d)


def _brief(con, corp_code: str) -> dict[str, Any]:
    row = con.execute(
        "SELECT corp_code, corp_name, sector FROM companies WHERE corp_code = ?", (corp_code,)
    ).fetchone()
    return compact(dict(row))


def resolve_company(name: str, *, db=None, con=None) -> dict[str, Any]:
    # **인자 검사가 connect 보다 먼저다.** 빈 이름은 DB 를 볼 이유가 없다.
    # 순서가 반대면 `data/` 가 없는 환경에서 sqlite3 가 OperationalError 를
    # 던지고, 그게 "빈 이름입니다" 대신 올라간다. 실패 이유가 바뀐다.
    raw = nfc((name or "").strip())
    if not raw:
        return fail("기업명이 비어 있습니다.")

    own = con is None
    con = con or connect(db)
    try:

        # ---------------------------------------------------------- ⓪ corp_code
        # **SPEC 이 "기업명 또는 corp_code" 라고 약속했는데 안 지키고 있었다.**
        # `resolve_company` 가 방금 발급한 코드를 되돌려주면 별칭 표에서 못 찾고
        # **"이 코퍼스에 없습니다" 로 실패한다.** 모델은 그 문장을 그대로 옮겨
        #
        #     "현대오토에버는 코퍼스에 포함되지 않은 70개 기업 중 하나입니다"
        #
        # 라고 답한다 — **존재하는 기업을 없다고 하는 거짓말**이고 지표 ④·⑦ 을
        # 동시에 깎는다. 실측(2026-08-27, 60문항 세트)에서 largest_deal 오답
        # 2건이 전부 이 경로였다.
        #
        #     [1] resolve_company({"name": "HMM"}) -> ok=True
        #     [2] query_events({"company": "00164645", ...}) -> ★ok=False★
        #
        # **모델 행동이 잘못된 게 아니다.** 코드를 받아 다음 툴에 넘기는 것은
        # 우리가 SPEC 에 적어둔 사용법이다. 계약을 코드가 안 지켰다.
        if raw.isdigit() and len(raw) == 8:
            hit = con.execute("SELECT corp_code FROM companies WHERE corp_code = ?",
                              (raw,)).fetchone()
            if hit:
                out = _company(con, hit[0])
                out.update(ok=True, matched_by="corp_code", query=raw)
                return out
            # 8자리 숫자인데 없으면 **그건 진짜로 코퍼스 밖이다.** 아래로 안 보낸다 —
            # 별칭 탐색이 엉뚱한 부분일치를 줄 수 있다.
            n = con.execute("SELECT count(*) FROM companies").fetchone()[0]
            return fail(f"corp_code '{raw}' 는 이 코퍼스에 없습니다. 기업명으로 다시 부르세요.",
                        query=raw, corpus_company_count=n)

        # ---------------------------------------------------------- ① · ②
        variants = [(raw, "exact")]
        for v, how in ((despace_chars(raw), "despaced"), (strip_legal(raw), "legal_stripped")):
            if v and v != raw:
                variants.append((v, how))

        for value, how in variants:
            hits = con.execute(
                "SELECT DISTINCT corp_code FROM company_aliases WHERE alias_key = ?",
                (alias_key(value),)).fetchall()
            if len(hits) == 1:
                out = _company(con, hits[0][0])
                out.update(ok=True, matched_by=how, query=raw)
                return out
            if len(hits) > 1:
                # 별칭 충돌은 적재 시 0건으로 검증하지만, 방어적으로 남긴다
                return fail("같은 표기를 쓰는 기업이 둘 이상입니다.", ambiguous=True, query=raw,
                            candidates=[_brief(con, h[0]) for h in hits])

        # ------------------------------------------------------------- ③
        # 방향을 나눈다.
        #   정방향  질의어가 별칭에 들어 있다     '하이닉스' -> SK하이닉스     확정 가능
        #   역방향  별칭이 질의어에 들어 있다     'kt전자상거래' -> KT         확정 금지
        #
        # 역방향은 코퍼스에 없는 회사를 짧은 별칭 하나로 끌어온다. 'KT'(2자)가
        # 'kt전자상거래' 안에 있다는 이유로 단일 확정되면 에이전트는 그대로
        # KT 얘기를 한다. matched_by 를 붙여도 모델은 ok:true 만 본다.
        # 그래서 역방향 단독 매칭은 **후보로만** 돌려준다.
        key = alias_key(raw)
        if len(key) >= 2:
            fwd = [r[0] for r in con.execute(
                "SELECT DISTINCT corp_code FROM company_aliases "
                "WHERE instr(alias_key, ?) > 0", (key,)).fetchall()]
            # 역방향은 별칭이 너무 짧으면 우연히 걸린다. 3자 이상만 본다.
            rev = [r[0] for r in con.execute(
                "SELECT DISTINCT corp_code FROM company_aliases "
                "WHERE length(alias_key) >= 3 AND instr(?, alias_key) > 0", (key,)).fetchall()]

            if len(fwd) == 1:
                out = _company(con, fwd[0])
                out.update(ok=True, matched_by="partial", query=raw)
                return out

            codes = list(dict.fromkeys(fwd + rev))
            if codes:
                why = (f"'{raw}' 로는 기업이 하나로 좁혀지지 않습니다."
                       if len(codes) > 1 else
                       f"'{raw}' 는 '{_brief(con, codes[0])['corp_name']}' 을 포함하는 표기입니다. "
                       f"같은 기업을 가리키는지 확인이 필요합니다.")
                return fail(why, ambiguous=True, query=raw,
                            candidates=[_brief(con, x) for x in codes])

        # ------------------------------------------------------ 못 찾음
        names = [r[0] for r in con.execute("SELECT corp_name FROM companies").fetchall()]
        near = difflib.get_close_matches(raw, names, n=3, cutoff=0.5)
        return fail(
            f"'{raw}' 은 코퍼스에 없습니다. 이 코퍼스는 70개 기업만 담고 있어, "
            "상장사라도 수집 대상이 아니면 조회되지 않습니다.",
            query=raw, suggestions=near, corpus_company_count=len(names))
    finally:
        if own:
            con.close()
