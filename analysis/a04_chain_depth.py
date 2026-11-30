"""a03 에서 원본 0건이 507건(50%) 나온 이유를 가른다.

가설 A: 정정의 정정 -> 대상이 원본이 아니라 이전 '정정본'이다 (체인 2단계 이상)
가설 B: 원본이 코퍼스 수집 범위 밖이다
가설 C: 본문의 '제출일'과 manifest 의 rcept_dt 가 다르다
"""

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

TAG = re.compile(r"<[^>]+>")
DATE = re.compile(r"(20\d{2})\s*[-.년]\s*(\d{1,2})\s*[-.월]\s*(\d{1,2})")
LABELS = ["정정관련 공시서류제출일", "정정대상 공시서류의 최초제출일",
          "최초제출일", "정정관련공시서류제출일", "공시서류제출일"]

MIN_DT = min(r["rcept_dt"] for r in rows)


def body(r, limit=300_000):
    d = ROOT / r["file_path"]
    files = sorted(d.glob("*")) if d.is_dir() else []
    if not files:
        return ""
    return re.sub(r"\s+", " ", TAG.sub(" ", files[0].read_bytes()[:limit].decode("utf-8", errors="replace")))


def target_date(text):
    for lab in LABELS:
        i = text.find(lab)
        if i < 0:
            continue
        m = DATE.search(text, i, i + 200)
        if m:
            return f"{m.group(1)}{int(m.group(2)):02d}{int(m.group(3)):02d}"
    return None


# 전체(정정 포함)를 대상으로 인덱싱
all_by = {}
for r in rows:
    all_by.setdefault((r["corp_code"], r["doc_group"]), []).append(r)

verdict = Counter()
depth_examples = []

for r in corr:
    t = body(r)
    if not t:
        continue
    d = target_date(t)
    if not d:
        continue

    same_day = [c for c in all_by.get((r["corp_code"], r["doc_group"]), [])
                if c["rcept_dt"] == d and c["rcept_no"] != r["rcept_no"]]
    originals = [c for c in same_day if not c.get("is_correction")]
    corrections = [c for c in same_day if c.get("is_correction")]

    if originals:
        verdict["원본에 직접 연결"] += 1
    elif corrections:
        verdict["이전 정정본에 연결 (체인 2단계+)"] += 1
        if len(depth_examples) < 4:
            depth_examples.append((r["corp_name"], r["doc_group"], r["rcept_dt"], d, len(corrections)))
    elif d < MIN_DT:
        verdict["대상이 코퍼스 수집 시작일 이전"] += 1
    else:
        verdict["해당 날짜에 문서 없음"] += 1

total = sum(verdict.values())
print(f"정정공시 {total}건 (본문·날짜 확보분)\n")
for k, v in verdict.most_common():
    print(f"  {k:<32} {v:>4}  ({v/total:.0%})")

print(f"\n  코퍼스 수집 시작일: {MIN_DT}")
for e in depth_examples:
    print(f"    체인 예: {e[0]} [{e[1]}] 정정본 {e[2]} -> 대상 {e[3]} (그날 정정본 {e[4]}건)")

# '해당 날짜에 문서 없음' 이 정말 없는지, 날짜 오차 ±3일로 재확인
print("\n=== 날짜 오차 허용(±3일) 시 회수율 ===")
def shift(d, k):
    import datetime
    dt = datetime.date(int(d[:4]), int(d[4:6]), int(d[6:])) + datetime.timedelta(days=k)
    return dt.strftime("%Y%m%d")

recovered = 0
still_none = 0
for r in corr:
    t = body(r)
    if not t:
        continue
    d = target_date(t)
    if not d or d < MIN_DT:
        continue
    pool = all_by.get((r["corp_code"], r["doc_group"]), [])
    exact = [c for c in pool if c["rcept_dt"] == d and c["rcept_no"] != r["rcept_no"]]
    if exact:
        continue
    near = [c for c in pool if c["rcept_dt"] in {shift(d, k) for k in (-3, -2, -1, 1, 2, 3)}
            and c["rcept_no"] != r["rcept_no"]]
    if near:
        recovered += 1
    else:
        still_none += 1
print(f"  ±3일로 찾아짐: {recovered}건 / 그래도 없음: {still_none}건")
