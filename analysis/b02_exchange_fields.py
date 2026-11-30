"""거래소공시 1,469건 전량에서 필드를 뽑아 정형성을 측정한다.

목적: doc_subtype 별로 어떤 라벨이 몇 %나 나오는지 알아야 정규화 스키마를 확정할 수 있다.
"""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from bs4 import BeautifulSoup

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
ex = [r for r in rows if r["doc_group"] == "exchange"]

NUM_PREFIX = re.compile(r"^\s*[\d]+\s*[.)]\s*")


def norm_label(s: str) -> str:
    """'1. 계약금액(원)' -> '계약금액(원)'. 번호는 서식마다 달라서 뗀다."""
    s = " ".join(s.split())
    s = NUM_PREFIX.sub("", s)
    return s.lstrip("- ").strip()


def extract(path: Path):
    """(라벨, 값) 목록과 표 개수를 돌려준다. exchange 는 meta 가 euc-kr 로 거짓 선언돼
    있으므로 반드시 바이트를 UTF-8 로 먼저 디코딩한다."""
    soup = BeautifulSoup(path.read_bytes().decode("utf-8"), "lxml")
    tables = soup.find_all("table")
    pairs = []
    for t in tables:
        for tr in t.find_all("tr"):
            cells = [" ".join(c.get_text(" ", strip=True).split()) for c in tr.find_all(["td", "th"])]
            cells = [c for c in cells if c != ""]
            if len(cells) < 2:
                continue
            # 마지막 칸을 값, 그 앞을 라벨로 본다 (rowspan 그룹은 앞 칸에 들어온다)
            label = norm_label(cells[-2])
            value = cells[-1]
            if label:
                pairs.append((label, value))
    return pairs, len(tables)


by_sub = defaultdict(list)
n_tables = Counter()
fail = []
utf8_ok = euckr_meta = 0

for r in ex:
    d = ROOT / r["file_path"]
    files = sorted(d.glob("*"))
    if not files:
        fail.append((r["doc_id"], "파일 없음"))
        continue
    p = files[0]
    raw = p.read_bytes()
    if b"euc-kr" in raw[:800].lower():
        euckr_meta += 1
    try:
        raw.decode("utf-8")
        utf8_ok += 1
    except UnicodeDecodeError:
        fail.append((r["doc_id"], "UTF-8 디코딩 실패"))
        continue
    try:
        pairs, nt = extract(p)
    except Exception as e:
        fail.append((r["doc_id"], f"{type(e).__name__}: {e}"))
        continue
    n_tables[nt] += 1
    by_sub[r["doc_subtype"]].append(pairs)

print(f"거래소공시 {len(ex)}건")
print(f"  meta 에 euc-kr 선언: {euckr_meta}건 ({euckr_meta/len(ex):.0%})")
print(f"  실제 UTF-8 디코딩 성공: {utf8_ok}건 ({utf8_ok/len(ex):.0%})")
print(f"  파싱 실패: {len(fail)}건")
for f in fail[:5]:
    print(f"    {f}")

print(f"\n  문서당 <table> 개수 분포: {dict(sorted(n_tables.items()))}")

print("\n=== doc_subtype 분포 ===")
subs = Counter({k: len(v) for k, v in by_sub.items()})
for s, n in subs.most_common(15):
    print(f"  {n:>5}  {s}")
if len(subs) > 15:
    print(f"  ... (+{len(subs)-15} 종)")
print(f"  총 {len(subs)}종")

print("\n=== 상위 5개 subtype 의 라벨 커버리지 ===")
for s, n in subs.most_common(5):
    docs = by_sub[s]
    cnt = Counter()
    for pairs in docs:
        for lab, _ in set(pairs):
            cnt[lab] += 1
    print(f"\n--- {s}  ({n}건) ---")
    for lab, c in cnt.most_common(18):
        print(f"   {c/n:>5.0%}  {lab}")

print("\n=== 값 형식 샘플 (단일판매공급계약체결) ===")
key = subs.most_common(1)[0][0]
seen = defaultdict(set)
for pairs in by_sub[key][:400]:
    for lab, val in pairs:
        if len(seen[lab]) < 3 and val not in ("-", ""):
            seen[lab].add(val[:46])
for lab in list(seen)[:14]:
    print(f"   {lab}")
    for v in list(seen[lab])[:3]:
        print(f"       {v}")
