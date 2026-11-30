"""'III. 재무에 관한 사항'이 54%뿐인 이유를 가른다.

가설 A: 분기·반기보고서는 서식이 달라 제목이 다르다
가설 B: 금융업 등 업종별 서식 차이
가설 C: 경로 조립 문제 (상위 SECTION 에 TITLE 이 없어 trail 이 끊김)
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

TOC = INTERIM_DIR / "periodic_toc.jsonl"
secs = [json.loads(l) for l in TOC.read_text(encoding="utf-8").splitlines() if l.strip()]

docs = defaultdict(set)          # subtype -> doc_id 집합
paths_by_sub = defaultdict(Counter)
for s in secs:
    docs[s["doc_subtype"]].add(s["doc_id"])
    if s["level"] <= 2:
        paths_by_sub[s["doc_subtype"]][s["path"]] += 1

print("=== subtype 별 문서 수 ===")
for sub, d in sorted(docs.items(), key=lambda kv: -len(kv[1])):
    print(f"  {sub:<9} {len(d)}건")

print("\n=== subtype 별 상위 목차 (level<=2, 상위 12) ===")
for sub in ["annual", "half", "quarter"]:
    n = len(docs[sub])
    print(f"\n--- {sub} ({n}건) ---")
    for p, c in paths_by_sub[sub].most_common(12):
        print(f"   {c/n:>5.0%}  {p[:70]}")

print("\n=== '요약재무정보' 를 담은 경로 (전체) ===")
c = Counter(s["path"] for s in secs if "요약재무정보" in s["title"])
for p, n in c.most_common(8):
    print(f"   {n:>5}  {p[:75]}")
have = {s["doc_id"] for s in secs if "요약재무정보" in s["title"]}
print(f"   -> 요약재무정보 섹션을 가진 문서: {len(have)} / {len(set(s['doc_id'] for s in secs))}")

print("\n=== AASSOCNOTE 로 보면? (D-0-3-1-0 = 요약재무정보) ===")
byassoc = defaultdict(set)
for s in secs:
    if s.get("assoc"):
        byassoc[s["assoc"]].add(s["doc_id"])
alldocs = len({s["doc_id"] for s in secs})
for a in ["D-0-3-1-0", "D-0-3-2-0", "D-0-2-0-0", "L-0-2-1-L1", "D-0-1-1-0"]:
    d = byassoc.get(a, set())
    titles = {s["title"] for s in secs if s.get("assoc") == a}
    print(f"   {a:<12} {len(d):>5}/{alldocs} ({len(d)/alldocs:>4.0%})  제목: {sorted(titles)[:2]}")

print("\n=== AASSOCNOTE ID 전체 목록 (문서 커버리지 순) ===")
rank = sorted(byassoc.items(), key=lambda kv: -len(kv[1]))
for a, d in rank:
    t = sorted({s["title"] for s in secs if s.get("assoc") == a})
    print(f"   {len(d)/alldocs:>5.0%}  {a:<14} {t[0][:52] if t else ''}")

print("\n=== 금융업 여부에 따른 차이 ===")
fin = {s["doc_id"] for s in secs if "금융" in s["path"] or "보험" in s["path"]}
print(f"   경로에 금융/보험 포함 문서: {len(fin)}")
