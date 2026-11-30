r"""`proposal:969` 의 `20/30 -> 0/30` 을 **원시 로그로 직접 센다.**

    python analysis/v10_ab_recount.py

**CLOVA `0`회 · DB 미접속 · 즉시.** 입력은
`analysis/_out/resolve_tool_ab_20260904_161945.json` (`09-06` 에 `_out` 이
저장소로 들어와 셀 수 있게 됐다).

**로그의 `e40009_death` 플래그를 믿지 않는다.** `trace` 에서 다시 세고 **플래그와
행 단위로 대조한다** — 플래그가 틀렸으면 `resolve_tool_ab_20260904.md` 의 표도
틀린 것이고, 그러면 제안서의 `p = 1.4e-08` 이 통째로 흔들린다.

**왜 이 파일이 필요한가.** `p` 값 대조(`v09`)는 **"문서가 적은 표"** 를 다시 계산할
뿐이라 **표 자체가 틀린 경우를 못 잡는다**(`0.7430` 이 그 예였다). 이 파일은
**표를 로그에서 다시 만든다.**
"""
import json
import sys
from collections import Counter
from math import comb
from pathlib import Path

# **★저장소 기준 상대 경로로 잡는다★** (2026-09-06). 처음에 작성자 기계의
# 절대 경로(`C:\Projects\nowork-yespay-agent`)가 박혀 있었다 — **다른 기계에서
# `FileNotFoundError` 로 죽는다.** 재현용 스크립트인데 재현이 안 되는 형태고,
# **심사자 기계에서도 안 돈다.** 같은 축을 `v08`·`v09` 에서도 확인했다(둘은 이미
# `parents[1]` 을 쓴다).
ROOT = Path(__file__).resolve().parents[1]
sys.stdout.reconfigure(errors="replace")

LOG = ROOT / "analysis/_out/resolve_tool_ab_20260904_161945.json"
d = json.loads(LOG.read_text(encoding="utf-8"))
rows = d["rows"]

print(f"로그  {LOG.name}  ({LOG.stat().st_size:,} B)")
print(f"design  {d['design']}")
print(f"summary {json.dumps(d['summary'], ensure_ascii=False)}")
print(f"full 팔 도구 {len(d['full_tool_names'])}종 · without 팔 {len(d['without_resolve_tool_names'])}종")
print(f"  차집합: {sorted(set(d['full_tool_names']) - set(d['without_resolve_tool_names']))}")
print()


def recount(r):
    """`trace` 에서 직접 판정한다 — 플래그를 안 본다."""
    tr = r.get("trace") or ""
    ans = (r.get("answer") or "").strip()
    has = "40009" in tr
    died = ("예외" in tr) or ("확인할 수 없습니다" in ans and len(ans) < 40)
    return has and died


arms = sorted({r["arm"] for r in rows})
print(f"{'팔':<18}{'회차':>5}{'플래그 사망':>11}{'★재계수 사망★':>15}{'일치':>6}"
      f"{'전체 사망':>10}{'resolve 호출':>13}")
print("-" * 80)
tab = {}
for arm in arms:
    rs = [r for r in rows if r["arm"] == arm]
    flag = sum(1 for r in rs if r.get("e40009_death"))
    mine = sum(1 for r in rs if recount(r))
    died = sum(1 for r in rs if r.get("died"))
    rc = sum(1 for r in rs if "resolve_company" in (r.get("tools") or []))
    tab[arm] = (mine, len(rs))
    print(f"{arm:<18}{len(rs):>5}{flag:>11}{mine:>15}{'O' if flag == mine else '★X★':>6}"
          f"{died:>10}{rc:>13}")

mism = [(r["run"], r["id"], r["arm"]) for r in rows
        if bool(r.get("e40009_death")) != recount(r)]
print(f"\n행 단위 불일치 {len(mism)}건 {mism[:6]}")

print("\n문항별 (full 팔)")
per = Counter()
tot = Counter()
for r in rows:
    if r["arm"] != "full":
        continue
    tot[r["id"]] += 1
    per[r["id"]] += recount(r)
for q in sorted(tot):
    print(f"  {q:<20} {per[q]} / {tot[q]}")

a, n1 = tab["full"]
c, n2 = tab["without_resolve"]
b, dd = n1 - a, n2 - c
tot_c = comb(n1 + n2, a + c)
pk = lambda k: comb(n1, k) * comb(n2, a + c - k) / tot_c
obs = pk(a)
p2 = sum(pk(k) for k in range(0, min(n1, a + c) + 1) if pk(k) <= obs * (1 + 1e-9))
print(f"\n★재계수 결과  {a}/{n1}  ->  {c}/{n2}★")
print(f"★Fisher 양측 p = {p2:.4g}★   문서값 1.4e-08")
print(f"문서 표(resolve_tool_ab_20260904.md)  full 20 · without 0  ->  "
      f"{'★일치★' if (a, c) == (20, 0) else '★불일치★'}")

assert len(rows) == 60, "검산 실패: 60회차가 아니다"
assert not mism, "검산 실패: 플래그와 재계수가 갈린다"
print("\n검산 통과 — 60회차 · 플래그 == 재계수")
