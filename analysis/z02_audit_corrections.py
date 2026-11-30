"""전수 감사 2 — 정정공시 1,004건 전량 + 그룹별 텍스트 총량 전수.

재검증 대상 (문서에 적힌 값):
  analysis-corrections.md  대비표 98% (표본 400건)
                           본문에 자기 외 접수번호 3.5% (표본 200건)
                           라벨 99.8% / 날짜추출 100% / 연결 49·18·31·2%  <- 이미 전수
  analysis-major-holding   e03 태그속성 접수번호 (exchange 표본 250건)
  data-notes.md            그룹별 텍스트 (표본 40개씩): periodic 354M / holding 17M
                           / major 3M / exchange 3M = 3.77억자
"""

# ⚠ 대비표 검출이 '정정 전'(한 칸)을 놓친다 (함정 ⑨). z08_diff_detect_fix.py 가 바로잡았다.

import json
import re
import sys
from collections import Counter
from pathlib import Path

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

TAG = re.compile(rb"<[^>]*>")
WS = re.compile(r"\s+")
TAGSTR = re.compile(r"<[^>]+>")
RCEPT = re.compile(r"\b(20\d{12})\b")
ATTR = re.compile(r"""<[^>]*?["'][^"']*?(20\d{12})[^"']*?["'][^>]*?>""")

# ---------------------------------------------------------------- 그룹별 텍스트 전수
print("=" * 76)
print("[그룹별 텍스트 총량 — 전수]  (문서 기재: 표본 40개씩 추정 periodic 354M / holding 17M / major 3M / exchange 3M)")
print("=" * 76)
group_chars = Counter()
group_bytes = Counter()
for r in rows:
    g = r["doc_group"]
    if g == "periodic":
        continue  # z01 에서 섹션 단위로 전수 측정
    for p in (ROOT / r["file_path"]).glob("*"):
        if not p.is_file():
            continue
        raw = p.read_bytes()
        group_bytes[g] += len(raw)
        text = TAG.sub(b" ", raw).decode("utf-8", errors="replace")
        group_chars[g] += len(WS.sub(" ", text).strip())

for g in ["major", "exchange", "holding"]:
    print(f"  {g:<9} {group_bytes[g]/1e9:>6.2f}GB  텍스트 {group_chars[g]/1e6:>8,.0f}M자")

# ---------------------------------------------------------------- 정정 전수
print("\n" + "=" * 76)
print("[정정공시 전수 1,004건]  (문서 기재: 대비표 98%/표본400, 본문 접수번호 3.5%/표본200)")
print("=" * 76)
corr = [r for r in rows if r.get("is_correction")]


def body(r, limit=400_000):
    files = sorted((ROOT / r["file_path"]).glob("*"))
    if not files:
        return None, None
    raw = files[0].read_bytes()[:limit]
    return raw.decode("utf-8", errors="replace"), files[0]


diff_hit = diff_miss = 0
text_rcept = attr_rcept = 0
by_group = Counter()
checked = 0
for r in corr:
    t, _ = body(r)
    if t is None:
        continue
    checked += 1
    flat = WS.sub(" ", TAGSTR.sub(" ", t))
    if ("정정전" in flat and "정정후" in flat) or ("정 정 전" in flat and "정 정 후" in flat):
        diff_hit += 1
        by_group[r["doc_group"]] += 1
    else:
        diff_miss += 1
    if {n for n in RCEPT.findall(flat) if n != r["rcept_no"]}:
        text_rcept += 1
    if {n for n in ATTR.findall(t) if n != r["rcept_no"]}:
        attr_rcept += 1

print(f"  검사 {checked}건")
print(f"  정정전/정정후 대비표 포함   {diff_hit:>5}  ({diff_hit/checked:.1%})   미포함 {diff_miss}")
print(f"    그룹별 포함: {dict(by_group)}")
tot_by_group = Counter(r["doc_group"] for r in corr)
for g in sorted(tot_by_group):
    print(f"      {g:<9} {by_group[g]:>4}/{tot_by_group[g]:<4} ({by_group[g]/tot_by_group[g]:.0%})")
print(f"  본문 텍스트에 자기 외 접수번호  {text_rcept:>5}  ({text_rcept/checked:.1%})")
print(f"  태그 속성에 자기 외 접수번호    {attr_rcept:>5}  ({attr_rcept/checked:.1%})")

# ---------------------------------------------------------------- exchange charset 전수 재확인
print("\n" + "=" * 76)
print("[exchange charset 전수 재확인]  (문서 기재: euc-kr 선언 100% / UTF-8 디코딩 100%)")
print("=" * 76)
ex = [r for r in rows if r["doc_group"] == "exchange"]
euckr = utf8ok = 0
for r in ex:
    files = sorted((ROOT / r["file_path"]).glob("*"))
    if not files:
        continue
    raw = files[0].read_bytes()
    if b"euc-kr" in raw[:800].lower():
        euckr += 1
    try:
        raw.decode("utf-8")
        utf8ok += 1
    except UnicodeDecodeError:
        pass
print(f"  euc-kr 선언 {euckr}/{len(ex)} ({euckr/len(ex):.1%})")
print(f"  UTF-8 디코딩 성공 {utf8ok}/{len(ex)} ({utf8ok/len(ex):.1%})")
