"""`09-05` 판정 — **마커를 세고 분모를 `60` 으로 고정한다.**

**채점기를 안 쓴다.** 여기서 세는 것은 전부 `trace` 에 찍힌 **기록**이고,
`r["ok"]` 계열은 손대지 않는다.

    [표:사용] / [표:미사용]   ★핵심 산출물★ — 모델이 파서 값을 썼는가
    [출처]                    본문 미열람 상태의 본문 지표 문장 제거 (커밋 2)
    [힌트]                    assoc 힌트가 붙었는가 (커밋 3)
    [표]                      파서가 값을 쥐었는가 (커밋 4)
    40009                     ★abeee56 의 표적★

**★단위가 셋 다 다르다 — 같은 "회차" 로 부르면 다음 판에서 어긋난다★**

    [표:사용]/[표:미사용]  ★지표★ 단위   한 회차에 여러 지표가 붙을 수 있다
    [출처]                ★세그먼트★ 단위 한 회차에서 여러 문장이 지워질 수 있다
    [힌트]                ★회차★ 단위    회차당 최대 하나
    [표]                  ★회차★ 단위    회차당 최대 하나

**★분모는 `60` 고정이다★** — `abeee56` 이 사망을 없애면 죽은 회차 제외로는
분모가 `54 → 60` 으로 커져 **고친 게 없어도 성적이 낮아 보인다**
(`docs/proposal.md` 「분모 규약」).

    python analysis/v06_judge_0905.py analysis/_out/ask_<label>_<시각>.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / "preprocessing"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

# **서명 둘을 다 본다** — `v04` 와 같은 규약이다. 하나만 보면 놓친다.
_E40009 = re.compile(r"거부\(40009\)|\"code\"\s*:\s*\"40009\"|40009 Unsupported")
_USED = re.compile(r"^\[표:(사용|미사용)\]\s*(\S+)\s+(.*)$", re.M)
_SRC = re.compile(r"^\[출처\]", re.M)
_HINT = re.compile(r"^\[힌트\]\s*섹션\s*(\S+)", re.M)
_TBL = re.compile(r"^\[표\]\s*(\S+)", re.M)
_RECOVERED = re.compile(r"강제 거부\(40009\).*auto 로 되돌림")


# **★"안 쓴" 과 "환산을 흘린" 을 가른다★** (2026-09-05).
#
# 처음엔 **`"파서 숫자 앞 5자리가 답변에 있나"`** 로 셌는데 **`4` 를 냈다** —
# **반올림**(`3,147,839 → 3,148`)과 **자릿수 탈락**(`27027993 → 20702939`)을
# 못 잡는다. 손으로 대조하면 `8` 인데 **손 대조는 재현이 안 된다.**
#
# **자기 파서가 최근접인가 + 차순위와의 격차**로 바꿨다. 연쇄(`2조 702억
# 9,399만`)를 **하나의 금액으로 합쳐** 유효숫자를 비교한다 — 안 합치면
# `'2조'`(유효숫자 1자리)가 최근접으로 잡혀 `12` 가 나온다.
#
#   M01 d=3 · M06 d=3 · L02 d=1 · M08 ★d=4★   ->  ★집었다★ (문턱 d<=4)
#   M03 d=5                                  ->  판정 불가 (문장에 그 수가 없다)
_SIG_DIST_MAX = 4


def _lev(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _sig(n: float) -> str:
    """**유효숫자만 남긴다** — 뒤 `0` 을 떼고 앞 8자리."""
    return (str(int(round(n))).rstrip("0") or "0")[:8]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--denominator", type=int, default=60,
                    help="분모. ★기본 60 고정★ — 죽은 회차를 빼지 않는다")
    a = ap.parse_args()

    rows = []
    for f in a.files:
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        rows += d.get("rows", [])

    n = len(rows)
    used, unused = Counter(), Counter()
    src = hint = tbl = dead = recovered = 0
    unused_rows, dead_rows = [], []

    for r in rows:
        tr = r.get("trace") or ""
        qid = r.get("id") or r.get("question_id") or "?"
        for kind, key, rest in _USED.findall(tr):
            (used if kind == "사용" else unused)[key] += 1
            if kind == "미사용":
                unused_rows.append((qid, key, rest.strip()))
        src += len(_SRC.findall(tr))
        hint += len(_HINT.findall(tr))
        tbl += len(_TBL.findall(tr))
        # **★40009 를 두 종류로 가른다★** (2026-09-05 실측). 첫 판에서 안 갈라
        # `6` 을 냈는데 **둘은 회복된 회차였다.**
        #
        #   `강제 거부(40009) — auto 로 되돌림`  ->  ★사망 아님★ (답변 230·341자)
        #   `예외: RuntimeError: CLOVA 호출 실패`  ->  ★사망★ (NO_ANSWER 폴백)
        #
        # `toolChoice` 강제가 거부당하는 것은 **코드가 이미 처리하는 정상 경로**다.
        # 그걸 사망으로 세면 `abeee56` 이 안 먹힌 것처럼 보인다.
        if _E40009.search(tr) or _E40009.search(r.get("answer") or ""):
            if _RECOVERED.search(tr):
                recovered += 1
            else:
                dead += 1
                dead_rows.append(qid)

    u, nu = sum(used.values()), sum(unused.values())
    print(f"회차 {n}  ·  ★분모 {a.denominator} 고정★"
          f"{'  (회차 수가 분모와 다르다 — 확인할 것)' if n != a.denominator else ''}")
    print("=" * 66)
    print(f"  [표:사용]    ★{u:3d}★   모델이 파서 값을 썼다 — ★지표★ 단위")
    print(f"  [표:미사용]  ★{nu:3d}★   ★값을 줬는데 안 썼다 — 이게 핵심 산출물★")
    if u + nu:
        print(f"               채택률 ★{u / (u + nu) * 100:.1f}%★")
    print(f"  [표]         {tbl:3d}    파서가 값을 쥔 ★회차★ (커밋 4)")
    print(f"  [힌트]       {hint:3d}    assoc 힌트가 붙은 ★회차★ (커밋 3)")
    print(f"  [출처]       {src:3d}    본문 미열람 지표 문장 제거 — ★세그먼트★ (커밋 2)")
    print(f"  40009 사망   ★{dead:3d}★   {dead / a.denominator * 100:.1f}%"
          f"  ({', '.join(dead_rows[:8]) if dead_rows else '없음'})")
    print(f"  40009 회복    {recovered:3d}    강제 거부 -> auto — ★사망이 아니다★")

    print()
    print("판정 문면 —  `[출처] 0` 은 실패가 아니다")
    print("  ★성공★  [출처] 0 + [표:사용] 다수   값을 줬고 모델이 썼다")
    print("  ★실패★  [출처] 0 + [표:미사용] 다수 값을 줬는데 안 썼다")
    print("  ★회귀★  [출처] 가 늘었다            본문 없이 지표를 말한 회차가 늘었다")

    if unused_rows:
        # **★"안 쓴" 과 "환산을 흘린" 을 가른다★** — 처방이 다르다.
        sys.path[:0] = [str(ROOT), str(ROOT / "preprocessing")]
        from app.agent import _answer_money_values, _PARSED_MONEY_SCALE
        _SRCSEG = re.compile(r"^\[출처\].*?— (.*)$", re.M)
        grab = und = 0
        detail = []
        for r in rows:
            tr = r.get("trace") or ""
            segs = " ".join(_SRCSEG.findall(tr)) or (r.get("answer") or "")
            for _, key, val, unit in re.findall(
                    r"^\[표:(미사용)\]\s*(\S+)\s+([\d,]+)(\S*)$", tr, re.M):
                u = re.split(r"[,/]", unit)[0].replace(" ", "").strip()
                tgt = _sig(int(val.replace(",", "")) * _PARSED_MONEY_SCALE.get(u, 1))
                cand = [_sig(v) for v in _answer_money_values(segs) if len(_sig(v)) >= 3]
                if not cand:
                    und += 1
                    detail.append((r.get("id"), key, "판정 불가", "-"))
                    continue
                d0 = min(_lev(tgt, q) for q in cand)
                if d0 <= _SIG_DIST_MAX:
                    grab += 1
                    detail.append((r.get("id"), key, "★환산을 흘림★", f"d={d0}"))
                else:
                    detail.append((r.get("id"), key, "안 씀", f"d={d0}"))
        print()
        print("★미사용의 갈래 — 처방이 다르다★")
        print(f"  ★파서 숫자를 집고 환산을 흘림  {grab:3d}★  "
              f"-> ★코드 보충이 정확히 이 자리다★")
        print(f"  판정 불가 (문장에 그 수가 없다) {und:3d}")
        print(f"  아예 안 씀                    "
              f"{len(unused_rows) - grab - und:3d}")
        for qid, key, kind, d in detail:
            print(f"    {qid:6s} {key:10s} {kind:12s} {d}")
        print()
        print(f"★사람이 볼 회차 — [표:미사용] {len(unused_rows)}행★")
        print("  (보충 발동 조건은 ★1건이라도★ 다 — analysis/evidence/code_fill_spec_20260904.md)")
        for qid, key, rest in unused_rows:
            print(f"    {qid:6s} {key:10s} {rest}")
    else:
        print()
        print("★[표:미사용] 0행 — 코드 보충을 넣지 않는다★ (커밋 3·4 로 닫혔다)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
