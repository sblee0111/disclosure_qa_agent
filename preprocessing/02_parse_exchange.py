"""거래소공시 1,469건을 events / corrections 로 적재한다.

analysis/b03 의 정규화기를 이관하면서 공용 lib 로 바꿨다.

**거래소공시는 HTML 이다.** 확장자는 .xml 이지만 내용이 HTML 이고,
전수 1,469건이 `<meta charset="euc-kr">` 로 거짓 선언돼 있다.
바이트를 UTF-8 로 먼저 디코딩해서 넘겨야 한다.

이 스크립트가 쓰는 것
    events           4 subtype, typed field
    corrections      exchange 정정 631건의 '문서 자체 사실'
    correction_items 정정전/정정후 대비표

쓰지 않는 것
    corrections.corrects_rcept_no / chain_root / chain_depth
    documents.is_latest
    -> 체인 구성은 06_corrections.py 가 전 그룹을 모아서 한다

    python preprocessing/02_parse_exchange.py
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.sqlio import UPSERT_CORRECTION  # noqa: E402
from lib.paths import DB_PATH, corpus_root, setup_stdout  # noqa: E402
from lib.text import contains_all, decode_disclosure, norm_label  # noqa: E402

setup_stdout()

AMOUNT = re.compile(r"^-?[\d,]+$")
DATE = re.compile(r"(20\d{2})\s*[-.년]\s*(\d{1,2})\s*[-.월]\s*(\d{1,2})")
# 관련공시: '2024-10-15 단일판매ㆍ공급계약체결 2023-02-02 투자판단 관련 주요경영사항'
RELATED = re.compile(r"(20\d{2})-(\d{2})-(\d{2})\s*([^\d]{2,40})")

# 라벨 -> events 컬럼. 번호 접두사를 뗀 정규화 라벨 기준.
FIELD_MAP = {
    "체결계약명": "title", "해지계약명": "title", "제목": "title",
    "판매ㆍ공급계약 구분": "contract_type", "판매ㆍ공급계약 해지 구분": "contract_type",
    "투자구분": "contract_type",
    "계약금액(원)": "amount", "해지금액(원)": "amount", "투자금액(원)": "amount",
    "최근매출액(원)": "base_amount", "자기자본(원)": "base_amount",
    "매출액대비(%)": "ratio", "자기자본대비(%)": "ratio",
    "계약상대": "counterparty", "회사와의 관계": "counterparty_relation",
    "판매ㆍ공급지역": "region", "투자대상": "region",
    "시작일": "period_start", "종료일": "period_end",
    "계약(수주)일자": "event_date", "해지일자": "event_date",
    "이사회결의일(결정일)": "event_date",
    "이사회결의일(결정일) 또는 사실확인일": "event_date",
    "사실발생(확인)일": "event_date", "결정일": "event_date",
    "해지 주요사유": "reason", "투자목적": "reason", "주요내용": "reason",
    "유보기한": "reserved_until", "유보사유": "reserved_reason",
    "기타 투자판단과 관련한 중요사항": "note",
    "정정일자": "correction_date",
    "정정사유": "correction_reason",
    "정정관련 공시서류": "corrects_report_nm",
    "정정관련 공시서류제출일": "corrects_rcept_dt",
    "관련공시": "related_raw", "※ 관련공시": "related_raw",
}
RATIO_BASE = {"매출액대비(%)": "매출액", "자기자본대비(%)": "자기자본"}

# subtype -> event_category. 질의는 subtype 이름을 모른다.
CATEGORY = {
    "단일판매공급계약체결": "계약",
    "단일판매공급계약해지": "계약",
    "신규시설투자등": "투자",
    "투자판단관련주요경영사항": "기타",
}

FIELDS = ("title", "contract_type", "amount", "base_amount", "ratio", "ratio_base",
          "counterparty", "counterparty_relation", "region", "period_start", "period_end",
          "event_date", "reason", "reserved_until", "reserved_reason", "note",
          "correction_date", "correction_reason", "corrects_report_nm", "corrects_rcept_dt",
          "related_raw")


def to_date(v: str | None) -> str | None:
    m = DATE.search(v or "")
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None


def to_int(v: str | None) -> int | None:
    v = (v or "").strip()
    return int(v.replace(",", "")) if AMOUNT.match(v) and v not in ("-", "") else None


def to_float(v: str | None) -> float | None:
    try:
        return float((v or "").replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def parse_related(raw: str | None) -> list[dict]:
    """'2024-10-15 단일판매ㆍ공급계약체결' -> [{"date": "20241015", "kind": "..."}]

    해지 -> 원계약 연결의 유일한 실마리다. 접수번호로는 못 붙는다
    (태그 속성의 번호는 DART 체계라 거래소공시 rcept_no 와 다르다).
    """
    out = []
    for y, m, d, kind in RELATED.findall(raw or ""):
        out.append({"date": f"{y}{m}{d}", "kind": kind.strip()})
    return out


def parse_doc(path: Path) -> tuple[dict, list[dict]]:
    """(필드 맵, 정정 대비표 항목들)"""
    soup = BeautifulSoup(decode_disclosure(path.read_bytes()), "lxml")
    fields: dict[str, object] = {}
    raw_pairs: dict[str, str] = {}
    diffs: list[dict] = []

    for t in soup.find_all("table"):
        trs = [[" ".join(c.get_text(" ", strip=True).split())
                for c in tr.find_all(["td", "th"])] for tr in t.find_all("tr")]

        # 정정 대비표 헤더는 표의 첫 행이 아니다. 실측: '4. 정정사항' 안내 행 뒤
        # 5번째 행에 온다. 그리고 '정정 전'(한 칸) 변형이 있어 공백을 무시해야 한다.
        head_i = next(
            (i for i, cells in enumerate(trs)
             if any(contains_all(c, "정정전") for c in cells)
             and any(contains_all(c, "정정후") for c in cells)),
            None,
        )
        if head_i is not None:
            for cells in trs[head_i + 1:]:
                if len(cells) >= 3:
                    diffs.append({"item": norm_label(cells[0]),
                                  "before": cells[-2], "after": cells[-1]})
            trs = trs[:head_i]   # 헤더 앞은 정정 메타라 계속 처리한다

        for cells in trs:
            cells = [c for c in cells if c]
            if len(cells) < 2:
                continue
            raw_label, value = cells[-2], cells[-1]
            label = norm_label(raw_label)
            col = FIELD_MAP.get(label)
            if not col or value in ("-", ""):
                continue
            raw_pairs.setdefault(label, value)
            if col in ("amount", "base_amount"):
                fields.setdefault(col, to_int(value))
            elif col == "ratio":
                fields.setdefault(col, to_float(value))
                fields.setdefault("ratio_base", RATIO_BASE.get(label))
            elif col in ("period_start", "period_end", "event_date",
                         "correction_date", "corrects_rcept_dt"):
                fields.setdefault(col, to_date(value))
            else:
                fields.setdefault(col, value)

    fields["_raw"] = raw_pairs
    return fields, diffs


def run(con: sqlite3.Connection, root: Path) -> int:
    docs = con.execute(
        "SELECT doc_id, rcept_no, rcept_dt, corp_code, corp_name, doc_subtype, "
        "is_correction, file_path FROM documents WHERE doc_group='exchange' ORDER BY rcept_no"
    ).fetchall()
    print(f"거래소공시 {len(docs)}건\n")

    ev_rows, corr_rows, item_rows = [], [], []
    errors = []
    cat_counter, diff_counter = Counter(), Counter()

    sectors = dict(con.execute("SELECT corp_code, sector FROM companies").fetchall())

    for doc_id, rcept_no, rcept_dt, corp_code, corp_name, subtype, is_corr, fpath in docs:
        files = sorted((root / fpath).glob("*"))
        if not files:
            errors.append((doc_id, "파일 없음"))
            continue
        try:
            f, diffs = parse_doc(files[0])
        except Exception as e:
            errors.append((doc_id, f"{type(e).__name__}: {e}"))
            continue

        cat = CATEGORY.get(subtype, "기타")
        cat_counter[cat] += 1
        related = parse_related(f.get("related_raw"))

        payload = {k: f.get(k) for k in FIELDS if k != "related_raw"}
        payload["related"] = related
        payload["raw"] = f.get("_raw", {})

        ev_rows.append((
            doc_id, rcept_no, rcept_dt, corp_code, corp_name, sectors.get(corp_code),
            "exchange", subtype, cat, f.get("event_date"),
            f.get("title"), f.get("counterparty"), f.get("region"),
            f.get("reason"), f.get("note"),
            f.get("amount"), "원", None, f.get("base_amount"),
            f.get("ratio"), f.get("ratio_base"),
            f.get("period_start"), f.get("period_end"),
            f.get("reserved_until"), f.get("reserved_reason"),
            int(bool(is_corr)), json.dumps(payload, ensure_ascii=False),
        ))

        if is_corr:
            has_diff = bool(diffs)
            diff_counter[has_diff] += 1
            corr_rows.append((
                rcept_no,
                (f.get("corrects_rcept_dt") or "").replace("-", "") or None,
                f.get("correction_date"), f.get("correction_reason"),
                int(has_diff), None if has_diff else "no_comparison_table",
            ))
            for i, d in enumerate(diffs):
                item_rows.append((rcept_no, i, d["item"], d["before"], d["after"], d.get("reason")))

    con.execute("DELETE FROM events WHERE doc_group='exchange'")
    con.executemany(
        """INSERT OR REPLACE INTO events
           (doc_id, rcept_no, rcept_dt, corp_code, corp_name, sector, doc_group, doc_subtype,
            event_category, event_date, title, counterparty, region, reason, note,
            amount, amount_unit, amount_label, base_amount, ratio, ratio_base,
            period_start, period_end, reserved_until, reserved_reason,
            is_correction, fields_json)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", ev_rows)
    con.executemany(
        UPSERT_CORRECTION, corr_rows)
    # 재실행 시 항목 수가 줄면 이전 seq 가 남는다. rcept_no 단위로 지우고 넣는다.
    con.executemany("DELETE FROM correction_items WHERE rcept_no=?",
                    [(r[0],) for r in corr_rows] if corr_rows else [])
    con.executemany(
        """INSERT OR REPLACE INTO correction_items
           (rcept_no, seq, item, before, after, reason) VALUES (?,?,?,?,?,?)""", item_rows)
    con.commit()

    print(f"events           {len(ev_rows):>5}건  실패 {len(errors)}건")
    for e in errors[:5]:
        print(f"    {e}")
    print(f"corrections      {len(corr_rows):>5}건  대비표 있음 {diff_counter[True]} / 없음 {diff_counter[False]}")
    print(f"correction_items {len(item_rows):>5}건")
    print(f"\nevent_category   {dict(cat_counter)}")
    print("\n주의: corrections 를 다시 채웠다. 06_corrections.py 를 이어서 실행할 것.")
    print("      체인(corrects_rcept_no·chain_root)과 is_latest 는 06 이 계산한다.")

    return len(errors)


def verify(con: sqlite3.Connection) -> int:
    fail = 0
    q = lambda s, *a: con.execute(s, a).fetchall()  # noqa: E731

    n = q("SELECT count(*) FROM events WHERE doc_group='exchange'")[0][0]
    print(f"\n=== events (exchange) {n}건 ===")
    if n != 1469:
        print(f"  FAIL: 1,469건이어야 한다"); fail += 1

    print("\n=== subtype 별 핵심 필드 채움률 ===")
    for sub, tot in q("SELECT doc_subtype, count(*) FROM events WHERE doc_group='exchange' "
                      "GROUP BY 1 ORDER BY 2 DESC"):
        parts = []
        for col in ("amount", "event_date", "counterparty", "period_start", "title"):
            c = q(f"SELECT count(*) FROM events WHERE doc_group='exchange' "
                  f"AND doc_subtype=? AND {col} IS NOT NULL", sub)[0][0]
            parts.append(f"{col} {c/tot:.0%}")
        print(f"  {sub:<22} {tot:>5}건  " + " / ".join(parts))

    print("\n=== 금액 (원 단위 저장) ===")
    mx = q("SELECT corp_name, title, amount FROM events WHERE doc_group='exchange' "
           "AND amount IS NOT NULL ORDER BY amount DESC LIMIT 1")[0]
    print(f"  최대 {mx[2]:,}원  {mx[0]} — {mx[1]}")
    if mx[2] != 22764764160000:
        print("  FAIL: 삼성전자 22.76조 계약이 최대여야 한다"); fail += 1

    print("\n=== 정정 대비표 ===")
    tot = q("SELECT count(*) FROM corrections c JOIN documents d USING(rcept_no) "
            "WHERE d.doc_group='exchange'")[0][0]
    ok = q("SELECT count(*) FROM corrections c JOIN documents d USING(rcept_no) "
           "WHERE d.doc_group='exchange' AND c.diff_available=1")[0][0]
    items = q("SELECT count(*) FROM correction_items")[0][0]
    print(f"  정정 {tot}건 / 대비표 {ok}건 ({ok/tot:.0%}) / 항목 {items}건")
    if tot != 631 or ok != 631:
        print("  FAIL: exchange 정정 631건 전부 대비표를 가져야 한다"); fail += 1

    dt = q("SELECT count(*) FROM corrections c JOIN documents d USING(rcept_no) "
           "WHERE d.doc_group='exchange' AND c.corrects_rcept_dt IS NOT NULL")[0][0]
    print(f"  대상제출일 추출 {dt}건 ({dt/tot:.0%})")

    print("\n=== 골드셋 Q5 — LG에너지솔루션 해지 2건 ===")
    rows = q("SELECT rcept_no, amount, json_extract(fields_json,'$.related') "
             "FROM events WHERE doc_group='exchange' AND doc_subtype='단일판매공급계약해지' "
             "AND corp_name='LG에너지솔루션' ORDER BY rcept_no")
    for r in rows:
        rel = json.loads(r[2] or "[]")
        print(f"  {r[0]}  {r[1]:>18,}원  관련공시 {[x['date'] for x in rel]}")
    if len(rows) != 2:
        print(f"  FAIL: 2건이어야 하는데 {len(rows)}건"); fail += 1
    else:
        want = {"20251217800800": "20241015", "20251226800706": "20240401"}
        for r in rows:
            rel = json.loads(r[2] or "[]")
            dates = [x["date"] for x in rel]
            if want[r[0]] not in dates:
                print(f"  FAIL: {r[0]} 의 관련공시에 {want[r[0]]} 가 없다"); fail += 1

    return fail


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--db", type=Path, default=DB_PATH)
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    con.execute("PRAGMA foreign_keys = ON")
    try:
        fail = run(con, corpus_root()) if not args.verify else 0
        fail += verify(con)
    finally:
        con.close()
    print("\n" + ("검증 통과 — 실패 0건" if fail == 0 else f"검증 실패 {fail}건"))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
