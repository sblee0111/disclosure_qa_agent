"""AASSOCNOTE 커버리지의 분모를 명확히 한다.

상대측 지적: "이 문서에서 TITLE 143개, AASSOCNOTE 고유값 53개.
AASSOCNOTE 는 표준 서식 섹션에만 붙어 전체 목차를 대체하지 못한다."

c02 에서 나는 <SECTION-*> 요소만 셌다. TITLE 은 SECTION 의 제목으로도 쓰이지만
표 캡션으로도 쓰인다(c01 실측: TITLE 151 vs SECTION 59). 분모가 다르다.
여기서 TITLE 기준 / SECTION 기준을 각각 재계산한다.
"""

# ⚠ 이 스크립트는 `id(el) in set` 으로 노드 신원을 판별한다 (docs/analysis-method.md 함정 ①).
#   lxml 은 프록시가 해제되면 id() 를 재사용한다. 여기서는 TITLE 리스트를 먼저 잡아
#   참조가 유지된 덕에 우연히 맞았다. 같은 방식으로 z01 을 짰다가 틀렸다.
#   베끼지 말 것. 바로잡은 판은 z03_audit_assoc_fix.py 다.

import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

from lxml import etree

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
per = [r for r in rows if r["doc_group"] == "periodic"]
random.seed(7)
sample = random.sample(per, 120)

PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
SECTIONS = {"SECTION-1", "SECTION-2", "SECTION-3", "SECTION-4"}

n_titles = n_sections = 0
title_with_assoc = 0
sec_titles = 0            # SECTION 의 직계 자식인 TITLE
sec_titles_assoc = 0
caption_titles = 0        # SECTION 제목이 아닌 TITLE (표 캡션 등)
caption_assoc = 0
assoc_ids = set()
per_doc = []
atoc = Counter()
docs = 0

for r in sample:
    files = sorted((ROOT / r["file_path"]).glob("*.xml"))
    if not files:
        continue
    try:
        root = etree.parse(str(files[0]), PARSER).getroot()
    except Exception:
        continue
    docs += 1
    t_all = [e for e in root.iter("TITLE")]
    s_all = [e for e in root.iter() if isinstance(e.tag, str) and e.tag.upper() in SECTIONS]
    # SECTION 의 직계 TITLE 집합
    sec_title_set = set()
    for s in s_all:
        t = s.find("TITLE")
        if t is not None:
            sec_title_set.add(id(t))

    n_titles += len(t_all)
    n_sections += len(s_all)
    ids_here = set()
    for t in t_all:
        a = t.get("AASSOCNOTE")
        atoc[t.get("ATOC")] += 1
        if a:
            title_with_assoc += 1
            assoc_ids.add(a)
            ids_here.add(a)
        if id(t) in sec_title_set:
            sec_titles += 1
            if a:
                sec_titles_assoc += 1
        else:
            caption_titles += 1
            if a:
                caption_assoc += 1
    per_doc.append((len(t_all), len(s_all), len(ids_here)))

print(f"표본 {docs}건\n")
print("=== 분모별 개수 ===")
print(f"  <TITLE>   총 {n_titles:,}   문서당 평균 {n_titles/docs:.0f}")
print(f"  <SECTION> 총 {n_sections:,}   문서당 평균 {n_sections/docs:.0f}")

print("\n=== AASSOCNOTE 보유율 (분모별) ===")
print(f"  TITLE 전체 기준        {title_with_assoc:>7,}/{n_titles:>7,}  = {title_with_assoc/n_titles:.1%}")
print(f"    ├ SECTION 의 제목    {sec_titles_assoc:>7,}/{sec_titles:>7,}  = {sec_titles_assoc/max(sec_titles,1):.1%}")
print(f"    └ 표 캡션 등 기타    {caption_assoc:>7,}/{caption_titles:>7,}  = {caption_assoc/max(caption_titles,1):.1%}")

print(f"\n=== 고유 AASSOCNOTE ID ===")
print(f"  전체 표본에서 {len(assoc_ids)}종")
d = sorted(x[2] for x in per_doc)
print(f"  문서당 고유 ID 수: 중앙값 {d[len(d)//2]}, 최소 {d[0]}, 최대 {d[-1]}")

t = sorted(x[0] for x in per_doc)
s = sorted(x[1] for x in per_doc)
print(f"\n  문서당 TITLE   중앙값 {t[len(t)//2]}  최대 {t[-1]}")
print(f"  문서당 SECTION 중앙값 {s[len(s)//2]}  최대 {s[-1]}")

print(f"\n=== ATOC 속성 (목차 포함 여부) ===")
for k, v in atoc.most_common():
    print(f"  ATOC={k}: {v:,} ({v/n_titles:.1%})")

print("\n=== 결론 도출용 ===")
print(f"  AASSOCNOTE 가 커버하는 것: 표준 서식 섹션 {len(assoc_ids)}종")
print(f"  커버 못 하는 TITLE: {n_titles - title_with_assoc:,}개 ({1 - title_with_assoc/n_titles:.0%})")
print("  -> 표준 섹션 식별은 AASSOCNOTE, 그 하위 경로는 TITLE 계층이 필요하다")
