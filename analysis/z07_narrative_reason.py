"""대비표 없는 서술형 8건에서 '정정사유' 텍스트가 실제로 뽑히는지 확인한다.

합의: 이 8건은 원문 비교를 시도하지 않고 정정사유 텍스트를 근거로 제시한다.
전제는 "정정사유가 이미 파싱되는 필드라 추가 비용 0" 이므로 그걸 검증한다.
"""

import json
import re

from _paths import corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

TAG = re.compile(r"<[^>]+>")
WS = re.compile(r"\s+")

# z04 로 특정한 서술형 8건 (XML 미제공 2건 제외)
NARRATIVE = [
    "20231005000478", "20231005000482", "20240322000986", "20240326000894",
    "20240326001023", "20240328001188", "20240516001695", "20241230000635",
]

LABELS = ["정정사유", "정정 사유", "정정사항", "정정 사항", "변경사항"]


def extract_reason(text: str) -> tuple[str, str] | None:
    """라벨 뒤 텍스트를 정정사유로 뽑는다."""
    for lab in LABELS:
        i = text.find(lab)
        if i < 0:
            continue
        seg = text[i + len(lab): i + len(lab) + 400].strip(" :：　")
        seg = WS.sub(" ", seg).strip()
        if seg:
            return lab, seg
    return None


print(f"서술형 정정 {len(NARRATIVE)}건 — 정정사유 추출 가능 여부\n")
ok = 0
for rc in NARRATIVE:
    r = next((x for x in rows if x["rcept_no"] == rc), None)
    if r is None:
        print(f"{rc}: manifest 없음"); continue
    files = sorted((ROOT / r["file_path"]).glob("*.xml"))
    if not files:
        print(f"{rc}: xml 없음"); continue
    raw = files[0].read_bytes()[:400_000].decode("utf-8", errors="replace")
    flat = WS.sub(" ", TAG.sub(" ", raw))
    got = extract_reason(flat)
    print(f"{r['corp_name']:<12} {rc}  {r['report_nm'][:26]}")
    if got:
        ok += 1
        lab, seg = got
        print(f"   [{lab}] {seg[:170]}")
    else:
        print("   추출 실패")
    print()

print(f"=> 추출 성공 {ok}/{len(NARRATIVE)}건")
