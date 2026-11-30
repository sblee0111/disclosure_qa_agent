"""정정공시 본문에 원본을 식별할 단서가 무엇이 있는지 직접 들여다본다.

a01 결과: manifest 에 연결 필드 없음, 본문에 원 접수번호도 3.5% 뿐,
같은 기업·유형 안 원본 후보 중앙값 7개. 그렇다면 본문에 무엇이 있는가?
"""

import json
import re
from pathlib import Path

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
corr = [r for r in rows if r.get("is_correction")]

TAG = re.compile(r"<[^>]+>")
WS = re.compile(r"[ \t]+")


def head_text(r, n=1400):
    d = ROOT / r["file_path"]
    files = sorted(d.glob("*")) if d.is_dir() else []
    if not files:
        return ""
    raw = files[0].read_bytes()[:200_000]
    text = raw.decode("utf-8", errors="replace")
    text = TAG.sub(" ", text)
    lines = [WS.sub(" ", ln).strip() for ln in text.splitlines()]
    return "\n".join([ln for ln in lines if ln])[:n]


for group in ["exchange", "major", "periodic", "holding"]:
    r = next(x for x in corr if x["doc_group"] == group)
    print("=" * 78)
    print(f"[{group}] {r['report_nm']}  rcept={r['rcept_no']}  ({r['corp_name']})")
    print("=" * 78)
    print(head_text(r))
    print()

# 정정 관련 키워드가 얼마나 보편적으로 등장하는지
print("=" * 78)
print("정정 단서 키워드 출현율 (정정공시 300건 표본)")
print("=" * 78)
KEYS = ["정정신고", "정정일자", "정정사유", "정정전", "정정후", "최초제출일",
        "최초 제출일", "제출일자", "보고서제출일", "정정 전", "정정 후"]
hits = {k: 0 for k in KEYS}
n = 0
for r in corr[:300]:
    t = head_text(r, 20000)
    if not t:
        continue
    n += 1
    for k in KEYS:
        if k in t:
            hits[k] += 1
for k, v in sorted(hits.items(), key=lambda kv: -kv[1]):
    print(f"  {k:<12} {v:>4} / {n}  ({v/n:.0%})" if n else k)
