"""DART XML 표의 실제 구조를 본다. read_section 의 표->마크다운 변환기 설계용."""

import json
import sys
from collections import Counter
from pathlib import Path

from lxml import etree

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
per = [r for r in rows if r["doc_group"] == "periodic" and r["doc_subtype"] == "annual"]

PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)


def find_section(root, assoc):
    for t in root.iter("TITLE"):
        if t.get("AASSOCNOTE") == assoc:
            return t.getparent()
    return None


r = next(x for x in per if x["corp_name"] == "삼성전자")
f = sorted((ROOT / r["file_path"]).glob("*.xml"))[0]
print(f"{r['corp_name']} {r['report_nm']} {f.name} ({f.stat().st_size/1e6:.1f}MB)\n")

root = etree.parse(str(f), PARSER).getroot()
sec = find_section(root, "D-0-3-1-0")  # 1. 요약재무정보
print(f"섹션 찾음: {sec is not None}")

tables = sec.findall(".//TABLE")
print(f"섹션 내 <TABLE>: {len(tables)}개\n")

print("=== 섹션 내 표들의 크기 ===")
for i, tb_ in enumerate(tables):
    trs = tb_.findall(".//TR")
    ncell = len(tb_.findall(".//TD")) + len(tb_.findall(".//TH"))
    first = " ".join("".join(tb_.itertext()).split())[:50]
    print(f"  [{i}] rows={len(trs):>3} cells={ncell:>4}  {first}")
print()

# 단위 표기는 1x1 표로 따로 들어온다. 실제 데이터 표를 고른다.
t = next(tb_ for tb_ in tables if len(tb_.findall(".//TR")) > 3)

print("=== 표 하위 태그 구성 ===")
print("  " + ", ".join(f"{k}:{v}" for k, v in Counter(
    (e.tag if isinstance(e.tag, str) else "?") for e in t.iter()).most_common()))

print("\n=== COLGROUP ===")
cg = t.find("COLGROUP")
if cg is not None:
    for c in cg:
        print(f"  <{c.tag} {dict(c.attrib)}>")

print("\n=== THEAD 원본 ===")
th = t.find("THEAD")
if th is not None:
    for tr in th.findall("TR"):
        cells = []
        for c in tr:
            txt = " ".join("".join(c.itertext()).split())
            a = {k: v for k, v in c.attrib.items() if k in ("COLSPAN", "ROWSPAN", "AUNIT", "AUNITVALUE")}
            cells.append(f"{c.tag}[{txt[:28]}]{a if a else ''}")
        print("   " + " | ".join(cells))

print("\n=== TBODY 앞 6행 원본 ===")
tb = t.find("TBODY")
if tb is not None:
    for tr in tb.findall("TR")[:6]:
        cells = []
        for c in tr:
            txt = " ".join("".join(c.itertext()).split())
            a = {k: v for k, v in c.attrib.items() if k in ("COLSPAN", "ROWSPAN", "AUNIT", "AUNITVALUE")}
            cells.append(f"{c.tag}[{txt[:24]}]{a if a else ''}")
        print("   " + " | ".join(cells))

print("\n=== TD 안의 구조 (TE 가 무엇인가) ===")
for td in list(t.iter("TD"))[:3]:
    print(f"  <TD {dict(td.attrib)}>  text={td.text!r}")
    for ch in td:
        print(f"      <{ch.tag} {dict(ch.attrib)}> text={ch.text!r} tail={ch.tail!r}")

print("\n=== 표 주변 단위 표기 (P 태그) ===")
prev = t.getprevious()
for _ in range(4):
    if prev is None:
        break
    txt = " ".join("".join(prev.itertext()).split())
    if txt:
        print(f"  <{prev.tag}> {txt[:120]}")
    prev = prev.getprevious()
