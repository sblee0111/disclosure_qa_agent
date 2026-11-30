"""문서의 하이퍼링크(a 태그/속성)에 다른 공시의 접수번호가 들어 있는지 전 그룹에서 확인한다.

a01 에서 정정공시 본문 '텍스트'만 검사해 3.5% 로 나왔는데, e02 에서 해지 공시의
a 태그 속성에 원계약 접수번호가 있는 걸 발견했다. 정정도 같은 구조라면
제출일 매칭(복수 후보 4%) 대신 확정 연결이 된다.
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

RCEPT = re.compile(r"\b(20\d{12})\b")
# 태그 속성 안(따옴표 사이)에 있는 접수번호만 본다. 본문 텍스트는 a01 에서 이미 봤다.
ATTR = re.compile(r"""<[^>]*?["'][^"']*?(20\d{12})[^"']*?["'][^>]*?>""")

by_rcept = {r["rcept_no"]: r for r in rows}

for group in ["exchange", "major", "periodic", "holding"]:
    corr = [r for r in rows if r["doc_group"] == group and r.get("is_correction")]
    print("=" * 70)
    print(f"[{group}] 정정공시 {len(corr)}건 — 태그 속성 내 접수번호")
    print("=" * 70)
    hit = 0
    in_corpus = 0
    samples = []
    for r in corr[:250]:
        files = sorted((ROOT / r["file_path"]).glob("*"))
        if not files:
            continue
        text = files[0].read_bytes()[:400_000].decode("utf-8", errors="replace")
        found = {n for n in ATTR.findall(text) if n != r["rcept_no"]}
        if found:
            hit += 1
            known = [n for n in found if n in by_rcept]
            if known:
                in_corpus += 1
            if len(samples) < 4:
                samples.append((r["corp_name"], r["rcept_no"], sorted(found)[:2], len(known)))
    n = min(len(corr), 250)
    print(f"  표본 {n}건 중 속성에 다른 접수번호 발견: {hit}건 ({hit/max(n,1):.0%})")
    print(f"    그 중 코퍼스에 실제 존재하는 문서를 가리킴: {in_corpus}건")
    for s in samples:
        print(f"    {s[0]:<14} {s[1]} -> {s[2]}  (코퍼스 내 {s[3]}건)")
    print()
