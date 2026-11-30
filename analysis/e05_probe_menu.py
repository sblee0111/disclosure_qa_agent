"""주제 질의를 **사람이 쓰기 위한 재료**를 뽑는다 (`tests/retrieval_probes.yaml` 40건용).

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다


    python analysis/e05_probe_menu.py        # data/interim/probe_menu.md 생성

**★본문을 한 글자도 싣지 않는다.★** 청크 본문을 보고 질의를 쓰면 그 청크의 어휘가
질의에 들어가고 BM25 가 당연히 1위로 올린다. 그 세트로 "BM25 면 충분" 을 결론내면
순환이다. 그래서 이 스크립트는 `chunks.text` 를 **SELECT 하지 않는다** — `preview` 도
`path` 도 안 낸다. 사람이 보는 것은 **목차 제목과 규모 숫자뿐**이다.

**소제목은 걸러서 낸다.** `chunks.title` 은 `sub_index=0` 이면 섹션 제목이지만 그 뒤는
소제목인데, 파서가 본문 문장을 제목으로 잡은 것이 섞여 있다 —

    (1) 당기 및 전기 중 특수관계자에 대한 주요 손익 내역은 다음과 같습니다(단위:백만원).

이런 것은 **소제목이 아니라 본문**이라 그대로 내보내면 위 규칙이 무너진다. 문장형
어미(`~습니다`·`~다.`)와 40자 초과를 떨어뜨리고, 번호·글머리로 시작하는 것만 남긴다.
전수 6,492종 중 4,882종(75.2%)이 남는다.

**반복 주제와 고유 주제를 가른다.** 정기공시는 정형 서식이라 **assoc 단위 제목은
70종뿐이고 1개사 전용이 0종**이다 — 목차만 봐서는 그 기업 고유의 주제를 못 고른다.
소제목을 정규화(선행 번호·`(연결)`·`(2/2)` 제거)하면 갈린다.

    1개사 전용   1,036종 (74.3%)   보험계약자산 및 보험계약부채(삼성생명) 같은 것
    21개사 이상     36종 ( 2.5%)   유형자산·리스·이사회에 관한 사항 같은 정형 주제

두 갈래가 재는 것이 다르다. 반복 주제는 **기업 필터를 안 걸면 상위가 전부 다른 기업이
되는 자리**이고, 고유 주제는 **주제 검색이 원래 겨누는 자리**다. 40건에 둘을 섞는다.

**DB 는 `mode=ro` 로만 연다.**

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다
"""

from __future__ import annotations

import collections
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from _paths import INTERIM as INTERIM_DIR, setup_stdout  # noqa: E402
from lib.paths import DB_PATH  # noqa: E402

setup_stdout()

OUT = INTERIM_DIR / "probe_menu.md"

# 인덱스 대상 하한. `preprocessing/11_build_index.MIN_CHARS` 와 같은 값이어야 한다 —
# 텍스트로 읽어 두 곳이 갈리면 죽게 한다.
_SRC = (ROOT / "preprocessing" / "11_build_index.py").read_text(encoding="utf-8")
_M = re.search(r"^MIN_CHARS\s*=\s*(\d+)", _SRC, re.M)
assert _M, "11_build_index.py 에서 MIN_CHARS 를 못 찾았다"
MIN_CHARS = int(_M.group(1))

PAGE_LIMIT = 12_000          # read_section.PAGE_LIMIT. 페이지 수 계산에만 쓴다

# 목차 제목이 아니라 본문 문장인 것을 떨어뜨린다.
_SENT = re.compile(r"(다|음|임|요|까)\.?\s*$|습니다|입니다|합니다|같습니다")
_HEAD = re.compile(r"^\s*(\(?\d+[-.)]|[IVXivx]+\.|\(?[가-힣]\)|【)")
# 정규화 — 선행 번호와 꼬리 표기를 뗀다. '15-3. 보험계약자산 (연결) (2/2)' -> '보험계약자산'
_NUM = re.compile(r"^\s*[\(\[]?[\dIVXivx]+([-.)]\s*[\d]*)*[\)\].]?\s*")
_TAIL = re.compile(r"\s*\((\d+/\d+|연결|별도)\)\s*$")

# 표 밀도가 낮은 = 서술형 assoc (전수 실측, n_tables/n_chars). 주제어가 걸리는 자리다.
NARRATIVE = {"TTL_APPENDIX", "L-0-2-1-L1", "D-0-11-1-0", "L-0-2-7-L1",
             "D-0-1-2-0", "D-0-8-1-0", "D-0-11-2-0", "D-0-9-0-0"}


def norm(t: str) -> str:
    t = (t or "").strip()
    for _ in range(3):
        t = _TAIL.sub("", t)
    return _NUM.sub("", t).strip()


# 표 캡션은 제목이 아니라 본문에 가깝다 — 날짜·단위 표기가 붙는다.
#   '해외법인 (2024.12.31 현재, 단 위 : %)'
_CAPTION = re.compile(r"\d{4}\.\s*\d{1,2}\.\s*\d{1,2}|단\s*위|단위\s*:")


def is_heading(t: str) -> bool:
    """목차 제목처럼 생겼는가. **본문 문장과 표 캡션을 걸러내는 자리다.**"""
    t = (t or "").strip()
    return (bool(t) and len(t) <= 40 and not _SENT.search(t)
            and not _CAPTION.search(t) and bool(_HEAD.match(t)))


def pages(sizes: list[int]) -> int:
    """`read_section` 의 페이지 나누기. 사람이 '몇 번 읽어야 하나' 를 보게 한다."""
    out, i = 0, 0
    while i < len(sizes):
        size, j = 0, i
        while j < len(sizes):
            t = min(sizes[j], PAGE_LIMIT) if j == i else sizes[j]
            if j > i and size + 2 + t > PAGE_LIMIT:
                break
            size += t + (2 if j > i else 0)
            j += 1
        out += 1
        i = j
    return out


def connect_ro() -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{Path(DB_PATH).as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def load(con):
    """**`text` 를 안 뽑는다.** 본문이 산출물에 새는 경로를 원천에서 막는다."""
    rows = con.execute(
        "SELECT ch.doc_id, ch.assoc, ch.sub_index, ch.title, ch.n_chars, "
        "       d.corp_code, d.corp_name, d.doc_subtype, d.base_year, "
        "       COALESCE(co.sector, '-') AS sector "
        "FROM chunks ch "
        "JOIN documents d ON d.doc_id = ch.doc_id "
        "LEFT JOIN companies co ON co.corp_code = d.corp_code "
        "WHERE d.doc_group = 'periodic' AND d.is_latest = 1 "
        "ORDER BY ch.doc_id, ch.assoc, ch.sub_index").fetchall()
    sect = collections.OrderedDict()
    for r in rows:
        sect.setdefault((r["doc_id"], r["assoc"]), []).append(r)
    return sect


def build(sect):
    """(반복 후보, 고유 후보, 인덱스밖 후보) — 전부 결정적 순서다."""
    spread = collections.defaultdict(set)          # 정규화 소제목 -> 기업 집합
    for rs in sect.values():
        for r in rs[1:]:
            if r["n_chars"] < MIN_CHARS or not is_heading(r["title"]):
                continue
            t = norm(r["title"])
            if t:
                spread[t].add(r["corp_code"])

    rep, uniq, outdex = [], [], []
    for (doc_id, assoc), rs in sect.items():
        sizes = [r["n_chars"] or 0 for r in rs]
        head = rs[0]
        row = {
            "corp": head["corp_name"], "sector": head["sector"],
            "corp_code": head["corp_code"],
            "doc_id": doc_id, "subtype": head["doc_subtype"],
            "year": head["base_year"], "assoc": assoc,
            "section": (head["title"] or "(제목 없음)").strip(),
            "chunks": len(rs), "chars": sum(sizes), "pages": pages(sizes),
            "narr": assoc in NARRATIVE,
        }
        if max(sizes) < MIN_CHARS:                 # 섹션째 인덱스 밖
            outdex.append(dict(row, topic="(섹션 전체가 인덱스 밖)", ncorp=0))
            continue
        for r in rs[1:]:
            if r["n_chars"] < MIN_CHARS or not is_heading(r["title"]):
                continue
            t = norm(r["title"])
            if not t:
                continue
            n = len(spread[t])
            item = dict(row, topic=t, ncorp=n, sub=r["sub_index"],
                        sub_chars=r["n_chars"])
            # 2~20개사는 어느 쪽도 아니다 — 기업 필터의 효과가 애매해 판정이 흐려진다
            if n == 1:
                uniq.append(item)
            elif n >= 21:
                rep.append(item)
    return rep, uniq, outdex


def pick(cands, want, per_corp=2, per_topic=3, sort_key=None):
    """기업·섹터를 라운드로빈으로 흩어 뽑는다. **결정적이다** — 난수를 안 쓴다.

    한 기업이 목록을 잠식하면 40건이 그 기업 어휘만 재게 되고, 같은 주제가 잠식하면
    같은 자리를 여러 번 재게 된다. 그래서 **기업 상한과 주제 상한을 둘 다** 건다 —
    반복 주제 블록에서 `기타 참고사항` 이 다섯 줄을 먹던 것이 그 때문이다.

    섹터를 돌아가며 채우는 것이 흩는 본체다. 섹터가 어휘를 가르고, 어휘가 IDF 를
    가르고, IDF 가 BM25 순위를 가른다.
    """
    key = sort_key or (lambda x: (not x["narr"], -x["sub_chars"]))
    # **버킷은 (섹터, assoc) 다.** 섹터만으로 돌리면 assoc 이 6~8종으로 좁아진다 —
    # 서술형 우선 정렬이 그 8종을 앞으로 몰기 때문이다. 그러면 청크의 36%를 차지하는
    # `D-0-3-3-0`·`D-0-3-5-0` 이 후보에 아예 없어 그 자리를 못 재게 된다.
    # 두 축으로 돌리면 서술형이 앞서면서도 표 중심 섹션이 목록에 남는다.
    by_sector = collections.OrderedDict()
    for x in sorted(cands, key=key):
        by_sector.setdefault((x["sector"], x["assoc"]), []).append(x)
    out, n_corp, n_topic, seen = [], collections.Counter(), collections.Counter(), set()
    while len(out) < want:
        moved = False
        for sec in list(by_sector):
            q = by_sector[sec]
            while q:
                x = q.pop(0)
                if n_corp[x["corp"]] >= per_corp or n_topic[x["topic"]] >= per_topic:
                    continue
                if (x["corp"], x["topic"]) in seen:
                    continue
                out.append(x)
                n_corp[x["corp"]] += 1
                n_topic[x["topic"]] += 1
                seen.add((x["corp"], x["topic"]))
                moved = True
                break
            if len(out) >= want:
                break
        if not moved:
            break
    return out


_WORD = re.compile(r"[\s·,()/]+")


def est_candidates(con, rows):
    """4단계(정답 찾기)에서 사람이 읽을 후보가 몇 청크인지 **미리 센다.**

    **본문을 안 낸다** — `LIKE` 로 개수만 센다. 이 숫자가 검수 시간을 지배한다:
    메뉴 118행 전수로 중앙 25청크 · 75% 41 · 95% 89 · 최대 225다. 50을 넘는 행은
    읽는 데만 십수 분이라 **고르기 전에 버리는 게 싸다.**

    사람이 쓸 낱말과 다를 수 있으니 **어림값**이다.
    """
    base = ("FROM chunks ch JOIN documents d ON d.doc_id=ch.doc_id "
            "WHERE d.doc_group='periodic' AND d.is_latest=1 AND ch.n_chars>=? "
            "AND d.corp_code=? AND d.base_year=? AND d.doc_subtype=?")
    for x in rows:
        words = [w for w in _WORD.split(x["topic"]) if len(w) >= 2][:2]
        if not words or x["topic"].startswith("("):
            x["cand"] = x["chunks"]
            continue
        toc = con.execute(f"SELECT count(*) n {base} AND ch.assoc=?",
                          (MIN_CHARS, x["corp_code"], x["year"], x["subtype"],
                           x["assoc"])).fetchone()["n"]
        like = con.execute(
            f"SELECT count(*) n {base} AND (" + " OR ".join("ch.text LIKE ?" for _ in words) + ")",
            (MIN_CHARS, x["corp_code"], x["year"], x["subtype"],
             *[f"%{w}%" for w in words])).fetchone()["n"]
        x["cand"] = max(toc, like)


def table(rows, start=1):
    head = ("| # | 기업 | 섹터 | 유형·연도 | assoc | 섹션 제목 | 주제(소제목) | 기업수 | "
            "청크 | 섹션 글자 | 페이지 | 후보 |\n"
            "|---|---|---|---|---|---|---|---|---|---|---|---|\n")
    body = "".join(
        f"| {start+i} | {x['corp']} | {x['sector']} | {x['subtype']} {x['year']} | "
        f"`{x['assoc']}` | {x['section'][:26]} | **{x['topic'][:32]}** | "
        f"{x['ncorp'] or '-'} | {x['chunks']} | {x['chars']:,} | {x['pages']} | "
        f"{'**' + str(x['cand']) + '**' if x['cand'] > 50 else x['cand']} |\n"
        for i, x in enumerate(rows))
    return head + body


def main() -> int:
    con = connect_ro()
    try:
        sect = load(con)
        rep, uniq, outdex = build(sect)
        print(f"후보 원본  반복 {len(rep):,} · 고유 {len(uniq):,} · 인덱스밖 {len(outdex):,}")

        a = pick(uniq, 60)                          # 고유 주제
        b = pick(rep, 60)                           # 반복 주제
        # 인덱스 밖은 **기업당 1건**이다. 한 문서가 스텁 섹션을 여럿 들고 있어
        # 그냥 정렬하면 여덟 줄이 전부 한 기업이 된다.
        c = pick([x for x in outdex if x["section"] != "(제목 없음)"], 8,
                 per_corp=1, per_topic=8,
                 sort_key=lambda x: (x["subtype"] != "quarter", x["doc_id"], x["assoc"]))
        for g in (a, b, c):
            est_candidates(con, g)
    finally:
        con.close()

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        f.write(HEADER)
        f.write(f"\n## A. 고유 주제 ({len(a)}행) — 그 기업에만 있는 소제목\n\n")
        f.write("주제 검색이 원래 겨누는 자리다. 기업 필터를 걸면 경쟁 청크가 적다.\n\n")
        f.write(table(a, 1))
        f.write(f"\n## B. 반복 주제 ({len(b)}행) — 21개사 이상이 공유하는 소제목\n\n")
        f.write("**기업 필터를 안 걸면 상위가 전부 다른 기업이 되는 자리다.** "
                "`corp_code` 필터가 실제로 듣는지를 이쪽이 잰다.\n\n")
        f.write(table(b, len(a) + 1))
        # C 섹션 설명의 수치는 **여기서 실측한다.** 하드코딩하면 문턱이나 코퍼스가
        # 바뀔 때 설명만 낡는다 — 실제로 "섹션 전체가 100자 미만" 이라고 적혀 있었으나
        # `build` 의 분류는 `max(sizes) < MIN_CHARS` 였다.
        out_st = collections.Counter(x["subtype"] for x in outdex)
        all_st = collections.Counter(rs[0]["doc_subtype"] for rs in sect.values())
        one = sum(1 for x in outdex if x["chunks"] == 1)
        f.write(f"\n## C. 인덱스 밖 ({len(c)}행) — 모든 청크가 {MIN_CHARS}자 미만\n\n")
        f.write("BM25 인덱스에 아예 없어 임베딩을 붙여도 못 찾는다. "
                "판정 코드가 구제율 분모에서 빼는지 확인하려고 **1~2건만** 넣는다.\n\n")
        f.write(f"**분류 기준은 `max(n_chars) < {MIN_CHARS}` 다 — 섹션 글자수 합이 "
                f"아니다.** 청크 하나만 문턱을 넘으면 그 assoc 은 인덱스에 들어간다. "
                f"이 코퍼스에서는 두 기준이 같은 집합을 낸다 — 인덱스 밖 assoc "
                f"{len(outdex):,}개 중 **{one:,}개가 청크 1개**라 합과 최대가 같고, "
                f"글자수 합의 최대가 {max(x['chars'] for x in outdex):,}자다.\n\n")
        f.write("분기보고서에 몰려 있다 — **doc_subtype 별 assoc 중 인덱스 밖 비율**: "
                + " · ".join(
                    f"{st} {out_st[st]:,}/{all_st[st]:,} = {out_st[st] / all_st[st] * 100:.1f}%"
                    for st in ("quarter", "half", "annual"))
                + f" (전체 {len(outdex):,}/{len(sect):,} = "
                  f"{len(outdex) / len(sect) * 100:.1f}%).\n\n")
        f.write(table(c, len(a) + len(b) + 1))
        f.write(FOOTER)
    print(f"-> {OUT}  (A {len(a)} · B {len(b)} · C {len(c)} 행)")
    return 0


HEADER = """# 주제 질의 후보 메뉴 — `tests/retrieval_probes.yaml` 40건용

**생성**: `python analysis/e05_probe_menu.py` · 재실행하면 같은 결과다(난수 없음)

> **★본문이 한 글자도 없다.★** `chunks.text` 를 SELECT 하지 않는다. 여기 있는 것은
> 목차 제목과 규모 숫자뿐이다. **질의를 쓰는 동안 본문을 열지 마라** — 열면 그 어휘가
> 질의에 들어가 BM25 가 당연히 1위가 되고, 그 세트로는 아무것도 판정할 수 없다.

## 채울 목표

| 축 | 목표 | 왜 |
| --- | --- | --- |
| 고유 주제 (A) | **20건** | 주제 검색이 겨누는 자리 |
| 반복 주제 (B) | **20건** | 기업 필터가 듣는지를 재는 자리 |
| 인덱스 밖 (C) | **1~2건** | 분모에서 빼는지 확인용. **40 위에 더한다** |
| 기업 | 한 기업 **최대 2건** (≥20개사) | 40건이 한 기업 어휘만 재지 않게 |
| 서술형 assoc | **≥20건** | `D-0-3-3-0`·`D-0-3-5-0` 은 표 밀도가 3~10배라 주제어가 안 걸린다 |
| annual | **≥14건** | 본문이 가장 두껍다 |
| 회계연도 | **목표 없음** | 아래 참고 |

**회계연도에는 목표를 안 잡는다.** BM25 는 연도를 안 보고 `base_year` 는 문서 집합만
좁힌다. 같은 기업의 2023 사업보고서와 2025 사업보고서는 목차도 문투도 거의 같아
**적중률을 바꿀 기전이 없다.** 다만 2026 은 문서가 70건(1분기)뿐이라 모집단이 작으니
거기만으로 채우지는 마라.

"""

FOOTER = """
## 쓰는 절차 (한 건)

1. 위 표에서 한 행을 고른다. **A 와 B 를 섞어 고른다**
2. 그 행의 `기업 · 섹터 · 섹션 제목 · 주제(소제목)` 만 보고 **질의를 먼저 쓴다**
   - `question` — 사람이 할 법한 질의. **기업명이 들어간다**
   - `search.query` — 툴에 넘길 주제어. **기업명을 빼고 주제만**
3. `search.corp_code` · `base_year` · `doc_subtype` 를 그 행에 맞춰 채운다
4. **여기까지 쓴 뒤에** 정답 청크를 찾는다 — 목차 경로(`toc`)와 문자열 전수(`like`)로.
   **BM25(`search_chunks`)로 후보를 모으지 마라.** 판정 대상이 BM25 적중률인데
   후보를 BM25 로 모으면 그것이 못 찾는 정답은 세트에 애초에 못 들어간다
5. `tests/retrieval_probes.yaml` 에 `status: ready` 로 적는다

**`후보` 열이 검수 시간을 지배한다.** 전수로 재보면 중앙 25청크 · 75% 41 · 95% 89 ·
최대 225다. **50을 넘는 행(굵게 표시)은 고르지 말고 다른 행으로 넘어가라** — 읽는 데만
십수 분이고, 그 시간에 다른 행 둘을 끝낼 수 있다. 어림값이라 실제로 열어 보고 많으면
낱말을 하나 더 붙여 좁히거나 버린다.

## 하면 안 되는 것

- **본문·`preview` 를 보고 질의를 쓰지 마라.** 자기충족이 되고 판정이 무의미해진다
- **`search.query` 에 기업명·별칭을 넣지 마라.** 설계 §0 이 "기업명은 필터" 로 못박았고
  스키마 테스트가 `resolve_company` 와 같은 매처로 잡는다
- **질문 문장의 숫자를 그대로 옮겨 적지 마라** — 연도·기수는 필터 필드로 간다.
  `search.query` 는 주제어만 담는다
- 위 표의 `주제(소제목)` 를 **그대로 복사하지 마라.** 그건 목차 어휘라 BM25 에
  유리하게 기울 수 있다. 그 주제를 **사람 말로 바꿔** 쓴다
"""


if __name__ == "__main__":
    raise SystemExit(main())
