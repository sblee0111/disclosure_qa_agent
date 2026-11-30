"""공용 문자열 정규화 함수 테스트.

양쪽 파서가 같은 규칙을 쓰는지가 핵심이라, 규칙이 바뀌면 여기서 먼저 깨져야 한다.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "preprocessing"))

from lib.text import (  # noqa: E402
    alias_key,
    contains_all,
    despace_chars,
    label_key,
    norm_label,
    nospace,
    strip_legal,
    strip_tags,
)


@pytest.mark.parametrize("text", [
    "... 정 정 전 정 정 후 ...",      # 자간 (258건)
    "... 정정전 정정후 ...",          # 붙여쓰기 (155건)
    "... 정정 전 정정 후 ...",        # 한 칸 (70건)
    "정정\n전\t정정  후",             # 줄바꿈·탭·연속공백
])
def test_contains_all_ignores_whitespace(text):
    """공시 문서의 공백 변형 세 가지를 모두 잡아야 한다. 놓치면 대비표 검출이 어긋난다."""
    assert contains_all(text, "정정전", "정정후")


def test_contains_all_negative():
    assert not contains_all("정정사유만 있는 문서", "정정전", "정정후")


@pytest.mark.parametrize("raw,want", [
    ("1. 취득예정금액(원)", "취득예정금액(원)"),
    ("2) 계약금액(원)", "계약금액(원)"),
    ("- 체결계약명", "체결계약명"),
    ("  9. 취득결정일  ", "취득결정일"),
])
def test_norm_label_strips_number_prefix(raw, want):
    assert norm_label(raw) == want


def test_label_key_is_whitespace_free():
    """events 와 chunks 가 같은 항목을 같은 키로 저장해야 한다."""
    assert label_key("2. 계약 금액 (원)") == label_key("2.계약금액(원)")
    assert " " not in label_key("1. 취득 예정 금액 (원)")


@pytest.mark.parametrize("raw,want", [
    ("KT CORPORATION", "KT"),          # \b 없으면 'KTORATION' 이 된다
    ("NAVER Corporation", "NAVER"),
    ("삼성전자주식회사", "삼성전자"),
    ("(주)LG생활건강", "LG생활건강"),
])
def test_strip_legal_respects_word_boundary(raw, want):
    assert strip_legal(raw) == want


def test_despace_chars():
    assert despace_chars("에 이 치 디 현 대") == "에이치디현대"
    assert despace_chars("한화 오션") == "한화 오션"     # 2토큰은 자간 표기가 아니다


def test_strip_tags_removes_attributes():
    """태그를 안 지우면 속성 안의 값까지 본문으로 잡힌다."""
    html = '<a href="/x?rcpNo=20241015000258">공시</a> 본문'
    out = strip_tags(html)
    assert "20241015000258" not in out
    assert out == "공시 본문"


def test_nospace():
    assert nospace(" 정 정  전\n") == "정정전"


@pytest.mark.parametrize("a,b", [
    ("NAVER", "naver"),
    ("KT Corporation", "kt corporation"),
    ("SK하이닉스", "SK하이닉스"),
])
def test_alias_key_is_case_insensitive(a, b):
    """사용자가 'naver' 로 물어도 'NAVER' 를 찾아야 한다."""
    assert alias_key(a) == alias_key(b)


# --- 표 변환기 ---------------------------------------------------------

from lib.table import format_korean_won, parse_unit, to_won  # noqa: E402


@pytest.mark.parametrize("n,want", [
    (333_605_938_000_000, "333조 6,059억원"),   # 주최 측 예시 답변 형식
    (22_764_764_160_000, "22조 7,647억원"),
    (398_800_000_000, "3,988억원"),
    (28_533_520_000, "285억원"),
    (0, "0원"),
    (None, "-"),
])
def test_format_korean_won(n, want):
    assert format_korean_won(n) == want


@pytest.mark.parametrize("raw,unit,scale", [
    ("(단위 : 백만원)", "백만원", 1_000_000),
    ("(단위 : 천원)", "천원", 1_000),
    ("(단위 : 백만원, %)", "백만원, %", 1_000_000),   # 복합 단위는 첫 토큰이 배율
    ("(단위 : 억원)", "억원", 100_000_000),
    ("(단위 : 주)", "주", None),                      # 통화가 아니면 배율 없음
    ("단위 없음", None, None),
])
def test_parse_unit(raw, unit, scale):
    assert parse_unit(raw) == (unit, scale)


def test_to_won_applies_scale():
    """단위를 놓치면 100만 배 틀린다."""
    assert to_won("333,605,938", 1_000_000) == 333_605_938_000_000
    assert to_won("△1,234", 1_000) == -1_234_000       # 공시는 음수를 △ 로 쓴다
    assert to_won("해당사항 없음", 1_000_000) is None
    assert to_won("1,234", None) is None                # 배율 모르면 환산하지 않는다


# --- 격자 펼치기 -------------------------------------------------------

from lxml import etree  # noqa: E402

from lib.table import blocks_from_section, to_grid  # noqa: E402


def _xml(s: str):
    return etree.fromstring(s)


def test_to_grid_reads_te_cells():
    """`TE` 는 `TD` 의 자식이 아니라 `<TR>` 의 셀이다.

    `TD`/`TH` 만 보면 재무제표 주석 표가 통째로 빈 행이 된다.
    삼성전자 사업보고서 1건에서 `TE` 16,845개가 전부 부모가 `TR` 이고,
    이걸 빠뜨리면 표 셀 글자수의 27.3% 가 사라진다.
    """
    grid = to_grid(_xml("""
        <TABLE><TBODY>
          <TR><TH>과목</TH><TH>당기</TH></TR>
          <TR><TE>매출액</TE><TE>333,605,938</TE></TR>
        </TBODY></TABLE>"""))
    assert grid == [["과목", "당기"], ["매출액", "333,605,938"]]


def test_to_grid_reads_tu_cells():
    """`TU` 는 기간·코드가 속성으로 정규화된 셀이다. 표시 텍스트를 그대로 읽는다."""
    grid = to_grid(_xml("""
        <TABLE><TBODY><TR>
          <TU AUNIT="PERIODFROM" AUNITVALUE="20250101">2025년 01월 01일</TU>
          <TU AUNIT="PERIODTO" AUNITVALUE="20251231">2025년 12월 31일</TU>
        </TR></TBODY></TABLE>"""))
    assert grid == [["2025년 01월 01일", "2025년 12월 31일"]]


def test_to_grid_ignores_nested_table_rows():
    """`TD` 안에 든 표의 행이 바깥 격자에 붙으면 안 된다.

    `findall(".//TR")` 로 훑으면 안쪽 행이 바깥 표의 행으로 딸려 올라와 열이 밀린다.
    삼성전자 사업보고서 1건에 `TD` 안의 `TABLE` 이 112개 있다.
    """
    grid = to_grid(_xml("""
        <TABLE><TBODY>
          <TR><TD>바깥1</TD><TD>바깥2</TD></TR>
          <TR><TD>셀</TD><TD>
            <TABLE><TBODY><TR><TD>안쪽A</TD><TD>안쪽B</TD><TD>안쪽C</TD></TR></TBODY></TABLE>
          </TD></TR>
        </TBODY></TABLE>"""))
    assert len(grid) == 2, f"중첩 표의 행이 딸려 왔다: {grid}"
    assert grid[0] == ["바깥1", "바깥2"]
    assert grid[1][0] == "셀"
    assert "안쪽A" in grid[1][1]   # 내용은 셀 텍스트로 남는다


def test_to_grid_still_expands_spans():
    """기존 동작 유지 — COLSPAN·ROWSPAN 은 그대로 펼쳐진다."""
    grid = to_grid(_xml("""
        <TABLE><TBODY>
          <TR><TD ROWSPAN="2">구분</TD><TD COLSPAN="2">금액</TD></TR>
          <TR><TD>당기</TD><TD>전기</TD></TR>
        </TBODY></TABLE>"""))
    assert grid == [["구분", "금액", ""], ["구분", "당기", "전기"]]


def test_caption_does_not_leak_to_next_table():
    """캡션은 표 하나에만 붙는다.

    안 지우면 캡션 없는 다음 표가 `가. 요약연결재무정보` 를 물려받아
    별도재무정보를 연결로 읽는다.
    """
    blocks = blocks_from_section(_xml("""
        <SECTION-2>
          <P>가. 요약연결재무정보</P>
          <TABLE><TBODY><TR><TD>연결</TD><TD>1</TD></TR></TBODY></TABLE>
          <TABLE><TBODY><TR><TD>딸림표</TD><TD>2</TD></TR></TBODY></TABLE>
        </SECTION-2>"""))
    assert len(blocks) == 2
    assert blocks[0].caption == "가. 요약연결재무정보"
    assert blocks[1].caption is None
