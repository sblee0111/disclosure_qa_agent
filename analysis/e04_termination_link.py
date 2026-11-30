"""해지 -> 원계약 연결을 '관련공시'의 날짜 + 서류명으로 시도한다.

e02: 해지 20건 전부에 '관련공시' = '2024-10-15 단일판매ㆍ공급계약체결' 형태가 있다.
e03: 태그 속성의 접수번호는 DART 번호라 코퍼스의 거래소공시 rcept_no 와 체계가 달라
     직접 조인되지 않는다(250건 중 1건).
=> 남은 키는 (기업, 관련공시 날짜, 서류 종류) 다.
"""

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from bs4 import BeautifulSoup

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

NUM_PREFIX = re.compile(r"^\s*\d+\s*[.)]\s*")
REL = re.compile(r"(20\d{2})-(\d{2})-(\d{2})\s*([^\d]{2,30})")

by_corp_dt = defaultdict(list)
for r in rows:
    if r["doc_group"] == "exchange":
        by_corp_dt[(r["corp_code"], r["rcept_dt"])].append(r)

MIN_DT = min(r["rcept_dt"] for r in rows)


def related(path):
    soup = BeautifulSoup(path.read_bytes().decode("utf-8"), "lxml")
    for t in soup.find_all("table"):
        for tr in t.find_all("tr"):
            cells = [" ".join(c.get_text(" ", strip=True).split()) for c in tr.find_all(["td", "th"])]
            cells = [c for c in cells if c]
            if len(cells) >= 2 and "관련공시" in NUM_PREFIX.sub("", cells[-2]):
                return cells[-1]
    return None


term = [r for r in rows if r["doc_group"] == "exchange" and r["doc_subtype"] == "단일판매공급계약해지"]
print(f"해지 공시 {len(term)}건\n")

ok = out_of_corpus = miss = 0
for r in sorted(term, key=lambda x: x["rcept_dt"]):
    files = sorted((ROOT / r["file_path"]).glob("*"))
    rel = related(files[0]) if files else None
    hits = REL.findall(rel or "")
    # 관련공시에 여러 건이 나열되면 '계약체결'류를 우선한다
    picked = None
    for y, m, d, kind in hits:
        if "체결" in kind:
            picked = (f"{y}{m}{d}", kind.strip())
            break
    if picked is None and hits:
        y, m, d, kind = hits[0]
        picked = (f"{y}{m}{d}", kind.strip())

    if picked is None:
        miss += 1
        status = "관련공시 없음"
        cand = []
    else:
        dt, kind = picked
        cand = by_corp_dt.get((r["corp_code"], dt), [])
        if cand:
            ok += 1
            status = f"확정 {cand[0]['rcept_no']} ({cand[0]['doc_subtype']})"
        elif dt < MIN_DT:
            out_of_corpus += 1
            status = f"원계약 {dt} 코퍼스 밖"
        else:
            miss += 1
            status = f"원계약 {dt} 못 찾음"
    print(f"  {r['corp_name']:<14} {r['rcept_dt']}  ->  {status}")

n = len(term)
print(f"\n  확정 연결      {ok}/{n}  ({ok/n:.0%})")
print(f"  코퍼스 밖      {out_of_corpus}/{n}  ({out_of_corpus/n:.0%})")
print(f"  실패          {miss}/{n}  ({miss/n:.0%})")
print(f"\n  연결 가능한 것 중 성공률: {ok}/{ok+miss} = {ok/max(ok+miss,1):.0%}")
