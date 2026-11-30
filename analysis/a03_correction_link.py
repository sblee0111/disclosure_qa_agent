"""정정 -> 원본 연결이 실제로 몇 %나 자동 확정되는지 측정한다.

a02 에서 확인한 단서:
  exchange: '2. 정정관련 공시서류제출일'   YYYY-MM-DD
  major   : '2. 정정대상 공시서류의 최초제출일'  YYYY년 MM월 DD일
연결 키 = (corp_code, doc_group, 원본제출일) 로 좁히면 후보가 몇 개로 줄어드는가.
"""

# ⚠ 대비표 검출이 '정정전' / '정 정 전' 두 패턴만 본다 (함정 ⑨).
#   '정정 전'(한 칸)을 놓쳐 8건을 오분류했다. 바로잡은 판은 z08_diff_detect_fix.py.
#   지금 정본은 lib.text.contains_all() 이다.

import json
import re
import sys
from collections import Counter
from pathlib import Path

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
corr = [r for r in rows if r.get("is_correction")]
orig = [r for r in rows if not r.get("is_correction")]

TAG = re.compile(r"<[^>]+>")
# 2025-07-28 / 2024년 11월 18일 / 2025.07.28 세 표기를 모두 받는다
DATE = re.compile(r"(20\d{2})\s*[-.년]\s*(\d{1,2})\s*[-.월]\s*(\d{1,2})")
LABELS = ["정정관련 공시서류제출일", "정정대상 공시서류의 최초제출일",
          "최초제출일", "정정관련공시서류제출일", "공시서류제출일"]


def body(r, limit=300_000):
    d = ROOT / r["file_path"]
    files = sorted(d.glob("*")) if d.is_dir() else []
    if not files:
        return ""
    text = files[0].read_bytes()[:limit].decode("utf-8", errors="replace")
    return re.sub(r"\s+", " ", TAG.sub(" ", text))


def find_original_date(text):
    """라벨 뒤에 처음 나오는 날짜를 원본 제출일로 본다."""
    for lab in LABELS:
        i = text.find(lab)
        if i < 0:
            continue
        m = DATE.search(text, i, i + 200)
        if m:
            return f"{m.group(1)}{int(m.group(2)):02d}{int(m.group(3)):02d}"
    return None


by_corp_group = {}
for r in orig:
    by_corp_group.setdefault((r["corp_code"], r["doc_group"]), []).append(r)

stats = Counter()
cand_sizes = []
label_found = Counter()
examples = []

for r in corr:
    text = body(r)
    if not text:
        stats["본문없음"] += 1
        continue
    for lab in LABELS:
        if lab in text:
            label_found[lab] += 1
            break
    else:
        label_found["(라벨 없음)"] += 1

    d = find_original_date(text)
    if not d:
        stats["날짜 추출 실패"] += 1
        continue
    stats["날짜 추출 성공"] += 1

    cands = [c for c in by_corp_group.get((r["corp_code"], r["doc_group"]), []) if c["rcept_dt"] == d]
    cand_sizes.append(len(cands))
    if len(cands) == 1:
        stats["원본 1건 확정"] += 1
    elif len(cands) == 0:
        stats["원본 0건"] += 1
    else:
        stats["원본 2건 이상"] += 1
        if len(examples) < 3:
            examples.append((r["corp_name"], r["doc_group"], d, len(cands)))

n = len(corr)
print(f"정정공시 {n}건 분석\n")
print("=== 정정 라벨 출현 ===")
for k, v in label_found.most_common():
    print(f"  {k:<28} {v:>4}  ({v/n:.0%})")

print("\n=== 원본 제출일 추출 및 매칭 ===")
for k in ["날짜 추출 성공", "날짜 추출 실패", "본문없음", "원본 1건 확정", "원본 0건", "원본 2건 이상"]:
    if stats[k]:
        print(f"  {k:<16} {stats[k]:>4}  ({stats[k]/n:.0%})")

if cand_sizes:
    c = Counter(cand_sizes)
    print(f"\n  후보 수 분포: {dict(sorted(c.items()))}")
for e in examples:
    print(f"    복수 후보 예: {e[0]} [{e[1]}] {e[2]} -> {e[3]}건")

print("\n=== 정정전/정정후 대비표 존재 여부 ===")
diff_hit = 0
checked = 0
for r in corr[:400]:
    t = body(r, 200_000)
    if not t:
        continue
    checked += 1
    if ("정정전" in t and "정정후" in t) or ("정 정 전" in t and "정 정 후" in t):
        diff_hit += 1
print(f"  표본 {checked}건 중 정정전/정정후 대비표 포함: {diff_hit}건 ({diff_hit/checked:.0%})")
