"""정정 대비표가 없는 정정공시를 특정한다.

z02 전수 결과: exchange 631/631, major 173/173, holding 41/41 은 100% 이고
periodic 만 149/159 (94%) 다. 나머지 10건이 어떤 문서인지, 대신 무엇이 들어
있는지를 확인해 담당자에게 케이스로 넘긴다.
"""

import json
import re
import sys
from pathlib import Path

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

TAGSTR = re.compile(r"<[^>]+>")
WS = re.compile(r"\s+")
DATE = re.compile(r"(20\d{2})\s*[-.년]\s*(\d{1,2})\s*[-.월]\s*(\d{1,2})")
LABELS = ["정정관련 공시서류제출일", "정정대상 공시서류의 최초제출일",
          "최초제출일", "정정관련공시서류제출일", "공시서류제출일"]
HINTS = ["정정사유", "정정사항", "정정 사유", "변경사항", "정정신고", "정 정 신 고"]

corr = [r for r in rows if r.get("is_correction") and r["doc_group"] == "periodic"]
print(f"periodic 정정공시 {len(corr)}건 검사\n")

missing = []
for r in corr:
    files = sorted((ROOT / r["file_path"]).glob("*"))
    if not files:
        missing.append((r, "파일 없음", None))
        continue
    raw = files[0].read_bytes()[:400_000].decode("utf-8", errors="replace")
    flat = WS.sub(" ", TAGSTR.sub(" ", raw))
    has = ("정정전" in flat and "정정후" in flat) or ("정 정 전" in flat and "정 정 후" in flat)
    if has:
        continue
    # 대비표가 없다면 대신 무엇이 있는가
    found = [h for h in HINTS if h in flat]
    d = None
    for lab in LABELS:
        i = flat.find(lab)
        if i >= 0:
            m = DATE.search(flat, i, i + 200)
            if m:
                d = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
            break
    missing.append((r, ", ".join(found) if found else "정정 관련 표기 없음", d))

print(f"대비표 없는 정정공시: {len(missing)}건\n")
print(f"{'기업':<14} {'접수번호':<16} {'보고서':<22} {'대상제출일':<12} 대신 들어있는 것")
print("-" * 108)
for r, hints, d in sorted(missing, key=lambda x: x[0]["rcept_dt"]):
    print(f"{r['corp_name']:<14} {r['rcept_no']:<16} {r['report_nm'][:22]:<22} {str(d):<12} {hints}")

out = INTERIM_DIR / "periodic_corrections_nodiff.json"
if out.parent.exists():
    out.write_text(json.dumps([
        {"doc_id": r["doc_id"], "rcept_no": r["rcept_no"], "corp_name": r["corp_name"],
         "report_nm": r["report_nm"], "rcept_dt": r["rcept_dt"],
         "corrects_rcept_dt": d, "hints": hints, "file_path": r["file_path"]}
        for r, hints, d in missing
    ], ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n-> {out}")
