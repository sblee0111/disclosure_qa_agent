"""holding(5% 대량보유보고)의 실제 표 구조를 본다.

f03 에서 라벨 빈도가 3218% 로 나왔다 = 한 문서에 같은 라벨이 여러 번 반복된다.
라벨/값 방식이 아니라 행 지향(보고자별 레코드) 구조로 보인다.
"""

import json
import sys
from pathlib import Path

from lxml import etree

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)

hold = [r for r in rows if r["doc_group"] == "holding"]
r = next(x for x in hold if x["flr_nm"] == "국민연금공단")
f = sorted((ROOT / r["file_path"]).glob("*.xml"))[0]
print(f"{r['corp_name']} <- 제출인 {r['flr_nm']}  {r['rcept_no']}  ({f.stat().st_size/1024:.0f}KB)\n")

root = etree.parse(str(f), PARSER).getroot()


def txt(e):
    return " ".join("".join(e.itertext()).split())


tables = list(root.iter("TABLE"))
print(f"<TABLE> {len(tables)}개\n")
for ti, tbl in enumerate(tables[:6]):
    trs = tbl.findall(".//TR")
    print(f"--- table[{ti}] rows={len(trs)} ---")
    for tr in trs[:9]:
        parts = []
        for c in tr:
            tag = c.tag if isinstance(c.tag, str) else "?"
            t = txt(c)
            if not t:
                continue
            extra = f"@{c.get('AUNIT')}" if c.get("AUNIT") else ""
            parts.append(f"{tag}[{t[:26]}]{extra}")
        if parts:
            print("   " + " ".join(parts))
    print()
