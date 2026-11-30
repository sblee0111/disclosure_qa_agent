"""단위 표 판정 규칙을 정기공시 전수로 재본다. `lib/table.is_unit_table` 의 근거.

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다


**이 스크립트가 저장소에 없어서 지적을 받았다.** 핵심 분류 규칙을 길이에서
문장종결로 바꿨는데, 그 판단을 만든 측정을 재실행할 방법이 문서의 표 하나뿐이었다.
상한이나 규칙을 다시 건드릴 때 여기서 재검증한다.

두 손실의 성격이 다르다. **대칭이 아니다.**

    단위 표를 놓침   else 로 빠져 1x1 데이터 표 블록이 된다.
                     텍스트는 남고 **단위 결합만 깨진다**.
    본문을 오인      블록이 안 만들어지고 `pending_unit` 으로 삼켜진다.
                     **문장이 청크에서 사라진다.** 이쪽이 더 나쁘다.

후보(1행 1셀 + `UNIT_RE`, 각주 제외) 전부에 규칙을 나란히 걸고, 두 규칙이
갈리는 셀을 직접 찍어본다. **정답 라벨이 없으므로 차집합을 눈으로 보는 것이
유일한 검증이다** — cap 40 을 접은 것도, 여분 규칙을 접은 것도 그렇게 판단했다.

    python analysis/d04_unit_rule_census.py
    python analysis/d04_unit_rule_census.py --diff sentence_end residual10
    python analysis/d04_unit_rule_census.py --limit 250 --show 30

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다
"""

from __future__ import annotations

import argparse
import collections
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "preprocessing"))

from lib import table as T  # noqa: E402
from lib.dart import parse  # noqa: E402
from lib.paths import DB_PATH, corpus_root, setup_stdout  # noqa: E402

# `_SENTENCE_END` 의 두 대안. 각각 몇 건을 단독으로 잡는지 따로 센다.
ENDING = re.compile(r"(니다|습니다|입니다|됩니다)\s*[.。]?\s*$")   # 한국어 종결어미
PERIOD = re.compile(r"[.。]\s*$")                                  # 마침표만

# 단위 표기 앞뒤에 흔히 붙는 장식. 잔여 텍스트를 셀 때 이건 내용이 아니다.
_DECOR = re.compile(r"[\[\]()（）<>《》\s:：,，.·\-~/|]+")


def residual(txt: str, m: re.Match) -> str:
    """단위 표기를 지우고 남는 **내용** 문자.

    `[기준일 : 2023. 3. 31] (단위 : 백만원)` 은 잔여가 `기준일20230331` 이다.
    괄호·콜론·마침표는 장식이라 빼고 센다 — 안 빼면 날짜 라벨이 본문으로 몰린다.
    """
    return _DECOR.sub("", txt[:m.start()] + txt[m.end():])


def rules(txt: str, m: re.Match) -> dict[str, bool]:
    """규칙별 '단위 표로 인정하는가'. True = 단위 표."""
    L = len(txt)
    prefix = txt[:m.start()].strip()
    slack = L - (m.end() - m.start())
    res = residual(txt, m)
    end_before = bool(ENDING.search(prefix) or PERIOD.search(prefix))
    # 매치 **뒤**가 문장으로 끝나는 경우. '...추정치는 1,707,235(단위: t)입니다.'
    end_after = bool(ENDING.search(txt[m.end():].strip()))
    return {
        "cap40": L <= 40,
        "cap60": L <= 60,
        "cap80": L <= 80,
        "slack40": slack <= 40,
        # 현재 채택된 규칙 (lib/table.py)
        "sentence_end": (not end_before) and L <= 80,
        # 친구 제안 — 단위 표기를 지우고 남는 게 10자 이상이면 본문
        "residual10": len(res) < 10,
        "residual16": len(res) < 16,
        # 문장종결 + 접미까지 (위 3건 같은 후치 종결을 잡는다)
        "sent_both": (not end_before) and (not end_after) and L <= 80,
        # 후보안: 문장종결(양쪽) 이거나 잔여가 짧으면 인정
        "sent_both_or_short": ((not end_before) and (not end_after) and L <= 80)
                              or len(res) < 10,
    }


ORDER = ["cap40", "cap60", "cap80", "slack40", "sentence_end",
         "residual10", "residual16", "sent_both", "sent_both_or_short"]

# lib/table.is_unit_table 이 실제로 쓰는 규칙. 아래에서 일치를 확인한다.
ADOPTED = "sent_both"


def old_unit(tbl) -> bool:
    """규칙을 바꾸기 전의 판정. `TD`/`TH` 만, `.//` 로 훑는다.

    `TE`/`TU` 를 몰라서 놓치던 것이 아래 '새 후보' 다.
    """
    trs = tbl.findall(".//TR")
    cells = tbl.findall(".//TD") + tbl.findall(".//TH")
    return len(trs) == 1 and len(cells) == 1 and bool(T.UNIT_RE.search(T.cell_text(cells[0])))


def candidates(root):
    """길이·문장 가드를 **빼고** '1행 1셀 + UNIT_RE' 만 통과시킨 후보.

    각주(`※`, `주)`)는 어느 규칙에서도 단위 표가 아니므로 여기서 뺀다.
    """
    for tbl in root.iter("TABLE"):
        cell = T.single_cell(tbl)
        if cell is None:
            continue
        txt = T.cell_text(cell)
        m = T.UNIT_RE.search(txt)
        if not m:
            continue
        if txt.startswith("※") or txt.startswith("주)"):
            continue
        yield tbl, cell, txt, m


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--diff", nargs=2, metavar=("A", "B"),
                    help="두 규칙이 갈리는 셀을 찍는다")
    ap.add_argument("--limit", type=int, default=None, help="문서 수 제한 (표본)")
    ap.add_argument("--show", type=int, default=15)
    ap.add_argument("--worst", metavar="RULE",
                    help="그 규칙이 **인정한** 셀을 잔여 길이 내림차순으로 찍는다. "
                         "'아직 삼켜지는 본문' 이 남았는지 보는 용도")
    args = ap.parse_args()

    setup_stdout()
    root_dir = corpus_root()
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT file_path FROM documents WHERE doc_group='periodic' "
        "AND body_source='xml' ORDER BY rcept_no").fetchall()
    if args.limit:
        rows = rows[:args.limit]

    # 규칙별 [기존검출을 버림, 새후보를 인정, 새후보를 버림, 전체 인정]
    stat = {k: [0, 0, 0, 0] for k in ORDER}
    n_old = n_new = row_gain = 0
    tag_new: dict[str, int] = {}
    only_ending = only_period = both_end = 0
    a_not_b: list[str] = []
    b_not_a: list[str] = []
    worst: list[tuple[int, str]] = []
    drift: list[str] = []

    for i, r in enumerate(rows):
        files = sorted((root_dir / r["file_path"]).glob("*.xml"))
        if not files:
            continue
        for tbl, cell, txt, m in candidates(parse(files[0])):
            old = old_unit(tbl)
            n_old += old
            n_new += (not old)
            if not old:
                tag_new[cell.tag] = tag_new.get(cell.tag, 0) + 1
                if len(tbl.findall(".//TR")) != 1:
                    row_gain += 1

            prefix = txt[:m.start()].strip()
            e, p = bool(ENDING.search(prefix)), bool(PERIOD.search(prefix))
            if e and p:
                both_end += 1
            elif e:
                only_ending += 1
            elif p:
                only_period += 1

            res = rules(txt, m)
            # **이 스크립트가 lib 에서 흘러내리는 것을 막는다.** 규칙을 lib 에서만
            # 고치고 여기를 안 고치면 표는 그대로인데 코드는 달라진다 — 그러면
            # 이 파일이 근거 노릇을 못 한다.
            if T.is_unit_table(tbl) != res[ADOPTED]:
                drift.append(txt)

            for k, ok in res.items():
                s = stat[k]
                s[3] += ok
                if old and not ok:
                    s[0] += 1
                elif not old:
                    s[1 if ok else 2] += 1

            if args.worst and res.get(args.worst):
                worst.append((len(residual(txt, m)), txt))

            if args.diff:
                a, b = args.diff
                if res[a] and not res[b]:
                    a_not_b.append(txt)
                elif res[b] and not res[a]:
                    b_not_a.append(txt)

        if (i + 1) % 250 == 0:
            print(f"  ... {i + 1}/{len(rows)}", flush=True)

    print(f"\n문서 {len(rows):,}건")
    print(f"  기존 검출(TD/TH)      {n_old:,}")
    print(f"  새 후보(TE/TU)        {n_new:,}   {dict(sorted(tag_new.items()))}")
    print(f"  own_rows 로 늘어난 것 {row_gain}건")

    print(f"\n{'규칙':>20}{'기존탈락':>10}{'새것유지':>10}{'본문제거':>10}{'최종인정':>10}")
    for k in ORDER:
        s = stat[k]
        mark = "  <- 채택 (lib/table.py)" if k == ADOPTED else ""
        print(f"{k:>20}{s[0]:>10,}{s[1]:>10,}{s[2]:>10,}{s[3]:>10,}{mark}")

    if drift:
        print(f"\n!! lib/table.is_unit_table 과 이 스크립트의 {ADOPTED} 가 "
              f"{len(drift):,}건에서 갈린다. 둘 중 하나가 낡았다.")
        for t in drift[:args.show]:
            print(f"  | {t[:110]}")
    else:
        print(f"\nlib/table.is_unit_table == {ADOPTED}  (전 후보 일치)")

    print(f"\n_SENTENCE_END 두 대안 — 종결어미만 {only_ending:,} / "
          f"마침표만 {only_period:,} / 둘 다 {both_end:,}")

    if args.diff:
        a, b = args.diff
        print(f"\n[{a} 는 인정, {b} 는 버림] {len(a_not_b):,}건")
        for t in a_not_b[:args.show]:
            print(f"  | {len(t):>3}자 {t[:110]}")
        print(f"\n[{b} 는 인정, {a} 는 버림] {len(b_not_a):,}건")
        for t in b_not_a[:args.show]:
            print(f"  | {len(t):>3}자 {t[:110]}")

    if args.worst:
        worst.sort(key=lambda x: -x[0])
        print(f"\n[{args.worst} 가 인정한 것 — 잔여 길이 상위] 총 {len(worst):,}건")
        for n, t in worst[:args.show]:
            print(f"  | 잔여{n:>3} {len(t):>3}자 {t[:110]}")
        hist = collections.Counter(min(n // 5 * 5, 40) for n, _ in worst)
        print("  잔여 길이 분포(5자 구간, 40+ 는 합침):",
              {k: hist[k] for k in sorted(hist)})

    conn.close()


if __name__ == "__main__":
    main()
