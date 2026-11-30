"""대비표 검출 로직을 고쳐 전수 재측정한다.

z07 에서 서술형 8건의 '정정사유' 뒤에 "정정 전 정정 후" 헤더가 그대로 나왔다.
기존 검출은 이랬다.

    if ("정정전" in flat and "정정후" in flat) or ("정 정 전" in flat and "정 정 후" in flat):

"정정 전"(한 칸)은 두 패턴 어디에도 안 걸린다. 공백 변형이 최소 세 가지다.
공백을 모두 제거하고 비교하는 게 맞다.
"""

import json
import re
from collections import Counter

from _paths import corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

TAG = re.compile(r"<[^>]+>")
WS = re.compile(r"\s+")
corr = [r for r in rows if r.get("is_correction")]


def flat_text(path, limit=400_000):
    raw = path.read_bytes()[:limit].decode("utf-8", errors="replace")
    return WS.sub(" ", TAG.sub(" ", raw))


old_hit = new_hit = 0
no_file = 0
old_miss_new_hit = []
still_missing = []
by_group_new = Counter()
tot_by_group = Counter(r["doc_group"] for r in corr)

for r in corr:
    files = sorted((ROOT / r["file_path"]).glob("*"))
    if not files:
        no_file += 1
        continue
    flat = flat_text(files[0])
    nospace = flat.replace(" ", "")

    old = ("정정전" in flat and "정정후" in flat) or ("정 정 전" in flat and "정 정 후" in flat)
    new = "정정전" in nospace and "정정후" in nospace

    old_hit += old
    if new:
        new_hit += 1
        by_group_new[r["doc_group"]] += 1
        if not old:
            old_miss_new_hit.append(r)
    else:
        still_missing.append(r)

n = len(corr)
print(f"정정공시 {n}건 (파일 없음 {no_file}건 제외)\n")
print(f"  기존 검출 (공백 변형 미처리)  {old_hit:>5}  ({old_hit/n:.1%})")
print(f"  수정 검출 (공백 제거 후 비교)  {new_hit:>5}  ({new_hit/n:.1%})")
print(f"  기존이 놓쳤던 건               {len(old_miss_new_hit):>5}")

print("\n=== 기존 검출이 놓쳤던 문서 ===")
for r in old_miss_new_hit:
    print(f"  {r['corp_name']:<14} {r['rcept_no']}  {r['doc_group']:<9} {r['report_nm'][:30]}")

print("\n=== 수정 후에도 대비표가 없는 문서 ===")
for r in still_missing:
    files = sorted((ROOT / r["file_path"]).glob("*"))
    fmt = r["file_format"]
    print(f"  {r['corp_name']:<14} {r['rcept_no']}  {r['doc_group']:<9} "
          f"{r['report_nm'][:26]:<26} file_format={fmt}")

print("\n=== 그룹별 (수정 검출) ===")
for g in sorted(tot_by_group):
    print(f"  {g:<9} {by_group_new[g]:>4}/{tot_by_group[g]:<5} ({by_group_new[g]/tot_by_group[g]:.0%})")

print("\n=== 실제로 쓰이는 공백 변형 ===")
variants = Counter()
for r in corr[:400]:
    files = sorted((ROOT / r["file_path"]).glob("*"))
    if not files:
        continue
    flat = flat_text(files[0])
    for v in ["정정전", "정정 전", "정 정 전", "정정  전"]:
        if v in flat:
            variants[v] += 1
for v, c in variants.most_common():
    print(f"  {v!r:<12} {c}건 (표본 400)")
