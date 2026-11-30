"""전수 감사 3 — z01 의 SECTION제목/캡션 분해가 버그였다. 바로잡아 전수 재측정.

z01 결과: SECTION 제목 92,009 인데 SECTION 총계는 55,566. 92,009 > 55,566 은 불가능하다.

원인: lxml 은 C 노드마다 파이썬 프록시를 필요할 때 만들고, 참조가 끊기면 해제한다.
해제된 프록시의 id() 는 재사용되므로 `id(el) in some_set` 방식이 오염된다.
z01 은 SECTION 을 먼저 훑어 id 를 모은 뒤 TITLE 을 따로 훑어서, 그 사이에 프록시가
해제되고 id 가 돌려쓰였다. c04(표본 119건)는 TITLE 리스트를 먼저 잡아 참조를
유지했기 때문에 우연히 맞았다.

수정: id() 를 쓰지 않고, TITLE 의 부모가 SECTION 인지 직접 본다.
"""

import json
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

n_titles = n_sections = 0
sec_titles = sec_titles_assoc = 0
other_titles = other_assoc = 0
title_assoc = 0
parent_tags = Counter()
docs = 0

for i, r in enumerate(per):
    files = sorted((ROOT / r["file_path"]).glob("*.xml"))
    if not files:
        continue
    try:
        root = etree.parse(str(files[0]), PARSER).getroot()
    except Exception:
        continue
    docs += 1
    for el in root.iter():
        if isinstance(el.tag, str) and el.tag.upper() in SECTIONS:
            n_sections += 1
    for t in root.iter("TITLE"):
        n_titles += 1
        a = t.get("AASSOCNOTE")
        if a:
            title_assoc += 1
        p = t.getparent()
        ptag = (p.tag if p is not None and isinstance(p.tag, str) else "?").upper()
        parent_tags[ptag] += 1
        # SECTION 의 '첫 TITLE' 만 섹션 제목으로 본다
        is_section_title = ptag in SECTIONS and p.find("TITLE") is t
        if is_section_title:
            sec_titles += 1
            if a:
                sec_titles_assoc += 1
        else:
            other_titles += 1
            if a:
                other_assoc += 1
    if (i + 1) % 250 == 0:
        print(f"  ... {i+1}/{len(per)}", flush=True)


def pct(a, b):
    return f"{a/b:.1%}" if b else "-"


print(f"\n{'='*72}\n전수 재측정 (id() 미사용): periodic {docs}건\n{'='*72}")
print(f"  TITLE   {n_titles:>8,}")
print(f"  SECTION {n_sections:>8,}")
print(f"\n  TITLE 의 부모 태그 분포:")
for t, n in parent_tags.most_common(8):
    print(f"    {t:<12} {n:>8,}  {pct(n, n_titles)}")

print(f"\n[AASSOCNOTE 보유율]")
print(f"  TITLE 전체        {title_assoc:>8,}/{n_titles:>8,}  {pct(title_assoc, n_titles):>7}")
print(f"    SECTION 제목    {sec_titles_assoc:>8,}/{sec_titles:>8,}  {pct(sec_titles_assoc, sec_titles):>7}")
print(f"    그 외 TITLE     {other_assoc:>8,}/{other_titles:>8,}  {pct(other_assoc, other_titles):>7}")
print(f"\n  검산: SECTION 제목 {sec_titles:,} <= SECTION {n_sections:,} ? "
      f"{'OK' if sec_titles <= n_sections else 'FAIL'}")
print(f"        SECTION 제목 + 그 외 = {sec_titles + other_titles:,} == TITLE {n_titles:,} ? "
      f"{'OK' if sec_titles + other_titles == n_titles else 'FAIL'}")
