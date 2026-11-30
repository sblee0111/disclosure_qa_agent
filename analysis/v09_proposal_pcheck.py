r"""제안서에 실린 `2x2` `p` 값 **전수 대조** — 심사자가 수의 출처를 볼 수 있게 한다.

    python analysis/v09_proposal_pcheck.py

**CLOVA `0`회 · DB 미접속 · 즉시 끝난다.** `scipy` 를 안 쓴다(`math.comb` 직접).

분할표는 `docs/proposal.md` 의 **문맥에서 읽어 여기 적었다.** 각 항목이
`(문서 위치, 설명, 팔1 사건/시행, 팔2 사건/시행, 문서에 적힌 값)` 이고,
**양측·단측을 둘 다 내서 어느 쪽이 문서값과 맞는지 표시한다.**

> **`proposal:970`(`0.7430`)은 수치는 재현되지만 검정이 성립하지 않는다.**
> `6` 은 `40009` **이벤트 총수**, `4` 는 **그중 사망**이다 — **같은 `60`회차를
> 분자만 바꿔 두 팔로 놓은 것**이다(`measure_v7_20260904.md:33-34`). 처방 전후
> 팔은 존재하지 않는다(같은 문서 `:249` 가 *"`abeee56` 없는 팔을 같은 `30`문항으로
> 안 쟀다"* 고 적었다). **문서에서 빼야 하는 수이고, 여기 남긴 것은 그 판단의 근거다.**
"""
import sys
from math import comb

sys.stdout.reconfigure(errors="replace")


def _tab(a, b, c, d):
    tot = comb(a + b + c + d, a + c)
    return lambda k: comb(a + b, k) * comb(c + d, a + c - k) / tot


def two(a, b, c, d):
    pk = _tab(a, b, c, d)
    obs = pk(a)
    return sum(pk(k) for k in range(0, min(a + b, a + c) + 1) if pk(k) <= obs * (1 + 1e-9))


def one_greater(a, b, c, d):
    pk = _tab(a, b, c, d)
    return sum(pk(k) for k in range(a, min(a + b, a + c) + 1))


def one_less(a, b, c, d):
    pk = _tab(a, b, c, d)
    return sum(pk(k) for k in range(0, a + 1))


CASES = [
    ("proposal:590", "섹션 ID 알려주기 2/10 vs 기준선 3/20", (2, 10), (3, 20), "1.000"),
    ("proposal:592/597", "toolChoice 로컬 20/20 vs 기준선 3/20", (20, 20), (3, 20), "2.6e-8"),
    ("proposal:598", "서버 재현 6/6 vs 기준선 3/20", (6, 6), (3, 20), "3.6e-4"),
    ("proposal:601", "합산 26/26 vs 기준선 3/20", (26, 26), (3, 20), "6.5e-10"),
    ("proposal:626", "기준선 6/10 vs sub만 7/10", (6, 10), (7, 10), "1.0000"),
    ("proposal:627/633", "기준선 6/10 vs function만 4/5", (6, 10), (4, 5), "0.6004"),
    ("proposal:628/738", "기준선 14/20 vs 둘다 2/10", (14, 20), (2, 10), "0.0187"),
    ("proposal:646", "기준선 3벌 20/30 vs 둘다 2/10", (20, 30), (2, 10), "0.0246"),
    ("proposal:647", "3차 한 벌 6/10 vs 둘다 2/10", (6, 10), (2, 10), "0.1698"),
    ("proposal:693", "깊은소절 강제 0/10 vs 기준선 3/20", (0, 10), (3, 20), "0.532"),
    ("proposal:745", "환각 0/4 vs 5/5", (0, 4), (5, 5), "0.0079"),
    ("proposal:969", "선별 6문항 A/B 20/30 vs 0/30", (20, 30), (0, 30), "1.4e-08"),
    ("proposal:970", "[삭제 대상] 이벤트 6/60 vs 사망 4/60", (6, 60), (4, 60), "0.7430"),
]


def close(x, s):
    """문서 표기와 같은 자리수로 반올림해 비교한다."""
    s = s.strip()
    if "e" in s:
        m, e = s.split("e")
        digits = len(m.split(".")[1]) if "." in m else 0
        return f"{x:.{digits}e}".replace("e-0", "e-") == s.replace("e-0", "e-")
    digits = len(s.split(".")[1]) if "." in s else 0
    return f"{x:.{digits}f}" == s


print(f"{'위치':<18}{'설명':<40}{'양측':>11}{'단측':>11}  판정")
print("-" * 96)
bad = []
for loc, desc, (a, n1), (c, n2), doc in CASES:
    b, d = n1 - a, n2 - c
    p2, pg, pl = two(a, b, c, d), one_greater(a, b, c, d), one_less(a, b, c, d)
    p1 = min(pg, pl)
    if close(p2, doc):
        verd = "★일치(양측)★"
    elif close(p1, doc):
        verd = "★일치(단측)★"
    else:
        verd = f"★불일치 — 문서 {doc}★"
        bad.append((loc, desc, doc, p2, p1))
    print(f"{loc:<18}{desc:<40}{p2:>11.4g}{p1:>11.4g}  {verd}")

print()
if bad:
    print(f"★불일치 {len(bad)}건★")
    for loc, desc, doc, p2, p1 in bad:
        print(f"  {loc} {desc}\n     문서 {doc} · 양측 {p2:.6g} · 단측 {p1:.6g}")
else:
    print("★전부 일치★")
