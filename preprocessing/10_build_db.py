"""DB를 만들고 companies · company_aliases · documents 를 적재한다.

파서보다 먼저 돌린다. `documents` 는 A 쪽 `list_filings` 의 입력이라
이게 없으면 상대 작업이 막힌다.

    python preprocessing/10_build_db.py            # data/agent.db 생성
    python preprocessing/10_build_db.py --verify   # 적재 결과만 검사

이 스크립트가 채우는 것
    companies        universe.csv 70개사
    company_aliases  universe.csv + 문서 표지 유래
    documents        manifest.jsonl 4,204건

채우지 않는 것
    documents.is_latest   기본 1 로 두고 06_corrections.py 가 확정한다
    events / holdings / corrections / chunks   각 파서 담당
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.dart import parse, row_cells  # noqa: E402
from lib.paths import DB_PATH, INTERIM, REPO, corpus_root, setup_stdout  # noqa: E402
from lib.text import alias_key, despace_chars, nfc, strip_legal, strip_tags  # noqa: E402

setup_stdout()

SCHEMA = Path(__file__).resolve().parent / "schema.sql"

# major 는 manifest 의 doc_subtype 이 598건 전부 비어 있다. report_nm 에서 뽑는다.
MAJOR_SUBTYPE = re.compile(r"주요사항보고서\s*\(([^)]+)\)")

# viewer.html 이 본문 전문인지 표지·목차인지 가르는 기준.
# 실측: 한화에어로 503,667자(전문) vs KB금융 18,586 / 한화오션 18,258 (표지·목차)
HTML_BODY_MIN_CHARS = 100_000


def major_subtype(report_nm: str) -> str:
    m = MAJOR_SUBTYPE.search(report_nm)
    if m:
        return m.group(1).strip()
    return report_nm.replace("[기재정정]", "").strip()


def resolve_body_source(row: dict, root: Path) -> str:
    """본문을 어떤 형식으로 읽을 수 있는가.

    manifest.file_format 이 'xml' 이 아닌 3건만 실제 파일을 본다.
    glob("*.xml") 로만 찾으면 이 3건이 조용히 빠지고, 그러면 한화에어로
    2026년 1분기 분기보고서가 통째로 사라진다 (그 기수의 유일한 문서다).
    """
    if row.get("file_format") == "xml":
        return "xml"

    d = root / row["file_path"]
    if not d.is_dir():
        return "none"

    html = sorted(d.glob("*viewer.html")) or sorted(d.glob("*.html"))
    if html:
        text = strip_tags(html[0].read_bytes().decode("utf-8", errors="replace"))
        if len(text) >= HTML_BODY_MIN_CHARS:
            return "html"

    if sorted(d.glob("*.pdf")):
        return "pdf"
    return "html" if html else "none"


def alias_variants(name: str) -> list[str]:
    """한 표기에서 파생 표기를 만든다. **순서가 계약이다.**

    '에 이 치 디 현 대 중 공 업 주 식 회 사' 같은 자간 표기와
    법인격 접미사를 뗀 형태를 함께 넣는다.

    **`set` 이었는데 그게 빌드를 비결정적으로 만들고 있었다.**

    **`strip_legal` 이 같은 키로 접히는 짝을 만든다.**

        alias_variants('JYP Ent')  ->  ['JYP Ent', 'JYPEnt']
        alias_key 는 둘 다 'jypent'

    아래 적재부의 `seen.setdefault((alias_key, corp_code), r)` 가 **먼저 온 것을
    남기는데**, `set` 순회 순서는 파이썬 문자열 해시가 프로세스마다 달라 매번
    바뀐다. 그래서 어느 표기가 저장될지가 빌드마다 갈렸다.

    같은 커밋·같은 입력으로 두 번 빌드해 확인했다.

        run1  ('JYP Ent', 'jypent', …)   ('Hyundai-Rotem Co.', 'hyundai-rotemco.', …)
        run2  ('JYPEnt',  'jypent', …)   ('Hyundai-RotemCo.',  'hyundai-rotemco.', …)

        368행 중 5행이 이렇게 갈렸다. companies·documents 는 두 번 다 같았다.
        고친 뒤 세 번 돌려 내용 해시가 전부 같다.

    **`corp_code` 매핑은 안 바뀌므로 조회 결과는 같다.** 바뀌는 것은 저장되는
    표시 문자열이고, 그래서 눈에 안 띄었다. 그래도 **"같은 코드가 같은 산출물을
    낸다" 가 제출 요건의 재현성 주장이라 고쳐야 한다.**

    삽입 순서를 지키면서 **원본 표기가 이기게** 뒀다 — `v` 를 `strip_legal(v)`
    보다 먼저 넣으므로 `'JYP Ent'` 처럼 공백이 살아 있는 쪽이 남는다.
    사람이 읽는 값이다.
    `sorted(set(...))` 로도 결정성은 서지만 그건 우연히 정해지는 승자이고,
    이쪽은 **어느 표기를 남길지가 코드에 적혀 있다.**
    """
    out: dict[str, None] = {}          # 삽입 순서를 지키는 dedup
    for v in (name, despace_chars(name)):
        v = v.strip()
        if not v:
            continue
        out.setdefault(v, None)
        stripped = strip_legal(v)
        if stripped:
            out.setdefault(stripped, None)
    return list(out)


# 표지에서 회사명을 뽑을 때 볼 라벨. **그룹마다 다르다.**
#
# holding 은 `발행회사명` 만 본다. 대량보유상황보고서에는 보고자(주주)의 상호도
# 실려서, 라벨을 `회사명|상호` 까지 넓히고 첫 매칭을 취하면 주주 이름이
# 발행회사의 별칭이 될 수 있다.
#
# **실측하면 이 코퍼스에서는 넓혀도 결과가 같다 — 1,083건 전부 차이 0건이다.**
# 지금 새고 있는 건 아니다. 라벨 등장 순서에 기대는 구조를 안 만들려고 좁혀둔 것이고,
# 그래서 가드도 동작이 아니라 패턴을 본다(test_holding_cover_label_stays_narrow).
COVER_LABELS = {
    "major": re.compile(r"^회\s*사\s*명\s*[:：]?$"),
    "holding": re.compile(r"^발\s*행\s*회\s*사\s*명\s*[:：]?$"),
}
COVER_SOURCE = {"major": "major_cover", "holding": "holding_issuer"}

# 라벨 옆 셀이 회사명이 아닌 서식이 있을 때, 문장 한 줄이 통째로 별칭이 되는 걸 막는다.
# **실측 최대는 25자다**(major+holding 1,680건, 다음이 14자). 40 은 그 위의 여유이고
# 지금은 한 건도 걸리지 않는다 — 값을 조이려면 25 근처가 아니라 실측을 다시 해야 한다.
COVER_MAXLEN = 40


def cover_name(doc_dir: Path, label: re.Pattern) -> str | None:
    """문서 표지의 회사명 셀 하나를 뽑는다. 없으면 None.

    **첫 매칭에서 멈춘다.** 이게 이 함수에서 제일 중요한 줄이다. 주요사항보고서
    본문에는 자회사·거래상대의 '회사명' 행이 더 있고, `break` 를 지우면 그것들이
    제출인의 별칭이 된다. 실측으로 새는 것 17종:

        ㈜케이티넥스알        -> 케이티
        (주)한화방산          -> 한화에어로스페이스
        주식회사 에코프로글로벌  -> 에코프로비엠
        한화글로벌에셋(주)     -> 한화솔루션

    전부 별개 법인이다. `(주)한화방산` 이 한화에어로스페이스로 확정되면 그 뒤는
    통째로 다른 회사 얘기가 된다.

    회사명조차 아닌 것도 섞인다 — `'취득일자'` · `'매출채권'` · `'거래대상회사'`.
    라벨 옆 셀이 값이 아니라 다음 헤더인 서식이다. 이런 표기가 별칭이 되면
    부분일치가 아무 질의나 문다.
    """
    files = sorted(doc_dir.glob("*.xml"))
    if not files:
        return None
    try:
        root = parse(files[0])
    except Exception:
        return None
    if root is None:
        return None
    for tr in root.iter("TR"):
        cells = [c for c in row_cells(tr) if c]
        if len(cells) >= 2 and label.match(cells[0].strip()):
            v = nfc(cells[1]).strip()
            return v if v and len(v) <= COVER_MAXLEN else None
    return None


def cover_aliases(manifest: list[dict], root: Path) -> list[tuple[str, str, str, str]]:
    """major·holding 표지에서 별칭 후보를 모은다. (alias, alias_key, corp_code, source).

    universe.csv 에는 없는 표기가 여기 있다 — 한글 음차('네이버' · '에스케이텔레콤' ·
    '씨제이제일제당'), 자간 표기('에 이 치 디 현 대 …'), 구 사명('현대일렉트릭앤에너지시스템').
    사용자는 이 이름들로 묻는다.

    periodic 표지는 보지 않는다. major·holding 만으로 70개사 전부에 표기가 붙고,
    사업보고서는 파일이 훨씬 커서 값에 비해 비싸다.
    """
    out: list[tuple[str, str, str, str]] = []
    for grp, label in COVER_LABELS.items():
        src = COVER_SOURCE[grp]
        docs = [r for r in manifest if r["doc_group"] == grp]
        hit = 0
        for r in docs:
            nm = cover_name(root / r["file_path"], label)
            if not nm:
                continue
            hit += 1
            for v in alias_variants(nm):
                out.append((v, alias_key(v), r["corp_code"], src))
        print(f"  {grp:<8} 표지 회사명 {hit:>5}/{len(docs)}건")
    return out


def build(con: sqlite3.Connection, root: Path) -> None:
    con.executescript(SCHEMA.read_text(encoding="utf-8"))

    # ------------------------------------------------------------ companies
    with (root / "universe.csv").open(encoding="utf-8-sig", newline="") as fh:
        universe = list(csv.DictReader(fh))

    con.executemany(
        """INSERT OR REPLACE INTO companies
           (corp_code, corp_name, listed_name, corp_eng_name, stock_code,
            market, industry, sector, note)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        [(u["corp_code"], nfc(u["corp_name"]), nfc(u.get("listed_name") or ""),
          u.get("corp_eng_name"), u.get("stock_code"), u.get("market"),
          u.get("industry"), u.get("sector"), u.get("note") or None)
         for u in universe],
    )
    print(f"companies      {len(universe):>5}건")

    manifest = [json.loads(l) for l in
                (root / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

    # ------------------------------------------------------------ aliases
    # **universe 유래를 먼저 넣는다.** 아래 dedup 이 먼저 온 것을 남기므로,
    # 같은 표기가 양쪽에 있으면 source 가 'universe' 로 남는다.
    rows = []
    for u in universe:
        for field, src in (("corp_name", "universe"),
                           ("listed_name", "universe"),
                           ("corp_eng_name", "eng")):
            val = (u.get(field) or "").strip()
            if not val:
                continue
            for v in alias_variants(nfc(val)):
                rows.append((v, alias_key(v), u["corp_code"], src))
    n_universe = len({(r[1], r[2]) for r in rows})

    rows += cover_aliases(manifest, root)

    seen: dict[tuple[str, str], tuple] = {}
    for r in rows:
        seen.setdefault((r[1], r[2]), r)

    # **먼저 비운다.** 별칭은 전부 규칙에서 나온 것이라 규칙이 좁아지면 사라져야 한다.
    # `INSERT OR REPLACE` 만 쓰면 예전 규칙이 만든 행이 그대로 남아, 스캔을 꺼도
    # DB 는 계속 초록불이고 `verify` 의 출처 검사도 통과한다(뮤테이션으로 확인했다).
    # companies·documents 는 universe.csv·manifest 가 원본이라 이 문제가 없다.
    con.execute("DELETE FROM company_aliases")
    con.executemany(
        "INSERT OR REPLACE INTO company_aliases (alias, alias_key, corp_code, source) VALUES (?,?,?,?)",
        list(seen.values()),
    )
    print(f"company_aliases {len(seen):>4}건  (universe {n_universe} + 표지 {len(seen) - n_universe})")

    # ------------------------------------------------------------ documents
    docs = []
    body_counter = Counter()
    for r in manifest:
        subtype = r.get("doc_subtype")
        if r["doc_group"] == "major" and not subtype:
            subtype = major_subtype(r["report_nm"])
        bs = resolve_body_source(r, root)
        body_counter[bs] += 1
        docs.append((
            r["doc_id"], r["rcept_no"], r["rcept_dt"], r["corp_code"], nfc(r["corp_name"]),
            r["doc_group"], subtype, r["report_nm"], int(bool(r.get("is_correction"))),
            r.get("base_year"), r.get("base_month"), r.get("flr_nm"),
            r.get("n_files"), r["file_path"], bs,
        ))

    con.executemany(
        """INSERT OR REPLACE INTO documents
           (doc_id, rcept_no, rcept_dt, corp_code, corp_name, doc_group, doc_subtype,
            report_nm, is_correction, base_year, base_month, flr_nm, n_files,
            file_path, body_source)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        docs,
    )
    print(f"documents      {len(docs):>5}건  body_source={dict(body_counter)}")
    con.commit()


def verify(con: sqlite3.Connection, root: Path) -> int:
    """적재 결과를 검사한다. 반환값은 실패 건수."""
    fail = 0
    q = lambda s, *a: con.execute(s, a).fetchall()  # noqa: E731

    print("\n=== 건수 ===")
    for t, want in (("companies", 70), ("documents", 4204)):
        got = q(f"SELECT count(*) FROM {t}")[0][0]
        ok = got == want
        fail += not ok
        print(f"  {t:<16} {got:>5} / {want:<5} {'OK' if ok else 'FAIL'}")
    print(f"  company_aliases  {q('SELECT count(*) FROM company_aliases')[0][0]:>5}")

    print("\n=== 별칭 출처 ===")
    by_src = dict(q("SELECT source, count(*) FROM company_aliases GROUP BY 1"))
    for s, n in sorted(by_src.items(), key=lambda x: -x[1]):
        print(f"  {s:<16} {n:>5}")
    # **개수는 못 박지 않는다.** 코퍼스가 바뀌면 값이 바뀐다. 대신 출처가 통째로
    # 사라지는 것을 잡는다 — 표지 라벨 서식이 달라져 스캔이 0건이 되면 별칭이
    # universe 유래로 조용히 되돌아가고, 총계만 찍어서는 아무도 모른다.
    for s in ("universe", "eng", "major_cover", "holding_issuer"):
        if not by_src.get(s):
            print(f"  FAIL: source={s!r} 별칭이 0건이다")
            fail += 1

    print("\n=== doc_group ===")
    for g, n in q("SELECT doc_group, count(*) FROM documents GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  {g:<10} {n:>5}")

    print("\n=== body_source ===")
    for b, n in q("SELECT body_source, count(*) FROM documents GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  {b:<6} {n:>5}")
    non_xml = q("SELECT corp_name, rcept_no, body_source, report_nm FROM documents "
                "WHERE body_source != 'xml' ORDER BY rcept_no")
    for c, r, b, nm in non_xml:
        print(f"    {c:<16} {r}  {b:<5} {nm}")
    if len(non_xml) != 3:
        print(f"  FAIL: xml 이 아닌 문서가 3건이어야 하는데 {len(non_xml)}건"); fail += 1

    print("\n=== major doc_subtype (manifest 가 비어 report_nm 에서 파싱) ===")
    n_null = q("SELECT count(*) FROM documents WHERE doc_group='major' AND doc_subtype IS NULL")[0][0]
    kinds = q("SELECT count(DISTINCT doc_subtype) FROM documents WHERE doc_group='major'")[0][0]
    print(f"  NULL {n_null}건 / 유형 {kinds}종")
    if n_null:
        print("  FAIL: major 에 doc_subtype NULL 이 남았다"); fail += 1

    print("\n=== 별칭 충돌 (한 표기가 여러 기업) ===")
    conflicts = q("SELECT alias_key, count(*) c FROM company_aliases GROUP BY 1 HAVING c > 1")
    print(f"  {len(conflicts)}건")
    for k, c in conflicts[:5]:
        names = q("SELECT co.corp_name FROM company_aliases a JOIN companies co "
                  "USING(corp_code) WHERE a.alias_key=?", k)
        print(f"    {k!r} -> {[n[0] for n in names]}")
    fail += len(conflicts)

    print("\n=== 외래키 ===")
    orphan = q("SELECT count(*) FROM documents d LEFT JOIN companies c USING(corp_code) "
               "WHERE c.corp_code IS NULL")[0][0]
    print(f"  companies 에 없는 corp_code 를 가진 documents: {orphan}")
    fail += orphan

    # 뒤 셋은 universe.csv 에 없다 — 표지 유래라야 걸린다. 사용자는 이렇게 묻는다.
    print("\n=== 별칭 조회 시연 ===")
    for name in ["현대차", "naver", "엔씨소프트", "LIG넥스원", "SK하이닉스",
                 "네이버", "에스케이텔레콤", "씨제이제일제당"]:
        hit = q("SELECT c.corp_name FROM company_aliases a JOIN companies c USING(corp_code) "
                "WHERE a.alias_key = ?", alias_key(name))
        print(f"  {name:<12} -> {hit[0][0] if hit else '(못 찾음)'}")
        if not hit:
            fail += 1

    print("\n=== 접수일 범위 (periodic 만 6월까지) ===")
    for g, lo, hi in q("SELECT doc_group, min(rcept_dt), max(rcept_dt) FROM documents GROUP BY 1 ORDER BY 1"):
        print(f"  {g:<10} {lo} ~ {hi}")

    return fail


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--verify", action="store_true", help="적재 없이 검사만")
    ap.add_argument("--db", type=Path, default=DB_PATH)
    args = ap.parse_args()

    root = corpus_root()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    INTERIM.mkdir(parents=True, exist_ok=True)
    print(f"corpus : {root}")
    print(f"db     : {args.db}\n")

    con = sqlite3.connect(args.db)
    con.execute("PRAGMA foreign_keys = ON")
    try:
        if not args.verify:
            build(con, root)
        fail = verify(con, root)
    finally:
        con.close()

    print("\n" + ("검증 통과 — 실패 0건" if fail == 0 else f"검증 실패 {fail}건"))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
