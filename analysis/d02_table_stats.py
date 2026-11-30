"""DART XML 표의 실태를 표본 집계하고, 표->마크다운 변환기 시제품을 검증한다.

d01 에서 확인한 구조:
  TABLE[1x1]  '(단위 : 백만원)'   <- 단위가 별도 표로 온다
  TABLE[data] THEAD + TBODY       <- 본표. 2번째 헤더 행이 TBODY 안에 있다
  TABLE[note] '※ ...'             <- 각주도 별도 표

단위를 놓치면 백만원/원 을 헷갈려 수치가 100만 배 틀린다. 변환기는 이 셋을 묶어야 한다.
"""

# ⚠ 이 파일을 표 변환의 이관 원본으로 쓰지 말 것.
#   여기 to_grid 는 (1) .//TR 로 중첩 표의 행까지 훑고 (2) 셀을 TD/TH 로만 센다.
#   둘 다 preprocessing/lib/table.py 로 이관하면서 고쳤다 — own_rows + CELL_TAGS.
#   TE/TU 를 빼면 재무제표 주석 표가 통째로 빈 행이 된다 (셀 글자수의 27%).

import json
import random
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
random.seed(0)
sample = random.sample(per, 150)

PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
UNIT = re.compile(r"\(\s*단위\s*[:：]\s*([^)]{1,30})\)")


def cell_text(c):
    return " ".join("".join(c.itertext()).split())


def table_to_markdown(tbl, unit=None, note=None):
    """표를 마크다운으로. colspan/rowspan 을 실제 격자로 펼쳐서 열이 밀리지 않게 한다."""
    grid = []
    occupied = {}
    r = 0
    for tr in tbl.findall(".//TR"):
        cols = [c for c in tr if (c.tag in ("TD", "TH"))]
        row = []
        c_i = 0
        for c in cols:
            while (r, c_i) in occupied:
                row.append(occupied.pop((r, c_i)))
                c_i += 1
            txt = cell_text(c)
            cs = int(c.get("COLSPAN", 1) or 1)
            rs = int(c.get("ROWSPAN", 1) or 1)
            for dc in range(cs):
                row.append(txt if dc == 0 else "")
                for dr in range(1, rs):
                    occupied[(r + dr, c_i + dc)] = txt if dc == 0 else ""
            c_i += cs
        while (r, c_i) in occupied:
            row.append(occupied.pop((r, c_i)))
            c_i += 1
        grid.append(row)
        r += 1
    if not grid:
        return ""
    width = max(len(x) for x in grid)
    grid = [x + [""] * (width - len(x)) for x in grid]

    out = []
    if unit:
        out.append(f"(단위: {unit})")
    head, body = grid[0], grid[1:]
    out.append("| " + " | ".join(head) + " |")
    out.append("|" + "---|" * width)
    for x in body:
        out.append("| " + " | ".join(x) + " |")
    if note:
        out.append(f"> {note}")
    return "\n".join(out)


stats = Counter()
units = Counter()
rowcounts = []
colcounts = []
aunits = Counter()
docs_done = 0

for r in sample:
    files = sorted((ROOT / r["file_path"]).glob("*.xml"))
    if not files:
        continue
    try:
        root = etree.parse(str(files[0]), PARSER).getroot()
    except Exception:
        stats["파싱 실패"] += 1
        continue
    docs_done += 1
    for tbl in root.iter("TABLE"):
        trs = tbl.findall(".//TR")
        cells = tbl.findall(".//TD") + tbl.findall(".//TH")
        stats["표"] += 1
        if len(trs) == 1 and len(cells) == 1:
            txt = cell_text(cells[0])
            m = UNIT.search(txt)
            if m:
                stats["단위 표(1x1)"] += 1
                units[m.group(1).strip()] += 1
            elif txt.startswith("※") or txt.startswith("주)"):
                stats["각주 표"] += 1
            else:
                stats["기타 1x1"] += 1
            continue
        stats["데이터 표"] += 1
        rowcounts.append(len(trs))
        colcounts.append(max((len([c for c in tr if c.tag in ("TD", "TH")]) for tr in trs), default=0))
        if tbl.find("THEAD") is not None:
            stats["THEAD 있음"] += 1
            if len(tbl.find("THEAD").findall("TR")) > 1:
                stats["THEAD 다단(2행+)"] += 1
        if any(c.get("COLSPAN") and c.get("COLSPAN") != "1" for c in cells):
            stats["COLSPAN 사용"] += 1
        if any(c.get("ROWSPAN") and c.get("ROWSPAN") != "1" for c in cells):
            stats["ROWSPAN 사용"] += 1
        for c in cells:
            if c.get("AUNIT"):
                aunits[c.get("AUNIT")] += 1

print(f"표본 {docs_done}건 (periodic 무작위)\n")
print("=== 표 분류 ===")
tot = stats["표"]
for k in ["표", "데이터 표", "단위 표(1x1)", "각주 표", "기타 1x1", "파싱 실패"]:
    if stats[k]:
        print(f"  {k:<16} {stats[k]:>7,}  ({stats[k]/tot:.1%})")

d = stats["데이터 표"]
print("\n=== 데이터 표 특성 ===")
for k in ["THEAD 있음", "THEAD 다단(2행+)", "COLSPAN 사용", "ROWSPAN 사용"]:
    print(f"  {k:<18} {stats[k]:>7,}  ({stats[k]/d:.1%})")

rc, cc = sorted(rowcounts), sorted(colcounts)
print(f"\n  행 수   중앙값 {rc[len(rc)//2]}  95% {rc[int(len(rc)*.95)]}  최대 {rc[-1]}")
print(f"  열 수   중앙값 {cc[len(cc)//2]}  95% {cc[int(len(cc)*.95)]}  최대 {cc[-1]}")

print("\n=== 단위 표기 (상위 20) ===")
for u, n in units.most_common(20):
    print(f"  {n:>6}  (단위 : {u})")
print(f"  총 {len(units)}종")

print("\n=== 셀의 AUNIT 속성 (상위 15) ===")
for a, n in aunits.most_common(15):
    print(f"  {n:>7}  {a}")
print(f"  총 {len(aunits)}종")

# --- 변환기 시연 ---
print("\n" + "=" * 70)
print("표->마크다운 변환 시연: 삼성전자 요약재무정보")
print("=" * 70)
r = next(x for x in per if x["corp_name"] == "삼성전자" and x["doc_subtype"] == "annual")
root = etree.parse(str(sorted((ROOT / r["file_path"]).glob("*.xml"))[0]), PARSER).getroot()
sec = next(t.getparent() for t in root.iter("TITLE") if t.get("AASSOCNOTE") == "D-0-3-1-0")
tables = sec.findall(".//TABLE")

unit = None
for tbl in tables:
    cells = tbl.findall(".//TD") + tbl.findall(".//TH")
    if len(tbl.findall(".//TR")) == 1 and len(cells) == 1:
        m = UNIT.search(cell_text(cells[0]))
        if m:
            unit = m.group(1).strip()
        continue
    md = table_to_markdown(tbl, unit=unit)
    print("\n".join(md.splitlines()[:9]))
    print("   ...")
    break
