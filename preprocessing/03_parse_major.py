"""주요사항보고서 598건을 events / corrections 로 적재한다.

DART XML 이라 값이 `<TE>`/`<TU>` 에 있다 (lib/dart.py 참고).
subtype 은 manifest 가 비어 있어 report_nm 에서 파싱한 값이 documents 에 이미 있다.

    python preprocessing/03_parse_major.py
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.dart import (  # noqa: E402
    aunit_date, correction_items, correction_target_date, extract_pairs, first, parse, text_of,
)
from lib.sqlio import UPSERT_CORRECTION  # noqa: E402
from lib.paths import DB_PATH, corpus_root, setup_stdout  # noqa: E402

setup_stdout()

# subtype -> event_category. 질의는 28종 이름을 다 알지 못한다.
CATEGORY = {
    "유상증자결정": "자금조달", "무상증자결정": "자금조달",
    "전환사채권발행결정": "자금조달", "교환사채권발행결정": "자금조달",
    "상각형조건부자본증권발행결정": "자금조달",
    "자본으로인정되는채무증권발행결정": "자금조달",
    "감자결정": "지배구조", "회사합병결정": "지배구조", "회사분할결정": "지배구조",
    "회사분할합병결정": "지배구조", "주식교환ㆍ이전결정": "지배구조",
    "자기주식취득결정": "자기주식", "자기주식처분결정": "자기주식",
    "자기주식취득신탁계약체결결정": "자기주식", "자기주식취득신탁계약해지결정": "자기주식",
    "자기전환사채매도결정": "자기주식", "제3자의전환사채매수선택권행사": "자기주식",
    "타법인주식및출자증권양수결정": "자산거래", "타법인주식및출자증권양도결정": "자산거래",
    "유형자산양수결정": "자산거래", "유형자산양도결정": "자산거래",
    "영업양수결정": "자산거래",
}

# 대표 금액을 뽑을 라벨 우선순위. 앞에서 맞으면 멈춘다.
AMOUNT_LABELS = [
    ("취득예정금액", "보통주식"), ("처분예정금액", "보통주식"),
    ("사채의권면", "총액"), ("계약금액",), ("양수금액",), ("양도금액",),
    ("취득금액",), ("처분금액",), ("발행금액",), ("자본감소",),
    ("취득예정금액",), ("처분예정금액",),
]
# 대표 일자. AUNIT 코드가 있으면 그걸 우선한다 (AUNITVALUE 가 정규화 값).
DATE_AUNITS = ("ACQ_DATE", "SEL_DATE", "DEC_DATE", "DRC_DT", "BSH_DATE", "PYM_DT")
DATE_LABELS = [("취득결정일",), ("처분결정일",), ("이사회결의일",), ("결정일",),
               ("계약일",), ("해지결정일",), ("신탁계약해지",), ("납입일",), ("발행일",)]
PURPOSE_LABELS = [("취득목적",), ("처분목적",), ("자금조달의목적",), ("양수목적",), ("합병의목적",)]


FUND_PURPOSE_KEYS = ("시설자금", "영업양수자금", "운영자금", "채무상환자금",
                     "타법인증권취득자금", "기타자금")


def sum_fund_purpose(pairs):
    """유상증자·사채발행은 대표 금액 필드가 없고 '자금조달의 목적'이 항목별로 쪼개져 있다.

    합계를 조달금액으로 본다.
    총계 = 신주수 x 발행가액 과 일치하는 것으로 검산했다
    (레인보우로보틱스 20230103000001: 28,982,080,000 + 30,000,000,000
     = 1,940,200주 x 30,400원 = 58,982,080,000).

    항목이 rowspan 으로 묶여 있어 두 번째 행부터는 부모 라벨('자금조달의 목적')이
    사라진다. 그래서 부모를 요구하지 않고 항목 이름으로만 찾는다.
    """
    total, hit = 0, 0
    for p in pairs:
        flat = p.label.replace(" ", "")
        if "(원)" not in flat:
            continue
        if any(k in flat for k in FUND_PURPOSE_KEYS) and p.num is not None:
            total += p.num
            hit += 1
    return (total, "자금조달의 목적 합계") if hit else (None, None)


def pick_amount(pairs):
    for keys in AMOUNT_LABELS:
        p = first(pairs, *keys)
        if p and p.num is not None:
            return p.num, p.label
    return sum_fund_purpose(pairs)


def pick_date(pairs):
    d = aunit_date(pairs, *DATE_AUNITS)
    if d:
        return d
    for keys in DATE_LABELS:
        p = first(pairs, *keys)
        if p:
            v = (p.aunitvalue or "").strip()
            if len(v) == 8 and v.isdigit():
                return f"{v[:4]}-{v[4:6]}-{v[6:]}"
    return None


def pick_text(pairs, table):
    for keys in table:
        p = first(pairs, *keys)
        if p:
            return p.value
    return None


def run(con: sqlite3.Connection, root: Path) -> int:
    docs = con.execute(
        "SELECT doc_id, rcept_no, rcept_dt, corp_code, corp_name, doc_subtype, "
        "is_correction, file_path FROM documents WHERE doc_group='major' ORDER BY rcept_no"
    ).fetchall()
    sectors = dict(con.execute("SELECT corp_code, sector FROM companies").fetchall())
    print(f"주요사항보고서 {len(docs)}건\n")

    ev, corr, items, errors = [], [], [], []
    cat_c, diff_c = Counter(), Counter()

    for doc_id, rcept_no, rcept_dt, corp_code, corp_name, subtype, is_corr, fpath in docs:
        files = sorted((root / fpath).glob("*.xml"))
        if not files:
            errors.append((doc_id, "xml 없음")); continue
        try:
            r = parse(files[0])
            pairs = extract_pairs(r)
        except Exception as e:
            errors.append((doc_id, f"{type(e).__name__}: {e}")); continue

        cat = CATEGORY.get(subtype, "기타")
        cat_c[cat] += 1
        amount, amount_label = pick_amount(pairs)

        payload = {"raw": {p.label: p.value for p in pairs if p.value not in ("", "-")}}
        ev.append((
            doc_id, rcept_no, rcept_dt, corp_code, corp_name, sectors.get(corp_code),
            "major", subtype, cat, pick_date(pairs),
            subtype, None, None, pick_text(pairs, PURPOSE_LABELS), None,
            amount, "원", amount_label, None, None, None,
            None, None, None, None,
            int(bool(is_corr)), json.dumps(payload, ensure_ascii=False),
        ))

        if is_corr:
            # 문서 순서 그대로 이어야 라벨 바로 뒤의 날짜를 잡는다.
            # 태그별로 따로 모으면 라벨과 값이 갈라져 33%밖에 안 붙는다.
            flat = re.sub(r"\s+", " ", "".join(r.itertext()))
            diffs = correction_items(r)
            diff_c[bool(diffs)] += 1
            corr.append((
                rcept_no, correction_target_date(flat), None,
                pick_text(pairs, [("정정사유",)]),
                int(bool(diffs)), None if diffs else "no_comparison_table",
            ))
            for i, d in enumerate(diffs):
                items.append((rcept_no, i, d["item"], d["before"], d["after"], d.get("reason")))

    con.execute("DELETE FROM events WHERE doc_group='major'")
    con.executemany(
        """INSERT OR REPLACE INTO events
           (doc_id, rcept_no, rcept_dt, corp_code, corp_name, sector, doc_group, doc_subtype,
            event_category, event_date, title, counterparty, region, reason, note,
            amount, amount_unit, amount_label, base_amount, ratio, ratio_base,
            period_start, period_end, reserved_until, reserved_reason,
            is_correction, fields_json)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", ev)
    con.executemany(
        UPSERT_CORRECTION, corr)
    # 재실행 시 항목 수가 줄면 이전 seq 가 남는다. rcept_no 단위로 지우고 넣는다.
    con.executemany("DELETE FROM correction_items WHERE rcept_no=?",
                    [(r[0],) for r in corr] if corr else [])
    con.executemany(
        """INSERT OR REPLACE INTO correction_items
           (rcept_no, seq, item, before, after, reason) VALUES (?,?,?,?,?,?)""", items)
    con.commit()

    print(f"events           {len(ev):>5}건  실패 {len(errors)}건")
    for e in errors[:5]:
        print(f"    {e}")
    print(f"corrections      {len(corr):>5}건  대비표 {diff_c[True]} / 없음 {diff_c[False]}")
    print(f"correction_items {len(items):>5}건")
    print(f"\nevent_category   {dict(cat_c)}")
    print("\n주의: corrections 를 다시 채웠다. 06_corrections.py 를 이어서 실행할 것.")
    print("      체인(corrects_rcept_no·chain_root)과 is_latest 는 06 이 계산한다.")

    return len(errors)


def verify(con) -> int:
    fail = 0
    q = lambda s, *a: con.execute(s, a).fetchall()  # noqa: E731

    n = q("SELECT count(*) FROM events WHERE doc_group='major'")[0][0]
    print(f"\n=== events (major) {n}건 ===")
    if n != 598:
        print("  FAIL: 598건이어야 한다"); fail += 1

    print("\n=== 자금조달 유형 (골드셋 Q4) ===")
    for sub in ("유상증자결정", "전환사채권발행결정", "신주인수권부사채권발행결정",
                "교환사채권발행결정", "상각형조건부자본증권발행결정"):
        c = q("SELECT count(*) FROM events WHERE doc_subtype=?", sub)[0][0]
        mark = "  <- 코퍼스에 없음. 질의 시 한계 고지 대상" if c == 0 else ""
        print(f"  {sub:<24} {c:>4}건{mark}")

    print("\n=== 상위 subtype 채움률 ===")
    for sub, tot in q("SELECT doc_subtype, count(*) FROM events WHERE doc_group='major' "
                      "GROUP BY 1 ORDER BY 2 DESC LIMIT 6"):
        parts = []
        for col in ("event_date", "amount", "reason"):
            c = q(f"SELECT count(*) FROM events WHERE doc_subtype=? AND {col} IS NOT NULL", sub)[0][0]
            parts.append(f"{col} {c/tot:.0%}")
        print(f"  {sub:<26} {tot:>4}건  " + " / ".join(parts))

    print("\n=== 정정 (major 173건) ===")
    tot = q("SELECT count(*) FROM corrections c JOIN documents d USING(rcept_no) "
            "WHERE d.doc_group='major'")[0][0]
    ok = q("SELECT count(*) FROM corrections c JOIN documents d USING(rcept_no) "
           "WHERE d.doc_group='major' AND c.diff_available=1")[0][0]
    dt = q("SELECT count(*) FROM corrections c JOIN documents d USING(rcept_no) "
           "WHERE d.doc_group='major' AND c.corrects_rcept_dt IS NOT NULL")[0][0]
    print(f"  정정 {tot}건 / 대비표 {ok}건 ({ok/tot:.0%}) / 대상제출일 {dt}건 ({dt/tot:.0%})")
    if tot != 173 or ok != 173:
        print("  FAIL: major 정정 173건 전부 대비표를 가져야 한다"); fail += 1

    print("\n=== 표본 ===")
    for r in q("SELECT corp_name, doc_subtype, event_date, amount, amount_label "
               "FROM events WHERE doc_group='major' AND amount IS NOT NULL "
               "ORDER BY amount DESC LIMIT 4"):
        print(f"  {r[0]:<14} {r[1]:<22} {r[2]}  {r[3]:>18,}원  ({r[4]})")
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
