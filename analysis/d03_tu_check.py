"""d02 에서 셀(TD/TH)의 AUNIT 이 0종으로 나왔다. AUNIT 은 어디에 붙어 있는가?"""

import json
import random
import sys
from collections import Counter
from pathlib import Path

from lxml import etree

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
per = [r for r in rows if r["doc_group"] == "periodic"]
random.seed(1)
sample = random.sample(per, 40)

PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)

tag_with_aunit = Counter()
aunit_kinds = Counter()
tu_parent = Counter()
examples = []
docs = 0

for r in sample:
    files = sorted((ROOT / r["file_path"]).glob("*.xml"))
    if not files:
        continue
    try:
        root = etree.parse(str(files[0]), PARSER).getroot()
    except Exception:
        continue
    docs += 1
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if el.get("AUNIT"):
            tag_with_aunit[el.tag] += 1
            aunit_kinds[el.get("AUNIT")] += 1
            if el.tag == "TU" and len(examples) < 8:
                p = el.getparent()
                examples.append((el.get("AUNIT"), el.get("AUNITVALUE"),
                                 " ".join("".join(el.itertext()).split())[:34],
                                 p.tag if p is not None else "?"))
        if el.tag == "TU":
            p = el.getparent()
            tu_parent[p.tag if p is not None else "?"] += 1

print(f"표본 {docs}건\n")
print("=== AUNIT 속성을 가진 태그 ===")
for t, n in tag_with_aunit.most_common():
    print(f"  {n:>8,}  <{t}>")

print(f"\n=== <TU> 의 부모 태그 ===")
for t, n in tu_parent.most_common(8):
    print(f"  {n:>8,}  <{t}>")

print(f"\n=== AUNIT 값 종류 (상위 25 / 총 {len(aunit_kinds)}종) ===")
for a, n in aunit_kinds.most_common(25):
    print(f"  {n:>8,}  {a}")

print("\n=== TU 예시 ===")
for a, v, txt, p in examples:
    print(f"  <{p}><TU AUNIT={a} AUNITVALUE={v}> {txt}")
