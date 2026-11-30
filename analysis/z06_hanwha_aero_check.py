"""리뷰 주장 두 가지를 실물로 검증한다.

주장 A: 한화에어로 viewer.html 본문에 '기재정정' 표기가 있다
        -> manifest 는 is_correction=False 다. 어긋나면 체인 구성에 영향.
주장 B: 대비표 부재가 periodic 정정의 공통 특성이다 (전체 재제출 방식이라)
        -> 그렇다면 149/159(94%)가 대비표를 갖는 것과 모순된다. 어느 쪽인가.
"""

import json
import re
import sys
from collections import Counter

from _paths import corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

TAG = re.compile(r"<[^>]+>")
WS = re.compile(r"\s+")


def text_of(path, limit=None):
    raw = path.read_bytes()
    if limit:
        raw = raw[:limit]
    return WS.sub(" ", TAG.sub(" ", raw.decode("utf-8", errors="replace"))).strip()


print("=" * 72)
print("주장 A — 한화에어로 viewer.html 의 정정 표기")
print("=" * 72)
r = next(x for x in rows if x["rcept_no"] == "20260513000860")
print(f"manifest:  report_nm={r['report_nm']!r}  is_correction={r['is_correction']}")
html = next(p for p in (ROOT / r["file_path"]).glob("*viewer.html"))
t = text_of(html)
print(f"viewer.html 텍스트: {len(t):,}자\n")

KEYS = ["기재정정", "정정신고", "정 정 신 고", "정정전", "정정후", "정 정 전", "정 정 후",
        "정정사유", "정정사항", "정정대상", "최초제출일", "정정일자"]
for k in KEYS:
    n = t.count(k)
    print(f"  {k:<10} {n:>4}회" + ("" if n else "   (없음)"))

i = t.find("기재정정")
if i >= 0:
    print(f"\n  '기재정정' 주변:\n    ...{t[max(0,i-160):i+160]}...")

print("\n" + "=" * 72)
print("주장 B — 대비표 부재가 periodic 정정의 공통 특성인가")
print("=" * 72)
per_corr = [x for x in rows if x["doc_group"] == "periodic" and x.get("is_correction")]
have = nohave = 0
by_corp_no = Counter()
for x in per_corr:
    files = sorted((ROOT / x["file_path"]).glob("*"))
    if not files:
        nohave += 1
        by_corp_no[x["corp_name"]] += 1
        continue
    flat = text_of(files[0], 400_000)
    if ("정정전" in flat and "정정후" in flat) or ("정 정 전" in flat and "정 정 후" in flat):
        have += 1
    else:
        nohave += 1
        by_corp_no[x["corp_name"]] += 1

print(f"  periodic 정정 {len(per_corr)}건")
print(f"    대비표 있음 {have}건 ({have/len(per_corr):.0%})")
print(f"    대비표 없음 {nohave}건 ({nohave/len(per_corr):.0%})")
print(f"\n  대비표 없는 건의 기업 분포: {dict(by_corp_no)}")

fin = {"KB금융", "신한지주", "하나금융지주", "우리금융지주", "메리츠금융지주",
       "삼성생명", "삼성화재해상보험", "미래에셋증권"}
n_fin = sum(v for k, v in by_corp_no.items() if k in fin)
print(f"  그중 금융지주·보험: {n_fin}건 / {sum(by_corp_no.values())}건")

print("\n  => 대비표를 갖는 periodic 정정이 다수라면 '전체 재제출이라 대비표가 없다'는")
print("     전체 특성이 아니라 일부 제출인의 서식 차이로 봐야 한다.")
