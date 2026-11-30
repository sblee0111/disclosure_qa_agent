"""전수 감사 1 — periodic 1,054건 전량 1회 파싱으로 모든 표본 기반 수치를 재측정한다.

재검증 대상 (문서에 적힌 값):
  analysis-tables.md   표본 150건: 데이터표 69.9% / 단위표 6.3% / 각주 0.6% / 기타1x1 23.3%
                       THEAD 46.8% / THEAD다단 17.1% / COLSPAN 22.0% / ROWSPAN 19.2%
                       행 중앙값 2·95% 24·최대 13,296 / 열 중앙값 2·95% 10·최대 193
                       단위 233종 (백만원 6,651 / 천원 2,849 / 원 670 ...)
  analysis-tables.md   표본 40건: AUNIT 167종, 셀 AUNIT 0개
  analysis-periodic.md 표본 119건: TITLE 108 / SECTION 53 / AASSOCNOTE 42.6%·84.6%·0.2%
                       고유 ID 58종 / ATOC Y 92.5%
"""

# ⚠ 이 스크립트의 'SECTION 제목/캡션' 분해는 틀렸다 (함정 ①, id() 재사용).
#   SECTION 제목 92,009 > SECTION 총계 55,566 이라는 불가능한 값이 나왔다.
#   바로잡은 판은 z03_audit_assoc_fix.py 다. 표 계수도 .//TR 과 TD/TH 기준이라
#   지금 파서(lib.dart.own_rows / lib.table.CELL_TAGS)와 다르다.

import json
import re
import sys
from collections import Counter
from pathlib import Path

from lxml import etree

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
per = [r for r in rows if r["doc_group"] == "periodic"]

PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
SECTIONS = {"SECTION-1", "SECTION-2", "SECTION-3", "SECTION-4"}
UNIT = re.compile(r"\(\s*단위\s*[:：]\s*([^)]{1,30})\)")

# 표
tbl_cls = Counter()
thead = Counter()
spans = Counter()
rowcounts, colcounts = [], []
units = Counter()
# TITLE / SECTION
n_titles = n_sections = 0
title_assoc = sec_titles = sec_titles_assoc = caption_titles = caption_assoc = 0
assoc_ids = Counter()
atoc = Counter()
# AUNIT
aunit_kinds = Counter()
aunit_owner = Counter()
cell_aunit = 0
# 텍스트
total_chars = 0
errors = []
docs = 0


def cell_text(c):
    return " ".join("".join(c.itertext()).split())


def own_chars(sec):
    n = 0

    def rec(node):
        nonlocal n
        if node.text:
            n += len(node.text.strip())
        for ch in node:
            tag = (ch.tag if isinstance(ch.tag, str) else "").upper()
            if tag not in SECTIONS:
                rec(ch)
            if ch.tail:
                n += len(ch.tail.strip())

    rec(sec)
    return n


for i, r in enumerate(per):
    files = sorted((ROOT / r["file_path"]).glob("*.xml"))
    if not files:
        errors.append((r["doc_id"], "파일 없음"))
        continue
    try:
        root = etree.parse(str(files[0]), PARSER).getroot()
    except Exception as e:
        errors.append((r["doc_id"], f"{type(e).__name__}"))
        continue
    docs += 1

    sec_title_ids = set()
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.upper()
        if tag in SECTIONS:
            n_sections += 1
            t = el.find("TITLE")
            if t is not None:
                sec_title_ids.add(id(t))
            total_chars += own_chars(el)
        if el.get("AUNIT"):
            aunit_kinds[el.get("AUNIT")] += 1
            aunit_owner[tag] += 1
            if tag in ("TD", "TH"):
                cell_aunit += 1

    for t in root.iter("TITLE"):
        n_titles += 1
        atoc[t.get("ATOC")] += 1
        a = t.get("AASSOCNOTE")
        if a:
            title_assoc += 1
            assoc_ids[a] += 1
        if id(t) in sec_title_ids:
            sec_titles += 1
            if a:
                sec_titles_assoc += 1
        else:
            caption_titles += 1
            if a:
                caption_assoc += 1

    for tbl in root.iter("TABLE"):
        trs = tbl.findall(".//TR")
        cells = tbl.findall(".//TD") + tbl.findall(".//TH")
        tbl_cls["표"] += 1
        if len(trs) == 1 and len(cells) == 1:
            t = cell_text(cells[0])
            m = UNIT.search(t)
            if m:
                tbl_cls["단위표"] += 1
                units[m.group(1).strip()] += 1
            elif t.startswith("※") or t.startswith("주)"):
                tbl_cls["각주표"] += 1
            else:
                tbl_cls["기타1x1"] += 1
            continue
        tbl_cls["데이터표"] += 1
        rowcounts.append(len(trs))
        colcounts.append(max((len([c for c in tr if c.tag in ("TD", "TH")]) for tr in trs), default=0))
        th = tbl.find("THEAD")
        if th is not None:
            thead["있음"] += 1
            if len(th.findall("TR")) > 1:
                thead["다단"] += 1
        if any(c.get("COLSPAN") and c.get("COLSPAN") != "1" for c in cells):
            spans["COLSPAN"] += 1
        if any(c.get("ROWSPAN") and c.get("ROWSPAN") != "1" for c in cells):
            spans["ROWSPAN"] += 1

    if (i + 1) % 200 == 0:
        print(f"  ... {i+1}/{len(per)}", flush=True)


def pct(a, b):
    return f"{a/b:.1%}" if b else "-"


print(f"\n{'='*76}\n전수 감사: periodic {docs}건 (실패 {len(errors)}건)\n{'='*76}")

print("\n[표 분류]  (문서 기재: 데이터 69.9 / 단위 6.3 / 각주 0.6 / 기타1x1 23.3, 표본 150건)")
tot = tbl_cls["표"]
for k in ["표", "데이터표", "단위표", "각주표", "기타1x1"]:
    print(f"  {k:<10} {tbl_cls[k]:>9,}  {pct(tbl_cls[k], tot):>7}")

d = tbl_cls["데이터표"]
print("\n[데이터 표 특성]  (문서 기재: THEAD 46.8 / 다단 17.1 / COLSPAN 22.0 / ROWSPAN 19.2)")
print(f"  THEAD 있음   {thead['있음']:>9,}  {pct(thead['있음'], d):>7}")
print(f"  THEAD 다단   {thead['다단']:>9,}  {pct(thead['다단'], d):>7}")
print(f"  COLSPAN     {spans['COLSPAN']:>9,}  {pct(spans['COLSPAN'], d):>7}")
print(f"  ROWSPAN     {spans['ROWSPAN']:>9,}  {pct(spans['ROWSPAN'], d):>7}")

rc, cc = sorted(rowcounts), sorted(colcounts)
print("\n[표 크기]  (문서 기재: 행 2/24/13,296, 열 2/10/193)")
print(f"  행  중앙값 {rc[len(rc)//2]}  95% {rc[int(len(rc)*.95)]}  최대 {rc[-1]:,}")
print(f"  열  중앙값 {cc[len(cc)//2]}  95% {cc[int(len(cc)*.95)]}  최대 {cc[-1]:,}")

print(f"\n[단위 표기]  (문서 기재: 233종 / 백만원 6,651 / 천원 2,849 / 원 670)")
print(f"  총 {len(units)}종")
for u, n in units.most_common(8):
    print(f"    {n:>6,}  {u}")

print(f"\n[TITLE / SECTION]  (문서 기재: TITLE 108 / SECTION 53, 표본 119건)")
print(f"  TITLE   총 {n_titles:>8,}  문서당 평균 {n_titles/docs:.0f}")
print(f"  SECTION 총 {n_sections:>8,}  문서당 평균 {n_sections/docs:.0f}")

print(f"\n[AASSOCNOTE]  (문서 기재: TITLE 42.6% / SECTION제목 84.6% / 캡션 0.2% / 58종)")
print(f"  TITLE 전체 기준     {title_assoc:>8,}/{n_titles:>8,}  {pct(title_assoc, n_titles):>7}")
print(f"    SECTION 제목      {sec_titles_assoc:>8,}/{sec_titles:>8,}  {pct(sec_titles_assoc, sec_titles):>7}")
print(f"    표 캡션 등         {caption_assoc:>8,}/{caption_titles:>8,}  {pct(caption_assoc, caption_titles):>7}")
print(f"  고유 ID {len(assoc_ids)}종")

print(f"\n[ATOC]  (문서 기재: Y 92.5% / N 7.5%)")
for k, v in atoc.most_common():
    print(f"  ATOC={str(k):<5} {v:>9,}  {pct(v, n_titles):>7}")

print(f"\n[AUNIT]  (문서 기재: 167종, 셀 AUNIT 0개, 표본 40건)")
print(f"  총 {len(aunit_kinds)}종 / 출현 {sum(aunit_kinds.values()):,}회")
print(f"  보유 태그: {dict(aunit_owner.most_common(5))}")
print(f"  TD·TH 가 AUNIT 을 가진 경우: {cell_aunit}개")

print(f"\n[텍스트 총량]  (문서 기재: 338M자 / 225M 토큰 / 22,541원)")
print(f"  {total_chars/1e6:,.0f}M자  ≈ {total_chars/1.5/1e6:,.0f}M 토큰  ≈ {total_chars/1.5/1000*0.1:,.0f}원")
