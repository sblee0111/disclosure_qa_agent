r"""커밋 `D`(표기) 게이트 — `display()` 전수 회귀. **이 스크립트가 게이트다.**

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다


    python analysis/check_display.py        전수 (D-0-3-1-0 · D-0-3-6-0, 5,249 파서 값)

**통과 = `②③` 실패 `0`.** 종료 코드 `0` 이면 넣고, `1` 이면 `D` 만 뺀다.CLOVA `0`회 · BM25 미로드 · DB 는 `mode=ro` · **벽시계 약 `2.4초`**
(`v07_skew_cites.py` 는 `0.9초`). **`1.3초` 는 DB 질의만 잰 값이었다** —
저장소에 두 값이 남지 않게 여기서 못박는다 (2026-09-05 A 정정).

`display()` 가 사는 자리
------------------------
**정본은 `app.agent.display` 다.** 커밋 `D` 가 그 자리에 넣고 이 파일은 import 만
한다. 아직 없으면 **이 파일 안의 후보**로 떨어져 게이트를 미리 돌릴 수 있게 한다
— 어느 쪽을 썼는지 첫 줄에 찍는다. **후보로 돈 결과는 게이트 통과가 아니다.**

**★후보를 지우지 마라★** — 정본이 들어오면 `④` 가 **둘을 전수로 대조한다.**
`②③` 의 수(`0 / 5,249` · 최악 `2.498e-04`)는 **후보 기준으로 낸 것**이라,
옮기다 한 줄이라도 흘리면 그 수를 인용할 수 없다. `④` 가 그걸 사람 눈 대신 잡는다.

두 문턱을 갈라 둔다 (2026-09-05 합의)
--------------------------------------
```
GEN_TOL     = 2.5e-4   생성이 멈추는 문턱
DISPLAY_TOL = 5.0e-4   검증이 재는 문턱   (= _TABLE_USE_REL_TOL / 10)
```
**같은 값을 쓰면 `②` 가 항등이 된다** — 생성이 문턱을 만족할 때까지 자르므로
`잔차 < 문턱` 이 정의상 참이고, 최악값이 문턱에 딱 붙는다(실측 `4.998e-04` 대
`5.0e-4`). 갈라 두면 최악이 `2.498e-04` 로 내려가 **검증 문턱 기준 여유가 `2.00배`**
가 되고, 나중에 생성 규칙이 느슨해지면 최악값이 올라오는 게 보인다.
**여유가 생기는 것은 검증 문턱 기준이지 생성 기준이 아니다** — 최악은 어떤
문턱을 쓰든 그 문턱에 붙는다. 그것이 `"문턱까지 자른다"` 의 필연이다.

검사 셋의 관계 — **`"전수 3종 0실패"` 로 읽지 말 것**
-----------------------------------------------------
```
①  round-trip  잔차 < 0.5%      <- ★③ 의 인라인 사본★ (하네스가 손으로 다시 짠 것)
②  잔차 < 0.05%                 <- 같은 err 을 10배 조인 자로 잰다. ① 을 포함한다
③  _uses_parsed_figure(display) <- ★유일한 독립 회귀 검사★ (프로덕션 함수를 통과)
④  정본 == 후보                  <- 표기 품질이 아니라 ★이식 사고★ 를 잡는다
```
**게이트 판정은 `②③④`** 다 — `④` 는 정본이 들어온 뒤에만 돈다.

`④` 가 세 가지를 본다.

    ★이름이 둘 이상 잡힌다★   무엇이 정본인지 코드가 못 정한다  ->  ★실패★
    ★값이 다르다★            옮기다 흘렸다                     ->  ★실패★
    공백만 다르다            `"200원"` 대 `"200 원"`           ->  세어서 보여만 준다

**공백으로는 게이트를 안 세운다** — `_ANSWER_MONEY` 가 `\s*` 를 허용해 어떤 값도
못 바꾸고, 그걸로 막으면 맞는 커밋이 막힌다. **대신 건수를 항상 찍는다.**
뮤테이션 3종(`억 1e8→1e7` · `만 1e4→1e5` · `조 1e12→1e11`) 전수에서 **`①` 만
빨간 건이 `0`건**이고 **`①`·`③` 의 실패 수가 세 번 다 같았다**(2026-09-05).
`①` 을 지우지는 않는다 — 마커 문턱과의 관계를 남기는 값이 있다.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(errors="replace")

from app.agent import (_PARSED_MONEY_SCALE, _TABLE_USE_REL_TOL,  # noqa: E402
                       _answer_money_values, _uses_parsed_figure,
                       parse_dividends, parse_summary_financials)

MARKER_TOL = _TABLE_USE_REL_TOL          # 0.005  — ①·③ 이 쓰는 문턱
DISPLAY_TOL = MARKER_TOL / 10            # 0.0005 — ② 가 재는 문턱
GEN_TOL = DISPLAY_TOL / 2                # 0.00025 — 생성이 멈추는 문턱
assert GEN_TOL * 2 <= DISPLAY_TOL, "생성 문턱이 검증 문턱에 붙으면 ② 가 항등이 된다"

UNITS = (("조", 10**12), ("억", 10**8), ("만", 10**4), ("원", 1))
EOK = 10**8


def norm_unit(unit: str) -> str:
    """`_uses_parsed_figure` 와 **같은 정규화**. 다르면 두 곳이 갈린다.

    실측에 `'백만원, 최대주주 : 주'` 같은 값이 있다. 정규화 뒤에는
    `백만원 3,544 · 원 1,433 · 천원 272` 셋뿐이고 미지 단위 `0`건이다.
    """
    return re.split(r"[,/]", str(unit))[0].replace(" ", "").strip()


def _candidate_display(value: float, unit: str) -> str:
    """**후보** — 커밋 `D` 가 `app/agent.py` 로 옮기면 이 함수는 안 쓰인다.

    조·억·만·원 넷만 쓴다. `_ANSWER_MONEY` 가 그대로 읽으므로 단위 사전 확장에
    안 매달린다(전수 5,249건에서 `백`·`십`·`천` 문자 `0`건 — 2026-09-05).

    **억까지는 무조건 내려간다** — 문턱만 보고 멈추면 `31,062,912백만원` 이
    `"31조 원"` 이 된다(상대오차 `2.0e-3` 이라 문턱은 통과한다). `629억` 이 사라진다.
    """
    won = float(value) * _PARSED_MONEY_SCALE[norm_unit(unit)]
    sign, rest = ("-" if won < 0 else ""), abs(won)
    if rest == 0:
        return "0원"
    parts: list[str] = []
    for name, scale in UNITS:
        q, rest = (divmod(rest, scale) if scale > 1 else (rest, 0.0))
        if int(q):
            parts.append(f"{int(q):,}{name}")
        if parts and scale <= EOK and rest / abs(won) < GEN_TOL:
            break
    if not parts:
        parts = [f"{abs(won):,.0f}원"]
    if not parts[-1].endswith("원"):
        parts[-1] += " 원"
    return sign + " ".join(parts)


# **★이름을 하나로 못 박지 않는다★** — `from app.agent import display` 만 보면
# 커밋 `D` 가 `_format_money` 로 넣었을 때 **ImportError 가 조용히 후보로 떨어지고
# `④` 가 아예 안 돈다.** 초록으로 통과하는데 아무것도 안 지키는 그 형태다.
# 여기 없는 이름으로 넣을 거면 **이 목록에 그 이름을 추가하는 것까지가 커밋 `D` 다.**
#
# **★둘 이상 잡히면 고르지 않고 실패한다★** — 먼저 잡히는 것을 쓰면 나머지가
# **검사 밖에 남는다.** 조용히 하나를 고르는 것이 바로 우리가 반복해 잡아온 형태다.
_CANON_NAMES = ("display", "_format_money", "format_money")

import app.agent as _agent                                            # noqa: E402

_FOUND = [n for n in _CANON_NAMES if callable(getattr(_agent, n, None))]
AMBIGUOUS = _FOUND if len(_FOUND) > 1 else []


def _required_positionals(fn) -> int:
    import inspect
    try:
        ps = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return 2
    return sum(1 for p in ps
               if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
               and p.default is p.empty)


if len(_FOUND) == 1:
    _canon = getattr(_agent, _FOUND[0])
    _nargs = _required_positionals(_canon)
    if _nargs == 1:
        # **★인자 모양이 둘이다★** — `_format_money(won: int)` 는 **원 단위 정수**를
        # 받는다(`PR #178` 실측). 이름만 맞추고 그대로 부르면 `TypeError` 로
        # 첫 값에서 죽는다. 여기서 환산해 넘긴다.
        def display(value, unit):                                     # noqa: F811
            return _canon(int(float(value) * _PARSED_MONEY_SCALE[norm_unit(unit)]))
    else:
        display = _canon
    SOURCE = f"app.agent.{_FOUND[0]}  ★정본★  (필수 인자 {_nargs}개)"
elif AMBIGUOUS:
    display = _candidate_display
    SOURCE = (f"★모호하다 — {', '.join(AMBIGUOUS)} 가 다 있다★  "
              "하나만 남기거나 _CANON_NAMES 를 줄여라")
else:
    display = _candidate_display
    SOURCE = ("이 파일의 후보  ★게이트 통과 아님 — 커밋 D 가 app/agent.py 에 넣어야 한다★"
              f"  (찾아본 이름: {', '.join(_CANON_NAMES)})")

CANON = display is not _candidate_display   # 정본이 들어왔나


def load_figures() -> list[tuple[str, str, dict]]:
    con = sqlite3.connect(f"file:{(ROOT / 'data/agent.db').as_posix()}?mode=ro", uri=True)
    out = []
    try:
        for assoc, parser in (("D-0-3-1-0", parse_summary_financials),
                              ("D-0-3-6-0", parse_dividends)):
            buf: dict[str, list[str]] = {}
            for doc_id, text in con.execute(
                    "SELECT doc_id, text FROM chunks WHERE assoc=? ORDER BY doc_id, sub_index",
                    (assoc,)):
                buf.setdefault(doc_id, []).append(text or "")
            for doc_id, texts in buf.items():
                for k, v in parser("\n".join(texts)).items():
                    out.append((doc_id, k, v))
    finally:
        con.close()
    return out


def main() -> int:
    print(f"display 출처 — {SOURCE}")
    print(f"문턱 — 생성 {GEN_TOL:.2%} · 검증 {DISPLAY_TOL:.2%} · 마커 {MARKER_TOL:.1%}\n")

    figs = load_figures()
    units = Counter(norm_unit(v["unit"]) for _, _, v in figs)
    unknown = [f for f in figs if norm_unit(f[2]["unit"]) not in _PARSED_MONEY_SCALE]
    print(f"파서 값 {len(figs)}건 · unit {dict(units)} · 미지 단위 {len(unknown)}건")
    if unknown:
        print("  ★미지 단위가 있다 — display 를 만들 수 없다. 그 회차는 폴백이다★")
        for f in unknown[:5]:
            print("   ", f[0], f[1], f[2])

    f1 = f2 = f3 = f4 = f4_space = 0
    worst: tuple[float, tuple | None] = (0.0, None)
    lens = []
    for doc_id, k, v in figs:
        if norm_unit(v["unit"]) not in _PARSED_MONEY_SCALE:
            continue
        won = float(v["value"]) * _PARSED_MONEY_SCALE[norm_unit(v["unit"])]
        s = display(v["value"], v["unit"])
        lens.append(len(s))

        if CANON:                                   # ④ — 옮기다 흘렸나
            c = _candidate_display(v["value"], v["unit"])
            if s != c:
                # **★값 차이와 공백 차이를 가른다★** — 공백 하나는 어떤 값도
                # 못 바꾼다(`_ANSWER_MONEY` 가 `\s*` 를 허용한다). 게이트를
                # 세우는 것은 **값 차이뿐**이고, 공백은 세어서 보여만 준다.
                if s.replace(" ", "") == c.replace(" ", ""):
                    f4_space += 1
                    if f4_space <= 3:
                        print(f"  ④공백 {doc_id} {k} {v['value']}{v['unit']}  "
                              f"정본«{s}»  후보«{c}»")
                else:
                    f4 += 1
                    if f4 <= 5:
                        print(f"  ④실패 {doc_id} {k} {v['value']}{v['unit']}  "
                              f"정본«{s}»  후보«{c}»")
        vals = _answer_money_values(s)
        err = min((abs(c - won) / abs(won) for c in vals), default=float("inf")) if won \
            else (0.0 if vals else float("inf"))

        if err >= MARKER_TOL:                       # ① — ③ 의 인라인 사본
            f1 += 1
            print(f"  ①실패 {doc_id} {k} {v['value']}{v['unit']} -> «{s}» {vals}")
        elif err > worst[0]:
            worst = (err, (doc_id, k, v["value"], v["unit"], s))
        if err >= DISPLAY_TOL:                      # ② — 같은 err, 10배 조인 자
            f2 += 1
            print(f"  ②실패 {doc_id} {k} {v['value']}{v['unit']} -> «{s}» 잔차 {err:.1e}")
        if not _uses_parsed_figure(s, v):           # ③ — 유일한 독립 회귀 검사
            f3 += 1
            print(f"  ③실패 {doc_id} {k} {v['value']}{v['unit']} -> «{s}»")

    n = len(figs) - len(unknown)
    print()
    print(f"①  round-trip  < {MARKER_TOL:.1%}        실패 {f1} / {n}   (③ 의 인라인 사본)")
    print(f"②  잔차        < {DISPLAY_TOL:.2%}       실패 {f2} / {n}   (① 을 포함한다)")
    print(f"③  _uses_parsed_figure(display)  실패 {f3} / {n}   ★독립 검사★")
    if CANON:
        print(f"④  정본 == 이 파일의 후보       ★값 불일치 {f4}★ / {n}   "
              f"(공백만 다른 것 {f4_space}건 — 게이트를 안 세운다)")
    elif AMBIGUOUS:
        print(f"④  ★{', '.join(AMBIGUOUS)} 가 다 잡힌다★ — 무엇이 정본인지 "
              "코드가 못 정한다")
    else:
        print("④  정본 == 후보                 —      (정본이 아직 없다)")
    print(f"    최악 상대오차 {worst[0]:.3e}  (검증 문턱 대비 여유 "
          f"{DISPLAY_TOL / worst[0]:.2f}배)  {worst[1]}")
    print(f"    표기 길이 최대 {max(lens)}자 · 평균 {sum(lens) / len(lens):.2f}자")

    ok = not (f2 or f3 or f4 or AMBIGUOUS)
    print(f"\n★게이트 {'통과' if ok else '실패'}★ — 판정은 ②③ 로 하고 "
          f"④ 는 이식 사고를 막는다"
          f"{'' if CANON else '  (후보로 돌았으므로 예행이다)'}")
    if CANON and not f4:
        print("   ★정본이 후보와 전수 일치한다 — 위 ②③ 수를 그대로 인용해도 된다★")

    # **★후보로 돌면 종료 코드가 0 이면 안 된다★** (2026-09-05).
    #
    # 문서는 *"후보로 돈 결과는 게이트 통과가 아니다"* 라고 하는데
    # **종료 코드로는 구분이 안 됐다** — `④` 가 아예 안 도는데 초록이었다.
    #
    # **되돌리기 표에 `D` 가 있다.** `D` 를 빼면 `display` 가 사라지고,
    # 게이트는 **조용히 후보로 폴백해 `EXIT=0`** 을 낸다. 그러면
    # **되돌린 것을 모르고 "게이트 통과" 로 읽는다.**
    #
    # **`2` 를 쓴다** — 검사 실패(`1`)와 **예행(`2`)** 을 갈라야
    # `if ! check; then` 류가 둘을 같은 것으로 안 본다.
    if not CANON:
        print("   ★예행이다 — app.agent.display 가 없다. 종료 코드 2★")
        return 2
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
