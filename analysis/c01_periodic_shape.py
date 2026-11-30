"""정기공시 XML 한 건의 구조를 본다. 목차가 어떤 태그로 만들어지는지 확인용."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
per = [r for r in rows if r["doc_group"] == "periodic"]

# 작은 편의 사업보고서 하나를 고른다
cands = []
for r in per:
    if r["doc_subtype"] != "annual":
        continue
    files = sorted((ROOT / r["file_path"]).glob("*"))
    if files:
        cands.append((sum(f.stat().st_size for f in files), r, files))
cands.sort()
size, r, files = cands[len(cands) // 2]

print(f"{r['corp_name']} {r['report_nm']} rcept={r['rcept_no']}")
print(f"파일 {len(files)}개, 합계 {size/1e6:.1f}MB")
for f in files:
    print(f"   {f.name}  {f.stat().st_size/1e6:.1f}MB")

raw = files[0].read_bytes()
try:
    text = raw.decode("utf-8")
    enc = "utf-8"
except UnicodeDecodeError:
    text = raw.decode("euc-kr", errors="replace")
    enc = "euc-kr"
print(f"\n인코딩: {enc}, 길이 {len(text):,}자")
print(f"선언부: {text[:200]!r}")

print("\n=== 태그 빈도 (상위 25) ===")
tags = Counter(m.group(1).upper() for m in re.finditer(r"<([A-Za-z][\w-]*)", text))
for t, n in tags.most_common(25):
    print(f"  {n:>7}  <{t}>")

print("\n=== SECTION / TITLE 계층 샘플 ===")
for m in list(re.finditer(r"<(SECTION-\d|TITLE)\b([^>]*)>(.{0,90})", text, re.S | re.I))[:35]:
    kind = m.group(1).upper()
    attrs = " ".join(m.group(2).split())[:60]
    body = " ".join(m.group(3).split())[:70]
    print(f"  <{kind} {attrs}>  {body}")

print("\n=== TU(단위/기간) 속성 샘플 ===")
for m in list(re.finditer(r"<TU\b([^>]*)>", text, re.I))[:10]:
    print("  " + " ".join(m.group(1).split())[:110])
