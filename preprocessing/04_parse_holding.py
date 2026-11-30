"""대량보유상황보고서(5% 보고) 1,083건을 holdings 로 적재한다.

**행 지향 구조라 events 에 넣지 않는다.** 한 문서에 보고자·특별관계자가
여러 명이면 같은 라벨이 반복된다. 핵심은 요약정보 표 하나에 다 있고,
직전/이번 보유비율이 같은 표에 있어 증감 계산이 코드로 끝난다.

**개인정보를 지우지 않는다.** 실물을 확인한 결과 코퍼스에 고유식별정보
(주민등록번호·여권번호 등)는 한 건도 없다. 들어 있는 것은 전부 DART 가
공개하는 정식 기재사항이다.

    장병규        보고자 성명            공시의 주체
    이사회 의장     직업 / 발행회사와의 관계   지배구조 질의의 핵심
    730425       생년월일               고유식별정보 아님
    219-82-01593 법인 사업자등록번호       개인정보 아님
    02-625****** 전화번호               원본이 이미 마스킹돼 있다
    양재성        담당자 성명            DART 공개

보고자(`장병규`)를 답하면서 담당자(`양재성`)만 가릴 근거가 없다. 같은 문서의
같은 층위 기재사항이다. 그래서 **저장은 전부 하고, 검색 인덱스에서만 뺀다** —
개인정보 때문이 아니라 담당자 이름이 BM25 에 걸려 엉뚱한 문서가 상위로 오는
것을 막기 위해서다.

평가지표 ⑥ 대응은 데이터를 지우는 게 아니라 프롬프트 규칙으로 간다
(docs/agent-policy.md §6) — 있는 것을 숨기지 않고, 없는 것을 만들지 않는다.

    python preprocessing/04_parse_holding.py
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

from lib.dart import correction_items, correction_target_date, extract_pairs, parse  # noqa: E402
from lib.sqlio import UPSERT_CORRECTION  # noqa: E402
from lib.paths import DB_PATH, corpus_root, setup_stdout  # noqa: E402

setup_stdout()

# 검색 인덱스에서 제외할 라벨. 저장은 한다.
# 담당자 연락처는 공시 '내용'이 아니라 문의처라 검색어로 걸리면 노이즈만 된다.
NOINDEX_LABELS = (
    "업무상연락처", "담당자", "전화번호", "팩스번호", "이메일",
    "주소", "본점소재지", "생년월일",
)


def is_noindex(label: str) -> bool:
    flat = label.replace(" ", "")
    return any(k in flat for k in NOINDEX_LABELS)


def pick(pairs, *keys, nth: int = 0):
    """라벨에 키워드가 모두 든 n번째 값."""
    ks = [k.replace(" ", "") for k in keys]
    hits = [p for p in pairs
            if all(k in p.label.replace(" ", "") for k in ks) and p.value not in ("", "-")]
    return hits[nth] if len(hits) > nth else None


def pick_num(pairs, *keys) -> int | None:
    """숫자 값을 가진 첫 쌍.

    '법인구분 | 유가증권상장법인 | 의결권있는 발행주식 총수(주) | 728,002,365' 처럼
    한 TR 에 TU(코드)와 TE(숫자)가 함께 오면 pick() 은 앞의 코드를 집는다.
    """
    ks = [k.replace(" ", "") for k in keys]
    for p in pairs:
        if all(k in p.label.replace(" ", "") for k in ks) and p.num is not None:
            return p.num
    return None


def pick_pair_values(pairs, *keys) -> tuple:
    """'직전 보고서' 처럼 한 라벨에 값이 둘(주식수, 비율) 붙는 경우."""
    ks = [k.replace(" ", "") for k in keys]
    hits = [p for p in pairs if all(k in p.label.replace(" ", "") for k in ks)]
    nums = [h.num for h in hits if h.num is not None]
    floats = []
    for h in hits:
        try:
            f = float(h.value.replace(",", "").strip())
            if h.num is None or ("." in h.value):
                floats.append(f)
        except (TypeError, ValueError):
            pass
    return (nums[0] if nums else None), (floats[0] if floats else None)


def to_date8(p) -> str | None:
    v = (p.aunitvalue or "").strip() if p else ""
    return v if len(v) == 8 and v.isdigit() else None


def run(con: sqlite3.Connection, root: Path) -> int:
    docs = con.execute(
        "SELECT doc_id, rcept_no, rcept_dt, corp_code, corp_name, flr_nm, "
        "is_correction, file_path FROM documents WHERE doc_group='holding' ORDER BY rcept_no"
    ).fetchall()
    print(f"대량보유보고 {len(docs)}건\n")

    rows, corr, items, errors = [], [], [], []
    rt_c = Counter()
    noindex_c = 0

    for doc_id, rcept_no, rcept_dt, corp_code, corp_name, flr_nm, is_corr, fpath in docs:
        files = sorted((root / fpath).glob("*.xml"))
        if not files:
            errors.append((doc_id, "xml 없음")); continue
        try:
            r = parse(files[0])
            pairs = extract_pairs(r)
        except Exception as e:
            errors.append((doc_id, f"{type(e).__name__}: {e}")); continue

        prev_sh, prev_rt = pick_pair_values(pairs, "직전보고서")
        curr_sh, curr_rt = pick_pair_values(pairs, "이번보고서")

        rpt = pick(pairs, "보고구분")
        purpose = pick(pairs, "보유목적")
        reason = pick(pairs, "보고사유")
        ftype = pick(pairs, "보고자구분")
        relation = pick(pairs, "발행회사와의관계", nth=1) or pick(pairs, "발행회사와의관계")
        job = pick(pairs, "직업")
        total = pick_num(pairs, "발행주식총수")
        duty = to_date8(pick(pairs, "보고의무발생일"))
        base = to_date8(pick(pairs, "보고서작성기준일"))
        rt_c[(rpt.value if rpt else None)] += 1

        # fields_json — 전부 저장하되 검색 대상 여부를 표시한다.
        fields, noindex = {}, {}
        for p in pairs:
            if p.value in ("", "-"):
                continue
            (noindex if is_noindex(p.label) else fields).setdefault(p.label, p.value)
        noindex_c += len(noindex)

        rows.append((
            rcept_no, doc_id, rcept_dt, corp_code, corp_name, flr_nm,
            ftype.value if ftype else None,
            rpt.value if rpt else None,
            purpose.value if purpose else None,
            reason.value if reason else None,
            prev_sh, prev_rt, curr_sh, curr_rt,
            (curr_sh - prev_sh) if (curr_sh is not None and prev_sh is not None) else None,
            round(curr_rt - prev_rt, 4) if (curr_rt is not None and prev_rt is not None) else None,
            total, duty, base, int(bool(is_corr)),
            json.dumps({"fields": fields, "noindex": noindex,
                        "relation": relation.value if relation else None,
                        "job": job.value if job else None}, ensure_ascii=False),
        ))

        if is_corr:
            flat = re.sub(r"\s+", " ", "".join(r.itertext()))
            diffs = correction_items(r)
            corr.append((rcept_no, correction_target_date(flat), None, None,
                         int(bool(diffs)), None if diffs else "no_comparison_table"))
            for i, d in enumerate(diffs):
                items.append((rcept_no, i, d["item"], d["before"], d["after"], d.get("reason")))

    con.execute("DELETE FROM holdings")
    con.executemany(
        """INSERT OR REPLACE INTO holdings
           (rcept_no, doc_id, rcept_dt, corp_code, corp_name, filer_name, filer_type,
            report_type, purpose, reason, prev_shares, prev_ratio, curr_shares, curr_ratio,
            shares_delta, ratio_delta, total_shares, duty_date, base_date,
            is_correction, fields_json)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
    con.executemany(
        UPSERT_CORRECTION, corr)
    # 재실행 시 항목 수가 줄면 이전 seq 가 남는다. rcept_no 단위로 지우고 넣는다.
    con.executemany("DELETE FROM correction_items WHERE rcept_no=?",
                    [(r[0],) for r in corr] if corr else [])
    con.executemany(
        """INSERT OR REPLACE INTO correction_items
           (rcept_no, seq, item, before, after, reason) VALUES (?,?,?,?,?,?)""", items)
    con.commit()

    print(f"holdings         {len(rows):>5}건  실패 {len(errors)}건")
    for e in errors[:5]:
        print(f"    {e}")
    print(f"corrections      {len(corr):>5}건")
    print(f"\n보고구분         {dict(rt_c.most_common(5))}")
    print(f"검색 제외 필드    {noindex_c:,}개 (저장은 함. noindex 로 분리)")
    print("\n주의: corrections 를 다시 채웠다. 06_corrections.py 를 이어서 실행할 것.")
    print("      체인(corrects_rcept_no·chain_root)과 is_latest 는 06 이 계산한다.")

    return len(errors)


def verify(con) -> int:
    fail = 0
    q = lambda s, *a: con.execute(s, a).fetchall()  # noqa: E731

    n = q("SELECT count(*) FROM holdings")[0][0]
    print(f"\n=== holdings {n}건 ===")
    if n != 1083:
        print("  FAIL: 1,083건이어야 한다"); fail += 1

    print("\n=== 필드 채움률 ===")
    for col in ("report_type", "purpose", "curr_shares", "curr_ratio",
                "prev_ratio", "ratio_delta", "duty_date", "base_date", "total_shares"):
        c = q(f"SELECT count(*) FROM holdings WHERE {col} IS NOT NULL")[0][0]
        print(f"  {col:<14} {c/n:>5.0%}  ({c})")

    print("\n=== 공시 내용은 보존 (지배구조 질의에 필요) ===")
    for name in ("장병규", "국민연금공단"):
        r = q("SELECT filer_name, corp_name, json_extract(fields_json,'$.relation'), "
              "json_extract(fields_json,'$.job') FROM holdings WHERE filer_name=? LIMIT 1", name)
        if r:
            print(f"  {r[0][0]:<12} -> {r[0][1]:<12} 관계={r[0][2]}  직업={r[0][3]}")
        else:
            print(f"  {name}: 없음"); fail += 1

    print("\n=== 검색 제외 블록은 분리 저장 ===")
    r = q("SELECT json_extract(fields_json,'$.noindex') FROM holdings "
          "WHERE filer_name='장병규' LIMIT 1")[0][0]
    keys = list(json.loads(r).keys())
    print(f"  noindex 키 {len(keys)}개: {[k[:28] for k in keys[:4]]}")
    idx = q("SELECT count(*) FROM holdings WHERE json_extract(fields_json,'$.fields') LIKE '%담당자%'")[0][0]
    print(f"  fields(검색 대상) 안에 담당자 라벨: {idx}건")
    if idx:
        print("  FAIL: 담당자는 noindex 로 가야 한다"); fail += 1

    print("\n=== 지분율 변동 표본 ===")
    for r in q("SELECT filer_name, corp_name, base_date, prev_ratio, curr_ratio, ratio_delta "
               "FROM holdings WHERE ratio_delta IS NOT NULL ORDER BY abs(ratio_delta) DESC LIMIT 5"):
        print(f"  {r[0]:<12} {r[1]:<14} {r[2]}  {r[3]:>6}% -> {r[4]:>6}%  ({r[5]:+.2f}%p)")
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
