"""툴이 공유하는 것 — DB 연결, 날짜 정규화, 응답 다듬기.

**툴은 예외를 던지지 않는다.** 못 찾았으면 `ok: false` 와 이유를 담아 돌려준다.
에이전트가 그걸 읽고 사용자에게 "왜 못 하는지"를 말해야 하기 때문이다
(평가지표 ⑦ 정보한계 대응). 예외로 끊으면 루프가 그냥 죽는다.
"""

from __future__ import annotations

import calendar
import math
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "preprocessing") not in sys.path:
    sys.path.insert(0, str(ROOT / "preprocessing"))

from lib.paths import DB_PATH  # noqa: E402
from lib.table import format_korean_won  # noqa: E402

_DIGITS = re.compile(r"\D")

# 코퍼스 수집 범위. 밖의 질의는 '없다' 가 아니라 '범위 밖' 이라고 답해야 한다.
#
# **종류마다 다르다.** 한동안 상한을 `20260630` 하나로 두고 도구가 모델에게
# 그렇게 말했는데, **어느 종류의 상한도 아니었다.** 정형 3종은 2026-03 에서
# 끝나므로 2026년 4~6월 계약 질의에서 모델이 "범위 안인데 0건" 으로 읽고
# **"그런 계약이 없다" 로 간다** — `agent-policy.md` 가 금지한 답이고 지표
# ④·⑦ 에 동시에 걸린다. (A 발견, 2026-08-26. `tests/test_corpus_bounds.py`
# 가 DB 와 대조해 드리프트를 잡는다.)
CORPUS_BOUNDS = {
    "exchange": ("20230102", "20260331"),
    "holding": ("20230102", "20260331"),
    "major": ("20230102", "20260330"),
    "periodic": ("20230512", "20260619"),
}

# 전체 하한·상한. **어느 한 종류의 값이 아니라 합집합이다** — 종류를 아는
# 자리에서는 `corpus_range()` 를 써서 그 종류의 값을 말해야 한다.
CORPUS_START = min(lo for lo, _ in CORPUS_BOUNDS.values())
CORPUS_END = max(hi for _, hi in CORPUS_BOUNDS.values())


def corpus_range(*groups: str) -> tuple[str, str]:
    """주어진 `doc_group` 들의 수집 구간 `(하한, 상한)`.

    **도구는 자기가 뒤진 종류의 구간을 말해야 한다.** 전체 구간을 말하면
    안 뒤진 종류의 넓은 상한이 딸려 나가고, 모델은 그걸 "범위 안" 으로 읽는다.
    """
    known = [CORPUS_BOUNDS[g] for g in groups if g in CORPUS_BOUNDS]
    if not known:
        return CORPUS_START, CORPUS_END
    return min(lo for lo, _ in known), max(hi for _, hi in known)


def connect(db: str | Path | None = None) -> sqlite3.Connection:
    # **★읽기 전용으로 연다★** (2026-09-01). 툴 여섯이 이 경로를 쓰고 **쓰기문이
    # 하나도 없다.** `sqlite3.connect` 는 **파일이 없으면 빈 DB 를 만들어** 뒤
    # 조회가 조용히 `0건` 이 되는데, `mode=ro` 면 그 자리에서 예외가 난다.
    #
    # **`:memory:` 는 그대로 둔다** — 테스트가 쓰고, URI 로 열면 다른 DB 가 된다.
    _t = str(db or DB_PATH)
    con = (sqlite3.connect(_t) if _t == ":memory:"
           else sqlite3.connect(f"file:{_t}?mode=ro", uri=True))
    con.row_factory = sqlite3.Row
    return con


def as_ymd(value: str | int | None, *, end: bool = False) -> str | None:
    """'2025' / '2025-07' / '2025-07-28' / '20250728' 을 YYYYMMDD 로.

    `end=True` 면 부분 표기를 그 구간의 마지막 날로 채운다 — `date_to='2025'`
    를 20250101 로 읽으면 그 해가 통째로 빠진다.

    **비교용 상한은 일부러 31 로 채운다.** 문자열 비교라 `'20250228' <= '20250231'`
    이 참이고 `'20250301'` 은 걸러진다. 실제 월말(28/30)로 채우면 윤년·말일
    계산을 매번 해야 하는데 얻는 게 없다.

    다만 이 값을 **사람에게 보여주면 안 된다** — 응답의 `filters.date_to` 로
    나가면 모델이 "2025년 2월 31일까지" 로 인용한다. 표시용은 `as_ymd_display()`.
    """
    if value is None or value == "":
        return None
    s = _DIGITS.sub("", str(value))
    if len(s) == 4:
        return s + ("1231" if end else "0101")
    if len(s) == 6:
        return s + ("31" if end else "01")
    if len(s) == 8:
        return s
    return None


def as_ymd_display(ymd: str | None) -> str | None:
    """비교용 YYYYMMDD 를 사람이 읽는 날짜로. 존재하지 않는 날은 실제 월말로 당긴다.

    `20250231` -> `2025-02-28`
    """
    if not ymd or len(ymd) != 8 or not ymd.isdigit():
        return ymd
    y, m, d = int(ymd[:4]), int(ymd[4:6]), int(ymd[6:])
    if not 1 <= m <= 12:
        return ymd
    last = calendar.monthrange(y, m)[1]
    return f"{y:04d}-{m:02d}-{min(max(d, 1), last):02d}"


def money(won: int | None) -> dict[str, Any] | None:
    """금액은 항상 원 단위 정수와 사람이 읽는 표기를 함께 준다.

    정수만 주면 모델이 '333,605,938백만 원' 처럼 제 표기를 만들어 쓴다.
    """
    if won is None:
        return None
    return {"won": int(won), "text": format_korean_won(int(won))}


# 모델이 boolean 을 문자열로 보낼 때가 있다. HCX 는 arguments 를 dict 로 주지만
# 값이 항상 파이썬 타입인 건 아니다.
_FALSY = {"false", "0", "no", "n", "off", "", "none", "null", "아니오", "아니요"}


def as_bool(value: Any) -> bool:
    """문자열 'false' 를 False 로 읽는다. **`bool("false")` 는 True 다.**

    이 함정은 다른 것들과 **방향이 반대라 더 나쁘다.**

        보통의 실수   조건이 좁아진다  ->  "못 찾았다"      사용자가 안다
        이 실수      필터가 꺼진다    ->  틀린 값이 실린다   사용자가 모른다

    `include_superseded` 에서 실제로 물렸다. 정정 전 접수본이 돌아온다.

        query_events(category='계약')                              834건
        query_events(category='계약', include_superseded='false')  1,126건  (+292)
        list_filings('메리츠금융지주', include_superseded='false')   13 -> 33

    **표본을 잘못 고르면 안 보인다.** 삼성전자로 재면 정정본이 없어 13 = 13 이라
    "안전하다" 는 결론이 나온다. 정정본이 있는 기업으로 확인할 것.

    `is_latest` 를 코드로 관리한다는 설계가 여기서 뚫린다 — 제안서 7.4 ① 이
    "정책이 아니라 구조로 차단한다" 고 적어둔 자리다.
    """
    if isinstance(value, str):
        return value.strip().casefold() not in _FALSY
    return bool(value)


def compact(d: dict[str, Any]) -> dict[str, Any]:
    """None·빈 값을 뺀다. 컨텍스트에 들어가는 토큰을 줄인다."""
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def json_safe(v: Any) -> Any:
    """`inf`·`-inf`·`NaN` **셋만** 문자열로 바꾼다. 나머지는 그대로 둔다.

    **표준 JSON 에는 이 세 값이 없다.** `json.dumps` 는 기본값(`allow_nan=True`)으로
    `Infinity`·`NaN` 을 그냥 찍는데, 그건 파이썬 확장이지 JSON 이 아니다. 그 문자열이
    `role:tool` 로 HCX 에 그대로 나가고 `retrieved_context` 에도 남는다.

    **모델이 준 값을 되돌려주는 자리가 실제로 그렇게 된다** — `given=` 이 대표적이다.
    `top_k=1e400` 을 보내면 `json.loads` 가 `inf` 로 읽어 우리 손에 들어온다.

    셋만 바꾸는 이유: 전부 `repr()` 로 감싸면 `given=5` 가 `"5"` 가 되고
    `given="사업보고서"` 가 `"'사업보고서'"` 가 된다. 표준 JSON 으로 멀쩡히 표현되는
    99%를 망가뜨려 0.1%를 고치는 셈이다. 표기는 `repr()` 이라 `'inf'`·`'-inf'`·`'nan'`
    이다 — 받은 값이 무엇이었는지를 말하지, 모델이 어떻게 썼는지(`1e400` 일 수도 있다)를
    흉내내지 않는다.
    """
    if isinstance(v, float) and not math.isfinite(v):
        return repr(v)
    if isinstance(v, dict):
        return {k: json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [json_safe(x) for x in v]
    return v


def fail(reason: str, **extra: Any) -> dict[str, Any]:
    # `extra` 는 모델이 준 값이 되돌아 나가는 자리다(`given=`). 여기 한 곳에서 막는다 —
    # 호출부마다 감싸면 새 `fail(given=...)` 이 생길 때 조용히 빠진다.
    return {"ok": False, "reason": reason, **{k: json_safe(v) for k, v in extra.items()}}
