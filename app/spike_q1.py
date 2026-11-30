"""골드셋 Q1 을 end-to-end 로 돌린다.

    "삼성전자의 2025년 연결기준 매출액은 얼마인가?"

파이프라인 세로 절단면이다. 툴을 정식으로 만들기 전에 경로가 실제로
도는지 확인하는 용도.

    resolve_company  별칭 -> corp_code            (company_aliases)
    list_filings     회계연도 기준 문서 선택        (documents)
    read_section     AASSOCNOTE 앵커로 섹션 추출    (lib.table)
    [코드]           단위 환산 + 증감률 계산         <- LLM 에 맡기지 않는다
    [HCX-005]        근거 텍스트로 서술
    [코드]           접수번호 인용 첨부              <- LLM 이 지어내면 안 된다

    python app/spike_q1.py
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "preprocessing"))
sys.path.insert(0, str(ROOT / "app"))

from lib.paths import DB_PATH, corpus_root, setup_stdout  # noqa: E402
from lib.table import blocks_from_section, format_korean_won, pick_block, to_won  # noqa: E402
from lib.text import alias_key  # noqa: E402

from clova import ClovaClient  # noqa: E402

setup_stdout()

QUESTION = "삼성전자의 2025년 연결기준 매출액은 얼마인가?"
PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)


def resolve_company(con, name: str):
    row = con.execute(
        "SELECT c.corp_code, c.corp_name, c.sector FROM company_aliases a "
        "JOIN companies c USING(corp_code) WHERE a.alias_key = ?", (alias_key(name),)
    ).fetchone()
    return row


def list_filings(con, corp_code: str, base_year: int, subtype: str = "annual"):
    return con.execute(
        "SELECT doc_id, rcept_no, rcept_dt, report_nm, file_path, body_source "
        "FROM documents WHERE corp_code=? AND doc_group='periodic' AND doc_subtype=? "
        "AND base_year=? AND is_latest=1 ORDER BY rcept_dt DESC", (corp_code, subtype, base_year)
    ).fetchall()


def read_section(file_path: str, assoc: str):
    files = sorted((corpus_root() / file_path).glob("*.xml"))
    if not files:
        return None
    root = etree.parse(str(files[0]), PARSER).getroot()
    for t in root.iter("TITLE"):
        if t.get("AASSOCNOTE") == assoc:
            return t.getparent(), " ".join((t.text or "").split())
    return None


def main() -> int:
    con = sqlite3.connect(DB_PATH)
    print(f"질의: {QUESTION}\n")

    # 1 ------------------------------------------------------------------
    comp = resolve_company(con, "삼성전자")
    print(f"[1] resolve_company  '삼성전자' -> {comp[1]} ({comp[0]}, {comp[2]})")

    # 2 ------------------------------------------------------------------
    docs = list_filings(con, comp[0], 2025)
    print(f"[2] list_filings     base_year=2025 annual is_latest=1 -> {len(docs)}건")
    for d in docs:
        print(f"      {d[2]}  {d[1]}  {d[3]}  body={d[5]}")
    doc = docs[0]

    # 3 ------------------------------------------------------------------
    got = read_section(doc[4], "D-0-3-1-0")
    if not got:
        print("섹션을 찾지 못했습니다."); return 1
    sec, title = got
    blocks = blocks_from_section(sec)
    print(f"[3] read_section     D-0-3-1-0 '{title}' -> 표 블록 {len(blocks)}개")
    for i, b in enumerate(blocks):
        print(f"      [{i}] {len(b.grid)}행 x {len(b.grid[0]) if b.grid else 0}열  "
              f"단위={b.unit_raw}  캡션={b.caption!r}")

    # 연결/별도는 캡션으로 고른다. 위치로 고르면 서식이 조금만 달라도 별도를 읽는다.
    blk = pick_block(blocks, "연결")
    if blk is None:
        print("연결 재무정보 블록을 찾지 못했습니다."); return 1
    print(f"[3] 블록 선택        캡션 {blk.caption!r} (연결)")
    row = blk.find_row("매출액")
    if not row:
        print("매출액 행을 찾지 못했습니다."); return 1
    print(f"[3] 매출액 행        {row[:4]}")

    # 4 ---- 계산은 코드가 한다 -------------------------------------------
    cur = to_won(row[1], blk.unit_scale)
    prev = to_won(row[2], blk.unit_scale)
    yoy = (cur - prev) / prev * 100 if cur and prev else None
    cur_ko, prev_ko = format_korean_won(cur), format_korean_won(prev)
    print(f"[4] 코드 계산        당기 {cur_ko} / 전기 {prev_ko} / 증감 {yoy:+.2f}%")

    header = blk.grid[0]
    period = blk.grid[1] if len(blk.grid) > 1 else []
    context = blk.to_markdown(max_rows=40)

    # 5 ---- LLM 은 서술만 -------------------------------------------------
    system = (
        "너는 공시 분석 어시스턴트다. 아래 규칙을 반드시 지킨다.\n"
        "1. 제공된 공시 원문에 없는 내용은 절대 답하지 않는다.\n"
        "2. 수치는 이미 계산된 값을 그대로 쓴다. 직접 계산하지 않는다.\n"
        "3. 확인할 수 없으면 '공시에서 확인되지 않음'이라고 명시한다.\n"
        "4. 접수번호는 시스템이 붙이므로 네가 만들어 쓰지 않는다.\n"
        "5. 금액은 [코드가 계산한 값]의 한글 표기를 그대로 쓴다. "
        "표의 백만원 단위 숫자를 그대로 옮기지 않는다.\n"
        "6. 두세 문장으로 간결하게 답한다."
    )
    user = (
        f"[질문]\n{QUESTION}\n\n"
        f"[근거 공시]\n{doc[3]} (접수일 {doc[2]})\n"
        f"섹션: {title}\n\n{context}\n\n"
        f"[코드가 계산한 값 — 이 표기를 그대로 쓴다]\n"
        f"- 2025년 연결 매출액: {cur_ko}\n"
        f"- 2024년 연결 매출액: {prev_ko}\n"
        f"- 전년 대비: {yoy:+.1f}%\n"
    )

    cli = ClovaClient()
    print("[5] HCX-005 호출     temperature=0.1 ...")
    answer = cli.chat(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        max_tokens=400, temperature=0.1,
    )
    cli.close()

    # 6 ---- 인용은 코드가 붙인다 -----------------------------------------
    citation = f"(근거: {doc[3]}, 접수번호 {doc[1]}, {title})"

    print("\n" + "=" * 74)
    print("최종 답변")
    print("=" * 74)
    print(answer.strip())
    print(citation)

    print("\n" + "=" * 74)
    print("검증 — 골드셋 Q1 기대값")
    print("=" * 74)
    exp_amount, exp_yoy, exp_rcept = 333605938000000, 10.9, "20260310002820"
    checks = [
        ("amount_won", cur == exp_amount, f"{cur:,} vs {exp_amount:,}"),
        ("yoy_pct", abs(yoy - exp_yoy) < 0.1, f"{yoy:.2f} vs {exp_yoy}"),
        ("cite_rcept_no", doc[1] == exp_rcept, f"{doc[1]} vs {exp_rcept}"),
        ("한글 금액 표기", "333조" in answer, f"{cur_ko!r} 사용 여부"),
        ("백만원 원문 미사용", "333,605,938" not in answer, "표 숫자를 그대로 옮기지 않았는가"),
    ]
    fail = 0
    for name, ok, detail in checks:
        fail += not ok
        print(f"  {'OK  ' if ok else 'FAIL'} {name:<18} {detail}")

    print(f"\n토큰 사용 {cli.usage.prompt} + {cli.usage.completion} = {cli.usage.total}"
          f"  (약 {cli.usage.cost_won():.2f}원)")
    print("\n" + ("Q1 통과" if fail == 0 else f"Q1 실패 {fail}건"))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
