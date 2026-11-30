"""`05_parse_periodic.py` 의 Phase 1 검증 기준을 코드로 옮긴 것.

브리프 4장 Phase 1 (대상: 삼성전자 사업보고서 2025, doc_id periodic_20260310002820)

    1. `D-0-3-1-0` 청크가 있고 그 안에 골드셋 Q1 의 근거 수치가 뽑혀 있다
    2. 청크 `n_chars` 합계가 `c02_periodic_toc.py` 가 잰 자기몫 총량과 오차 5% 이내
    3. 표에 단위 표기가 결합돼 있다 — 놓치면 수치가 100만 배 틀린다

코퍼스나 `periodic_toc.jsonl` 이 없으면 건너뛴다. CI 에 5.3GB 를 두지 않는다.
"""

import contextlib
import importlib.util
import io
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest
from lxml import etree

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "preprocessing"))

from lib.paths import INTERIM, corpus_root  # noqa: E402
from lib.table import TableBlock  # noqa: E402
from lib.text import contains_all  # noqa: E402

DOC = "periodic_20260310002820"
ASSOC = "D-0-3-1-0"          # 1. 요약재무정보. 문서 100% 보유, 경로로 찾으면 54%
Q1_AMOUNT = "333,605,938"    # 골드셋 Q1 삼성전자 2025 연결 매출액 (백만원)


def _parser():
    """모듈명이 숫자로 시작해서 일반 import 가 안 된다."""
    spec = importlib.util.spec_from_file_location(
        "parse_periodic", REPO / "preprocessing" / "05_parse_periodic.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PP = _parser()                       # 코퍼스 없이도 되는 단위 테스트가 쓴다
md, split_block = PP.md, PP.split_block
MAX_CHUNK_CHARS = PP.MAX_CHUNK_CHARS


@pytest.fixture(scope="module")
def chunks():
    try:
        corpus = corpus_root()
    except SystemExit as e:
        pytest.skip(f"코퍼스가 없다: {e}")
    rows = [json.loads(l) for l in (corpus / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    rec = next((r for r in rows if r["doc_id"] == DOC), None)
    if rec is None:
        pytest.skip(f"manifest 에 {DOC} 가 없다")
    out, err = PP.parse_doc(rec, corpus)
    assert err is None, f"파싱 실패: {err}"
    assert out, "청크가 하나도 안 나왔다"
    return out


@pytest.fixture(scope="module")
def summary_chunk(chunks):
    c = next((x for x in chunks if x["chunk_id"] == f"{DOC}#{ASSOC}#0"), None)
    assert c is not None, f"{ASSOC} 청크가 없다"
    return c


def test_anchor_chunk_exists(summary_chunk):
    """앵커로 요약재무정보를 집는다. 목차 경로로 찾으면 문서의 54%만 걸린다."""
    assert summary_chunk["assoc"] == ASSOC
    assert summary_chunk["sub_index"] == 0
    assert summary_chunk["title"] == "1. 요약재무정보"


def test_goldset_q1_number_present(summary_chunk):
    """골드셋 Q1 의 근거 숫자가 실제로 청크 안에 있어야 한다.

    공백 변형(`333, 605,938`)이 있어도 걸리도록 `contains_all` 로 본다 (함정 ⑨).
    """
    assert contains_all(summary_chunk["text"], Q1_AMOUNT)


def test_unit_is_attached_to_table(summary_chunk):
    """단위 표(1x1)가 본표에 결합돼야 한다.

    본표만 변환하면 `(단위: 백만원)` 이 사라져 195조원이 1억 9천만원으로 읽힌다.
    """
    text = summary_chunk["text"]
    assert "(단위: 백만원)" in text
    assert text.index("(단위: 백만원)") < text.index(Q1_AMOUNT), "단위가 표 위에 와야 한다"


def test_chunk_ids_unique(chunks):
    """`chunk_id` 는 chunks 의 PRIMARY KEY 다. 같은 assoc 이 두 번 나와도 안 겹쳐야 한다."""
    ids = [c["chunk_id"] for c in chunks]
    dup = {i for i in ids if ids.count(i) > 1}
    assert not dup, f"중복 chunk_id: {sorted(dup)[:5]}"


def test_schema_columns(chunks):
    """schema.sql 의 chunks 와 1:1 이어야 한다. 10_build_db 가 이 키로 적재한다."""
    cols = {"chunk_id", "doc_id", "corp_code", "base_year", "base_month",
            "assoc", "sub_index", "title", "path", "n_chars", "n_tables", "text"}
    for c in chunks:
        assert set(c) == cols, f"컬럼 불일치: {set(c) ^ cols}"


def test_short_chunks_are_kept(chunks):
    """100자 미만도 버리지 않는다. `read_section` 이 반환해야 한다.

    걸러내는 건 나중에 BM25 인덱스 단계에서 `n_chars` 로 한다.
    """
    assert any(c["n_chars"] < 100 for c in chunks), "짧은 섹션이 통째로 사라졌다"


def test_total_chars_match_c02(chunks):
    """함정 ② (중복 합산 폭주) 전용 상한 검사. **하한은 보지 않는다.**

    원래는 c02 와 5% 이내를 요구했다. 그 기준은 유지할 수 없다 —
    **세는 대상이 다르다.** c02 는 평문 글자수를 세고 청크는 마크다운 렌더
    글자수다. 전량 실측에서 산출물의 26.17%(122,326,112자)가 표 문법
    (파이프·구분선)이었고, 60행 절단을 걷어내 표 행을 전부 살리면 그 비중이
    더 커진다. 실측 +41.15% 는 데이터가 늘어난 결과이지 틀어진 게 아니다.

    그래서 이 테스트는 원래 목적인 폭주 탐지만 남긴다 — 중첩 섹션 텍스트를
    상위에 중복 합산하면 338M자가 1,345M자(4배)로 부푼다. 2배를 상한으로 둔다.
    **유실 탐지는 `test_body_chars_cover_source` 가 맡는다.**
    """
    toc = INTERIM / "periodic_toc.jsonl"
    if not toc.is_file():
        pytest.skip(f"{toc} 가 없다. python analysis/c02_periodic_toc.py 로 만든다")
    base = sum(json.loads(l)["n_chars"]
               for l in toc.read_text(encoding="utf-8").splitlines()
               if l.strip() and json.loads(l)["doc_id"] == DOC)
    got = sum(c["n_chars"] for c in chunks)
    assert got / base <= 2.0, f"중복 합산 의심: c02 {base:,}자 vs 청크 {got:,}자 ({got/base:.2f}배)"


# --------------------------------------------------------------- 유실 탐지 지표
# 세는 법은 05 가 전량 검산에 쓰는 것과 같아야 한다. 여기서 다시 구현하지 않는다.
body_chars, table_rows = PP.body_chars, PP.table_rows


def test_no_truncation_marker(chunks):
    """표를 60행에서 잘라내면 안 된다.

    `lib.table.TableBlock.to_markdown` 의 기본 상한(60행)에 걸리면
    `| ... (N행 생략) |` 이 남는다. 전량 609,916행이 그렇게 사라졌었다.
    05 는 `split_block()` 으로 먼저 나눠 넘기고 `max_rows` 로 절단을 끈다.
    """
    omit = sum(table_rows(c["text"])[1] for c in chunks)
    assert omit == 0, f"절단된 표가 {omit}개 남았다"


def test_body_chars_cover_source(chunks):
    """**유실 탐지의 주 지표.** 본문 글자수가 원문 텍스트의 95% 이상이어야 한다.

    분모를 `itertext` (파서가 읽은 모든 텍스트 노드)로 잡는 이유는, 그것만이
    05 의 순회 판단과 **무관한** 기준이기 때문이다. 표 행 커버리지는 분모가
    05 가 고른 렌더 대상이라 통째로 흘려도 100% 가 나온다 (실측: TABLE 에
    갇힌 섹션을 못 살리던 시절의 메리츠금융지주가 본문 275자인데 행 커버리지
    100.00%).  같은 문서에서 이 지표는 **0.05%** 로 즉시 걸린다.

    **상한은 보지 않는다.** 과다는 두 몫으로 갈리는데 성격이 다르다 (실측):
      헤더 반복   원문 대비 0.2~0.4%. 05 가 표를 나누며 의도적으로 더한 것
      ROWSPAN     원문 대비 3.0~18.5%. `lib.table.to_grid` 가 격자를 펼치며
                  복제하는 것으로 lib 소관이고 05 가 못 고친다
    상한을 두면 lib 의 부작용 때문에 05 가 빨간불이 된다.
    """
    corpus = corpus_root()
    rows = [json.loads(l) for l in (corpus / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    rec = next(r for r in rows if r["doc_id"] == DOC)
    root = etree.parse(str(sorted((corpus / rec["file_path"]).glob("*.xml"))[0]),
                       PP.PARSER).getroot()
    source = PP.source_chars(root)
    got = sum(body_chars(c["text"]) for c in chunks)
    assert got / source >= 0.95, f"원문 {source:,}자 대비 본문 {got:,}자 ({got/source:.2%})"


# --------------------------------------------------------------- split_block 경계
def _block(rows, cols=3, **kw):
    grid = [[f"h{j}" for j in range(cols)]]
    grid += [[f"r{i}c{j}" for j in range(cols)] for i in range(rows)]
    return TableBlock(grid=grid, **kw)


def test_split_keeps_small_table_whole():
    """임계값 이하면 나누지 않는다. 표의 99% 가 여기 해당한다 (행수 99% 가 46)."""
    b = _block(40)
    assert split_block(b) == [b]


def test_split_header_only_table():
    """헤더만 있고 데이터 행이 0 인 표. 전량 1,315,769개 중 647,911개다."""
    b = TableBlock(grid=[["a", "b"]])
    assert split_block(b) == [b]


def test_split_at_exact_threshold():
    """본문이 정확히 임계값이면 나누지 않는다 (경계는 `<=`)."""
    row = ["x" * 10, "y" * 10]
    per = PP._row_chars(row)                       # 행 하나의 렌더 길이
    n = PP.MAX_TABLE_CHARS // per
    b = TableBlock(grid=[["h1", "h2"]] + [list(row) for _ in range(n)])
    assert sum(PP._row_chars(r) for r in b.grid[1:]) <= PP.MAX_TABLE_CHARS
    assert split_block(b) == [b], "임계값 이하인데 나눴다"

    b2 = TableBlock(grid=b.grid + [list(row)])     # 한 행만 넘긴다
    assert len(split_block(b2)) > 1, "임계값을 넘었는데 안 나눴다"


def test_split_loses_no_row():
    """1,000행 초과 초대형 표(전량 52개)도 행을 하나도 안 버린다."""
    b = _block(2000, cols=6, caption="우발부채", unit_raw="백만원")
    parts = split_block(b)
    assert len(parts) > 1
    body = [r for p in parts for r in p.grid[1:]]
    assert body == b.grid[1:], "행이 빠지거나 순서가 바뀌었다"
    assert all(p.grid[0] == b.grid[0] for p in parts), "조각마다 헤더가 반복돼야 한다"


def test_split_slices_keep_unit_and_caption():
    """조각 **전부**에 단위와 캡션이 붙어야 한다.

    단위를 잃으면 195조원이 1억 9천만원으로 읽힌다 (Phase 1 검증 항목).
    뒤 조각에 캡션이 없으면 검색 결과 하나만 봐서는 무슨 표인지 알 수 없다.
    """
    parts = split_block(_block(2000, cols=6, caption="가. 요약연결재무정보", unit_raw="백만원"))
    for i, p in enumerate(parts):
        text = md(p)
        assert p.unit_scale == 1_000_000 or p.unit_raw == "백만원"
        assert "(단위: 백만원)" in text, f"{i}번 조각에 단위가 없다"
        assert "가. 요약연결재무정보" in text, f"{i}번 조각에 캡션이 없다"
        assert f"({i+1}/{len(parts)})" in text, f"{i}번 조각에 조각 번호가 없다"


def test_split_each_slice_fits_chunk():
    """조각 하나가 청크 상한을 넘으면 pack 이 나눌 수 없다."""
    for rows, cols in ((2000, 6), (5000, 2), (200, 40)):
        for p in split_block(_block(rows, cols=cols, caption="x", unit_raw="원")):
            assert len(md(p)) <= MAX_CHUNK_CHARS, f"{rows}x{cols} 조각이 {len(md(p))}자"


def test_split_slice_fits_table_budget():
    """조각의 **렌더 글자수**가 MAX_TABLE_CHARS 안에 들어와야 한다.

    예전 `fixed` 는 행마다 붙는 줄바꿈 1자를 안 셌다. 80행짜리 조각이 상한을
    80자 넘겼고 전량으로 4,645건이었다. 행이 많을수록 어긋나므로 행 수를 흔든다.
    """
    for rows, cols in ((300, 3), (2000, 6), (5000, 2), (200, 40)):
        for p in split_block(_block(rows, cols=cols, caption="가. 요약연결재무정보",
                                    unit_raw="백만원")):
            assert len(md(p)) <= PP.MAX_TABLE_CHARS, f"{rows}x{cols} 조각이 {len(md(p))}자"


# --------------------------------------------------------------- pack 파트 분할
# 예전 pack 은 세그먼트를 통째로 담아서 `cur` 이 비면 크기를 안 봤다. 세그먼트 하나가
# 상한을 넘으면 그대로 한 청크였고, 그게 10,000자 초과 청크 10,658개(14.2%)와
# 최장 385,670자의 유일한 발생 경로였다. → docs/budget.md
def _segs(*specs):
    """(title, [파트...]) 목록을 `render()` 가 만드는 세그먼트 모양으로."""
    return [{"title": t, "parts": list(ps), "tbl": [0] * len(ps), "n_tables": 0}
            for t, ps in specs]


def test_pack_splits_inside_segment():
    """세그먼트 하나가 상한을 넘으면 **파트 경계**에서 갈라진다. 파트는 안 버린다."""
    parts = ["x" * 3_000] * 10
    packs = PP.pack(_segs(("표", parts)))
    assert len(packs) > 1, "세그먼트가 통째로 한 청크가 됐다"
    assert all(p["size"] <= MAX_CHUNK_CHARS for p in packs)
    assert [q for p in packs for q in p["parts"]] == parts, "파트가 빠지거나 순서가 바뀌었다"


def test_pack_keeps_segment_title_on_continuation():
    """세그먼트가 갈려도 이어지는 묶음이 그 제목을 물려받아야 한다.

    `emit()` 이 `path = '{heading} > {title}'` 을 만든다. 제목을 잃으면 주소가
    상위로 올라가 `read_section(assoc, sub=...)` 이 그 조각을 못 찾는다.
    """
    packs = PP.pack(_segs(("5. 매출채권 (연결)", ["y" * 6_000] * 3)))
    assert len(packs) == 3
    assert all(p["title"] == "5. 매출채권 (연결)" for p in packs)


def test_pack_oversized_part_stands_alone():
    """상한을 넘는 파트는 혼자 한 청크가 되고, 앞에 쌓인 것은 먼저 끊는다.

    파트보다 잘게는 자르지 않는 것이 이번 방침이다. 이미 넘은 파트에 다른 표·문단을
    더 얹으면 초과폭만 커지고 그 파트들까지 거대 청크에 묻힌다.
    """
    big = "z" * 20_000
    packs = PP.pack(_segs((None, ["a" * 100, "b" * 100, big, "c" * 100])))
    assert [len(p["parts"]) for p in packs] == [2, 1, 1]
    assert packs[1]["parts"] == [big]


def test_pack_single_part_segment():
    """파트가 1개인 세그먼트는 갈릴 수 없다. 상한 이하면 앞 묶음에 붙는다."""
    packs = PP.pack(_segs((None, ["a" * 100]), ("t", ["b" * 100])))
    assert len(packs) == 1
    assert packs[0]["parts"] == ["a" * 100, "b" * 100]


def test_pack_empty_segment_keeps_table_count():
    """파트가 없는 세그먼트(단위 표만 만난 경우)의 표 수가 사라지면 안 된다."""
    empty = {"title": None, "parts": [], "tbl": [], "n_tables": 3}
    assert sum(p["n_tables"] for p in PP.pack([empty])) == 3
    segs = _segs((None, ["a" * 100]))
    segs[0]["n_tables"] = 2
    segs.append({"title": None, "parts": [], "tbl": [], "n_tables": 5})
    assert sum(p["n_tables"] for p in PP.pack(segs)) == 7


def test_pack_table_count_follows_the_part():
    """표 수가 그 표를 담은 묶음으로 따라가야 한다.

    세그먼트 단위로만 얹으면 갈린 뒤쪽 청크가 전부 `n_tables=0` 이 된다
    (파트 분할 도입 직후 실측 22,315개). 합계도 보존돼야 한다.
    """
    seg = _segs(("t", ["a" * 6_000, "b" * 6_000, "c" * 6_000]))[0]
    seg["tbl"] = [1, 0, 2]
    packs = PP.pack([seg])
    assert [p["n_tables"] for p in packs] == [1, 0, 2]
    assert sum(p["n_tables"] for p in packs) == 3


def test_pack_rejects_parts_tbl_length_mismatch():
    """`parts` 와 `tbl` 의 길이가 어긋나면 **조용히 넘어가지 말고 터져야 한다.**

    길이가 같다는 보장이 `render.add()` 의 관례뿐이다. `strict=True` 가 없으면 `zip` 이
    짧은 쪽에 맞추는데, **`tbl` 이 짧으면 파트가 루프에서 빠져 텍스트가 사라진다.**
    몇 개 빠지는 정도로는 본문/원문 95% 판정에 안 걸려 조용히 샌다.

    양방향을 다 본다 — 어느 쪽이 짧든 계약 위반이다.
    """
    short_tbl = _segs((None, ["a", "b", "c"]))          # tbl 이 짧다 -> 파트가 사라진다
    short_tbl[0]["tbl"] = [0, 0]
    with pytest.raises(ValueError):
        PP.pack(short_tbl)

    short_parts = _segs((None, ["a", "b"]))             # parts 가 짧다 -> 표 수가 샌다
    short_parts[0]["tbl"] = [0, 0, 0]
    with pytest.raises(ValueError):
        PP.pack(short_parts)


def test_pack_part_at_exact_limit():
    """상한을 정확히 맞추는 파트는 그대로 한 묶음이다 (경계는 `>`)."""
    exact = "x" * MAX_CHUNK_CHARS
    packs = PP.pack(_segs((None, [exact])))
    assert len(packs) == 1 and packs[0]["size"] == MAX_CHUNK_CHARS
    assert len(PP.pack(_segs((None, [exact, "y"])))) == 2, "1자만 더해도 넘으니 갈라야 한다"


def test_pack_size_equals_rendered_length():
    """`size` 회계가 `emit()` 이 실제로 찍는 글자수와 같아야 한다.

    예전 `sum(len(p)+2)` 는 세그먼트마다 2자를 더 셌고 `## {heading}` 접두는 아예
    안 셌다. 둘 다 상한을 조용히 넘기는 자리라 항등식으로 못 박는다.

    **전제 두 가지가 있다** — 묶음에 파트가 있고, 파트가 공백으로 안 끝난다.
    둘 다 깨질 때의 동작은 `test_pack_size_never_undercounts` 가 못 박는다.
    """
    heading = "3. 연결재무제표 주석"
    segs = _segs((None, ["a" * 4_000, "b" * 3_000]), ("t", ["c" * 2_500] * 4))
    packs = PP.pack(segs, len(heading) + 5)
    assert len(packs) > 1
    for i, p in enumerate(packs):
        body = "\n\n".join(p["parts"])
        text = f"## {heading}\n\n{body}".rstrip() if i == 0 else body
        assert p["size"] == len(text), f"{i}번 묶음 size {p['size']} vs 실제 {len(text)}"
        assert len(text) <= MAX_CHUNK_CHARS


def test_pack_size_never_undercounts():
    """항등식이 깨지는 두 경우. **어느 쪽도 `size` 를 실제보다 작게 세지 않는다.**

    `emit()` 의 `.rstrip()` 이 `i == 0` 분기에만 있어서 두 자리에서 어긋난다.

        본문이 빈 묶음          `'## 제목\\n\\n'` 이 `'## 제목'` 으로 -> size 가 2 크다
        공백으로 끝나는 파트    그게 첫 묶음의 끝에 오면      -> size 가 그만큼 크다

    **둘 다 `size > len(text)` 라 상한을 넘길 수는 없다.** 그게 이 회계가 지켜야 할
    성질이고, 등호는 그 위의 편의다.

    **고치지 않는다.** `.rstrip()` 을 빼면 본문이 빈 청크의 텍스트가 `'## 제목'` 에서
    `'## 제목\\n\\n'` 으로 바뀌는데 전량에 그런 청크가 5,339개(5.76%)다 — 검사를
    추가하려다 산출물을 바꾸는 건 손해다. 양쪽에 `.rstrip()` 을 걸어도 회계는 그대로
    어긋난다. 여기서 어긋남을 못 박아 둔다 — `rstrip` 위치를 건드리면 이게 먼저 운다.

    공백으로 끝나는 파트는 실무에서 안 나온다
    (`test_render_parts_never_end_with_whitespace`). 전량 파트 1,804,764개 중 0개다.
    """
    h = "1. 요약재무정보"
    # ① 본문이 빈 묶음
    p = PP.pack([], len(h) + 5)[0]
    assert p["parts"] == []
    assert p["size"] - len(f"## {h}\n\n".rstrip()) == 2

    # ② 공백으로 끝나는 파트가 첫 묶음의 마지막에 온다
    segs = _segs((None, ["a" * 4_000, "b" * 3_000]), ("t", ["c" * 2_499 + " "] * 4))
    packs = PP.pack(segs, len(h) + 5)
    assert len(packs) > 1
    for i, q in enumerate(packs):
        body = "\n\n".join(q["parts"])
        text = f"## {h}\n\n{body}".rstrip() if i == 0 else body
        assert q["size"] >= len(text), f"{i}번 묶음이 실제보다 작게 세어졌다"
        assert q["size"] - len(text) == (1 if i == 0 else 0)


def test_render_parts_never_end_with_whitespace():
    """**파트는 공백으로 끝나지 않는다.** 위 항등식이 성립하는 이유다.

    파트를 만드는 경로가 넷이고 전부 공백을 안 남긴다 — `el_text`(`collapse_ws` 가
    strip), `cell_text`(`" ".join(split())`), `> {각주}`(같은 `cell_text`),
    `md()`(표 행이 항상 `|` 로 끝난다). 새 경로가 생기면 여기서 걸린다.
    """
    root = etree.fromstring(
        "<SECTION-1>"
        "<P>표 캡션이 될 문단   </P>"
        "<TABLE><TBODY><TR><TD>셀 끝 공백   </TD><TD>   </TD></TR></TBODY></TABLE>"  # md
        "<TABLE><TBODY><TR><TE>※ 각주 끝 공백   </TE></TR></TBODY></TABLE>"  # > {각주}
        "<TABLE><P>행이 없어 격자가 안 나온다   </P></TABLE>"                 # cell_text
        "<P>표에 안 붙는 마지막 문단 끝 공백   </P>"                          # el_text
        "</SECTION-1>".encode(), PP.PARSER)
    parts = [p for s in PP.render(root)[0] for p in s["parts"]]
    # 표(캡션 포함) / 각주 / 격자 없는 표 / 홀로 남는 문단 — 네 경로가 다 걸려야 한다
    assert len(parts) == 4, parts
    assert parts[0].startswith("**") and "|---|" in parts[0]
    assert parts[1].startswith("> ")
    for p in parts:
        assert p == p.rstrip(), f"공백으로 끝나는 파트: {p[-40:]!r}"


def test_pack_many_parts_segment():
    """파트 843개짜리 세그먼트(KB금융 periodic_20250314001704#D-0-3-3-0#0, 385,670자).

    전량에서 가장 긴 청크였고 최대 파트는 8,128자다 — 전부 상한 안에 들어가야 한다.
    """
    packs = PP.pack(_segs(("3. 연결재무제표 주석", ["p" * 450] * 843)))
    assert all(p["size"] <= MAX_CHUNK_CHARS for p in packs)
    assert sum(len(p["parts"]) for p in packs) == 843


def test_pack_empty_parts_never_stored():
    """빈 파트는 `render.add()` 가 애초에 안 넣는다. 들어와도 묶음을 안 늘린다."""
    packs = PP.pack(_segs((None, [])), 0)
    assert len(packs) == 1 and packs[0]["parts"] == []
    packs = PP.pack(_segs((None, []), ("t", ["a" * 100])))
    assert len(packs) == 1 and packs[0]["parts"] == ["a" * 100]


# --------------------------------------------------------------- 상한 준수 (코퍼스)
# 파트 복원은 `PP.content_parts` 하나만 쓴다. 여기서 다시 구현하면 report() 의 판정과
# 테스트가 서로 다른 것을 보게 된다.
content_parts = PP.content_parts


def test_content_parts_strips_heading():
    """`## {heading}` 접두만 떼고 나머지는 그대로 돌려준다."""
    assert content_parts("## 3. 주석\n\na\n\nb") == ["a", "b"]
    assert content_parts("a\n\nb") == ["a", "b"]
    assert content_parts("## 3. 주석") == []
    assert content_parts("| a |\n|---|\n| b |") == ["| a |\n|---|\n| b |"], "표 안을 쪼개면 안 된다"


def test_over_limit_chunks_are_single_part(chunks):
    """상한을 넘는 청크는 **파트 하나짜리**만 남아야 한다.

    파트가 둘 이상인데 상한을 넘었다면 `pack()` 의 크기 회계가 새는 것이다.
    파트보다 잘게 자르는 것(거대 셀·거대 문단 분할)은 이 단계 밖이다.
    """
    bad = [(c["chunk_id"], c["n_chars"], len(content_parts(c["text"]))) for c in chunks
           if c["n_chars"] > MAX_CHUNK_CHARS and len(content_parts(c["text"])) > 1]
    assert not bad, f"파트가 여러 개인데 상한을 넘은 청크: {bad[:5]}"


def test_n_tables_covers_rendered_tables(chunks):
    """청크의 `n_tables` 가 그 청크에 실제로 찍힌 표 수보다 작으면 안 된다.

    단위 표·각주 표는 표로 세지만 격자를 안 만들므로 `>=` 다. 파트 분할 뒤에도
    표가 든 청크가 0 으로 떨어지지 않는 것을 못 박는다.
    """
    sep = re.compile(r"^\|(-{3}\|)+$", re.M)
    bad = [(c["chunk_id"], c["n_tables"], len(sep.findall(c["text"]))) for c in chunks
           if c["n_tables"] < len(sep.findall(c["text"]))]
    assert not bad, f"n_tables 가 실제 표 수보다 작다: {bad[:5]}"


def test_over_limit_chunk_count(chunks):
    """삼성전자 사업보고서의 상한 초과 청크 수를 못 박는다.

    실측 2건 (`D-0-3-3-0#1` 23,557자 / `D-0-3-5-0#11` 15,628자). 둘 다 표 하나가
    1행 1열로 통째로 온 것이라 파트 분할로는 못 줄인다 → 이슈 #27 후속.
    """
    over = [c for c in chunks if c["n_chars"] > MAX_CHUNK_CHARS]
    assert len(over) == 2, [(c["chunk_id"], c["n_chars"]) for c in over]


# --------------------------------------------------------------- 검산의 크기 판정
# **판정이 없어서 청크 14.2% 가 상한을 넘는 것을 임베딩 단계에서야 알았다.**
# 그래서 판정 자체를 테스트한다 — 초록불만 확인하면 판정이 죽어 있어도 모른다.
def _audit_db(*chunks_):
    """(n_chars, text) 목록으로 메모리 DB 를 만든다. 코퍼스가 없어도 돈다.

    **최소 3개 문서로 나눠 넣는다.** 전에는 doc_id 가 전부 `'d'` 하나였다 — 그러면
    `_report_lines()` 가 만드는 `per_doc` 도 1건이 되어 `report()` 의 문서당 청크 수
    분위수 계산(`statistics.quantiles`, 데이터 2개 이상 필요) 경로가 테스트를 전혀
    안 탔다. `len(per_doc)==1` 이 배포 대상(Python 3.12)에서 죽는 게 이번 버그였는데,
    그 경로 자체가 안 덮여서 안 걸렸다. 청크가 3개 미만이면 크기 판정(>10,000자)에
    안 걸리는 더미 청크로 채워 문서 수를 맞춘다.
    """
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE chunks (chunk_id TEXT, doc_id TEXT, n_chars INTEGER, text TEXT)")
    rows = [(f"d{i % 3}#x#{i}", f"d{i % 3}", len(t), t) for i, t in enumerate(chunks_)]
    used = {r[1] for r in rows}
    for i, missing in enumerate(sorted({"d0", "d1", "d2"} - used)):
        filler = "x" * 10
        rows.append((f"{missing}#filler#{i}", missing, len(filler), filler))
    con.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?)", rows)
    return con


def test_size_audit_counts():
    """`size_audit` 이 세 가지를 각각 세는지."""
    under = "a" * 5_000                                     # 상한 이하
    one = "b" * 11_000                                      # 초과, 파트 1개
    embed = "c" * 14_000                                    # 임베딩 상한도 초과
    two = "d" * 6_000 + "\n\n" + "e" * 6_000                # 초과, 파트 2개 <- 있으면 안 된다
    assert PP.size_audit(_audit_db(under, one, embed, two)) == (3, 1, 1)
    assert PP.size_audit(_audit_db(under)) == (0, 0, 0)


def test_size_audit_ignores_heading_part():
    """`## {heading}` 접두를 파트로 세면 정상 청크가 FAIL 로 찍힌다."""
    assert PP.size_audit(_audit_db("## 3. 연결재무제표 주석\n\n" + "z" * 11_000)) == (1, 0, 0)


def _report_lines(con, **kw):
    """`report()` 를 실제로 돌려 출력 줄을 받는다. 판정 문자열을 여기서 본다.

    `per_doc` 을 `con` 의 실제 문서 구성(`_audit_db` 가 만든 doc_id 그룹)에서 뽑는다.
    하드코딩된 1건짜리 리스트는 분위수 계산(len(per_doc)>=2 필요) 경로를 가린다.
    """
    buf = io.StringIO()
    max_chunk = kw.pop("max_chunk", 0)
    rows = con.execute("SELECT doc_id, count(*) FROM chunks GROUP BY doc_id").fetchall()
    per_doc = [{"doc_id": doc_id, "corp_name": "테스트", "n_chunks": n, "secs": 0.0,
                "size": 0, "body": 0, "source": 0, "max_chunk": max_chunk}
               for doc_id, n in rows]
    with contextlib.redirect_stdout(buf):
        PP.report(con, ["t"] * len(per_doc), len(per_doc), sum(n for _, n in rows),
                  0, 0, 0, per_doc, [], "out.jsonl")
    return buf.getvalue().splitlines()


def _line(lines, key):
    return next(l for l in lines if key in l)


def test_report_quantile_path_actually_runs(monkeypatch):
    """`_audit_db`/`_report_lines` 가 진짜로 3개 문서를 만들어 분위수 경로를 태우는지.

    이 단언이 없으면 `_audit_db` 를 고쳐도 `_report_lines` 가 여전히 1건짜리
    `per_doc` 을 하드코딩해 쓸 때 아무도 못 잡는다 — 문서 수·분위수 문구를 직접 본다.
    """
    monkeypatch.setattr(PP, "MAX_OVER_CHUNK", 999)
    monkeypatch.setattr(PP, "MAX_OVER_EMBED", 999)
    con = _audit_db("a" * 100)
    assert con.execute("SELECT count(DISTINCT doc_id) FROM chunks").fetchone()[0] == 3
    lines = _report_lines(con)
    line = _line(lines, "문서당 청크 수")
    assert "분포 없음" not in line, "1건짜리 문구가 나왔다 — 3문서 경로가 안 탔다"
    assert "25%" in line and "중앙" in line and "75%" in line


def test_report_single_doc_does_not_crash():
    """`--doc` 단일 문서 실행처럼 `per_doc` 이 정확히 1건일 때 report() 가 안 죽어야 한다.

    실제 파이프라인(문서 1,051건)과 이 테스트가 예전에 쓰던 `_audit_db`(문서 1건
    고정)는 이 경로를 안 덮었다 — `--doc` 하나로 돌리는 경로만 여기 걸린다.
    `statistics.quantiles([x], n=4)` 가 배포 대상(Python 3.12)에서
    `StatisticsError: must have at least two data points` 를 던지는 지점이다
    (로컬 3.14 는 표준 라이브러리 동작이 바뀌어 이 회귀를 재현하지 않는다 — 별도로
    Python 3.12 인터프리터로 직접 확인했다. 보고 참고).
    """
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE chunks (chunk_id TEXT, doc_id TEXT, n_chars INTEGER, text TEXT)")
    per_doc = [{"doc_id": "d", "corp_name": "테스트", "n_chunks": 7, "secs": 0.0,
                "size": 0, "body": 0, "source": 0, "max_chunk": 100}]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        PP.report(con, ["t"], 1, 7, 0, 0, 0, per_doc, [], "out.jsonl")   # 죽으면 여기서 예외
    lines = buf.getvalue().splitlines()
    line = _line(lines, "문서당 청크 수")
    assert "7" in line and "분포 없음" in line


def test_report_size_judgments_pass(monkeypatch):
    """기준선 안이면 세 판정이 모두 OK 다."""
    monkeypatch.setattr(PP, "MAX_OVER_CHUNK", 5)
    monkeypatch.setattr(PP, "MAX_OVER_EMBED", 5)
    lines = _report_lines(_audit_db("a" * 11_000), max_chunk=11_000)
    assert "OK" in _line(lines, f"{MAX_CHUNK_CHARS:,}자 초과 판정")
    assert "OK" in _line(lines, f"{PP.EMBED_MAX_CHARS:,}자 초과 청크")
    assert "OK" in _line(lines, "파트 2개 이상")


def test_report_size_judgments_fail(monkeypatch):
    """**빨간불이 실제로 뜨는지.** 초록불만 보면 판정이 죽어 있어도 모른다."""
    monkeypatch.setattr(PP, "MAX_OVER_CHUNK", 0)
    monkeypatch.setattr(PP, "MAX_OVER_EMBED", 0)
    con = _audit_db("a" * 14_000, "b" * 6_000 + "\n\n" + "c" * 6_000)
    lines = _report_lines(con, max_chunk=14_000)
    assert "FAIL" in _line(lines, f"{MAX_CHUNK_CHARS:,}자 초과 판정")
    assert "FAIL" in _line(lines, f"{PP.EMBED_MAX_CHARS:,}자 초과 청크")
    assert "FAIL" in _line(lines, "파트 2개 이상")


def test_report_splittable_has_no_baseline(monkeypatch):
    """파트 2개 이상은 기준선이 없다 — 1건이라도 FAIL 이어야 한다.

    `pack()` 의 계약 그 자체라 코퍼스가 바뀌어도 0 이다. 여기에 기준선을 두면
    '파트 경계로 자를 수 있는데 안 자른 것'을 허용하게 된다.
    """
    monkeypatch.setattr(PP, "MAX_OVER_CHUNK", 999)
    monkeypatch.setattr(PP, "MAX_OVER_EMBED", 999)
    con = _audit_db("b" * 6_000 + "\n\n" + "c" * 6_000)
    assert "FAIL" in _line(_report_lines(con, max_chunk=12_002), "파트 2개 이상")


# --------------------------------------------------------------- 단위·각주 셀 접근
# `add_table` 이 `cells = findall(".//TD") + findall(".//TH")` 로 셀을 집고 `cells[0]`
# 을 읽었다. **`TE`/`TU` 한 셀짜리 표는 `TD`/`TH` 가 0개라 IndexError 로 죽는다.**
# B 의 lib 수정(fix/tommy/review-followups)이 그런 표 2,959개를 단위 표로 판정하기
# 시작하면 전량 파싱이 첫 문서에서 멈춘다 — 그래서 05 를 먼저 고친다.
#
# 아래는 **합성 XML 이라 B 의 lib 이 없어도 돈다.** 어느 lib 인지에 의존하는 단언은
# 하지 않는다 (현재 lib 은 데이터 표로, B lib 은 단위 표로 본다. 둘 다 죽지 않으면 된다).
_META = {"doc_id": "t", "corp_code": "0", "base_year": 2025, "base_month": 12}


def _chunk_text(body: str) -> str:
    root = etree.fromstring(
        f'<DOCUMENT><SECTION-1><TITLE AASSOCNOTE="X-1">테스트</TITLE>'
        f'{body}</SECTION-1></DOCUMENT>'.encode(), PP.PARSER)
    return "\n".join(c["text"] for c in PP.chunk_document(root, _META))


def test_te_unit_table_does_not_raise():
    """`TE` 한 셀 단위 표 + 본표. 죽지 않고 단위 문자열과 수치가 둘 다 남아야 한다."""
    text = _chunk_text(
        "<TABLE><TBODY><TR><TE>(단위 : 백만원)</TE></TR></TBODY></TABLE>"
        "<TABLE><TBODY><TR><TD>매출액</TD><TE>333,605,938</TE></TR></TBODY></TABLE>")
    assert "백만원" in text, "단위 표기가 사라졌다"
    assert "333,605,938" in text


def test_te_note_table_does_not_raise():
    """각주 표도 같은 경로다 (`is_note_table` -> `cells[0]`)."""
    text = _chunk_text(
        "<TABLE><TBODY><TR><TD>구분</TD><TE>1,000</TE></TR></TBODY></TABLE>"
        "<TABLE><TBODY><TR><TE>※ 각주입니다</TE></TR></TBODY></TABLE>")
    assert "※ 각주입니다" in text


def test_td_unit_table_still_attaches():
    """지금 붙던 것은 계속 붙어야 한다. 산출물 불변의 단위 테스트 판이다."""
    text = _chunk_text(
        "<TABLE><TBODY><TR><TD>(단위 : 백만원)</TD></TR></TBODY></TABLE>"
        "<TABLE><TBODY><TR><TD>매출액</TD><TE>333,605,938</TE></TR></TBODY></TABLE>")
    assert "(단위: 백만원)" in text
    assert text.index("(단위: 백만원)") < text.index("333,605,938")


def test_unit_cell_agrees_with_predicate():
    """판정이 True 를 낸 표에서 `unit_cell` 이 그 셀을 줘야 한다.

    어긋나면 단위가 조용히 안 붙는다 — 100만 배 오차 자리다.
    """
    tbl = etree.fromstring("<TABLE><TBODY><TR><TD>(단위 : 백만원)</TD></TR></TBODY></TABLE>")
    assert PP.is_unit_table(tbl)
    c = PP.unit_cell(tbl)
    assert c is not None and PP.cell_text(c) == "(단위 : 백만원)"


def test_unit_cell_none_falls_back_to_data_table(monkeypatch):
    """판정은 True 인데 셀을 못 얻는 모순. **죽지도, 삼키지도 않는다.**

    삼키면(`pending_unit` 으로 보내고 `return`) 그 문장이 청크에서 통째로 사라진다.
    데이터 표로 흘리면 결합만 잃고 텍스트는 남는다. 후자를 고정한다.
    """
    monkeypatch.setattr(PP, "unit_cell", lambda tbl: None)
    monkeypatch.setattr(PP, "is_unit_table", lambda tbl: True)
    before = PP.STATS["unit_cell_missing"]
    text = _chunk_text("<TABLE><TBODY><TR><TD>(단위 : 천원)</TD></TR></TBODY></TABLE>")
    assert "(단위 : 천원)" in text, "표를 삼켜서 본문이 사라졌다"
    assert PP.STATS["unit_cell_missing"] > before, "검산 카운터가 안 올랐다"


def test_note_cell_none_falls_back_to_data_table(monkeypatch):
    """각주 쪽도 같다."""
    monkeypatch.setattr(PP, "unit_cell", lambda tbl: None)
    monkeypatch.setattr(PP, "is_note_table", lambda tbl: True)
    before = PP.STATS["note_cell_missing"]
    text = _chunk_text("<TABLE><TBODY><TR><TD>※ 각주</TD></TR></TBODY></TABLE>")
    assert "※ 각주" in text
    assert PP.STATS["note_cell_missing"] > before
