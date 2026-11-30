r"""`40009` 사망이 **질문 유형과 연관되는가** — 검정 전부를 한 파일에 둔다.

    python analysis/v08_death_family_test.py

**CLOVA `0`회 · DB 미접속 · 순수 계산.** 약 `20`초(순열 `200,000`회).
`scipy` 를 안 쓴다 — `math.comb` 로 초기하 분포를 직접 더한다. 의존성을 늘리지 않는다.
**난수 시드를 `SEED` 로 박았다** — 순열검정은 시드가 없으면 재현이 안 된다.

왜 이 파일이 있나
-----------------
제안서가 `p` 값을 싣는데 **그 수를 만든 코드가 저장소에 없었다**(2026-09-05 확인).
주최 공지가 *"제출해주신 코드를 검증하는 작업도 진행될 수 있음"* 이라 **적은 수는
저장소에서 재현되어야 한다.** 여기 있는 것은 전부 이 파일 하나로 다시 나온다.

세 방식을 갈라 재는 이유
------------------------
```
①  회차 단위 pooled   7/16 대 2/104   ->  ★쓰지 않는다★
    같은 문항을 두 팔에서 두 번 센다 — 사망 9 중 6이 문항 3개에서 나온다
②  문항 단위          4/8  대 2/52    ->  참고
    pseudo-replication 은 없앴지만 ★section_num 을 데이터로 골랐다★ (사후 선택)
③  ★전역 순열★        유형 9종        ->  ★이것을 보고한다★
    유형을 데이터로 고르지 않는다. 통계량은 "유형별 사망률의 최대값"
```

읽는 법 — **`p` 하나로 결론을 내지 마라**
-----------------------------------------
사망 사건이 **`6`개뿐**이다. `leave-one-out` 을 같이 낸다 — **`section_num` 사망이
한 건만 빠져도 `p` 가 `0.042 → 0.205` 로 간다.** `"유의하다"` 가 아니라
**`"약한 신호"`** 로 읽어야 하는 이유가 그 표에 있다.
"""
from __future__ import annotations

import json
import random
import sys
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.stdout.reconfigure(errors="replace")

SEED = 20260905
N_PERM = 200_000
ARM_NEW = "analysis/evidence/probe_run_abcd_0905_20260905_165403.json"
ARM_BASE = "analysis/evidence/probe_run_base584_0905_20260905_170358.json"


def fisher_one_sided(a: int, b: int, c: int, d: int) -> float:
    """`2×2` 우측 단측 정확검정 — 관측 이상으로 치우칠 확률."""
    tot = comb(a + b + c + d, a + c)
    return sum(comb(a + b, k) * comb(c + d, a + c - k) / tot
               for k in range(a, min(a + b, a + c) + 1))


def fisher_two_sided(a: int, b: int, c: int, d: int) -> float:
    """`2×2` 양측 정확검정 — 관측 이하 확률의 표를 다 더한다."""
    tot = comb(a + b + c + d, a + c)

    def pk(k: int) -> float:
        return comb(a + b, k) * comb(c + d, a + c - k) / tot

    obs = pk(a)
    return sum(pk(k) for k in range(0, min(a + b, a + c) + 1) if pk(k) <= obs + 1e-12)


def load(rel: str) -> list[dict]:
    d = json.loads((ROOT / rel).read_text(encoding="utf-8"))
    return d.get("rows") or d.get("results") or []


def deaths(rows: list[dict]) -> set[str]:
    """**`40009` 으로 답을 못 낸 회차.** 회복(`auto` 되돌림 후 답변)은 뺀다."""
    out = set()
    for r in rows:
        trace, ans = r.get("trace") or "", r.get("answer") or ""
        if "40009" not in trace:
            continue
        if "예외" in trace or ("확인할 수 없습니다" in ans and len(ans.strip()) < 40):
            out.add(r.get("id"))
    return out


def family(qid: str) -> str:
    return (qid or "").rsplit("-", 1)[0]


def perm_p(ids, sizes, fams, dead, n=N_PERM, seed=SEED):
    """전역 순열검정 — 통계량은 **유형별 사망률의 최대값**.

    유형 라벨을 고정한 채 사망 표시만 섞는다. **어느 유형이 높은지 미리 안 고른다.**
    """
    rnd = random.Random(seed)
    rate = lambda cnt: max(cnt[f] / sizes[f] for f in fams)
    obs = rate({f: sum(1 for i in ids if family(i) == f and i in dead) for f in fams})
    pool = [1 if i in dead else 0 for i in ids]
    hit = 0
    for _ in range(n):
        rnd.shuffle(pool)
        k, m = 0, 0.0
        for f in fams:
            m = max(m, sum(pool[k:k + sizes[f]]) / sizes[f])
            k += sizes[f]
        hit += m >= obs
    return (hit + 1) / (n + 1), obs


def main() -> int:
    new, base = load(ARM_NEW), load(ARM_BASE)
    dn, db = deaths(new), deaths(base)
    ever = dn | db
    ids = sorted({r.get("id") for r in new})
    fams = sorted({family(i) for i in ids})
    sizes = {f: sum(1 for i in ids if family(i) == f) for f in fams}

    print(f"모집단 — probe {len(ids)}문항 · {len(fams)}유형 · 두 팔(배포본 · +A·B·C·D)")
    print(f"사망 — 배포본 {len(db)} {sorted(db)}")
    print(f"       새 판  {len(dn)} {sorted(dn)}")
    print(f"       ★배포본 ⊂ 새 판 : {db <= dn}★   역방향 {len(db - dn)}건")

    print("\n유형별 (사망 문항 / 문항)")
    for f in fams:
        c = sum(1 for i in ids if family(i) == f and i in ever)
        print(f"  {f:<18} {c} / {sizes[f]}")

    SN = "section_num"
    a = sum(1 for i in ids if family(i) == SN for s in (dn, db) if i in s)
    b = sizes[SN] * 2 - a
    c = sum(1 for i in ids if family(i) != SN for s in (dn, db) if i in s)
    d = (len(ids) - sizes[SN]) * 2 - c
    print(f"\n① 회차 pooled   {SN} {a}/{a + b}  ·  나머지 {c}/{c + d}")
    print(f"   Fisher 단측 p = {fisher_one_sided(a, b, c, d):.3e}   ★쓰지 않는다★")
    print("   같은 문항을 두 팔에서 두 번 센다 (pseudo-replication)")

    a2 = sum(1 for i in ids if family(i) == SN and i in ever)
    b2 = sizes[SN] - a2
    c2 = sum(1 for i in ids if family(i) != SN and i in ever)
    d2 = (len(ids) - sizes[SN]) - c2
    p2 = fisher_one_sided(a2, b2, c2, d2)
    print(f"\n② 문항 단위     {SN} {a2}/{a2 + b2}  ·  나머지 {c2}/{c2 + d2}")
    print(f"   Fisher 단측 p = {p2:.5f}   ·  Bonferroni ×{len(fams)} = {min(1.0, p2 * len(fams)):.5f}")
    print("   pseudo-replication 은 없앴지만 유형을 데이터로 골랐다")

    p3, obs = perm_p(ids, sizes, fams, ever)
    print(f"\n③ ★전역 순열★   최대 유형 사망률 {obs:.3f} · 순열 {N_PERM:,}회 · seed {SEED}")
    print(f"   ★p = {p3:.4f}★   ← 보고하는 수")

    print(f"\n민감도 — leave-one-out (사망 {len(ever)}건뿐이다)")
    for x in sorted(ever):
        q, o = perm_p(ids, sizes, fams, ever - {x}, n=50_000)
        flag = "  ★뒤집힌다★" if q > 0.05 else ""
        print(f"  -{x:<18} 최대율 {o:.3f} · p = {q:.4f}{flag}")
    q, o = perm_p(ids, sizes, fams, ever | {"out_of_range-01"}, n=50_000)
    print(f"  +out_of_range-01(가정)  최대율 {o:.3f} · p = {q:.4f}"
          + ("  ★뒤집힌다★" if q > 0.05 else ""))

    print("\n제안서에 이미 실린 수 — 재현")
    print(f"  선별 6문항 A/B  20/30 -> 0/30   Fisher 양측 p = "
          f"{fisher_two_sided(20, 10, 0, 30):.3e}   (문서값 1.4e-08)")
    print("  ★재분류 전후 p = 0.7430 은 분할표가 문서에 없어 재현 못 했다★")

    # 검산
    assert db <= dn, "검산 실패: 배포본 사망이 새 판의 부분집합이 아니다"
    assert sum(sizes.values()) == len(ids), "검산 실패: 유형별 문항 수 합이 안 맞는다"
    print("\n검산 통과 — 부분집합 · 유형별 합 == 전체")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
