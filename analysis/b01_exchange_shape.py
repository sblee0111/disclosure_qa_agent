"""거래소공시 HTML 한 건의 DOM 구조를 본다. 추출기를 어떻게 짤지 정하기 위한 사전 조사."""

import json
import sys
from pathlib import Path

from bs4 import BeautifulSoup

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
ex = [r for r in rows if r["doc_group"] == "exchange"]

r = next(x for x in ex if not x.get("is_correction") and "공급계약" in x["report_nm"])
d = ROOT / r["file_path"]
f = sorted(d.glob("*"))[0]

raw = f.read_bytes()
print(f"파일: {f.name}  ({len(raw):,} bytes)")
print(f"report_nm: {r['report_nm']}  corp: {r['corp_name']}  rcept: {r['rcept_no']}")

# 함정 ② 재확인: meta 는 euc-kr 인데 바이트는 UTF-8
head = raw[:600].decode("utf-8", errors="replace")
print(f"\nmeta 선언에 euc-kr 포함: {'euc-kr' in head.lower()}")
try:
    raw.decode("utf-8")
    print("UTF-8 디코딩: 성공")
except UnicodeDecodeError as e:
    print(f"UTF-8 디코딩: 실패 {e}")

soup = BeautifulSoup(raw.decode("utf-8"), "lxml")

tables = soup.find_all("table")
print(f"\n<table> 개수: {len(tables)}")
for ti, t in enumerate(tables):
    trs = t.find_all("tr")
    print(f"\n--- table[{ti}]  rows={len(trs)} ---")
    for tr in trs[:14]:
        cells = tr.find_all(["td", "th"])
        vals = []
        for c in cells:
            txt = " ".join(c.get_text(" ", strip=True).split())
            span = ""
            if c.get("colspan") and c["colspan"] != "1":
                span += f"+c{c['colspan']}"
            if c.get("rowspan") and c["rowspan"] != "1":
                span += f"+r{c['rowspan']}"
            vals.append(f"{txt[:38]}{span}")
        print("   | " + " | ".join(vals))
    if len(trs) > 14:
        print(f"   ... (+{len(trs)-14} rows)")
