"""주제 질의 한 건의 **정답 후보를 모아 보여주고 yaml 조각을 낸다** (40건용 루프 도구).

    # 1패스 — 낱말 진단과 후보 표 (화면)
    python analysis/e06_probe_pick.py 4 -q "신한지주 …소송 현황…" -s "응소 소송"

    # 2패스 — 정답 확정. **셸이 append 한다**
    python analysis/e06_probe_pick.py 4 -q "…" -s "응소 소송" --pick T2,T3 \
        --id P-04 >> tests/retrieval_probes.yaml

**★BM25 를 절대 안 탄다.★** 판정 대상이 BM25 적중률인데 후보를 BM25 로 모으면 그것이
못 찾는 정답은 세트에 애초에 못 들어간다 — 순환이다. 순위가 없는 전수 수집 두 경로만
쓴다(목차 `toc` · 문자열 `like`). 파일 끝 `_assert_no_bm25()` 가 그 계약을 지킨다.

**★질의를 먼저 받는다.★** `-q`·`-s` 없이는 본문을 한 글자도 안 낸다. 메뉴
(`e05_probe_menu.py`)에는 본문이 없으므로 **본문이 화면에 나오는 유일한 경로에 질의
입력이 걸려 있다** — "목차만 보고 질의를 쓴다" 가 인자 수준에서 지켜진다.

**표는 stderr, yaml 조각은 stdout.** 그래서 `>>` 가 조각만 받는다. `--pick` 이 없으면
stdout 에 아무것도 안 나가므로 실수로 `>>` 를 붙여도 파일이 안 변한다.

**후보는 세 층이고 번호가 층에 붙는다.**

    T#   ★지목 제목 계열 — 메뉴 행이 가리킨 소제목과 같은 제목의 청크
    X#   같은 assoc 의 나머지 (기본 접힘, `--expand-toc` 로 펼침)
    L#   같은 문서의 다른 assoc 에서 낱말이 걸린 청크

표시 순서대로 번호를 매기면 접었다 펴는 것만으로 번호가 바뀐다(실측: 행4에서 12행 중
5행). 층에 붙이면 `X` 를 펼쳐도 `T`·`L` 이 안 움직이고, **`--like` 를 바꿔도 `T` 는
불변이다**(TOC 층은 like 와 무관하다).

**`out_of_index` 는 자동으로 안 채운다.** 사람이 `--out-of-index` 로 선언하고 도구가
DB 실측과 대조해 어긋나면 조각을 안 내고 죽는다. 자동으로 채우면
`test_out_of_index_declaration_matches_n_chars` 가 같은 소스에서 나온 두 값을 비교하게
되어, 그 테스트가 잡으려던 실패("인덱스 밖이라 생각했는데 고른 청크가 인덱스 안")가
조용히 지나간다.

**DB 는 `mode=ro` 로만 연다.**
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime

import yaml

# ★import 순서가 계약이다.★ 이 모듈 최상위가 sys.path 에 <repo> 와
# <repo>/preprocessing 을 넣는다 — `lib.text` 는 그 뒤라야 보인다.
import e05_probe_menu as e05

from lib.text import alias_key  # noqa: E402

# **stdout 은 yaml 조각 전용이라 UTF-8 · LF 여야 한다.** `_paths.setup_stdout()` 은
# errors 만 고치고 encoding 은 cp949 로 둔다(실측). 그대로 `>>` 하면 한글이 cp949 로
# 파일에 들어가 `read_text(encoding="utf-8")` 하는 스키마 테스트가 죽는다.
# `tests/retrieval_probes.yaml` 은 CRLF 0줄이라 줄끝도 LF 로 맞춘다.
sys.stdout.reconfigure(encoding="utf-8", newline="\n")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

LOG = e05.INTERIM_DIR / "probe_pick.log"

# KWIC 폭. **앞머리 방식이 아니라 매치 주변이다** — 첫 매치 오프셋이 중앙 593자라
# 앞 300자만 보면 매치의 42.0%밖에 안 보인다(실측 n=1,451). 청크는 중앙 8,482자라
# 전문을 낼 수도 없다. 150자면 표 행 하나나 문장 하나가 통째로 들어와 판정이 선다.
KWIC_BEFORE, KWIC_AFTER = 60, 90

# 도구가 낱말을 자동으로 뽑았을 때, 문서 청크의 이 비율을 넘는 낱말은 접는다.
# '현황' 86/228 · '종류' 92/260 같은 낱말이 OR 를 지배해 후보가 무관한 것으로 찬다.
# **`--like` 를 사람이 주면 접지 않는다** — 명시적으로 정한 것이다.
SKIP_RATIO = 0.30

_WS = re.compile(r"\s+")
_WORD = re.compile(r"[\s·,()/]+")


class _Dumper(yaml.SafeDumper):
    """리스트를 부모 키 아래로 들여쓴다 — `tests/retrieval_probes.yaml` 기존 스타일."""

    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


class _Quoted(str):
    """★따옴표를 강제하는 문자열.★ `corp_code` 는 값에 따라 조용히 타입이 갈린다.

    `00382199` 는 8·9 가 있어 str 로 읽히지만 **`00126566` 은 자릿수가 전부 0~7 이라
    YAML 1.1 8진수로 읽혀 `int 44406` 이 된다**(실측). PyYAML 은 round-trip 을 지켜
    후자만 인용하므로 파일 안에서 같은 필드가 인용/비인용으로 갈리고, 사람이 그 줄을
    복사해 다른 코드로 고치는 순간 int 가 된다. `str` 서브클래스라 sqlite3 파라미터로
    그대로 나간다(실측).
    """


_Dumper.add_representer(
    _Quoted, lambda d, v: d.represent_scalar("tag:yaml.org,2002:str", str(v), style='"'))


def say(*a) -> None:
    """사람이 읽는 것은 전부 stderr 로 간다. stdout 은 yaml 조각의 몫이다."""
    print(*a, file=sys.stderr)


def die(msg: str) -> None:
    say(f"\n[실패] {msg}")
    raise SystemExit(2)


def build_menu(con) -> list[dict]:
    """★`e05.main()` 의 `pick` 인자를 그대로 복제한다.★

    하나라도 다르면 행 번호가 메뉴와 어긋나 **사람이 다른 행을 고른 줄 모른다.**
    e05 를 고치지 않는 조건에서 행 번호를 재현하는 유일한 길이라 복제한다 —
    e05 의 `main` 이 바뀌면 여기도 같은 PR 에서 고친다.
    """
    sect = e05.load(con)
    rep, uniq, outdex = e05.build(sect)
    return (e05.pick(uniq, 60) + e05.pick(rep, 60)
            + e05.pick([x for x in outdex if x["section"] != "(제목 없음)"], 8,
                       per_corp=1, per_topic=8,
                       sort_key=lambda x: (x["subtype"] != "quarter", x["doc_id"], x["assoc"])))


def search_filters(row: dict) -> dict:
    """★SQL 범위와 yaml 의 `search.*` 가 같은 자리에서 나온다.★

    두 곳에 따로 적으면 갈리고, 갈리면 "필터가 정답을 거르는" 케이스가 조용히 들어온다.
    `doc_id` 로 좁히지 않는 것도 여기서 정한다 — quarter 는 205/278 그룹(73.7%)이
    문서 2건(1·3분기)이라 doc_id 로 좁히면 검색이 보는 범위와 후보 범위가 갈린다.
    """
    return {"corp_code": _Quoted(row["corp_code"]), "base_year": row["year"],
            "doc_subtype": row["subtype"]}


_SCOPE = ("FROM chunks ch JOIN documents d ON d.doc_id = ch.doc_id "
          "WHERE d.doc_group = 'periodic' AND d.is_latest = 1 "
          "AND d.corp_code = ? AND d.base_year = ? AND d.doc_subtype = ?")


def _args(f: dict) -> tuple:
    return (f["corp_code"], f["base_year"], f["doc_subtype"])


def word_counts(con, f: dict, words: list[str]) -> tuple[int, dict[str, int]]:
    """낱말별 매치 건수. **이 표가 낱말을 고르는 근거다.**"""
    a = _args(f)
    total = con.execute(f"SELECT count(*) n {_SCOPE}", a).fetchone()["n"]
    return total, {w: con.execute(f"SELECT count(*) n {_SCOPE} AND ch.text LIKE ?",
                                  (*a, f"%{w}%")).fetchone()["n"] for w in words}


def candidates(con, row: dict, words: list[str]) -> list:
    """toc(assoc 전수) ∪ like(낱말 매치). **순위가 없다 — 결정적 정렬이다.**

    `n_chars >= MIN_CHARS` 를 **안 건다.** 메뉴 C 섹션(인덱스 밖 케이스)은 섹션째
    100자 미만이라 그 필터를 걸면 후보가 0건이 되어 그 케이스를 아예 못 만든다.
    대신 표에 `[밖]` 을 달아 사람이 보게 한다.
    """
    like = "".join(" OR ch.text LIKE ?" for _ in words)
    q = (f"SELECT ch.chunk_id, ch.doc_id, ch.assoc, ch.sub_index, ch.title, ch.n_chars, "
         f"ch.text {_SCOPE} AND (ch.assoc = ?{like}) "
         f"ORDER BY ch.doc_id, ch.assoc, ch.sub_index")
    return con.execute(q, (*_args(search_filters(row)), row["assoc"],
                           *[f"%{w}%" for w in words])).fetchall()


def label(rows: list, row: dict) -> dict[str, str]:
    """층 접두 번호 `T#/X#/L#`. **접힘·펼침과 무관하고 `--like` 에도 T 가 불변이다.**"""
    tgt = [r for r in rows
           if r["assoc"] == row["assoc"] and r["sub_index"] == row.get("sub")]
    # C 섹션 행은 `sub` 가 없다(섹션째 인덱스 밖). 그때는 assoc 전체가 T 층이다.
    tn = e05.norm(tgt[0]["title"] or "") if tgt else None
    out, n = {}, {"T": 0, "X": 0, "L": 0}
    for r in rows:
        if r["assoc"] != row["assoc"]:
            k = "L"
        elif tn is None or e05.norm(r["title"] or "") == tn:
            k = "T"
        else:
            k = "X"
        n[k] += 1
        out[r["chunk_id"]] = f"{k}{n[k]}"
    return out


def kwic(text: str, words: list[str]) -> tuple[str, int]:
    """매치 주변 150자와 매치 횟수. 매치가 없으면 앞머리를 준다."""
    t = _WS.sub(" ", text or "")
    hit = [t.find(w) for w in words if t.find(w) >= 0]
    cnt = sum(t.count(w) for w in words)
    if not hit:
        return t[:KWIC_BEFORE + KWIC_AFTER], 0
    p = min(hit)
    head = "…" if p > KWIC_BEFORE else ""
    return head + t[max(0, p - KWIC_BEFORE):p + KWIC_AFTER] + "…", cnt


def show(rows, lab, words, floor, expand_toc, picked) -> None:
    """★층별로 묶어 보여준다.★ 번호는 층에 붙어 있으므로 표시 순서와 무관하다.

    `@240514` 는 접수일이다. **quarter 는 한 필터에 문서가 둘(1·3분기)이라**
    `D-0-11-2-0#1` 이 두 벌 나온다 — 이것이 없으면 사람이 같은 청크로 읽는다.
    """
    hidden = 0
    for k, name in (("T", "T  지목 제목 계열"), ("X", "X  같은 assoc 나머지"),
                    ("L", "L  다른 assoc 낱말 매치")):
        group = [r for r in rows if lab[r["chunk_id"]][0] == k]
        if not group:
            continue
        if k == "X" and not expand_toc:
            hidden = len(group)
            continue
        say(f"  --- {name} ({len(group)}행)")
        for r in group:
            tag = lab[r["chunk_id"]]
            snip, cnt = kwic(r["text"], words)
            mark = "*" if tag in picked else " "
            out = "[밖]" if r["n_chars"] < floor else "   "
            say(f"{mark}{tag:<4} {out} {(r['title'] or '(제목 없음)')[:26]:<28} "
                f"n={r['n_chars']:>6,} x{cnt:<3} "
                f"{r['assoc']}#{r['sub_index']} @{r['doc_id'].split('_')[-1][2:8]}")
            say(f"          {snip}")
    if hidden:
        say(f"  --- X  같은 assoc 나머지 {hidden}행 접힘 — 필요하면 --expand-toc")


def revision_log(row_no: int, query: str) -> bool:
    """★질의를 고쳤는지 기록한다.★ 막지는 않는다 — 막으면 잘못 쓴 질의로 40건이 오염된다.

    후보(본문)를 본 뒤 `-s` 를 바꾸면 그 어휘가 질의에 들어올 수 있다. 같은 행에 서로
    다른 `-s` 가 둘 이상 기록되면 `sources.query_revised` 로 남겨 판정에서 따로 본다.
    """
    prev = set()
    if LOG.is_file():
        for line in LOG.read_text(encoding="utf-8").splitlines():
            p = line.split("\t")
            if len(p) == 3 and p[1] == str(row_no):
                prev.add(p[2])
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(f"{datetime.now().isoformat(timespec='seconds')}\t{row_no}\t{query}\n")
    return len(prev | {query}) > 1


def emit(con, row, chosen, lab, args, words, skipped, revised) -> None:
    """yaml 조각. **파생 필드는 전부 DB 에서 나온다** — 손으로 적을 자리가 없다."""
    ac = []
    for r in chosen:
        total = con.execute("SELECT sum(n_chars) FROM chunks WHERE doc_id = ? AND assoc = ?",
                            (r["doc_id"], r["assoc"])).fetchone()[0]
        ac.append({"chunk_id": r["chunk_id"], "assoc": r["assoc"],
                   "sub_index": r["sub_index"], "n_chars": r["n_chars"],
                   "assoc_total_chars": total})

    case = {"id": args.case_id, "status": "ready", "question": args.question.strip()}
    if args.out_of_index:
        case["out_of_index"] = True
    case["search"] = {"query": args.query.strip(), **search_filters(row)}
    case["answer_chunks"] = ac
    src = {"toc": [row["assoc"]], "like": words,
           "picked_from": sorted({"toc" if lab[r["chunk_id"]][0] in "TX" else "like"
                                  for r in chosen})}
    if skipped:
        src["like_skipped"] = skipped
    if revised:
        src["query_revised"] = True
    case["sources"] = src
    case["note"] = args.note or "TODO: 왜 이 청크인지 적는다"
    sys.stdout.write("\n" + yaml.dump([case], Dumper=_Dumper, allow_unicode=True,
                                      sort_keys=False, default_flow_style=False, width=88))


def _assert_no_bm25() -> None:
    """★이 도구는 BM25 를 안 탄다.★ 누가 import 를 넣으면 여기서 죽는다."""
    assert "rank_bm25" not in sys.modules, "rank_bm25 가 실렸다 — 이 도구의 계약 위반이다"
    assert not [k for k in sys.modules if k.startswith("app.tools")], \
        "app.tools 가 실렸다 — search_chunks 는 인덱스 pickle 을 연다"


def main() -> int:
    p = argparse.ArgumentParser(
        description="주제 질의 한 건의 정답 후보를 모아 보여주고 yaml 조각을 낸다")
    p.add_argument("row", type=int, help="메뉴 행 번호 (data/interim/probe_menu.md)")
    p.add_argument("-q", "--question", required=True, help="사람 질의. 기업명이 들어간다")
    p.add_argument("-s", "--search-query", dest="query", required=True,
                   help="툴에 넘길 주제어. ★기업명을 넣으면 죽는다★")
    p.add_argument("--like", help="쉼표로 나눈 낱말. 주면 자동 접기를 안 한다")
    p.add_argument("--pick", help="정답 라벨. 예: T2,T3,L1")
    p.add_argument("--id", dest="case_id", help="케이스 id. --pick 과 함께 필수")
    p.add_argument("--note", help="왜 그 청크를 골랐는지")
    p.add_argument("--out-of-index", action="store_true",
                   help="정답이 전부 인덱스 밖이라는 ★선언★. 실제와 다르면 죽는다")
    p.add_argument("--expand-toc", action="store_true", help="X 층을 펼친다")
    args = p.parse_args()
    if args.pick and not args.case_id:
        die("--pick 에는 --id 가 필요하다")

    con = e05.connect_ro()
    try:
        # ★기업명 검사를 후보 수집 앞에 둔다.★ `resolve_company` 와 같은 매처다 —
        # 목록을 새로 만들면 스키마 테스트와 두 판정이 갈린다.
        aliases = [(r["alias"], r["alias_key"]) for r in con.execute(
            "SELECT DISTINCT alias, alias_key FROM company_aliases "
            "WHERE length(alias_key) >= 3")]
        key = alias_key(args.query)
        hit = [a for a, ak in aliases if ak in key]
        if hit:
            die(f"search.query 에 기업 표기가 있다 {hit} — 기업명은 질의어가 아니라 "
                f"corp_code 필터다. query={args.query!r}")
        if args.question.strip() == args.query.strip():
            die("question 과 search.query 가 같다 — 기업명을 필터로 옮기는 단계를 안 거쳤다")

        menu = build_menu(con)
        if not 1 <= args.row <= len(menu):
            die(f"행 번호는 1~{len(menu)} 다")
        row = menu[args.row - 1]
        f = search_filters(row)
        floor = e05.MIN_CHARS

        say(f"행{args.row}  {row['corp']} · {row['sector']} · {row['subtype']} {row['year']} "
            f"· {row['assoc']}  |  섹션 {row['section']}  |  주제 {row['topic']}")
        say(f"       필터 {f}   (MIN_CHARS={floor})")

        # ── 낱말 진단
        auto = not args.like
        words = ([w.strip() for w in args.like.split(",") if w.strip()] if args.like
                 else [w for w in _WORD.split(args.query) if len(w) >= 2])
        if not words:
            die("낱말이 없다 — -s 에 2자 이상 낱말이 필요하다")
        total, cnt = word_counts(con, f, words)
        skipped = {}
        if auto:
            skipped = {w: c for w, c in cnt.items() if c > total * SKIP_RATIO}
            # ★전부 흔하면 접지 않는다.★ 그냥 접으면 like 층이 통째로 비어 후보가
            # assoc 뿐인데 `like_skipped` 에는 전부 접혔다고 적혀 기록이 모순된다.
            # 실제로 나는 자리다 — 행22 는 '금융상품' 75/226 · '공정가치' 76/226 이라
            # 둘 다 문턱을 넘는다.
            if len(skipped) == len(words):
                skipped = {}
            else:
                words = [w for w in words if w not in skipped]
        say("[낱말] " + " · ".join(
            f"{w} {c}/{total}" + ("(접음)" if w in skipped else "") for w, c in cnt.items()))
        if skipped:
            say(f"        접은 낱말은 --like 로 되살린다: --like {','.join(cnt)}")

        rows = candidates(con, row, words)
        lab = label(rows, row)
        rev = {v: k for k, v in lab.items()}
        picked_labels = [s.strip().upper() for s in args.pick.split(",")] if args.pick else []
        bad = [s for s in picked_labels if s not in rev]
        if bad:
            die(f"그런 라벨이 없다 {bad} — 표에 있는 것은 "
                f"{sorted(rev, key=lambda x: (x[0], int(x[1:])))}")

        say(f"[후보] {len(rows)}행  T{sum(1 for v in lab.values() if v[0] == 'T')} · "
            f"X{sum(1 for v in lab.values() if v[0] == 'X')} · "
            f"L{sum(1 for v in lab.values() if v[0] == 'L')}   like={words}")
        show(rows, lab, words, floor, args.expand_toc, set(picked_labels))

        revised = revision_log(args.row, args.query.strip())
        if revised:
            say("[주의] 이 행에 다른 -s 가 이미 기록돼 있다 — sources.query_revised 로 남긴다")
        if not args.pick:
            say("\n정답을 고르면 --pick T2,T3 --id P-xx 를 붙여 다시 부른다 "
                "(조각은 stdout 으로만 나간다)")
            return 0

        chosen = [r for r in rows if lab[r["chunk_id"]] in picked_labels]

        # ── ★의도와 실제를 대조한다.★ 자동으로 채우지 않는다
        sizes = [r["n_chars"] for r in chosen]
        actual = all(n < floor for n in sizes)
        if args.out_of_index and not actual:
            inside = [f"{lab[r['chunk_id']]}({r['n_chars']:,}자)" for r in chosen
                      if r["n_chars"] >= floor]
            die(f"--out-of-index 를 선언했는데 인덱스 안 청크가 섞였다: {', '.join(inside)}. "
                f"MIN_CHARS={floor}. 전부 미만일 때만 인덱스 밖 케이스다")
        if actual and not args.out_of_index:
            die(f"고른 정답이 전부 인덱스 밖이다 (n_chars={sizes}, MIN_CHARS={floor}). "
                f"이 케이스는 구제율 분모에서 빠져야 한다 — 의도한 것이면 "
                f"--out-of-index 를 붙이고, 아니면 다른 청크를 골라라")

        emit(con, row, chosen, lab, args, words, skipped, revised)
        say(f"\n-> {len(chosen)}건을 stdout 으로 냈다. "
            f"셸이 붙인다: ... --pick {args.pick} --id {args.case_id} "
            f">> tests/retrieval_probes.yaml")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    # ★모든 경로에서 계약을 확인한다.★ `main()` 끝에 두었더니 1패스(`--pick` 없음)의
    # 이른 `return` 과 `die()` 의 `SystemExit` 이 그 자리를 건너뛰었다 —
    # 뮤테이션(`import rank_bm25`)이 그 구멍을 드러냈다. `finally` 라야 전부 지난다.
    try:
        _code = main()
    finally:
        _assert_no_bm25()
    raise SystemExit(_code)
