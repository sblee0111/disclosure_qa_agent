"""해지 공시의 '관련공시' 필드에 원계약 접수번호가 들어 있는지 확인한다.

b02 집계에서 단일판매공급계약해지 20건 전부에 '관련공시'/'※ 관련공시' 라벨이 있었는데
b03 의 FIELD_MAP 에 넣지 않아 버렸다. 여기에 원계약 접수번호가 있으면
Q5(계약 이후 해지 여부) 매칭이 계약명 유사도(55%) 대신 확정 연결이 된다.
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

from bs4 import BeautifulSoup

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

NUM_PREFIX = re.compile(r"^\s*\d+\s*[.)]\s*")
RCEPT = re.compile(r"\b(20\d{12})\b")


def pairs(path):
    soup = BeautifulSoup(path.read_bytes().decode("utf-8"), "lxml")
    out = []
    for t in soup.find_all("table"):
        for tr in t.find_all("tr"):
            cells = [" ".join(c.get_text(" ", strip=True).split()) for c in tr.find_all(["td", "th"])]
            cells = [c for c in cells if c]
            if len(cells) >= 2:
                out.append((NUM_PREFIX.sub("", cells[-2]).lstrip("- ").strip(), cells[-1]))
    return out


def links(path):
    """a 태그의 href 나 onclick 에 접수번호가 있는지도 본다."""
    soup = BeautifulSoup(path.read_bytes().decode("utf-8"), "lxml")
    found = []
    for a in soup.find_all("a"):
        blob = " ".join(str(v) for v in a.attrs.values()) + " " + a.get_text(" ", strip=True)
        found += RCEPT.findall(blob)
    return found


for subtype, label in [("단일판매공급계약해지", "해지"), ("단일판매공급계약체결", "체결")]:
    docs = [r for r in rows if r["doc_group"] == "exchange" and r["doc_subtype"] == subtype]
    print("=" * 72)
    print(f"{label} 공시 {len(docs)}건 — '관련공시' 필드 조사")
    print("=" * 72)
    vals = Counter()
    with_rcept = 0
    shown = 0
    for r in docs[: 40 if subtype == "단일판매공급계약체결" else len(docs)]:
        files = sorted((ROOT / r["file_path"]).glob("*"))
        if not files:
            continue
        p = files[0]
        rel = [v for k, v in pairs(p) if "관련공시" in k]
        lk = links(p)
        if rel:
            v = rel[0]
            vals[v[:40]] += 1
            if RCEPT.search(v):
                with_rcept += 1
            if shown < 6:
                print(f"  {r['corp_name']:<14} {r['rcept_no']}  관련공시={v[:46]!r}  a태그 접수번호={lk[:2]}")
                shown += 1
    print(f"\n  '관련공시' 값 분포 (상위 6):")
    for v, n in vals.most_common(6):
        print(f"    {n:>4}  {v!r}")
    print(f"  값에 접수번호 포함: {with_rcept}건\n")
