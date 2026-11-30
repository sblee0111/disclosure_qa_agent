"""g01 별칭 사전을 보강한다.

빠진 것:
  1. universe.csv 의 corp_eng_name (70/70 채워져 있는데 안 넣었다)
  2. 자간 공백 — major 표지가 '에 이 치 디 현 대 중 공 업 주 식 회 사' 처럼 한 글자씩 띄어져 있다
  3. 별칭이 1개뿐인 9개사 — major/holding 문서가 없어 수집이 안 됐다. 정기공시 표지에서 보강
"""

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from lxml import etree

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
ALIAS = INTERIM_DIR / "company_alias.json"
PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)

rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
with (ROOT / "universe.csv").open(encoding="utf-8-sig", newline="") as fh:
    universe = list(csv.DictReader(fh))
out = json.loads(ALIAS.read_text(encoding="utf-8"))

print("=== universe.csv 의 note 컬럼 (수집 예외) ===")
for u in universe:
    if u.get("note"):
        print(f"  {u['corp_name']:<22} {u['note']}")

# 단어 경계 필수. 없으면 'KT CORPORATION' -> 'KTORATION' 이 된다(실측).
SUFFIX = re.compile(
    r"(주식회사|㈜|\(주\)|주\)|\b(?:Co\.,? ?Ltd\.?|CO\.,LTD|Inc\.?|Corp(?:oration)?\.?)\b)", re.I
)


def despace(s: str) -> str:
    """'에 이 치 디 현 대' 처럼 한 글자씩 띄어쓴 표기를 붙인다.

    공백으로 나눈 토큰이 전부 1글자면 자간 표기로 본다.
    """
    parts = s.split()
    if len(parts) >= 4 and all(len(p) == 1 for p in parts):
        return "".join(parts)
    return s


def strip_legal(s):
    return re.sub(r"\s+", "", SUFFIX.sub("", s)).strip()


def variants(s):
    v = {s, despace(s)}
    v |= {strip_legal(x) for x in list(v)}
    v |= {re.sub(r"\s+", "", x) for x in list(v)}
    return {x for x in v if x}


# 1) 영문명 + 기존 별칭 정규화
for u in universe:
    code = u["corp_code"]
    names = set(out[code]["aliases"])
    for n in list(names):
        names |= variants(n)
    if u.get("corp_eng_name"):
        e = u["corp_eng_name"].strip()
        names.add(e)
        names.add(strip_legal(e))
    out[code]["aliases"] = sorted(n for n in names if n)
    out[code]["corp_eng_name"] = u.get("corp_eng_name")
    out[code]["market"] = u.get("market")
    out[code]["note"] = u.get("note") or None

# 2) 별칭이 적은 기업을 정기공시 표지에서 보강
thin = [c for c, v in out.items() if len({a for a in v["aliases"] if not re.match(r"^[A-Za-z]", a)}) <= 2]
print(f"\n=== 한글 별칭이 2개 이하인 기업: {len(thin)}개 — 정기공시 표지에서 보강 ===")


def txt(e):
    return " ".join("".join(e.itertext()).split())


COMPANY_LABEL = re.compile(r"^(회\s*사\s*명|상\s*호)\s*[:：]?$")
for code in thin:
    corp = out[code]["corp_name"]
    docs = [r for r in rows if r["corp_code"] == code and r["doc_group"] == "periodic"]
    if not docs:
        print(f"  {corp:<22} 정기공시 없음")
        continue
    files = sorted((ROOT / docs[0]["file_path"]).glob("*.xml"))
    if not files:
        continue
    try:
        root = etree.parse(str(files[0]), PARSER).getroot()
    except Exception:
        continue
    found = set()
    for tr in root.iter("TR"):
        cells = [txt(c) for c in tr]
        cells = [c for c in cells if c]
        if len(cells) >= 2 and COMPANY_LABEL.match(cells[0].strip()):
            found |= variants(cells[1])
            break
    # DOCUMENT-NAME 옆 회사명 요소도 본다
    for tag in ("COMPANY-NAME", "COMPANY_NAME"):
        for e in root.iter(tag):
            found |= variants(txt(e))
    if found:
        out[code]["aliases"] = sorted(set(out[code]["aliases"]) | found)
        print(f"  {corp:<22} + {sorted(found)}")
    else:
        print(f"  {corp:<22} 표지에서 못 찾음")

ALIAS.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

sizes = Counter(len(v["aliases"]) for v in out.values())
print(f"\n별칭 사전 갱신 -> {ALIAS}")
print(f"  기업당 별칭 수 분포: {dict(sorted(sizes.items()))}")
print(f"  총 별칭 수: {sum(len(v['aliases']) for v in out.values())}")

print("\n=== 갱신 후 예시 ===")
for corp in ["HD현대중공업", "삼성전자", "케이티", "LIG디펜스앤에어로스페이스", "NAVER", "POSCO홀딩스"]:
    e = next((v for v in out.values() if v["corp_name"] == corp), None)
    if e:
        print(f"  {corp:<22} {e['aliases']}")

rev = defaultdict(set)
for code, v in out.items():
    for a in v["aliases"]:
        rev[a.lower()].add(code)
conflict = {a: c for a, c in rev.items() if len(c) > 1}
print(f"\n=== 별칭 충돌: {len(conflict)}건 ===")
for a, c in list(conflict.items())[:8]:
    print(f"  {a!r} -> {[out[x]['corp_name'] for x in c]}")
