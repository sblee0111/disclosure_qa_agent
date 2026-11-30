"""major 본표에서 '값'이 어디에 들어 있는지 확인한다.

f01 에서 TD/TH 만 읽었더니 라벨만 나오고 수치가 비었다. periodic 에서 <TU> 가
<TR> 의 자식이었던 것을 감안하면 major 도 값이 TU 에 있을 수 있다.
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

from lxml import etree

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
SUBTYPE = re.compile(r"주요사항보고서\s*\(([^)]+)\)")

major = [r for r in rows if r["doc_group"] == "major"]
r = next(x for x in major if "자기주식취득결정" in x["report_nm"] and x["corp_name"] == "삼성전자")
f = sorted((ROOT / r["file_path"]).glob("*.xml"))[0]
print(f"{r['corp_name']} {r['report_nm']} {r['rcept_no']}\n")

root = etree.parse(str(f), PARSER).getroot()

print("=== 전체 태그 빈도 ===")
print("  " + ", ".join(f"{k}:{v}" for k, v in Counter(
    (e.tag if isinstance(e.tag, str) else "?") for e in root.iter()).most_common(14)))

tables = list(root.iter("TABLE"))
tbl = tables[1]

print("\n=== 본표 TR 원본 (자식 태그를 전부 표시) ===")
for tr in tbl.findall(".//TR")[:16]:
    parts = []
    for c in tr:
        tag = c.tag if isinstance(c.tag, str) else "?"
        txt = " ".join("".join(c.itertext()).split())
        extra = ""
        if c.get("AUNIT"):
            extra = f"@{c.get('AUNIT')}={c.get('AUNITVALUE')}"
        parts.append(f"{tag}[{txt[:30]}]{extra}")
    print("  " + " ".join(parts))

print("\n=== TU 요소만 뽑아보기 ===")
tus = [e for e in root.iter("TU")]
print(f"  TU {len(tus)}개")
for t in tus[:24]:
    p = t.getparent()
    print(f"    <{p.tag if p is not None else '?'}><TU AUNIT={t.get('AUNIT')} "
          f"AUNITVALUE={t.get('AUNITVALUE')}> {' '.join(''.join(t.itertext()).split())[:34]}")

print("\n=== AUNIT 종류 (이 문서) ===")
for a, n in Counter(t.get("AUNIT") for t in tus).most_common(20):
    print(f"    {n:>3}  {a}")
