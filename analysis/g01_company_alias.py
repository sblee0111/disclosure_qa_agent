"""기업명 표기 변형을 모아 resolve_company 별칭 사전을 만든다.

수집원:
  1. universe.csv 의 컬럼들 (corp_name / listed_name / 영문명 등)
  2. manifest 의 corp_name / listed_name / flr_nm
  3. major 표지의 '회 사 명 :'  (법인격 포함 정식 명칭)
  4. holding 요약정보의 '발행회사명'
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
PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)

rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
with (ROOT / "universe.csv").open(encoding="utf-8-sig", newline="") as fh:
    universe = list(csv.DictReader(fh))

print("=== universe.csv 컬럼 17개 ===")
for c in universe[0]:
    vals = [u[c] for u in universe if u[c]]
    print(f"  {c:<22} 채움 {len(vals):>2}/70  예: {vals[:2]}")

print("\n=== corp_name != listed_name 인 경우 ===")
diff = [(u["corp_name"], u["listed_name"]) for u in universe
        if u.get("listed_name") and u["corp_name"] != u["listed_name"]]
for a, b in diff:
    print(f"  {a:<32} <- {b}")
print(f"  총 {len(diff)}건 / 70")


def txt(e):
    return " ".join("".join(e.itertext()).split())


# --- major 표지의 '회 사 명' -----------------------------------------
LABEL = re.compile(r"^회\s*사\s*명\s*[:：]?$")
formal = defaultdict(Counter)
major = [r for r in rows if r["doc_group"] == "major"]
for r in major:
    files = sorted((ROOT / r["file_path"]).glob("*.xml"))
    if not files:
        continue
    try:
        root = etree.parse(str(files[0]), PARSER).getroot()
    except Exception:
        continue
    for tr in root.iter("TR"):
        cells = [txt(c) for c in tr]
        cells = [c for c in cells if c]
        if len(cells) >= 2 and LABEL.match(cells[0].strip()):
            formal[r["corp_name"]][cells[1]] += 1
            break

print(f"\n=== major 표지 '회 사 명' (정식 법인명) — {len(formal)}개사 ===")
for corp in sorted(formal)[:24]:
    v = formal[corp].most_common(1)[0][0]
    mark = "  <-- 다름" if v.replace(" ", "") != corp.replace(" ", "") else ""
    print(f"  {corp:<26} {v}{mark}")

# --- holding 요약정보의 '발행회사명' ----------------------------------
issuer = defaultdict(Counter)
hold = [r for r in rows if r["doc_group"] == "holding"]
for r in hold[:400]:
    files = sorted((ROOT / r["file_path"]).glob("*.xml"))
    if not files:
        continue
    try:
        root = etree.parse(str(files[0]), PARSER).getroot()
    except Exception:
        continue
    for tr in root.iter("TR"):
        cells = [txt(c) for c in tr]
        cells = [c for c in cells if c]
        if len(cells) >= 2 and cells[0].strip() == "발행회사명":
            issuer[r["corp_name"]][cells[1]] += 1
            break

print(f"\n=== holding '발행회사명' 표기 — {len(issuer)}개사 (표본 400건) ===")
for corp in sorted(issuer)[:20]:
    print(f"  {corp:<26} {issuer[corp].most_common(1)[0][0]}")

# --- 별칭 사전 조립 ---------------------------------------------------
# 단어 경계를 걸어야 한다. \b 없이 'Corp\.?' 로 두면 'KT CORPORATION' 에서 'CORP' 만
# 잘려 'KTORATION' 이 만들어진다(실측).
SUFFIX = re.compile(
    r"(주식회사|㈜|\(주\)|주\)|\b(?:Co\.,? ?Ltd\.?|Inc\.?|Corp(?:oration)?\.?|Holdings?)\b)", re.I
)


def strip_legal(s):
    return re.sub(r"\s+", "", SUFFIX.sub("", s)).strip()


alias = defaultdict(set)
for u in universe:
    code = u["corp_code"]
    for key in ("corp_name", "listed_name"):
        if u.get(key):
            alias[code].add(u[key])
            alias[code].add(strip_legal(u[key]))
for corp, c in formal.items():
    code = next((u["corp_code"] for u in universe if u["corp_name"] == corp), None)
    if code:
        for v in c:
            alias[code].add(v)
            alias[code].add(strip_legal(v))
for corp, c in issuer.items():
    code = next((u["corp_code"] for u in universe if u["corp_name"] == corp), None)
    if code:
        for v in c:
            alias[code].add(v)
            alias[code].add(strip_legal(v))

out = {}
for u in universe:
    code = u["corp_code"]
    names = {n for n in alias[code] if n}
    out[code] = {"corp_name": u["corp_name"], "stock_code": u.get("stock_code"),
                 "sector": u.get("sector"), "aliases": sorted(names)}

path = INTERIM_DIR / "company_alias.json"
path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\n별칭 사전 -> {path}")
sizes = Counter(len(v["aliases"]) for v in out.values())
print(f"  기업당 별칭 수 분포: {dict(sorted(sizes.items()))}")

print("\n=== 별칭 예시 ===")
for corp in ["삼성전자", "현대자동차", "케이티", "NC", "LIG디펜스앤에어로스페이스", "SK하이닉스"]:
    e = next((v for v in out.values() if v["corp_name"] == corp), None)
    if e:
        print(f"  {corp:<24} {e['aliases']}")

# --- 충돌 검사 --------------------------------------------------------
rev = defaultdict(set)
for code, v in out.items():
    for a in v["aliases"]:
        rev[a].add(code)
conflict = {a: c for a, c in rev.items() if len(c) > 1}
print(f"\n=== 별칭 충돌 (한 표기가 여러 기업을 가리킴): {len(conflict)}건 ===")
for a, c in list(conflict.items())[:10]:
    print(f"  {a!r} -> {[out[x]['corp_name'] for x in c]}")
