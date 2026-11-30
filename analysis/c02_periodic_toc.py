"""정기공시 1,054건의 목차 구조를 전량 집계한다.

확인할 것:
  - 섹션 수 / 글자수 분포 -> 청킹 단위 결정
  - 100자 미만 '기재 생략' 섹션 비율 -> 임베딩 선별 기준
  - 목차 경로가 기업·연도 간 일관적인가 -> list_sections 설계
  - AASSOCNOTE(표준 서식 ID)를 안정 키로 쓸 수 있는가
  - 임베딩 실물량 재산정
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from lxml import etree

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
OUT = INTERIM_DIR / "periodic_toc.jsonl"
OUT.parent.mkdir(parents=True, exist_ok=True)

rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
per = [r for r in rows if r["doc_group"] == "periodic"]

PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
SECTIONS = {"SECTION-1", "SECTION-2", "SECTION-3", "SECTION-4"}


def own_content(sec):
    """섹션 '자기 몫'의 글자수·표 개수. 중첩된 하위 SECTION 의 서브트리는 제외한다.

    el.iter() 로 훑으면서 SECTION 을 만났을 때 continue 하면 그 노드만 건너뛸 뿐
    자손은 계속 세어져서, 깊이 24까지 중첩된 문서에서 텍스트가 수십 배로 부풀었다.
    (실측: 잘못 세면 1,345M자, 바르게 세면 아래 수치)
    """
    chars = 0
    tables = 0

    def rec(node):
        nonlocal chars, tables
        if node.text:
            chars += len(node.text.strip())
        for ch in node:
            tag = (ch.tag if isinstance(ch.tag, str) else "").upper()
            if tag in SECTIONS:
                pass  # 하위 섹션 본문은 그 섹션의 몫이다
            else:
                if tag == "TABLE":
                    tables += 1
                rec(ch)
            if ch.tail:
                chars += len(ch.tail.strip())

    rec(sec)
    return chars, tables


def section_stats(path: Path):
    """(path, title, level, assocnote, n_chars, n_tables) 목록을 돌려준다."""
    tree = etree.parse(str(path), PARSER)
    root = tree.getroot()
    if root is None:
        return []
    out = []

    def walk(node, trail):
        for child in node:
            tag = (child.tag if isinstance(child.tag, str) else "").upper()
            if tag in SECTIONS:
                t = child.find("TITLE")
                title = " ".join((t.text or "").split()) if t is not None else ""
                assoc = t.get("AASSOCNOTE") if t is not None else None
                new_trail = trail + [title] if title else trail
                own_chars, own_tables = own_content(child)
                out.append({
                    "path": " > ".join(new_trail),
                    "title": title,
                    "level": len(new_trail),
                    "assoc": assoc,
                    "atoc": (t.get("ATOC") if t is not None else None),
                    "n_chars": own_chars,
                    "n_tables": own_tables,
                })
                walk(child, new_trail)
            else:
                walk(child, trail)

    walk(root, [])
    return out


docs = 0
all_sections = 0
char_buckets = Counter()
level_counter = Counter()
assoc_have = assoc_none = 0
assoc_by_level = defaultdict(lambda: [0, 0])
path_freq = Counter()
assoc_to_titles = defaultdict(set)
sections_per_doc = []
subtype_sections = defaultdict(list)
total_chars_all = 0
total_chars_kept = 0
errors = []

with OUT.open("w", encoding="utf-8") as fh:
    for i, r in enumerate(per):
        files = sorted((ROOT / r["file_path"]).glob("*.xml"))
        if not files:
            errors.append((r["doc_id"], "파일 없음"))
            continue
        try:
            secs = section_stats(files[0])  # 본문만. 감사보고서는 별도 파일
        except Exception as e:
            errors.append((r["doc_id"], f"{type(e).__name__}: {e}"))
            continue
        docs += 1
        sections_per_doc.append(len(secs))
        subtype_sections[r["doc_subtype"]].append(len(secs))
        all_sections += len(secs)
        for s in secs:
            n = s["n_chars"]
            total_chars_all += n
            if n >= 100:
                total_chars_kept += n
            b = ("0" if n == 0 else "1-99" if n < 100 else "100-999" if n < 1000
                 else "1k-10k" if n < 10000 else "10k+")
            char_buckets[b] += 1
            level_counter[s["level"]] += 1
            lv_bucket = min(s["level"], 4)
            assoc_by_level[lv_bucket][1] += 1
            if s["assoc"]:
                assoc_have += 1
                assoc_by_level[lv_bucket][0] += 1
                assoc_to_titles[s["assoc"]].add(s["title"])
            else:
                assoc_none += 1
            if s["level"] <= 2:
                path_freq[s["path"]] += 1
            fh.write(json.dumps({"doc_id": r["doc_id"], "corp_name": r["corp_name"],
                                 "doc_subtype": r["doc_subtype"], "base_year": r["base_year"],
                                 **s}, ensure_ascii=False) + "\n")
        if (i + 1) % 200 == 0:
            print(f"  ... {i+1}/{len(per)}", flush=True)

print(f"\n문서 {docs}건 / 섹션 {all_sections:,}개 / 실패 {len(errors)}건 -> {OUT}")
for e in errors[:5]:
    print(f"  {e}")

s = sorted(sections_per_doc)
print(f"\n=== 문서당 섹션 수 ===")
print(f"  최소 {s[0]} / 25% {s[len(s)//4]} / 중앙값 {s[len(s)//2]} / 75% {s[3*len(s)//4]} / 최대 {s[-1]}")
for sub, v in sorted(subtype_sections.items(), key=lambda kv: -len(kv[1])):
    v = sorted(v)
    print(f"  {sub:<9} {len(v):>5}건  중앙값 {v[len(v)//2]:>4}  최대 {v[-1]:>4}")

print(f"\n=== 섹션 글자수 분포 ===")
for b in ["0", "1-99", "100-999", "1k-10k", "10k+"]:
    n = char_buckets[b]
    print(f"  {b:<9} {n:>7,}  ({n/all_sections:.1%})")
skip = char_buckets["0"] + char_buckets["1-99"]
print(f"  -> 100자 미만(기재 생략 등): {skip:,}개 ({skip/all_sections:.1%})")

print(f"\n=== 섹션 깊이 ===")
for lv, n in sorted(level_counter.items()):
    print(f"  level {lv}: {n:>7,}  ({n/all_sections:.1%})")

print(f"\n=== AASSOCNOTE (표준 서식 ID) ===")
print(f"  보유 {assoc_have:,} ({assoc_have/all_sections:.1%}) / 없음 {assoc_none:,}")
print("  레벨별 보유율:")
for lv in sorted(assoc_by_level):
    have, tot = assoc_by_level[lv]
    print(f"    level {lv:>2}: {have:>6,}/{tot:>6,}  ({have/tot:.0%})")
multi = {k: v for k, v in assoc_to_titles.items() if len(v) > 1}
print(f"  서로 다른 ID 종류: {len(assoc_to_titles):,}")
print(f"  같은 ID 인데 제목이 여러 개인 경우: {len(multi):,} ({len(multi)/max(len(assoc_to_titles),1):.1%})")
for k, v in list(multi.items())[:3]:
    print(f"    {k}: {sorted(v)[:3]}")

print(f"\n=== 상위 목차 경로 (level<=2, 상위 20) ===")
for p, n in path_freq.most_common(20):
    print(f"  {n:>5}/{docs}  ({n/docs:>4.0%})  {p[:78]}")

print(f"\n=== 임베딩 물량 재산정 ===")
print(f"  전체 섹션 텍스트    {total_chars_all/1e6:>9,.0f}M자  ≈ {total_chars_all/1.5/1e6:>7,.0f}M 토큰  ≈ {total_chars_all/1.5/1000*0.1:>8,.0f}원")
print(f"  100자 이상만        {total_chars_kept/1e6:>9,.0f}M자  ≈ {total_chars_kept/1.5/1e6:>7,.0f}M 토큰  ≈ {total_chars_kept/1.5/1000*0.1:>8,.0f}원")
