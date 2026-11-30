"""정정공시 1,004건이 원본과 어떻게 연결되는지 조사한다.

이게 점수를 가르는 부분인데(평가지표 ①정확성) manifest 에 연결 필드가 있는지
자체가 확인되지 않았다. 없으면 본문에서 원 접수번호를 파싱해야 하고, 그것도
없으면 (기업 + 유형 + 제목 + 날짜) 휴리스틱으로 묶어야 한다. 설계가 크게 갈린다.
"""

import json
import re
from collections import Counter
from pathlib import Path

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

corr = [r for r in rows if r.get("is_correction")]
orig = [r for r in rows if not r.get("is_correction")]
print(f"정정 {len(corr)} / 원본 {len(orig)} / 전체 {len(rows)}\n")

print("=== 정정공시의 doc_group 분포 ===")
for g, n in Counter(r["doc_group"] for r in corr).most_common():
    total = sum(1 for r in rows if r["doc_group"] == g)
    print(f"  {g:<9} {n:>4} / {total:<5} ({n/total:.0%})")

print("\n=== manifest 에 원본을 가리키는 필드가 있는가 ===")
keys = sorted({k for r in rows for k in r})
print(f"  전체 필드: {keys}")
extra = [k for k in keys if k not in {
    "doc_id","corp_code","corp_name","listed_name","stock_code","industry","sector",
    "doc_group","doc_subtype","report_nm","is_correction","rcept_no","rcept_dt",
    "flr_nm","base_year","base_month","file_path","file_format","n_files"}]
print(f"  예상 외 필드: {extra or '없음'}")

print("\n=== report_nm 에서 정정 표기 패턴 ===")
pat = Counter()
for r in corr:
    m = re.findall(r"\[([^\]]+)\]", r["report_nm"])
    pat[tuple(m) if m else ("(대괄호 없음)",)] += 1
for k, n in pat.most_common(8):
    print(f"  {n:>4}  {' / '.join(k)}")

print("\n  정정 report_nm 예시:")
for r in corr[:6]:
    print(f"    [{r['doc_group']:<8}] {r['report_nm']}")

print("\n=== 본문에 원 접수번호가 들어 있는가 (표본 조사) ===")
RCEPT = re.compile(r"\b(20\d{12})\b")
hit = miss = 0
samples = []
for r in corr[:200]:
    d = ROOT / r["file_path"]
    files = sorted(d.glob("*")) if d.is_dir() else []
    if not files:
        continue
    raw = files[0].read_bytes()[:400_000]
    text = raw.decode("utf-8", errors="replace")
    found = {n for n in RCEPT.findall(text) if n != r["rcept_no"]}
    if found:
        hit += 1
        if len(samples) < 5:
            samples.append((r["doc_group"], r["rcept_no"], sorted(found)[:3]))
    else:
        miss += 1
print(f"  표본 {hit+miss}건 중 자기 접수번호 외 20자리 번호 발견: {hit}건 / 미발견: {miss}건")
for g, own, found in samples:
    print(f"    [{g}] 자기={own}  본문={found}")

print("\n=== 같은 기업·같은 유형 안에서 원본 후보가 몇 개나 되는가 ===")
by_key = {}
for r in orig:
    by_key.setdefault((r["corp_code"], r["doc_group"], r["doc_subtype"]), []).append(r)
sizes = []
for r in corr:
    cand = by_key.get((r["corp_code"], r["doc_group"], r["doc_subtype"]), [])
    earlier = [c for c in cand if c["rcept_dt"] <= r["rcept_dt"]]
    sizes.append(len(earlier))
c = Counter(sizes)
print(f"  후보 0개(원본 없음): {c[0]}건")
print(f"  후보 1개(바로 확정): {c[1]}건")
print(f"  후보 2개 이상: {sum(n for k, n in c.items() if k >= 2)}건")
print(f"  후보 수 중앙값: {sorted(sizes)[len(sizes)//2]}")
