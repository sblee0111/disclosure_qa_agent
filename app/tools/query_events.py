"""`query_events` — 정형 이벤트 조회 (거래소공시 + 주요사항보고서).

계약·투자·자기주식·자금조달처럼 **수치가 표에 들어 있는** 공시를 다룬다.
정기공시 본문은 여기 없다 — 그건 `search_chunks` / `read_section` 몫이다.

세 가지를 코드가 책임진다. LLM 에 넘기면 틀리는 것들이다.

    금액 비교   전부 원 단위로 환산해 저장했으므로 SQL 에서 바로 비교한다.
                원문 단위 표기는 394종이다. 모델에게 맡기면 백만원과 억원을 섞는다.
    기간 필터   '2025년' 을 20250101~20251231 로 채운다.
    최신본 선택 정정된 옛 접수본을 기본으로 뺀다 (`is_latest`).

**`is_latest` 를 끄는 건 이력 질의뿐이다.** "계약이 이후 해지됐는가" 처럼
과거 접수본이 답의 일부인 경우만 `include_superseded=True` 로 부른다.
그 판단이 필요하면 보통 `get_history` 가 더 맞다.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ._common import (as_bool, as_ymd, as_ymd_display, corpus_range,
                      compact, connect, fail, money)
from .resolve_company import resolve_company
from lib.text import nospace  # noqa: E402

# **이 툴이 뒤지는 것은 정형 3종뿐이다.** 전체 코퍼스 구간을 말하면 정기공시의
# 넓은 상한(2026-06-19)이 딸려 나가고, 모델은 2026년 4~6월 계약 질의를
# "범위 안인데 0건" 으로 읽어 **"그런 계약이 없다" 로 간다.**
_EV_LO, _EV_HI = corpus_range("exchange", "major", "holding")

SPEC = {
    "type": "function",
    "function": {
        "name": "query_events",
        "description": (
            "거래소공시·주요사항보고서의 이벤트를 조건으로 찾는다. "
            "계약 체결·해지, 신규시설투자, 자기주식 취득·처분, 유상증자·전환사채 등이 들어 있다. "
            "금액은 원 단위로 환산돼 있어 그대로 비교·정렬할 수 있다. "
            "기본으로 정정된 옛 접수본은 제외한다.\n"
            "**여기에 없는 것**: 사업보고서·반기보고서·분기보고서(정기공시)의 본문, "
            "매출액·영업이익 같은 재무제표 수치, 사업 내용 서술. "
            "그런 질의에는 이 도구를 쓰지 마라 — 결과가 0건이거나 엉뚱한 이벤트가 나온다. "
            "**대신 list_filings → list_sections → read_section 으로 읽거나, "
            "주제어로 찾을 때는 search_chunks 를 써라.** "
            "**이 도구의 결과로 정기공시에 대해 '없다'고 답하면 안 된다.**"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "company": {"type": "string", "description": "기업명 또는 corp_code. 생략하면 전체 기업"},
                "category": {
                    "type": "string",
                    "description": "이벤트 대분류",
                    "enum": ["계약", "투자", "자금조달", "자기주식", "지배구조", "자산거래", "기타"],
                },
                "subtype": {
                    "type": "string",
                    "description": (
                        "세부 유형 부분일치. 예 '단일판매', '해지'. 공백은 무시한다. "
                        "결과에 available_subtypes 가 오면 그 표기가 이 코퍼스 어휘에 없다는 뜻이다 — "
                        "**해당 공시가 없다는 뜻이 아니다.** 목록에서 골라 다시 부르라."
                    ),
                },
                # **★한 시점을 물으면 둘 다 채워야 한다★** (외부 채점 2026-08-28).
                #
                # 실측에서 이렇게 났다.
                #
                #   질문   "삼성전자가 2026년 8월에 공시한 단일판매·공급계약이 있는가"
                #   호출   {"date_to": "2026-08"}          ★상한만★
                #   결과   2025-07 건이 걸려서 "네, 있습니다" + 근거 접수번호
                #
                # **없다고 해야 할 자리에서 있다고 하고 다른 연도를 근거로 댔다.**
                # 두 벌 다 났고 지표 ④·⑦ 을 동시에 깎는다.
                #
                # 바로 아래 `amount_min` 이 같은 자리다 — 한 줄짜리 설명으로
                # 자릿수와 방향이 셋 틀렸고, **명시해서 고쳤다.** 여기도 같다.
                # **★기각된 문면을 되돌렸다★** (2026-08-30). 위 주석의 처방이다.
                #
                # `A-7` 에서 **"네 벌 다 그대로 · 기각"** 으로 판정났는데
                # **코드에 남아 있었다** (A 지적). 되돌리는 이유는 정리가 아니라
                # **실측**이다.
                #
                #   #124 시점 -> 지금, 도구 SPEC 총 글자
                #     여섯 도구            ★전부 그대로★
                #     ★query_events★      1,816 -> 2,184자  ★+368자★
                #
                # `#139` 를 되돌렸는데 도달 CORE 가 `69.2%` 로 안 돌아오고
                # `50.0%`·`53.8%` 에서 멈췄다. **`#139` 가 코드에 없는데 남은
                # `-17.6%p`** 의 유일한 SPEC 후보가 이 `+368자` 다.
                #
                # **★`#136` 의 이득은 안 잃는다★** — 채택 근거가 문면이 아니라
                # 아래 `date_to` 월 단위 해석 **코드**였다. 문면은 그때도 기각이었다.
                "date_from": {"type": "string",
                              "description": "시작일. '2025' / '2025-07' / '20250728'"},
                "date_to": {"type": "string",
                            "description": "종료일. 부분 표기는 구간 끝으로 채운다"},
                # **자릿수와 방향을 둘 다 적는다.** 한 줄('최소 금액(원)')이었을 때
                # 실측에서 셋이 틀렸다 —
                #
                #   '1조원 이상'      -> amount_min: 10000            자릿수 8자리 부족
                #   '1000조원 넘는'   -> amount_min: 1000000000000    1조로 읽었다
                #   '… 이상인 것'     -> amount_max 를 썼다           방향이 반대
                #
                # 셋 다 답변이 "조건을 만족합니다" 로 단정돼 나갔다(지표 ④).
                # 모델이 인자를 채우기 전에 읽는 자리가 여기뿐이다.
                "amount_min": {
                    "type": "integer",
                    "description": ("이 금액 **이상**만 남긴다. **원 단위 정수**다 — "
                                    "1억=100000000, 1조=1000000000000, "
                                    "10조=10000000000000. '조'·'억' 을 그대로 넣지 마라"),
                },
                "amount_max": {
                    "type": "integer",
                    "description": ("이 금액 **이하**만 남긴다. 단위는 amount_min 과 같다. "
                                    "'이상'·'초과' 질의에는 이 인자를 쓰지 마라"),
                },
                "counterparty": {"type": "string", "description": "계약 상대방 부분일치"},
                "order": {
                    "type": "string",
                    "description": "정렬. 기본 date_desc",
                    "enum": ["date_desc", "date_asc", "amount_desc", "amount_asc"],
                },
                "include_superseded": {
                    "type": "boolean",
                    "description": "정정된 옛 접수본까지 포함할지. 기본 false",
                },
                "limit": {"type": "integer", "description": "최대 건수. 기본 20, 최대 100"},
                "offset": {"type": "integer", "description": "건너뛸 건수"},
            },
        },
    },
}

CATEGORIES = ("계약", "투자", "자금조달", "자기주식", "지배구조", "자산거래", "기타")
ORDERS = {
    "date_desc": "eff_date DESC, rcept_no DESC",
    "date_asc": "eff_date ASC, rcept_no ASC",
    # 금액 정렬에서 NULL 을 섞으면 '가장 큰 계약' 질의가 빈 행을 문다
    "amount_desc": "amount IS NULL, amount DESC",
    "amount_asc": "amount IS NULL, amount ASC",
}

# **★날짜 필터는 접수일(공시일) 기준이다★** (외부 채점 2026-08-28).
#
# 예전엔 `COALESCE(REPLACE(event_date,'-',''), rcept_dt)` 였다 — **사건일
# 우선**이다. 그래서 이렇게 났다.
#
#   질문   "대우건설이 2025년에 ★공시한★ 계약 관련 공시는 몇 건인가"
#   도구   2025년에 ★체결한★ 것만 센다
#   답변   "총 13건입니다" + 근거 접수번호 5개      ★확신에 차서 틀린다★
#
#   대우건설 2025 계약   rcept_dt 기준 ★27건★ · event_date 기준 13건
#   빠진 14건은 ★2024년 체결 · 2025년 공시★ 다
#
# **모델은 잘못이 없다.** 도구가 준 `total` 을 정확히 옮겼다 — **도구가 다른
# 질문에 답하고 있었다.**
#
# `rcept_dt` 로 바꾸는 근거 넷.
#
#   ① 질문이 "공시한" 이라고 명시했는데 "체결한" 을 셌다
#   ② `rcept_dt` 는 전 행에 있고 `event_date` 는 NULL 이 있다
#   ③ 코퍼스의 1차 키가 `rcept_no`·`rcept_dt` 이고 근거 인용도 접수번호다
#
# **★넷째 근거를 뺐다 — 순환이었다★** (A 지적, 2026-08-29). 처음엔
# *"SPEC 이 이미 '접수일 기준' 이라고 적고 있었다"* 를 근거로 댔는데,
# **그 문장은 전날 내가 `#136` 에서 넣은 것**이다. 원래는 `"시작일. '2025' /
# '2025-07' / '20250728'"` 이었다. **내가 쓴 문장을 내가 근거로 댄 것이다.**
# ①②③ 만으로 충분하다.
#
# **체결일로 걸러야 하는 질의는 응답의 `event_date` 를 보면 된다** — `_OUT` 에
# 이미 나간다. 전용 인자를 새로 만들지 않는 이유는, 오늘 실측에서 **날짜 인자를
# 늘릴수록 모델이 한쪽만 채우는 것**을 봤기 때문이다.
EFF_DATE = "rcept_dt"

_OUT = ("rcept_no", "rcept_dt", "corp_code", "corp_name", "sector", "doc_group",
        "doc_subtype", "event_category", "event_date", "title", "counterparty",
        "region", "reason", "amount_label", "ratio", "ratio_base",
        "period_start", "period_end", "reserved_until", "reserved_reason",
        "is_correction", "is_latest")


def _record(row, *, with_fields: bool) -> dict[str, Any]:
    d = {k: row[k] for k in _OUT}
    d["amount"] = money(row["amount"])
    d["base_amount"] = money(row["base_amount"])
    d["is_correction"] = bool(row["is_correction"])
    d["is_latest"] = bool(row["is_latest"])
    if with_fields and row["fields_json"]:
        try:
            d["fields"] = json.loads(row["fields_json"])
        except json.JSONDecodeError:
            pass
    return compact(d)


def query_events(
    company: str | None = None,
    category: str | None = None,
    subtype: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    amount_min: int | None = None,
    amount_max: int | None = None,
    counterparty: str | None = None,
    order: str = "date_desc",
    include_superseded: bool = False,
    limit: int = 20,
    offset: int = 0,
    with_fields: bool = False,
    *,
    db=None,
    con=None,
) -> dict[str, Any]:
    # **DB 가 필요 없는 인자 검증은 connect 위에서 한다.**
    # `resolve_company`·`get_history` 와 같은 이유다. 아래로 두면 `data/` 가
    # 없는 환경에서 sqlite 오류가 진짜 이유를 덮는다 —
    #
    #     기대  "category 는 ['계약', ...] 중 하나여야 합니다"
    #     실제  "OperationalError: unable to open database file"
    #
    # `call()` 이 이제 예외를 잡아주니 루프가 죽지는 않는다. 다만 **모델이 받는
    # reason 이 틀린다.** 카테고리를 고쳐 다시 부르면 될 것을 DB 장애로 읽고
    # 포기한다. 기업 조회·행 조회는 DB 가 필요하므로 아래에 그대로 둔다.
    if category and category not in CATEGORIES:
        return fail(f"category 는 {list(CATEGORIES)} 중 하나여야 합니다.", given=category)
    if order not in ORDERS:
        return fail(f"order 는 {list(ORDERS)} 중 하나여야 합니다.", given=order)

    # **★한 달만 주면 그 달을 뜻한다★** (외부 채점 2026-08-28).
    #
    #   질문   "삼성전자가 2026년 8월에 공시한 계약이 있는가"
    #   호출   {"date_to": "2026-08"}          ★상한만★
    #   결과   코퍼스 시작부터 전부 걸려 2025-07 건이 나오고
    #          모델이 그걸 근거로 **"네, 있습니다"** 라고 단정했다
    #
    # **없다고 해야 할 자리라 지표 ④·⑦ 을 동시에 깎는다.** 네 벌 다 났다.
    #
    # **앞서 둘을 재고 둘 다 기각했다.**
    #
    #   파라미터 description 에 "짝으로 준다"     네 벌 다 그대로 (#83 계열인데 안 들었다)
    #   filters 에 "(제한 없음)" 을 적어 보여줌   ★더 나빠졌다★ — 모델이 date_to 를
    #                                             계약 기간으로 오독해 "2026년 8월까지의
    #                                             계약을 공시했다" 로 답했다
    #
    # **설득도 안 되고 보여주기도 안 되니 인자 해석을 바꾼다.**
    #
    # 같은 회차의 대조가 범위를 좁혀준다 — `"2025년에"`(연 단위)는
    # `date_from`·`date_to` 를 **둘 다** 채운다. **연-월일 때만 한쪽을 뺀다.**
    # 그래서 **`date_to` 가 월 단위이고 `date_from` 이 없을 때만** 같은 달로
    # 채운다. 연 단위(`'2025'`)는 "그 해까지" 로 읽는 질의가 실재하므로 안 건드린다.
    # **★거울상(`date_from` 만 주는 경우)은 일부러 안 건드린다★** (A 지적).
    #
    #   {"date_to": "2026-08"}     -> 그 달로 좁힌다   "2026년 8월★에★"
    #   {"date_from": "2026-08"}   -> ★그대로 둔다★    "2026년 8월 ★이후★에"
    #
    # 상한만 주는 것은 거의 "그 시점" 을 뜻하지만, **하한만 주는 것은 "그때부터
    # 지금까지" 를 뜻하는 정당한 질의**다. 대칭으로 만들면 그 질의가 깨진다.
    # **빠뜨린 것이 아니다.**
    if date_to and not date_from and re.fullmatch(r"\d{4}-\d{2}", str(date_to).strip()):
        date_from = date_to
    lo, hi = as_ymd(date_from), as_ymd(date_to, end=True)
    if date_from and not lo:
        return fail("date_from 을 해석하지 못했습니다. 'YYYY' / 'YYYY-MM' / 'YYYY-MM-DD' 로 주세요.",
                    given=date_from)
    if date_to and not hi:
        return fail("date_to 를 해석하지 못했습니다.", given=date_to)

    own = con is None
    con = con or connect(db)
    try:
        where, params = [], []
        applied: dict[str, Any] = {}

        if company:
            hit = resolve_company(company, con=con)
            if not hit.get("ok"):
                # 기업을 못 정하면 조회하지 않는다. 빈 결과를 주면
                # 에이전트가 '그런 공시가 없다' 로 잘못 답한다.
                return fail("기업을 특정하지 못했습니다.", company_lookup=hit)
            where.append("corp_code = ?")
            params.append(hit["corp_code"])
            applied["company"] = hit["corp_name"]

        if category:
            # 유효성은 connect 위에서 이미 봤다.
            where.append("event_category = ?")
            params.append(category)
            applied["category"] = category

        # **저장된 doc_subtype 은 공백이 하나도 없다** (전수 2,067건 확인).
        # 그래서 모델이 '유상증자 결정' 처럼 띄어 쓰면 `instr` 이 0건을 내고,
        # 그 0건이 아래에서 "그런 공시가 없습니다" 로 읽힌다. 실측:
        #
        #     '유상증자 결정'      그대로 0건  ->  공백 제거 56건
        #     '단일판매 공급계약'   그대로 0건  ->  공백 제거 1,126건
        #
        # 질의 쪽 공백만 지운다. 저장값에 공백이 없으므로 결과는 항상 같거나 늘고,
        # 줄어들지 않는다.
        sub_key = nospace(subtype or "")
        if sub_key:
            where.append("instr(doc_subtype, ?) > 0")
            params.append(sub_key)
            applied["subtype"] = subtype

        # lo·hi 해석과 유효성은 connect 위에서 이미 했다.
        # 응답의 filters 에는 표시용을 넣는다. 비교용 상한(20250231 같은 값)이
        # 그대로 나가면 모델이 '2025년 2월 31일까지' 로 인용한다.
        if lo:
            where.append(f"{EFF_DATE} >= ?")
            params.append(lo)
            applied["date_from"] = as_ymd_display(lo)
        if hi:
            where.append(f"{EFF_DATE} <= ?")
            params.append(hi)
            applied["date_to"] = as_ymd_display(hi)


        # **금액 절의 자리를 기억해 둔다.** 아래에서 "금액 조건만 뺐을 때" 를 세야
        # 하는데, 그냥 섞어 넣으면 되돌릴 방법이 없다. **뒤에 오는 절(`is_latest`
        # 등)까지 같이 떨어뜨리면 개수가 틀린다** — 처음에 그렇게 짰다가 11 대신
        # 15 가 나왔다.
        amount_where: list[int] = []
        amount_param: list[int] = []
        for val, op, key in ((amount_min, ">=", "amount_min"),
                             (amount_max, "<=", "amount_max")):
            if val is None:
                continue
            where.append(f"amount {op} ?")
            params.append(int(val))
            amount_where.append(len(where) - 1)
            amount_param.append(len(params) - 1)
            applied[key] = int(val)

        if counterparty:
            where.append("instr(COALESCE(counterparty, ''), ?) > 0")
            params.append(counterparty)
            applied["counterparty"] = counterparty

        include_superseded = as_bool(include_superseded)
        if not include_superseded:
            where.append("is_latest = 1")
        applied["include_superseded"] = include_superseded

        limit = max(1, min(int(limit), 100))
        offset = max(0, int(offset))
        sql_where = (" WHERE " + " AND ".join(where)) if where else ""

        total = con.execute(f"SELECT count(*) FROM events{sql_where}", params).fetchone()[0]
        rows = con.execute(
            f"SELECT *, {EFF_DATE} AS eff_date FROM events{sql_where} "
            f"ORDER BY {ORDERS[order]} LIMIT ? OFFSET ?",
            [*params, limit, offset]).fetchall()

        # **★금액 합계를 코드가 낸다★** (`v7`, 2026-08-31).
        #
        # `agent-policy §4` 가 **"LLM 은 계산하지 않는다 — 합계·비중·대소 비교
        # 전부 코드"** 인데 **이 도구가 그 정책을 안 지키고 있었다.** `total` 만
        # 주고 합계를 안 줘서 모델이 직접 더했고 틀렸다.
        #
        #   M09  DB 실측 ★현대건설 31.6조 · 한화오션 19.9조★
        #        모델 r1 ★64조 · 34조★   r2 ★33조 · 10조★     둘 다 틀렸다
        #   S08  2,910 + 1,100 = 4,010 인데 **"3,410억"** 이라고 답했다
        #
        # **★잘림 때문이 아니다★** (리뷰어 검산). `limit` 기본 20이라 *"잘린
        # 20건을 더했다"* 는 가설이 있었는데 **상위 20 합이 `28.1조`** 라
        # `64조` 가 안 나온다. **`S08` 과 같은 순수 덧셈 오류**이고, 그래서
        # 제안서 문장이 *"잘려서 틀렸다"* 가 아니라 **"모델이 합계를 계산하면
        # 틀린다"** 가 된다.
        #
        # **★`total` 전체의 합이다★** — 돌려준 `events` 20건의 합이 아니다.
        # 그래야 `truncated:true` 일 때도 맞는 수가 나간다.
        #
        # **금액이 없는 행은 빠진다** — `SUM` 이 `NULL` 을 건너뛴다. 그 수는
        # 아래 `amount_missing` 이 이미 알린다.
        #
        # **★응답을 키우는 축이라 도달 축을 재고 채택한다★** — `note1`(산문) ·
        # `toc1`(목차)이 응답을 키워 도달을 깎은 전례가 있다. 여기는 **숫자
        # 필드 하나**라 훨씬 작지만 같은 축이다. 떨어지면 되돌린다.
        amount_sum = con.execute(
            f"SELECT SUM(amount) FROM events{sql_where}", params).fetchone()[0]

        out: dict[str, Any] = {
            "ok": True,
            "total": total,
            "returned": len(rows),
            "truncated": total > offset + len(rows),
            "filters": applied,
            "events": [_record(r, with_fields=with_fields) for r in rows],
        }
        if amount_sum:
            # `money()` 가 `_record` 와 같은 표기를 만든다 — 답변에 그대로 쓰라고
            # SYSTEM 이 시키므로 두 자리 표기가 갈리면 안 된다.
            out["amount_sum"] = money(amount_sum)

        # **금액 조건은 금액이 없는 행을 조용히 버린다.** SQL 에서 `NULL >= 2025`
        # 는 참도 거짓도 아니라 그 행이 그냥 빠진다. 모델은 `total` 만 보므로
        # **"금액이 작아서 빠졌다" 로 읽는다.**
        #
        # 실측(LG에너지솔루션): `amount_min` 을 걸면 17 -> 6 인데
        # **빠진 11건이 전부 금액이 없는 행**이고, 금액이 작아서 빠진 건 0건이다.
        # 코퍼스 전체로는 `events` 2,067건 중 483건(23.4%)이 금액 없는 행이다 —
        # 해지·정정처럼 금액이 원래 안 실리는 공시가 있다.
        #
        # **이걸 안 알리면 "해지된 계약 중 금액이 큰 것" 류 질의에서 해지 건이
        # 통째로 사라진 채 답이 나간다.** 지표 ⑦ 이 보는 자리다.
        if amount_where:
            # 금액 절만 빼고 나머지 조건은 그대로 둔 채, 금액이 없는 행을 센다.
            skip_w, skip_p = set(amount_where), set(amount_param)
            base_where = [c for i, c in enumerate(where) if i not in skip_w]
            base_params = [v for i, v in enumerate(params) if i not in skip_p]
            base_where.append("amount IS NULL")
            dropped = con.execute(
                "SELECT count(*) FROM events WHERE " + " AND ".join(base_where),
                base_params).fetchone()[0]
            if dropped:
                out.setdefault("limitations", []).append(
                    f"금액 조건 때문에 **금액이 기재되지 않은 {dropped}건**이 결과에서 "
                    f"빠졌습니다. 금액이 작아서가 아니라 원문에 금액이 없는 공시입니다 "
                    f"(해지·정정 등). 금액 조건 없이 다시 조회하면 그 {dropped}건도 나옵니다.")
        if total == 0:
            # **0건에는 두 가지가 섞여 있고, 모델이 해야 할 일이 서로 반대다.**
            #
            #   (A) subtype 표기가 이 코퍼스 어휘에 아예 없다   -> 다른 말로 다시 부른다
            #   (B) 어휘에는 있는데 다른 조건과 겹쳐 0건이다     -> 정말 없다고 답해도 된다
            #
            # 지금까지 둘 다 같은 문장으로 나갔다. (A) 를 (B) 로 읽으면 '그런 공시가
            # 없다' 는 오답이 된다 — 실제로는 분류 이름이 다를 뿐이다. 실측 예:
            #
            #     '영업양도' 0건   코퍼스에는 '영업양수결정' 만 있다
            #     '주식소각' 0건   코퍼스에는 '감자결정' 으로 들어 있다
            if sub_key and not con.execute(
                    "SELECT 1 FROM events WHERE instr(doc_subtype, ?) > 0 LIMIT 1",
                    (sub_key,)).fetchone():
                # 고를 수 있는 값을 같이 준다. 없으면 모델이 추측을 반복한다.
                scope, sp = "", []
                if applied.get("category"):
                    scope, sp = " WHERE event_category = ?", [applied["category"]]
                known = [r[0] for r in con.execute(
                    f"SELECT DISTINCT doc_subtype FROM events{scope} ORDER BY 1", sp).fetchall()]
                out["note"] = (
                    f"'{subtype}' 는 이 코퍼스의 세부 유형 표기에 없습니다. "
                    f"**해당 공시가 없다는 뜻이 아니라 분류 이름이 다르다는 뜻입니다.** "
                    f"아래 값 중에서 골라 다시 부르거나 subtype 없이 조회하세요."
                )
                out["available_subtypes"] = known
            else:
                out["note"] = (
                    f"조건에 맞는 정형 공시가 없습니다. 이 툴이 뒤지는 정형 공시의 "
                    f"수집 범위는 {_EV_LO}~{_EV_HI} 이고(정기공시는 상한이 다릅니다), "
                    f"정기공시 본문은 이 툴이 아니라 "
                    f"섹션 조회 툴에서 찾습니다."
                )
        return out
    finally:
        if own:
            con.close()
