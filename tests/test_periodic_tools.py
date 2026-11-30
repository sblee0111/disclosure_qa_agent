"""정기공시 툴 3종의 조회 경로 (이슈 #32 2단계).

**코퍼스가 필요한 것과 아닌 것을 나눈다.** `tests/test_tools.py` 와 같은 이유다 —
코퍼스를 아직 안 푼 사람도 조회 로직·페이지네이션은 검증되게 한다.

    mem 픽스처   메모리 SQLite 에 `schema.sql` 그대로. 코퍼스 없이 돈다
    con 픽스처   실제 `data/agent.db`. 없으면 skip

경계 케이스(상한 초과 청크·sub 범위 밖·본문 없는 문서)는 **메모리 쪽에 둔다.**
실 코퍼스에서 그 행을 찾아 고정하면 데이터가 바뀔 때 같이 깨진다.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "preprocessing"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from app.tools import call  # noqa: E402
from app.tools.read_section import PAGE_LIMIT  # noqa: E402
from lib.paths import DB_PATH  # noqa: E402

pytestmark = pytest.mark.filterwarnings("ignore")

Q1_TABLE = ("## 1. 요약재무정보\n\n(단위: 백만원)\n\n"
            "| 구분 | 제57기 | 제56기 |\n| --- | --- | --- |\n"
            "| 매출액 | 333,605,938 | 300,870,903 |\n")

# 상한을 넘는 표 하나. 잔존 364건(최대 115,812자)과 같은 형태다.
BIG_TABLE = "| 항목 | 값 |\n| --- | --- |\n" + "".join(
    f"| 계정 {i} | {i * 1000:,} |\n" for i in range(3000))


def _doc(con, rcept_no, corp_code, corp_name, subtype, year, month, report_nm,
         body="xml", latest=1, group="periodic"):
    doc_id = f"{group}_{rcept_no}"
    con.execute(
        "INSERT INTO documents(doc_id, rcept_no, rcept_dt, corp_code, corp_name, doc_group, "
        "doc_subtype, report_nm, base_year, base_month, file_path, body_source, is_latest) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (doc_id, rcept_no, rcept_no[:8], corp_code, corp_name, group, subtype, report_nm,
         year, month, f"raw/{doc_id}", body, latest))
    return doc_id


def _chunk(con, doc_id, assoc, sub, title, text):
    con.execute(
        "INSERT INTO chunks(chunk_id, doc_id, corp_code, base_year, base_month, assoc, "
        "sub_index, title, path, n_chars, n_tables, text) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (f"{doc_id}#{assoc}#{sub}", doc_id, "00126380", 2025, 12, assoc, sub, title, title,
         len(text), 1, text))


DOC = "periodic_20260310002820"


@pytest.fixture(scope="module")
def mem():
    """`schema.sql` 그대로인 메모리 DB. **코퍼스가 없어도 조회가 검증된다.**"""
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript((ROOT / "preprocessing" / "schema.sql").read_text(encoding="utf-8"))
    for code, name in (("00126380", "삼성전자"), ("00688996", "KB금융")):
        con.execute("INSERT INTO companies(corp_code, corp_name) VALUES (?,?)", (code, name))
        con.execute("INSERT INTO company_aliases(alias, alias_key, corp_code) VALUES (?,?,?)",
                    (name, name.lower(), code))

    _doc(con, "20260310002820", "00126380", "삼성전자", "annual", 2025, 12, "사업보고서 (2025.12)")
    # **삽입 순서가 목차 순서다.** assoc 사전순과 일부러 어긋나게 넣는다.
    _chunk(con, DOC, "_root", 0, "", "표지")
    _chunk(con, DOC, "L-0-2-1-L1", 0, "1. 사업의 개요", "당사는 …")
    _chunk(con, DOC, "D-0-3-1-0", 0, "1. 요약재무정보", Q1_TABLE)
    for i in range(4):
        _chunk(con, DOC, "D-0-3-3-0", i, "3. 연결재무제표 주석" if i == 0 else f"주석 {i}",
               f"주석 {i} " + "가" * 5000)
    _chunk(con, DOC, "D-0-3-5-0", 0, "5. 재무제표 주석", BIG_TABLE)

    old = _doc(con, "20260309000001", "00126380", "삼성전자", "annual", 2025, 12,
               "[정정전] 사업보고서", latest=0)
    _chunk(con, old, "D-0-3-1-0", 0, "1. 요약재무정보", "정정 전")
    _doc(con, "20250814002534", "00126380", "삼성전자", "half", 2025, 6, "반기보고서 (2025.06)")
    # 본문이 없는 문서 (PDF 대체수집) — 문서는 있는데 chunks 가 없다
    _doc(con, "20260619000667", "00688996", "KB금융", "annual", 2025, 12,
         "사업보고서 (2025.12)", body="pdf")
    # 정기공시가 아닌 문서
    _doc(con, "20250728000123", "00126380", "삼성전자", "단일판매공급계약", None, None,
         "단일판매·공급계약체결", group="exchange")
    con.commit()
    yield con
    con.close()


@pytest.fixture(scope="module")
def corpus():
    """실제 `data/agent.db`. 없으면 skip — `tests/test_tools.py` 의 `con` 과 같은 규약."""
    if not Path(DB_PATH).is_file():
        pytest.skip("data/agent.db 가 없습니다. python preprocessing/10_build_db.py 먼저 실행")
    c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    if not c.execute("SELECT count(*) FROM chunks").fetchone()[0]:
        c.close()
        pytest.skip("chunks 가 비어 있습니다. 05_parse_periodic 을 먼저 실행")
    yield c
    c.close()


# ------------------------------------------------------------------ list_filings
def test_filings_filters_and_excludes_superseded(mem):
    r = call("list_filings", company="삼성전자", doc_subtype="annual", base_year="2025", con=mem)
    assert r["ok"] and r["total"] == 1, r
    assert r["filings"][0]["doc_id"] == DOC
    both = call("list_filings", company="삼성전자", doc_subtype="annual",
                include_superseded=True, con=mem)
    assert both["total"] == 2, "정정 전 접수본이 기본으로 빠져야 한다"
    assert any(f["is_latest"] is False for f in both["filings"])


def test_filings_title_comes_from_report_nm(mem):
    """`documents` 에 title 컬럼이 없다. 없는 컬럼을 읽으면 조용히 빠진다."""
    r = call("list_filings", company="삼성전자", doc_subtype="annual", con=mem)
    assert r["filings"][0]["title"] == "사업보고서 (2025.12)"


def test_filings_body_available_separates_missing_body(mem):
    """문서가 '있다' 와 본문을 '읽을 수 있다' 는 다르다 (PDF 대체수집 2건 + HTML 1건)."""
    r = call("list_filings", company="KB금융", con=mem)
    assert r["ok"] and r["total"] == 1
    assert r["filings"][0]["body_available"] is False
    assert call("list_filings", company="삼성전자", doc_subtype="annual",
                con=mem)["filings"][0]["body_available"] is True


def test_filings_only_periodic(mem):
    r = call("list_filings", con=mem)
    assert all(f["doc_id"].startswith("periodic_") for f in r["filings"]), r["filings"]


def test_filings_zero_hits_stay_ok_and_explain(mem):
    """**0건에 ok:false 를 주면 모델이 툴 장애로 읽는다** (#40).

    범위 밖 기수는 '없다' 가 아니라 '수집 범위 밖' 이다.
    """
    r = call("list_filings", company="삼성전자", base_year="2019", con=mem)
    assert r["ok"] is True and r["total"] == 0
    assert "수집 범위 밖" in r["note"]
    assert r["available_years"] == [2025]
    assert r["available_subtypes"] == ["annual", "half"]


def test_filings_unresolvable_company_returns_company_lookup(mem):
    r = call("list_filings", company="없는회사이름", con=mem)
    assert r["ok"] is False and r["company_lookup"]["ok"] is False


# ----------------------------------------------------------------- list_sections
def test_sections_follow_document_order_not_assoc_sort(mem):
    """목차 순서가 나와야 모델이 읽는다. assoc 사전순은 목차 순서가 아니다."""
    got = [s["assoc"] for s in call("list_sections", doc_id=DOC, con=mem)["sections"]]
    assert got == ["_root", "L-0-2-1-L1", "D-0-3-1-0", "D-0-3-3-0", "D-0-3-5-0"]
    assert got != sorted(got), "사전순으로 뒤집히면 이 테스트가 잡는다"


def test_sections_aggregate_per_assoc(mem):
    s = {x["assoc"]: x for x in call("list_sections", doc_id=DOC, con=mem)["sections"]}
    assert s["D-0-3-3-0"]["n_chunks"] == 4
    assert s["D-0-3-3-0"]["n_chars"] > 20_000
    assert s["D-0-3-3-0"]["title"] == "3. 연결재무제표 주석", "sub_index=0 의 제목이어야 한다"
    assert s["_root"]["title"], "이름 없는 행을 내보내면 모델이 고를 근거가 없다"


def test_sections_missing_body_is_not_missing_document(mem):
    """`documents` 에는 있는데 `chunks` 가 없는 3건. '없는 문서' 로 답하면 안 된다."""
    r = call("list_sections", doc_id="periodic_20260619000667", con=mem)
    assert r["ok"] is False
    assert "PDF" in r["reason"] and "존재하지 않는다는 뜻이 아닙니다" in r["reason"]
    assert r["limitations"], "루프가 limitations 만 모아 한계 고지를 만든다"

    unknown = call("list_sections", doc_id="periodic_99999999999999", con=mem)
    assert unknown["ok"] is False and "코퍼스에 없는 문서" in unknown["reason"]


def test_sections_failures_still_carry_total(mem):
    """**실패에도 `total` 을 준다.** 성공만 주면 이 툴의 응답 스키마가 갈린다.

    `agent._force_next` 가 `last_ok` 와 `last_total` 을 둘 다 보는데, `total` 이
    아예 없으면 두 신호가 실전에서 겹쳐 `last_ok` 쪽을 관찰할 수 없다
    (`test_api_contract.py::test_failed_list_sections_does_not_force` 의 단서).
    **다만 `0` 도 `None` 도 거짓이라 강제 여부 자체는 안 바뀐다** — 여기서 굳히는
    것은 "실패에도 total 이 실린다" 는 계약뿐이다.

    `no_doc`·`no_body` 는 `read_section` 도 쓰는 공용 함수라 거기에 넣으면 안 된다.
    그래서 반대쪽(`total` 이 새지 않았는지)도 같이 본다.
    """
    for doc_id, mark in (("periodic_123", "형식입니다"),                 # connect 위 인자 검증
                         ("periodic_99999999999999", "코퍼스에 없는"),   # 코퍼스에 없다
                         ("exchange_20250728000123", "거래소공시"),      # 정기공시가 아니다
                         ("periodic_20260619000667", "PDF")):           # 본문이 없다
        r = call("list_sections", doc_id=doc_id, con=mem)
        assert mark in r["reason"], f"{doc_id} 가 다른 경로로 샜다 — {r['reason']}"
        assert r["ok"] is False and r["total"] == 0, f"{doc_id}: {sorted(r)}"

    assert "total" not in call("read_section", doc_id="periodic_99999999999999",
                               assoc="D-0-3-1-0", con=mem),         "read_section 에는 total 이 없다 — 공용 함수에 넣으면 여기로 샌다"


# ------------------------------------------------------------------ read_section
def test_read_section_single_page(mem):
    r = call("read_section", doc_id=DOC, assoc="D-0-3-1-0", con=mem)
    assert r["ok"] and "333,605,938" in r["text"]
    assert (r["sub_from"], r["sub_to"], r["has_more"], r["next_sub"]) == (0, 0, False, None)
    assert r["total_chars"] == len(Q1_TABLE)
    assert "limitations" not in r


def test_read_section_paginates_and_rejoins(mem):
    """이어붙인 결과가 원문이어야 한다 — 구분자가 `emit()` 의 `\\n\\n` 과 같아야 한다."""
    p1 = call("read_section", doc_id=DOC, assoc="D-0-3-3-0", con=mem)
    assert p1["has_more"] and p1["next_sub"] == p1["sub_to"] + 1
    assert len(p1["text"]) <= PAGE_LIMIT
    assert p1["limitations"], "일부만 줬다는 사실을 고지해야 한다"

    p2 = call("read_section", doc_id=DOC, assoc="D-0-3-3-0", sub=p1["next_sub"], con=mem)
    assert p2["sub_from"] == p1["sub_to"] + 1
    assert p2["has_more"] is False and p2["next_sub"] is None
    full = "\n\n".join(t for (t,) in mem.execute(
        "SELECT text FROM chunks WHERE doc_id = ? AND assoc = ? ORDER BY sub_index",
        (DOC, "D-0-3-3-0")))
    assert p1["text"] + "\n\n" + p2["text"] == full, "쪽을 이으면 섹션 원문이 된다"
    # `total_chars` 는 청크 `n_chars` 의 합이라 이어붙일 때 넣는 빈 줄(청크당 2자)은 안 센다
    assert p1["total_chars"] == len(full) - 2 * 3


def test_read_section_truncates_oversized_chunk_at_line_boundary(mem):
    """청크 하나가 상한을 넘는 잔존 364건. 표 중간에서 끊으면 표가 깨져 읽힌다."""
    r = call("read_section", doc_id=DOC, assoc="D-0-3-5-0", con=mem)
    body, _, tail = r["text"].partition("…(이하")
    assert tail, "자른 사실을 본문에 표기해야 한다"
    assert len(body) <= PAGE_LIMIT
    assert body.rstrip().endswith("|"), "줄 경계에서 잘라야 표 행이 안 깨진다"
    assert r["limitations"] and "잘린" in r["limitations"][0]
    assert r["has_more"] is False, "이 섹션은 청크가 하나뿐이다"


def _notice(r):
    """커버리지 고지(`섹션 전체는 …자입니다`)를 **자리가 아니라 내용으로** 찾는다.

    `limitations[0]` 으로 잡으면 안 된다. 페이지의 첫 청크가 상한을 넘으면 절단
    고지가 `limits` 에 **먼저** 들어가 커버리지 고지가 `[1]` 로 밀린다 — 실코퍼스
    `periodic_20250814002920 D-0-3-3-0 sub=32` 가 그 배치다. `mem` 픽스처는 상한
    초과 청크가 `D-0-3-5-0` 의 sub 0 하나뿐이라 그 조합이 안 나서, `[0]` 단언이
    **우연히** 통과하고 있었다.

    문구로 찾는 쪽을 골랐다. 순서를 안 보는 다른 방법은 `limitations` 를 이어붙여
    한 문자열로 보는 것인데, 그러면 **어느 고지에 든 말인지가 사라진다** — 이
    테스트가 정확히 가리려는 것이 "절단 고지 말고 커버리지 고지가 무엇을 말하는가"다.

    **1건인 것까지 단언한다.** 못 찾으면 `IndexError` 가 아니라 이유가 뜨고,
    문구가 둘로 갈라지면(같은 말을 두 번 싣는 회귀) 조용히 첫 번째를 집지 않는다.
    """
    got = [w for w in r.get("limitations") or [] if "섹션 전체는" in w]
    assert len(got) == 1, f"커버리지 고지가 1건이 아니다: {r.get('limitations')}"
    return got[0]


def test_read_section_lists_subs_when_more_pages(mem):
    """**모델이 어느 sub 를 부를지 알아야 한다.**

    `read_section` 은 `sub` 를 주면 그 자리를 한 번에 읽는데(`sub_index >= sub`),
    어디에 무엇이 있는지 알려주는 곳이 없었다 — `list_sections` 는 `n_chunks` 만
    주고 `MAX_STEPS` 가 8이라 순차 이어읽기는 4페이지쯤에서 예산이 끊긴다.
    전수 실측으로 **본문의 48.7%가 4페이지째 이후**에 있었다.
    """
    r = call("read_section", doc_id=DOC, assoc="D-0-3-3-0", con=mem)
    assert r["has_more"] is True
    assert [x["sub"] for x in r["subs"]] == [0, 1, 2, 3], "안 읽은 sub 까지 전부 준다"
    assert all(x["n_chars"] for x in r["subs"])
    assert "subs 목록에서" in _notice(r), "이어읽기 말고 점프도 있다고 알려야 한다"


def test_read_section_sub_titles_drop_the_repeated_prefix(mem):
    """`path` 앞부분은 모든 행에 같은 값이라 `title` 에 이미 있다 — 76행이면 76번 반복이다.

    떼고 나서 빈 행은 **섹션 제목을 도로 채우지 않는다.** 원문에 소제목이 없는
    것이고(`subs` 가 붙는 다페이지 assoc 의 청크 50,233개 중 38.9%), 채우면 모든
    행이 같아져 고를 근거가 안 되는데 정보처럼 보인다.
    """
    subs = {x["sub"]: x for x in
            call("read_section", doc_id=DOC, assoc="D-0-3-3-0", con=mem)["subs"]}
    assert "title" not in subs[0], "path 가 섹션 제목 그대로면 라벨을 안 붙인다"
    assert subs[1]["title"] == "주석 1"


@pytest.mark.parametrize("assoc", ["D-0-3-1-0", "L-0-2-1-L1"])
def test_read_section_omits_subs_on_single_page(mem, assoc):
    """1페이지로 끝나는 assoc 이 84.9%다. 그때 목차는 같은 말의 반복이다."""
    r = call("read_section", doc_id=DOC, assoc=assoc, con=mem)
    assert r["has_more"] is False and "subs" not in r


def test_read_section_lists_subs_on_last_page(mem):
    """**마지막 페이지에도 붙는다.** `has_more` 만 보면 여기가 빠지는데, 여기가
    `search_chunks` 힌트로 **바로 들어온** 호출이 앉는 자리다.

    뒤로는 `next_sub` 가 안내하지만 **앞으로 가는 길은 이 목록뿐이다.** 같은 소절이
    여러 청크로 쪼개진 (doc,assoc) 이 75.8%라, `sub=16` 에서 시작했는데 그 소절이
    `sub=15` 부터면 앞쪽을 영영 못 읽는다.
    """
    p1 = call("read_section", doc_id=DOC, assoc="D-0-3-3-0", con=mem)
    p2 = call("read_section", doc_id=DOC, assoc="D-0-3-3-0", sub=p1["next_sub"], con=mem)
    assert p2["has_more"] is False and p2["sub_from"] > 0
    assert [x["sub"] for x in p2["subs"]] == [0, 1, 2, 3]

    # **문구가 갈려야 한다.** next_sub 가 None 이라 "이어 읽으세요" 는 거짓 안내다.
    assert f"앞쪽 sub 0~{p2['sub_from'] - 1} 은 아직 읽지 않았습니다" in _notice(p2)
    # 이 금지는 **limitations 전체**에 걸린다 — 어느 고지에 섞여도 모델은 그대로 부른다
    assert not any("next_sub" in w for w in p2["limitations"]), \
        "None 인 값을 안내하면 모델이 그대로 부른다"
    assert "next_sub=" in _notice(p1), "첫 페이지 문구는 그대로여야 한다"


def test_read_section_subs_only_when_something_is_outside_the_page(mem):
    """네 갈래 중 **1페이지 assoc 만** 빠진다 (84.9%)."""
    one = call("read_section", doc_id=DOC, assoc="D-0-3-1-0", con=mem)
    assert (one["sub_from"], one["has_more"]) == (0, False)
    assert "subs" not in one and "limitations" not in one

    # 중간 페이지 — 앞뒤로 다 남아 있다 (mem 의 D-0-3-3-0 은 sub 1~2 가 한 페이지)
    mid = call("read_section", doc_id=DOC, assoc="D-0-3-3-0", sub=1, con=mem)
    assert (mid["sub_from"], mid["has_more"]) == (1, True)
    assert [x["sub"] for x in mid["subs"]] == [0, 1, 2, 3]
    assert "next_sub=" in _notice(mid), "뒤가 남았으면 이어읽기를 안내한다"


def test_read_section_sub_out_of_range(mem):
    """빈 본문을 ok:true 로 주면 모델이 '내용이 없다' 로 읽는다."""
    r = call("read_section", doc_id=DOC, assoc="D-0-3-1-0", sub=5, con=mem)
    assert r["ok"] is False and r["max_sub"] == 0
    assert "범위 밖" in r["reason"]


def test_read_section_unknown_assoc_points_at_list_sections(mem):
    r = call("read_section", doc_id=DOC, assoc="Z-9-9-9-9", con=mem)
    assert r["ok"] is False and "list_sections" in r["reason"]


def test_read_section_unknown_assoc_gives_the_valid_ones(mem):
    """**거절이 다음 행동을 줘야 한다.** 안내 문구만으로는 모델이 멈춘다.

    골드셋 Q3(두 기업 비교) 실측이 그 형태였다 — 목차를 안 보고 assoc 을 지어내
    거절당한 뒤 `[3] 도구 호출 없음 stop` 으로 "찾을 수 없습니다" 를 냈다.
    문구는 그때도 "list_sections 로 확인하세요" 였다.

    그래서 **고를 대상을 응답에 얹는다** (#40 `available_subtypes` 와 같은 축).
    돌려준 값이 실제로 다시 부를 수 있는 주소여야 의미가 있으므로 왕복까지 본다.
    """
    r = call("read_section", doc_id=DOC, assoc="Z-9-9-9-9", con=mem)
    got = [x["assoc"] for x in r["available_assocs"]]
    assert got == ["_root", "L-0-2-1-L1", "D-0-3-1-0", "D-0-3-3-0", "D-0-3-5-0"],         "목차 순서로 줘야 한다 — assoc 사전순은 목차 순서가 아니다"
    assert all(x.get("title") for x in r["available_assocs"]),         "이름 없는 행을 주면 모델이 고를 근거가 없어 지어내기가 자리만 옮긴다"

    again = call("read_section", doc_id=DOC, assoc=got[2], con=mem)
    assert again["ok"], "거절이 준 assoc 으로 다시 못 부르면 회복 경로가 아니다"


def test_read_section_missing_body_is_not_missing_document(mem):
    r = call("read_section", doc_id="periodic_20260619000667", assoc="D-0-3-1-0", con=mem)
    assert r["ok"] is False and "PDF" in r["reason"]


# --------------------------------------------------------------- 코퍼스가 필요한 것
def test_read_section_notice_survives_a_truncated_page(corpus):
    """**커버리지 고지의 자리는 고정이 아니다** — `_notice` 가 그걸 견디는지 여기서 태운다.

    페이지의 첫 청크가 상한을 넘으면 절단 고지가 `limitations[0]` 을 먼저 차지하고
    커버리지 고지가 뒤로 밀린다. **`mem` 픽스처로는 이 배치가 안 나온다** — 상한
    초과 청크가 1페이지짜리 `D-0-3-5-0` 의 sub 0 하나뿐이라 두 고지가 겹치지
    않는다. 위 `mem` 테스트들이 `[0]` 단언으로도 초록이던 이유가 그것이라,
    **실코퍼스에서 겹치는 페이지를 한 건 태우는 것이 이 수정의 검증이다.**

    행을 박지 않고 찾는다. 이 파일 도입부가 말한 대로 실코퍼스 행을 고정하면
    데이터가 바뀔 때 같이 깨진다 — 조건으로 찾으면 다른 행으로 옮겨갈 뿐이다.
    """
    row = corpus.execute(
        "SELECT doc_id, assoc, sub_index FROM chunks WHERE n_chars > ? AND sub_index > 0 "
        "ORDER BY doc_id, assoc, sub_index LIMIT 1", (PAGE_LIMIT,)).fetchone()
    assert row, "상한 초과 청크가 sub 0 에만 있다 — 이 테스트의 전제가 사라졌다"

    r = call("read_section", doc_id=row["doc_id"], assoc=row["assoc"],
             sub=row["sub_index"], con=corpus)
    assert r["ok"] and r["sub_from"] > 0, r
    assert "잘랐습니다" in r["limitations"][0], "절단 고지가 [0] 을 차지하는 상황이어야 한다"
    assert "subs 목록에서" in _notice(r), "[0] 이 절단 고지여도 커버리지 고지를 찾아야 한다"
    assert "subs" in r, "sub_from > 0 이면 하위 목차가 붙는다"


# `path` 가 `'섹션 제목 > 29. 소제목'` 꼴이고 `'> '` 뒤가 숫자로 시작하는 다페이지 assoc.
# **행을 박지 않고 조건으로 찾는다** — 데이터가 바뀌면 다른 행으로 옮겨갈 뿐이다.
# 청크 2개 이상 + 총량이 상한의 3배면 페이지가 반드시 둘 이상이라 `subs` 가 붙는다.
_NUMBERED = ("SELECT doc_id, assoc FROM chunks WHERE instr(path, '> ') > 0 "
             "AND substr(path, instr(path, '> ') + 2, 1) BETWEEN '0' AND '9' "
             "GROUP BY doc_id, assoc HAVING count(*) >= 2 AND sum(n_chars) > ? "
             "ORDER BY doc_id, assoc LIMIT 1")


def test_read_section_splits_the_heading_number_from_the_title(corpus):
    """**제목 앞 번호를 `heading_no` 로 뗀다** — 모델이 그 번호를 `sub` 로 착각했다.

    `#63` 검증에서 `subs` 의 `'29. 공정가치 측정 (연결)'`(sub=14)을 보고 `sub=29` 를
    불렀다(10회 중 1회). 한 문자열에 성격이 다른 두 숫자가 있으면 그렇게 된다.

    **`mem` 픽스처로는 이 분리가 한 번도 안 돈다.** 거기는 `path = title` 이고 제목이
    `'주석 1'` 이라 선행 번호가 없다 — 실코퍼스에서 태우는 것이 이 변경의 검증이다.
    """
    row = corpus.execute(_NUMBERED, (PAGE_LIMIT * 3,)).fetchone()
    assert row, "번호 붙은 소제목이 있는 다페이지 assoc 이 없다 — 전제가 사라졌다"

    r = call("read_section", doc_id=row["doc_id"], assoc=row["assoc"], con=corpus)
    assert "subs" in r, "다페이지면 하위 목차가 붙는다"
    numbered = [x for x in r["subs"] if "heading_no" in x]
    assert numbered, f"번호를 뗀 행이 하나도 없다: {r['subs'][:3]}"

    for x in numbered:
        assert x["heading_no"].isdigit(), x
        # 번호는 title 에서 빠져야 한다. 남아 있으면 분리한 의미가 없다
        assert not x["title"][:1].isdigit(), x
        assert x["title"].strip() == x["title"] and x["title"], x
    for x in r["subs"]:
        # **번호가 없으면 키를 아예 뺀다.** 빈 문자열을 넣지 않는다
        if "heading_no" not in x:
            assert not x.get("title", "")[:1].isdigit(), x


def test_read_section_keeps_merged_heading_numbers_as_written(corpus):
    """**번호는 크기를 안 가리고 뗀다.** `'910.'`(9·10 병합) 같은 파싱 산물이 36건 있다.

    문턱을 두면 "언제 떼는지" 가 모델에게 예측 불가가 된다. `heading_no` 는 주소가
    아니라 **원문에 적힌 그대로의 라벨**이라 세 자리를 그대로 실어도 거짓이 아니다.
    """
    row = corpus.execute(
        "SELECT doc_id, assoc FROM chunks WHERE instr(path, '> ') > 0 "
        "AND substr(path, instr(path, '> ') + 2, 4) GLOB '[0-9][0-9][0-9]*' "
        "GROUP BY doc_id, assoc HAVING count(*) >= 2 AND sum(n_chars) > ? "
        "ORDER BY doc_id, assoc LIMIT 1", (PAGE_LIMIT * 3,)).fetchone()
    if row is None:
        pytest.skip("세 자리 이상 병합 번호가 코퍼스에 없다")

    r = call("read_section", doc_id=row["doc_id"], assoc=row["assoc"], con=corpus)
    big = [x for x in r["subs"] if len(x.get("heading_no", "")) >= 3]
    assert big, f"세 자리 번호가 안 떼졌다: {r['subs'][:3]}"
    for x in big:
        assert x["heading_no"].isdigit() and not x["title"][:1].isdigit(), x


def test_read_section_out_of_range_carries_the_same_subs(corpus):
    """**범위 밖 거절이 고를 대상을 줘야 한다** — 없는 assoc 거절의 `available_assocs` 와 같은 축.

    이 자리로 오는 실패의 46.5%가 `heading_no` 를 `sub` 로 넣은 것이다(전수 실측).
    범위만 알려주면 모델은 방금 본 목록을 기억해 다시 골라야 하고, 같은 인자로
    재호출하면 `agent.py` 의 중복 차단에 걸려 이 안내조차 못 받는다.

    **정상 응답과 같은 값이어야 한다.** 조립이 두 곳이면 한쪽만 고쳐져 같은 섹션이
    호출마다 다르게 보인다.
    """
    row = corpus.execute(_NUMBERED, (PAGE_LIMIT * 3,)).fetchone()
    assert row, "전제가 사라졌다"
    max_sub = corpus.execute(
        "SELECT max(sub_index) FROM chunks WHERE doc_id = ? AND assoc = ?",
        (row["doc_id"], row["assoc"])).fetchone()[0]

    ok = call("read_section", doc_id=row["doc_id"], assoc=row["assoc"], con=corpus)
    bad = call("read_section", doc_id=row["doc_id"], assoc=row["assoc"],
               sub=max_sub + 1, con=corpus)

    assert bad["ok"] is False and bad["max_sub"] == max_sub
    assert bad["subs"] == ok["subs"], "거절이 정상 응답과 다른 목록을 주면 안 된다"
    assert "heading_no" in bad["reason"], "번호가 sub 가 아니라는 말이 사유에 있어야 한다"
    # **`limitations` 가 아니라 `reason` 이다** (#65). limitations 는 사용자 답변에
    # 실리는 정보의 한계이고, 이건 모델에게 고쳐 부르라는 지시다
    assert "limitations" not in bad, bad


def test_goldset_q1_path(corpus):
    """골드셋 Q1 — 목차 경로 전체. 본문에 '삼성전자' 가 없어 검색으로는 못 찾는다."""
    f = call("list_filings", company="삼성전자", doc_subtype="annual", base_year="2025", con=corpus)
    assert f["ok"] and f["total"] >= 1, f
    doc_id = f["filings"][0]["doc_id"]
    assert f["filings"][0]["body_available"] is True

    s = call("list_sections", doc_id=doc_id, con=corpus)
    assert s["ok"] and any(x["assoc"] == "D-0-3-1-0" for x in s["sections"]), s

    r = call("read_section", doc_id=doc_id, assoc="D-0-3-1-0", con=corpus)
    assert r["ok"] and "333,605,938" in r["text"], r["text"][:500]


def test_goldset_q1_deep_note_is_reachable_from_the_toc(corpus):
    """골드셋 Q1 의 D-0-3-3-0 은 17페이지다. **15번째 페이지를 목차 경로로 짚을 수 있어야 한다.**

    이 assoc 은 청크가 개당 7~10천자라 `PAGE_LIMIT` 12,000자에 하나씩만 들어간다.
    `MAX_STEPS` 가 8이라 순차로는 못 닿고, 전에는 `search_chunks` 가 `hits[].sub` 를
    짚어줄 때만 닿았다 — 그게 본문 48.7%가 검색에 의존하던 이유다.
    """
    r = call("read_section", doc_id="periodic_20260310002820", assoc="D-0-3-3-0", con=corpus)
    assert r["ok"] and r["has_more"] and r["total_chars"] > 150_000
    at = {x["sub"]: x for x in r["subs"]}
    # **번호와 제목이 갈려 있다.** 이 행이 `sub=14` 인데 원문 번호가 29라, 한 문자열로
    # 두면 모델이 `sub=29` 를 부른다 — 그 착각이 이 분리의 이유다
    assert at[14].get("title") == "공정가치 측정 (연결)", at[14]
    assert at[14].get("heading_no") == "29", at[14]
    assert len(at) == 17, "청크 전체가 목차에 있어야 한다"

    jump = call("read_section", doc_id="periodic_20260310002820", assoc="D-0-3-3-0",
                sub=14, con=corpus)
    assert jump["ok"] and jump["sub_from"] == 14
    assert "공정가치" in jump["text"][:200], "목차가 가리킨 자리가 실제로 그 내용이어야 한다"


def test_kb_latest_annual_has_no_body(corpus):
    """Q-kb-latest-annual-2025 — 최신본이 PDF 라 본문이 없다. '없는 문서' 가 아니다."""
    f = call("list_filings", company="KB금융", doc_subtype="annual", base_year="2025", con=corpus)
    assert f["ok"] and f["total"] >= 1
    latest = f["filings"][0]
    if latest["body_available"]:
        pytest.skip("최신본에 본문이 있다 — 코퍼스가 바뀌었으면 이 케이스를 다시 잡아야 한다")
    r = call("list_sections", doc_id=latest["doc_id"], con=corpus)
    assert r["ok"] is False and r["limitations"]


def test_lone_month_upper_bound_means_that_month():
    """**한 달만 주면 그 달을 뜻한다** (외부 채점 2026-08-28).

        질문   "삼성전자가 2026년 8월에 공시한 계약이 있는가"
        호출   {"date_to": "2026-08"}      ★상한만★
        결과   코퍼스 시작부터 전부 걸려 2025-07 건이 나오고
               모델이 그걸 근거로 **"네, 있습니다"** 라고 단정했다

    **없다고 해야 할 자리라 지표 ④·⑦ 을 동시에 깎는다.** 네 벌 다 났다.

    앞서 둘을 재고 둘 다 기각했다 — 파라미터 description(`#83` 계열)은 네 벌 다
    그대로였고, `filters` 에 "(제한 없음)" 을 보여주는 것은 **더 나빠졌다**
    (모델이 `date_to` 를 계약 기간으로 오독했다).

    **연 단위는 안 건드린다** — `"2025년까지"` 로 읽는 질의가 실재한다.
    같은 회차에서 `"2025년에"` 는 모델이 `date_from`·`date_to` 를 둘 다 채웠다.
    """
    from app.tools import call

    gone = call("query_events", company="삼성전자", category="계약", date_to="2026-08")
    assert gone["total"] == 0, "없는 달인데 다른 달 건이 걸린다"
    assert gone["filters"]["date_from"] == "2026-08-01"

    there = call("query_events", company="삼성전자", category="계약", date_to="2025-07")
    assert there["total"] >= 1, "있는 달까지 없다고 하면 안 된다"

    # 연 단위는 상한 그대로 — "그 해까지" 로 읽는 질의를 깨면 안 된다
    year = call("query_events", company="삼성전자", category="계약", date_to="2025")
    assert "date_from" not in year["filters"], "연 단위 상한에 하한을 만들어 넣었다"
    assert year["total"] >= 1

    # 둘 다 준 경우는 당연히 그대로
    both = call("query_events", company="삼성전자", category="계약",
                date_from="2023", date_to="2026-08")
    assert both["filters"]["date_from"] == "2023-01-01", "모델이 준 하한을 덮어썼다"


# ─────────────────────────────── 표의 "-" — ★#139 를 되돌려도 남는 가드★ (2026-08-30)
#
# `#139` 가 `read_section` SPEC 에 `"-"` 안내를 넣었다가 **도달 CORE 를
# `69.2% -> 30.8%` 로 떨어뜨려 되돌렸다**(`analysis/evidence/tool_spec_chain_20260830.md`).
#
# **되돌리면서 테스트 셋이 같이 지워졌는데 둘은 남길 자리였다** (A 지적).
#
#   test_read_section_spec_explains_the_dash            ★SPEC 문면 요구 — 지운다★
#   test_read_section_hands_dash_cells_over_untouched   원문 == 응답 대조
#   test_dash_section_and_plain_section_have_the_same_shape   응답 모양 불변
#
# **뒤 둘은 SPEC 문면과 무관하다.** `"-"` 가 원문 그대로 나가는지, 응답 키가
# 안 갈리는지를 본다 — **`#139` 를 되돌려도 그 성질은 그대로여야 한다.**
#
# **그리고 그 둘이 막던 것이 보호 규칙에 있는 처방 둘이다.**
#
#   `"-"` 를 `0` 으로 치환      ★원문 변조★
#   응답에 안내문을 얹기        note1 계열. ★넷 다 기각됐다★
#
# 가드를 지우면 **나중에 누가 그 처방을 넣어도 안 걸린다.** 대기열에
# `read_section` 응답을 건드릴 후속(`contexts` 출처 검사)도 있다.
# ─────────────────────────────────────────────── 표의 "-" (2026-08-29)


@pytest.fixture(scope="module")
def dash_mem():
    """**"-" 가 든 표와 안 든 표를 한 벌씩** 가진 메모리 DB.

    실 코퍼스의 크래프톤 행을 고정하지 않는다 — 이 파일 머리말이 적어둔 이유
    그대로다. 코퍼스가 바뀌면 같이 깨진다.
    """
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript((ROOT / "preprocessing" / "schema.sql").read_text(encoding="utf-8"))
    # `documents.corp_code` 가 `companies` 를 참조한다 — 회사를 먼저 넣지 않으면
    # FOREIGN KEY 로 죽고 픽스처 에러가 테스트 이름 대신 뜬다.
    con.execute("INSERT INTO companies(corp_code, corp_name) VALUES (?,?)",
                ("00126380", "삼성전자"))
    doc = _doc(con, "20231114001524", "00126380", "삼성전자", "quarter", 2023, 9,
               "분기보고서 (2023.09)")
    # 배당 표. **빈 셀과 "-" 셀을 일부러 같은 표에 섞는다** — 응답에서 둘이
    # 갈려 나가는지가 이 픽스처의 요점이다.
    _chunk(con, doc, "D-0-3-6-0", 0, "6. 배당에 관한 사항",
           "## 6. 배당에 관한 사항\n\n"
           "**나. 주요배당지표**\n"
           "| 구 분 | 주식의 종류 | 당기 | 전기 |\n|---|---|---|---|\n"
           "| (연결)당기순이익(백만원) |  | 607,288 | 500,154 |\n"
           "| 현금배당금총액(백만원) |  | - | - |\n"
           "| 주당 현금배당금(원) | 보통주 | - | - |\n")
    # "-" 가 하나도 없는 표
    _chunk(con, doc, "D-0-3-1-0", 0, "1. 요약재무정보", Q1_TABLE)
    con.commit()
    yield con
    con.close()


def test_read_section_hands_dash_cells_over_untouched(dash_mem):
    """**응답이 안 바뀌었는가.** 문면만 고쳤으니 본문은 한 글자도 달라지면 안 된다.

    보호 규칙이 금지한 처방이 둘이고 이 테스트가 그 둘을 막는다.

        `-` 를 0 으로 치환      원문 변조
        응답에 안내문을 얹기     `note1`·목차 동봉 계열. 넷 다 기각됐다

    **DB 원문과 응답 `text` 를 통째로 대조한다.** 부분 문자열 검사로는 어딘가에
    한 줄 덧붙은 것을 못 잡는다.

    ★못 잡는 것 셋★
      - 모델이 그 `text` 를 어떻게 해석하는가 (CLOVA 몫)
      - **청크가 여러 개인 섹션의 이음매** — 여기는 1청크라 완전 일치가 서지만,
        여러 청크면 `\n\n` 이 들어가 원문과 바이트가 달라진다
      - `limitations` 가 붙는 경로(다페이지·절단)는 여기서 안 탄다
    """
    from app.tools import call

    r = call("read_section", doc_id="periodic_20231114001524", assoc="D-0-3-6-0", con=dash_mem)
    raw = dash_mem.execute(
        "SELECT text FROM chunks WHERE doc_id=? AND assoc=? AND sub_index=0",
        ("periodic_20231114001524", "D-0-3-6-0")).fetchone()["text"]

    assert r["ok"] is True
    assert r["text"] == raw, "응답 본문이 원문과 다르다 — 치환이나 덧붙임이 있다"
    assert "| - | - |" in r["text"], "'-' 셀이 그대로 나가지 않는다"
    # **빈 셀과 '-' 셀이 갈려 나간다.** 둘을 뭉개면 모델이 구분할 근거를 잃는다
    assert "|  |" in r["text"], "빈 셀이 '-' 로 바뀌었다"


def test_dash_section_and_plain_section_have_the_same_shape(dash_mem):
    """**`-` 가 든 섹션과 안 든 섹션의 응답 모양이 같은가.**

    `-` 를 특별 취급하는 코드가 들어가면 여기서 갈린다 — 키가 늘거나
    `limitations` 가 한쪽에만 붙는 식이다. **키는 외부에 박힌 계약이라
    개명·삭제가 안 된다**(추가는 된다).

    ★못 잡는 것★ — 키 이름이 같은데 **값의 뜻이 바뀌는** 경우. 예를 들어
    `text` 에 주석을 섞어 넣으면 키 집합은 그대로다. 그건 위 테스트가 원문
    대조로 막는다.
    """
    from app.tools import call

    dash = call("read_section", doc_id="periodic_20231114001524", assoc="D-0-3-6-0", con=dash_mem)
    plain = call("read_section", doc_id="periodic_20231114001524", assoc="D-0-3-1-0", con=dash_mem)

    assert set(dash) == set(plain), f"'-' 유무로 응답 키가 갈린다: {set(dash) ^ set(plain)}"
    assert "-" in dash["text"] and "| - |" not in plain["text"], "표본이 갈리지 않았다"
    for k in ("ok", "has_more", "sub_from", "sub_to"):
        assert dash[k] == plain[k], f"{k} 가 '-' 유무로 갈린다"
