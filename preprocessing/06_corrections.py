"""정정 체인을 구성하고 is_latest 를 확정한다.

    corrections.corrects_rcept_no / chain_root_rcept_no / chain_depth / chain_root_available
    documents.is_latest  (events.is_latest / holdings.is_latest 에 반영)

**is_latest 정의 — 정정 체인 기준.** 자기 체인(원본 + 그 정정들)의 최신 접수본만 1.
정정된 적 없는 문서는 항상 1.

기수(base_year, base_month) 기준으로 잡으면 안 된다. base_* 는 periodic 에만
채워져 있고 major·exchange·holding 은 전부 NULL 이라, 한 기업의 모든 계약 공시가
한 버킷으로 묶여 최근 1건만 남는다 (실측 손실: 정형 3,150건 중 2,973건).

**연결 키는 접수번호가 아니라 '정정 대상 제출일'이다.** 본문 텍스트에 원 접수번호가
있는 건 전수 1,004건 중 1건뿐이다.

periodic 정정 159건의 헤더는 여기서 직접 읽는다. 05_parse_periodic 을 기다리면
is_latest 가 A 쪽 list_filings 를 계속 막는다 — 본문 청킹과 달리 정정 헤더는
문서 앞부분만 보면 된다.

    python preprocessing/06_corrections.py
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.dart import correction_items, correction_target_date, parse  # noqa: E402
from lib.sqlio import UPSERT_CORRECTION  # noqa: E402
from lib.paths import DB_PATH, corpus_root, setup_stdout  # noqa: E402

setup_stdout()


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.replace(" ", ""), b.replace(" ", "")).ratio()


def fill_periodic_corrections(con, root: Path) -> int:
    """periodic 정정의 대상제출일·대비표를 채운다.

    이미 있어도 다시 채운다. 파서가 고쳐졌을 때 옛 결과가 남으면 안 된다
    (실측: 대비표 오인 수집으로 120,416 항목이 남아 있었다).
    """
    todo = con.execute(
        "SELECT rcept_no, file_path, body_source FROM documents "
        "WHERE doc_group='periodic' AND is_correction=1"
    ).fetchall()
    if not todo:
        return 0

    rows, items = [], []
    for rcept_no, fpath, body in todo:
        if body != "xml":
            # 본문이 PDF 라 대비표를 확인할 수 없다 (KB금융·한화오션 2건)
            rows.append((rcept_no, None, None, None, 0, "source_format"))
            continue
        files = sorted((root / fpath).glob("*.xml"))
        if not files:
            rows.append((rcept_no, None, None, None, 0, "source_format"))
            continue
        r = parse(files[0])
        flat = re.sub(r"\s+", " ", "".join(r.itertext())[:400_000])
        diffs = correction_items(r)
        rows.append((rcept_no, correction_target_date(flat), None, None,
                     int(bool(diffs)), None if diffs else "no_comparison_table"))
        for i, d in enumerate(diffs):
            items.append((rcept_no, i, d["item"], d["before"], d["after"], d.get("reason")))

    con.executemany(
        UPSERT_CORRECTION, rows)
    con.executemany("DELETE FROM correction_items WHERE rcept_no=?",
                    [(r[0],) for r in rows] if rows else [])
    con.executemany(
        """INSERT OR REPLACE INTO correction_items
           (rcept_no, seq, item, before, after, reason) VALUES (?,?,?,?,?,?)""", items)
    con.commit()
    return len(rows)


def resolve_targets(con) -> tuple[dict, Counter]:
    """정정 -> 대상 문서를 확정한다. rcept_no -> 대상 rcept_no."""
    docs = {r[0]: r for r in con.execute(
        "SELECT rcept_no, rcept_dt, corp_code, doc_group, doc_subtype, report_nm, "
        "is_correction, base_year, base_month FROM documents").fetchall()}

    by_key = defaultdict(list)          # (corp, group, rcept_dt) -> docs
    by_period = defaultdict(list)       # (corp, group, base_year, base_month) -> docs
    for d in docs.values():
        by_key[(d[2], d[3], d[1])].append(d)
        if d[7]:
            by_period[(d[2], d[3], d[7], d[8])].append(d)

    min_dt = min(d[1] for d in docs.values())
    corr = con.execute("SELECT rcept_no, corrects_rcept_dt FROM corrections").fetchall()

    target, stat = {}, Counter()
    for rcept_no, dt in corr:
        me = docs.get(rcept_no)
        if me is None:
            stat["문서 없음"] += 1
            continue

        cands = []
        if dt:
            cands = [c for c in by_key.get((me[2], me[3], dt), []) if c[0] != rcept_no]

        if not cands and dt and dt < min_dt:
            stat["대상이 수집 시작일 이전"] += 1
            continue

        if not cands:
            # 대상제출일을 못 읽었거나(본문 PDF) 그 날짜에 문서가 없는 경우.
            # periodic 은 기수가 의미 있으므로 같은 기수의 직전 접수본으로 잇는다.
            if me[7]:
                same = [c for c in by_period.get((me[2], me[3], me[7], me[8]), [])
                        if c[0] != rcept_no and c[1] <= me[1]]
                if same:
                    prev = max(same, key=lambda c: (c[1], c[0]))
                    target[rcept_no] = prev[0]
                    stat["기수 폴백"] += 1
                    continue
            stat["대상 못 찾음"] += 1
            continue

        if len(cands) == 1:
            target[rcept_no] = cands[0][0]
            stat["단일 후보"] += 1
            continue

        # 복수 후보: 같은 subtype -> report_nm 유사도 -> 원본 우선
        best = max(cands, key=lambda c: (
            c[4] == me[4],
            similarity(c[5], me[5]),
            not c[6],
        ))
        target[rcept_no] = best[0]
        stat["복수 후보 해소"] += 1

    return target, stat


def build_chains(con, target: dict) -> tuple[dict, dict, dict]:
    """루트·깊이·루트 존재 여부를 계산한다."""
    docs = {r[0]: r for r in con.execute(
        "SELECT rcept_no, rcept_dt, is_correction FROM documents").fetchall()}

    root_of, depth_of = {}, {}
    for rcept_no in docs:
        seen, cur, d = {rcept_no}, rcept_no, 0
        while cur in target:
            nxt = target[cur]
            if nxt in seen or nxt not in docs:
                break
            seen.add(nxt)
            cur, d = nxt, d + 1
        root_of[rcept_no] = cur
        depth_of[rcept_no] = d

    # 루트가 원본(정정 아님)이면 체인 전체가 코퍼스 안에 있다
    root_available = {r: int(docs[root_of[r]][2] == 0) for r in docs}
    return root_of, depth_of, root_available


def run(con: sqlite3.Connection, root: Path) -> int:
    n = fill_periodic_corrections(con, root)
    if n:
        print(f"periodic 정정 헤더 {n}건 채움\n")

    target, stat = resolve_targets(con)
    print("=== 정정 -> 대상 연결 ===")
    tot = sum(stat.values())
    for k, v in stat.most_common():
        print(f"  {k:<22} {v:>5}  ({v/tot:.0%})")
    print(f"  연결 확정 {len(target)}/{tot} ({len(target)/tot:.0%})")

    root_of, depth_of, avail = build_chains(con, target)

    # is_latest: 체인별 최신 접수본만 1
    docs = con.execute("SELECT rcept_no, rcept_dt FROM documents").fetchall()
    latest_of = {}
    for rcept_no, rcept_dt in docs:
        r = root_of[rcept_no]
        cur = latest_of.get(r)
        if cur is None or (rcept_dt, rcept_no) > cur[0]:
            latest_of[r] = ((rcept_dt, rcept_no), rcept_no)

    is_latest = {r: int(latest_of[root_of[r]][1] == r) for r, _ in docs}

    con.executemany("UPDATE documents SET is_latest=? WHERE rcept_no=?",
                    [(v, k) for k, v in is_latest.items()])
    con.executemany(
        """UPDATE corrections SET corrects_rcept_no=?, chain_root_rcept_no=?,
           chain_depth=?, chain_root_available=? WHERE rcept_no=?""",
        [(target.get(r), root_of[r], depth_of[r], avail[r], r)
         for r, in con.execute("SELECT rcept_no FROM corrections").fetchall()])
    con.execute("UPDATE events SET is_latest=(SELECT is_latest FROM documents d "
                "WHERE d.rcept_no=events.rcept_no)")
    con.execute("UPDATE holdings SET is_latest=(SELECT is_latest FROM documents d "
                "WHERE d.rcept_no=holdings.rcept_no)")
    con.commit()

    print(f"\n=== 체인 ===")
    dc = Counter(depth_of[r] for r in depth_of if depth_of[r] > 0)
    print(f"  깊이 1(원본 직결) {dc[1]}  /  2단계 이상 {sum(v for k, v in dc.items() if k >= 2)}")
    av = Counter(avail[r] for r, in con.execute("SELECT rcept_no FROM corrections"))
    print(f"  체인 최상위가 코퍼스에 있음 {av[1]} / 없음 {av[0]}")
    print(f"  is_latest=1  {sum(is_latest.values()):,} / {len(is_latest):,}")
    return 0


def verify(con) -> int:
    fail = 0
    q = lambda s, *a: con.execute(s, a).fetchall()  # noqa: E731

    print("\n=== is_latest 분포 ===")
    for g, tot, lat in q("SELECT doc_group, count(*), sum(is_latest) FROM documents "
                         "GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  {g:<10} {lat:>5} / {tot:<5} ({lat/tot:.0%})")

    print("\n=== 정형은 대부분 살아 있어야 한다 (기수 기준이면 96% 가 죽는다) ===")
    for g, want_min in (("exchange", 0.5), ("major", 0.5), ("holding", 0.8)):
        lat, tot = q("SELECT sum(is_latest), count(*) FROM documents WHERE doc_group=?", g)[0]
        ok = lat / tot >= want_min
        fail += not ok
        print(f"  {'OK  ' if ok else 'FAIL'} {g:<10} {lat}/{tot} ({lat/tot:.0%})")

    print("\n=== 골드셋 Q-kb-latest-annual-2025 ===")
    rows = q("SELECT rcept_no, rcept_dt, is_correction, is_latest, body_source FROM documents "
             "WHERE corp_name='KB금융' AND doc_group='periodic' AND base_year=2025 "
             "AND doc_subtype='annual' ORDER BY rcept_dt")
    for r in rows:
        print(f"  {r[1]}  {r[0]}  정정={r[2]}  is_latest={r[3]}  body={r[4]}")
    latest = [r for r in rows if r[3] == 1]
    ok = len(latest) == 1 and latest[0][0] == "20260619000667"
    fail += not ok
    print(f"  {'OK  ' if ok else 'FAIL'} 최신본이 20260619000667 단일이어야 한다")

    print("\n=== 골드셋 Q2-hanwha-aero-2026q1 (원본, 그 기수 유일) ===")
    r = q("SELECT rcept_no, is_latest, body_source FROM documents WHERE corp_name='한화에어로스페이스' "
          "AND doc_group='periodic' AND base_year=2026 AND base_month=3")
    for x in r:
        print(f"  {x[0]}  is_latest={x[1]}  body={x[2]}")
    ok = len(r) == 1 and r[0][1] == 1
    fail += not ok
    print(f"  {'OK  ' if ok else 'FAIL'} 유일 문서이고 is_latest=1")

    print("\n=== 골드셋 Q5 — LG에너지솔루션 해지 (is_latest 로 조회되는가) ===")
    rows = q("SELECT rcept_no, amount, is_latest FROM events WHERE corp_name='LG에너지솔루션' "
             "AND doc_subtype='단일판매공급계약해지' ORDER BY rcept_no")
    for r in rows:
        print(f"  {r[0]}  {r[1]:>18,}원  is_latest={r[2]}")
    ok = len(rows) == 2 and all(r[2] == 1 for r in rows)
    fail += not ok
    print(f"  {'OK  ' if ok else 'FAIL'} 해지 2건이 모두 조회 가능해야 한다")

    print("\n=== 체인 2단계 이상 표본 ===")
    for r in q("SELECT c.rcept_no, d.corp_name, c.corrects_rcept_no, c.chain_root_rcept_no, "
               "c.chain_depth, c.chain_root_available FROM corrections c "
               "JOIN documents d USING(rcept_no) WHERE c.chain_depth >= 2 "
               "ORDER BY c.chain_depth DESC LIMIT 4"):
        print(f"  {r[1]:<14} {r[0]} -> {r[2]} ... 루트 {r[3]} (깊이 {r[4]}, 루트존재 {r[5]})")

    print("\n=== 체인 컬럼 완전성 (파서 재실행에 지워지지 않았는가) ===")
    n, rt, dp = q("SELECT count(*), count(chain_root_rcept_no), count(chain_depth) "
                  "FROM corrections")[0]
    ok = rt == n and dp == n
    fail += not ok
    print(f"  {'OK  ' if ok else 'FAIL'} chain_root {rt}/{n}  chain_depth {dp}/{n}")
    if not ok:
        print("  02·03·04 를 06 뒤에 다시 돌리면 이 값이 준다. 06 을 다시 실행할 것.")

    print("\n=== 대비표 없는 정정 (한계 고지 대상) ===")
    for r in q("SELECT c.rcept_no, d.corp_name, d.report_nm, c.diff_missing_reason, d.body_source "
               "FROM corrections c JOIN documents d USING(rcept_no) WHERE c.diff_available=0"):
        print(f"  {r[1]:<12} {r[0]}  {r[2][:26]:<26} {r[3]}  body={r[4]}")
    return fail


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--db", type=Path, default=DB_PATH)
    a = ap.parse_args()
    con = sqlite3.connect(a.db)
    con.execute("PRAGMA foreign_keys = ON")
    try:
        fail = run(con, corpus_root()) if not a.verify else 0
        fail += verify(con)
    finally:
        con.close()
    print("\n" + ("검증 통과 — 실패 0건" if fail == 0 else f"검증 실패 {fail}건"))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
