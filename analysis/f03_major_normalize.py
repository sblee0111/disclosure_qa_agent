"""major 598건 + holding 1,083건을 정규화하고 필드 커버리지를 측정한다.

f02 확인: DART XML 본표는 라벨이 <TD>, 값이 <TE>(텍스트·수치) 또는 <TU>(날짜·코드).
<TU> 는 AUNITVALUE 에 정규화 값(20241118)을 이미 갖고 있어 파싱이 필요 없다.
exchange(HTML, 값이 <td>) 와 구조가 달라 파서를 분기해야 한다.
"""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from lxml import etree

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
OUT = INTERIM_DIR
OUT.mkdir(parents=True, exist_ok=True)

rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
SUBTYPE = re.compile(r"주요사항보고서\s*\(([^)]+)\)")
NUM_PREFIX = re.compile(r"^\s*\d+\s*[-.)]\s*")
AMOUNT = re.compile(r"^-?[\d,]+$")


def subtype_of(r):
    m = SUBTYPE.search(r["report_nm"])
    return m.group(1).strip() if m else r["report_nm"].replace("[기재정정]", "").strip()


def txt(e):
    return " ".join("".join(e.itertext()).split())


def extract_pairs(path: Path):
    """(라벨경로, 값, AUNIT, AUNITVALUE) 목록. 라벨은 TD, 값은 TE/TU."""
    root = etree.parse(str(path), PARSER).getroot()
    out = []
    for tr in root.iter("TR"):
        labels, values = [], []
        for c in tr:
            tag = c.tag if isinstance(c.tag, str) else ""
            if tag in ("TD", "TH"):
                t = NUM_PREFIX.sub("", txt(c)).strip()
                if t:
                    labels.append(t)
            elif tag == "TE":
                values.append((txt(c), None, None))
            elif tag == "TU":
                values.append((txt(c), c.get("AUNIT"), c.get("AUNITVALUE")))
        if labels and values:
            key = " > ".join(labels)
            for v, a, av in values:
                out.append((key, v, a, av))
    return out


def to_num(v):
    v = (v or "").strip()
    return int(v.replace(",", "")) if AMOUNT.match(v) and v not in ("-", "") else None


# ------------------------------------------------------------------ major
major = [r for r in rows if r["doc_group"] == "major"]
recs, errs = [], []
label_by_sub = defaultdict(Counter)
aunit_all = Counter()

for r in major:
    files = sorted((ROOT / r["file_path"]).glob("*.xml"))
    if not files:
        errs.append((r["doc_id"], "파일 없음"))
        continue
    try:
        pairs = extract_pairs(files[0])
    except Exception as e:
        errs.append((r["doc_id"], f"{type(e).__name__}: {e}"))
        continue
    sub = subtype_of(r)
    fields = {}
    for k, v, a, av in pairs:
        label_by_sub[sub][k] += 1
        if a:
            aunit_all[a] += 1
        if k not in fields and v not in ("", "-"):
            fields[k] = {"value": v, "aunit": a, "aunitvalue": av, "num": to_num(v)}
    recs.append({
        "doc_id": r["doc_id"], "rcept_no": r["rcept_no"], "rcept_dt": r["rcept_dt"],
        "corp_code": r["corp_code"], "corp_name": r["corp_name"], "sector": r["sector"],
        "doc_group": "major", "doc_subtype": sub, "is_correction": r["is_correction"],
        "fields": fields,
    })

with (OUT / "major.jsonl").open("w", encoding="utf-8") as fh:
    for x in recs:
        fh.write(json.dumps(x, ensure_ascii=False) + "\n")

print(f"major 정규화 {len(recs)}건 / 실패 {len(errs)}건 -> {OUT/'major.jsonl'}")
for e in errs[:4]:
    print(f"  {e}")

print("\n=== 자금조달 관련 subtype (Q4: 유상증자·CB·BW·EB) ===")
FUND = {"유상증자결정": "유상증자", "전환사채권발행결정": "CB",
        "신주인수권부사채권발행결정": "BW", "교환사채권발행결정": "EB",
        "무상증자결정": "무상증자", "상각형조건부자본증권발행결정": "조건부자본증권"}
subs = Counter(x["doc_subtype"] for x in recs)
for k, label in FUND.items():
    print(f"  {label:<12} {k:<26} {subs.get(k, 0):>4}건")
print(f"\n  report_nm 에 '신주인수권' 포함: "
      f"{sum(1 for r in major if '신주인수권' in r['report_nm'])}건")

print("\n=== 주요 subtype 의 필드 커버리지 (상위 4종) ===")
for sub, n in subs.most_common(4):
    docs = [x for x in recs if x["doc_subtype"] == sub]
    cnt = Counter()
    for d in docs:
        for k in d["fields"]:
            cnt[k] += 1
    print(f"\n--- {sub} ({n}건) ---")
    for k, c in cnt.most_common(12):
        print(f"   {c/n:>5.0%}  {k[:58]}")

print(f"\n=== major 의 AUNIT 종류 (상위 20 / 총 {len(aunit_all)}종) ===")
for a, n in aunit_all.most_common(20):
    print(f"   {n:>5}  {a}")

# ------------------------------------------------------------------ holding
print("\n" + "=" * 70)
hold = [r for r in rows if r["doc_group"] == "holding"]
hrecs, herrs = [], []
hlabels = Counter()
for r in hold:
    files = sorted((ROOT / r["file_path"]).glob("*.xml"))
    if not files:
        herrs.append(r["doc_id"])
        continue
    try:
        pairs = extract_pairs(files[0])
    except Exception:
        herrs.append(r["doc_id"])
        continue
    fields = {}
    for k, v, a, av in pairs:
        hlabels[k] += 1
        if k not in fields and v not in ("", "-"):
            fields[k] = {"value": v, "aunit": a, "aunitvalue": av, "num": to_num(v)}
    hrecs.append({
        "doc_id": r["doc_id"], "rcept_no": r["rcept_no"], "rcept_dt": r["rcept_dt"],
        "corp_code": r["corp_code"], "corp_name": r["corp_name"],
        "flr_nm": r["flr_nm"], "doc_group": "holding",
        "is_correction": r["is_correction"], "fields": fields,
    })
with (OUT / "holding.jsonl").open("w", encoding="utf-8") as fh:
    for x in hrecs:
        fh.write(json.dumps(x, ensure_ascii=False) + "\n")

print(f"holding 정규화 {len(hrecs)}건 / 실패 {len(herrs)}건 -> {OUT/'holding.jsonl'}")
print("\n=== holding 라벨 빈도 (상위 18) ===")
for k, c in hlabels.most_common(18):
    print(f"   {c/max(len(hrecs),1):>6.0%}  {k[:58]}")

print("\n=== holding 제출인 상위 10 ===")
for f, n in Counter(r["flr_nm"] for r in hold).most_common(10):
    print(f"   {n:>4}  {f}")
