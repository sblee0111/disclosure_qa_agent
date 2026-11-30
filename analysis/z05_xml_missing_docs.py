"""원본 XML 미제공 3건의 실제 파일 구성과 is_latest 영향을 확인한다.

리뷰 지적: 이 3건이 periodic 파이프라인에서 빠지면 체인에서도 빠지고,
특히 KB금융 사업보고서(2025.12) 정정본(2026-06-19)이 누락되면
list_filings 가 3월 원본을 최신본으로 오판한다.
"""

import json
import sys
from pathlib import Path

from _paths import corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

TARGETS = ["20260619000667", "20240514001522", "20260513000860"]

print("=== 원본 XML 미제공 3건의 파일 구성 ===\n")
for rc in TARGETS:
    r = next((x for x in rows if x["rcept_no"] == rc), None)
    if r is None:
        print(f"{rc}: manifest 에 없음"); continue
    d = ROOT / r["file_path"]
    files = sorted(d.glob("*")) if d.is_dir() else []
    print(f"{r['corp_name']:<16} {rc}  {r['report_nm']}")
    print(f"  base={r['base_year']}.{r['base_month']:02d}  rcept_dt={r['rcept_dt']}  "
          f"is_correction={r['is_correction']}  file_format={r['file_format']}  n_files={r['n_files']}")
    if not files:
        print("  (파일 없음)")
    for f in files:
        kind = ""
        head = f.read_bytes()[:2048]
        if f.suffix.lower() == ".pdf" or head[:4] == b"%PDF":
            kind = "PDF"
        elif b"<html" in head.lower() or b"<!doctype" in head.lower():
            kind = "HTML"
        elif b"<?xml" in head[:200]:
            kind = "XML"
        size = f.stat().st_size
        # 본문 분량 추정 (태그 제거 후 글자수)
        chars = ""
        if kind in ("HTML", "XML"):
            import re
            t = re.sub(r"<[^>]+>", " ", f.read_bytes().decode("utf-8", errors="replace"))
            chars = f"  텍스트 {len(re.sub(r'\\s+', ' ', t).strip()):,}자"
        print(f"    {f.name:<34} {size/1024:>8,.0f}KB  {kind}{chars}")
    print()

print("=== is_latest 영향: 같은 기업·기수의 정기공시 ===\n")
for rc, label in [("20260619000667", "KB금융 사업보고서(2025.12)"),
                  ("20240514001522", "한화오션 분기보고서(2024.03)"),
                  ("20260513000860", "한화에어로 분기보고서(2026.03)")]:
    r = next((x for x in rows if x["rcept_no"] == rc), None)
    if r is None:
        continue
    same = [x for x in rows
            if x["corp_code"] == r["corp_code"] and x["doc_group"] == "periodic"
            and x["base_year"] == r["base_year"] and x["base_month"] == r["base_month"]]
    same.sort(key=lambda x: x["rcept_dt"])
    print(f"--- {label} ---")
    for x in same:
        mark = "  <-- XML 미제공" if x["rcept_no"] in TARGETS else ""
        latest = "  [최신 접수]" if x is same[-1] else ""
        print(f"  {x['rcept_dt']}  {x['rcept_no']}  {x['report_nm'][:34]:<34}"
              f" 정정={x['is_correction']}{latest}{mark}")
    if same and same[-1]["rcept_no"] in TARGETS:
        prev = same[-2] if len(same) > 1 else None
        print(f"  => 최신본이 XML 미제공 문서다. 제외하면 "
              f"{prev['rcept_no'] if prev else '없음'}({prev['rcept_dt'] if prev else '-'})를 최신본으로 오판한다.")
    print()
