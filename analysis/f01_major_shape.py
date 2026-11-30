"""주요사항보고서(major)와 대량보유보고(holding)의 구조를 본다.

exchange 와 달리 DART XML 이라 파서가 다르다. query_events 스키마를 확정하기 위한 사전 조사.
"""

import json
import sys
from collections import Counter
from pathlib import Path

from lxml import etree

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)


def cell(c):
    return " ".join("".join(c.itertext()).split())


import re

# major 는 manifest 의 doc_subtype 이 전부 None 이다. report_nm 에서 유형을 뽑아야 한다.
#   '[기재정정]주요사항보고서(자기주식취득결정)' -> '자기주식취득결정'
SUBTYPE = re.compile(r"주요사항보고서\s*\(([^)]+)\)")


def major_subtype(r):
    m = SUBTYPE.search(r["report_nm"])
    return m.group(1).strip() if m else r["report_nm"].replace("[기재정정]", "").strip()


print("=" * 72)
print("major doc_subtype 실태 (598건)")
print("=" * 72)
major = [r for r in rows if r["doc_group"] == "major"]
print(f"  manifest 의 doc_subtype: {Counter(r['doc_subtype'] for r in major).most_common()}")
print(f"\n  report_nm 에서 파싱한 유형:")
for s, n in Counter(major_subtype(r) for r in major).most_common():
    print(f"  {n:>4}  {s}")
print(f"  총 {len(set(major_subtype(r) for r in major))}종")

print("\n" + "=" * 72)
print("holding doc_subtype 분포 (1,083건)")
print("=" * 72)
hold = [r for r in rows if r["doc_group"] == "holding"]
for s, n in Counter(r["doc_subtype"] for r in hold).most_common(10):
    print(f"  {n:>4}  {s}")

# 자금조달 관련 subtype 만 골라 구조를 본다 (Q4: 유상증자/CB/BW/EB)
targets = []
seen = set()
for r in major:
    s = major_subtype(r)
    if s in seen:
        continue
    if any(k in s for k in ("유상증자", "전환사채", "신주인수권부사채", "교환사채", "자기주식취득")):
        targets.append(r)
        seen.add(s)
targets = targets[:4]

for r in targets:
    files = sorted((ROOT / r["file_path"]).glob("*.xml"))
    if not files:
        continue
    print("\n" + "=" * 72)
    print(f"[major/{major_subtype(r)}] {r['corp_name']} {r['rcept_no']}  ({files[0].stat().st_size/1024:.0f}KB)")
    print("=" * 72)
    root = etree.parse(str(files[0]), PARSER).getroot()
    tables = list(root.iter("TABLE"))
    print(f"  <TABLE> {len(tables)}개")
    for tbl in tables[:2]:
        for tr in tbl.findall(".//TR")[:22]:
            cs = [cell(c) for c in tr if c.tag in ("TD", "TH")]
            cs = [c for c in cs if c]
            if cs:
                print("    | " + " | ".join(x[:34] for x in cs))
        print("    ---")

# holding 구조
r = hold[0]
files = sorted((ROOT / r["file_path"]).glob("*.xml"))
print("\n" + "=" * 72)
print(f"[holding] {r['corp_name']} 제출인={r['flr_nm']} {r['rcept_no']}")
print("=" * 72)
root = etree.parse(str(files[0]), PARSER).getroot()
for tbl in list(root.iter("TABLE"))[:3]:
    for tr in tbl.findall(".//TR")[:14]:
        cs = [cell(c) for c in tr if c.tag in ("TD", "TH")]
        cs = [c for c in cs if c]
        if cs:
            print("    | " + " | ".join(x[:30] for x in cs))
    print("    ---")
