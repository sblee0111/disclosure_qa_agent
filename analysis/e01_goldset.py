"""주최 측 참고 질의 6종을 실제 코퍼스로 풀어본다.

목적은 정답 자체가 아니라 '어떤 툴이 없으면 못 푸는가'를 역산하는 것이다.
지금 있는 재료: data/interim/exchange.jsonl, periodic_toc.jsonl, manifest, universe.csv
"""

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from lxml import etree

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
INTERIM = INTERIM_DIR

rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
exch = [json.loads(l) for l in (INTERIM / "exchange.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
with (ROOT / "universe.csv").open(encoding="utf-8-sig", newline="") as fh:
    universe = list(csv.DictReader(fh))

PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
UNIT = re.compile(r"\(\s*단위\s*[:：]\s*([^)]{1,30})\)")

print("=" * 74)
print("universe 섹터 분포")
print("=" * 74)
for s, n in Counter(u["sector"] for u in universe).most_common():
    names = [u["corp_name"] for u in universe if u["sector"] == s]
    print(f"  {n:>2}  {s:<22} {', '.join(names[:6])}")

# ---------------------------------------------------------------- Q5
print("\n" + "=" * 74)
print("Q5 [복합추론/Closed] 2025년에 체결한 주요 계약 이후 해지된 계약이 존재하는가")
print("=" * 74)
term = [e for e in exch if e["doc_subtype"] == "단일판매공급계약해지"]
sign = [e for e in exch if e["doc_subtype"] == "단일판매공급계약체결"]
print(f"해지 공시 {len(term)}건 / 체결 공시 {len(sign)}건")

sign_by_corp = defaultdict(list)
for e in sign:
    sign_by_corp[e["corp_code"]].append(e)

matched = unmatched = 0
print("\n  해지 → 원계약 매칭 시도 (같은 기업, 해지일 이전 체결):")
for t in term:
    cands = [s for s in sign_by_corp.get(t["corp_code"], [])
             if s["rcept_dt"] < t["rcept_dt"]]
    # 계약명 유사도로 좁힌다
    exact = [s for s in cands if s.get("title") and t.get("title")
             and (s["title"] in t["title"] or t["title"] in s["title"])]
    if exact:
        matched += 1
    else:
        unmatched += 1
    if matched + unmatched <= 6:
        print(f"    {t['corp_name']:<12} {t['rcept_dt']}  해지금액 {t['amount']:>18,}"
              f"  후보 {len(cands):>3}건 → 계약명 일치 {len(exact)}건")
print(f"\n  계약명으로 원계약 특정: {matched}/{len(term)}건, 실패 {unmatched}건")

print("\n  2025년 해지 건:")
for t in sorted(term, key=lambda x: x["rcept_dt"]):
    if t["rcept_dt"].startswith("2025"):
        print(f"    {t['corp_name']:<14} {t['rcept_dt']}  {str(t.get('title'))[:34]:<34}"
              f" {t['amount'] if t['amount'] else 0:>16,}원")

# ---------------------------------------------------------------- Q3
print("\n" + "=" * 74)
print("Q3 [비교연산/Closed] 2차전지 기업 A와 B 중 2025년 설비투자 규모가 더 큰 기업은")
print("=" * 74)
batt = [u["corp_name"] for u in universe if "전지" in u["sector"] or "이차전지" in u["sector"]]
print(f"  universe 상 2차전지 섹터 기업: {batt}")

inv = [e for e in exch if e["doc_subtype"] == "신규시설투자등"]
print(f"\n  신규시설투자 공시 {len(inv)}건 중 2025년:")
inv25 = [e for e in inv if e["rcept_dt"].startswith("2025")]
for e in sorted(inv25, key=lambda x: -(x["amount"] or 0)):
    print(f"    {e['corp_name']:<16} {e['rcept_dt']}  {e['amount']:>18,}원  "
          f"자기자본대비 {e['ratio']}%  {str(e.get('reason'))[:26]}")
print(f"\n  → 2025년 신규시설투자 공시가 있는 기업: {sorted({e['corp_name'] for e in inv25})}")

# ---------------------------------------------------------------- Q1
print("\n" + "=" * 74)
print("Q1 [정보추출/Closed] 삼성전자의 2025년 연결기준 매출액은 얼마인가")
print("=" * 74)


def cell_text(c):
    return " ".join("".join(c.itertext()).split())


target = [r for r in rows if r["corp_name"] == "삼성전자" and r["doc_group"] == "periodic"
          and r["doc_subtype"] == "annual" and r["base_year"] == 2025]
print(f"  삼성전자 2025 사업보고서: {len(target)}건")
for t in target:
    print(f"    {t['report_nm']}  rcept={t['rcept_no']}  is_correction={t['is_correction']}")

if target:
    f = sorted((ROOT / target[0]["file_path"]).glob("*.xml"))[0]
    root = etree.parse(str(f), PARSER).getroot()
    sec = next((t.getparent() for t in root.iter("TITLE") if t.get("AASSOCNOTE") == "D-0-3-1-0"), None)
    print(f"  D-0-3-1-0 (요약재무정보) 섹션: {'찾음' if sec is not None else '없음'}")
    if sec is not None:
        unit = None
        for tbl in sec.findall(".//TABLE"):
            cells = tbl.findall(".//TD") + tbl.findall(".//TH")
            trs = tbl.findall(".//TR")
            if len(trs) == 1 and len(cells) == 1:
                m = UNIT.search(cell_text(cells[0]))
                if m:
                    unit = m.group(1).strip()
                continue
            hdr = [cell_text(c) for c in trs[0]]
            rev = [tr for tr in trs if any("매출액" in cell_text(c) for c in tr)]
            if rev:
                print(f"\n  [표] 단위={unit}  헤더={hdr[:5]}")
                for tr in trs[1:3]:
                    print(f"       (헤더 2행?) {[cell_text(c) for c in tr][:5]}")
                for tr in rev[:3]:
                    print(f"       {[cell_text(c) for c in tr][:5]}")
                break
