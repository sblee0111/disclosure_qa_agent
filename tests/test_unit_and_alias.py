"""전수 census 로 튜닝한 값들을 지키는 회귀 테스트.

리뷰 지적: **"이번 PR 에서 제일 비싼 결과물이 제일 무방비였다."**
`UNIT_CELL_MAXLEN` 은 periodic 전수 1,051건을 돌려 고른 값인데 이걸 지키는
테스트가 없었다. 누가 80 으로 올려도, `single_cell` 을 own 기준으로 바꿔도
전부 통과했다.

여기서 잡는 것 다섯.

    1. 날짜 표시 — 존재하지 않는 날(2월 31일)이 응답에 나가지 않는가
    2. 별칭 역방향 — 코퍼스 밖 표기가 단독 확정되지 않는가
    3. 복구 파서 — 셀 안에 든 셀을 찾는가 (신한지주 40셀)
    4. TE 단위 표가 잡히는가
    5. 본문 문장이 단위 표로 안 잡히는가

3~5 는 코퍼스가 필요하면 skip 한다. 나머지는 어디서나 돈다.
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

from lib import table as T  # noqa: E402
from lib.dart import parse, row_cell_elements  # noqa: E402
from lib.paths import DB_PATH, corpus_root  # noqa: E402


# ------------------------------------------------------------ 1. 날짜 표시
def test_month_end_is_real_date():
    """`20250231` 이 응답의 `filters.date_to` 로 나가면 모델이 '2월 31일' 로 인용한다.

    비교용은 31 로 채우는 게 맞다(문자열 비교라 정확하고 윤년 계산이 불필요).
    표시용만 실제 월말로 당긴다.
    """
    from app.tools._common import as_ymd, as_ymd_display
    assert as_ymd("2025-02", end=True) == "20250231", "비교용은 31 로 채운다"
    assert as_ymd_display("20250231") == "2025-02-28"
    assert as_ymd_display("20240231") == "2024-02-29", "윤년"
    assert as_ymd_display("20250431") == "2025-04-30"
    assert as_ymd_display("20250228") == "2025-02-28", "이미 유효한 날은 그대로"


# ------------------------------------------------------------ 2. 별칭 역방향
@pytest.fixture(scope="module")
def db():
    if not Path(DB_PATH).is_file():
        pytest.skip("data/agent.db 가 없습니다")
    c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    if not c.execute("SELECT count(*) FROM company_aliases").fetchone()[0]:
        pytest.skip("company_aliases 가 비어 있습니다")
    yield c
    c.close()


def test_reverse_partial_does_not_confirm(db):
    """`KT`(2자) 가 'kt전자상거래' 에 들어 있다는 이유로 단독 확정되면 안 된다.

    확정되면 에이전트가 그대로 KT 얘기를 한다. `matched_by` 를 붙여도 모델은
    `ok:true` 만 본다.
    """
    from app.tools import call
    r = call("resolve_company", name="kt전자상거래")
    assert r.get("ok") is not True, "코퍼스 밖 표기가 확정됐다"

    # 별칭이 3자 이상이면 후보로는 돌려준다 — 확정은 아니다
    r = call("resolve_company", name="삼성전자서비스")
    assert r.get("ok") is not True
    assert [c["corp_name"] for c in r.get("candidates", [])] == ["삼성전자"]

    # 정방향(질의어가 별칭에 포함)은 확정해도 된다
    r = call("resolve_company", name="하이닉스")
    assert r.get("ok") and r["corp_name"] == "SK하이닉스"


def test_cover_aliases_resolve(db):
    """문서 표지 유래 별칭이 실제로 적재됐는가.

    아래 표기는 **universe.csv 에 하나도 없다.** major 표지의 '회 사 명' 과
    holding 의 '발행회사명' 에서만 나온다. 사용자는 'NAVER' 가 아니라 '네이버' 로,
    'HD현대일렉트릭' 이 아니라 옛 사명으로 묻는다.

    표지 스캔이 조용히 0건이 되면(라벨 서식 변화 등) 별칭은 universe 유래 202건으로
    되돌아가고 총계만 봐서는 모른다. 여기서 잡는다.
    """
    from app.tools import call
    for name, want in (
        ("네이버", "NAVER"),                          # major 표지 '네이버 주식회사'
        ("에스케이텔레콤", "SK텔레콤"),                  # 한글 음차
        ("씨제이제일제당", "CJ제일제당"),
        ("에이치엠엠", "HMM"),                         # 영문 사명의 한글 표기
        ("현대일렉트릭앤에너지시스템", "HD현대일렉트릭"),    # 옛 사명
    ):
        r = call("resolve_company", name=name)
        assert r.get("ok"), f"{name!r} 을 못 찾았다 — 표지 유래 별칭이 빠졌다"
        assert r["corp_name"] == want, f"{name!r} -> {r['corp_name']}"


def _build_db_module():
    """모듈명이 숫자로 시작해서 일반 import 가 안 된다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "build_db", ROOT / "preprocessing" / "10_build_db.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cover_name_takes_only_the_first_match(tmp_path):
    """표지 회사명은 **첫 매칭 하나만** 쓴다.

    주요사항보고서 본문에는 자회사·거래상대의 '회사명' 행이 더 있다. 첫 매칭에서
    멈추지 않으면 실측 17종이 제출인의 별칭이 된다 — `㈜케이티넥스알` -> 케이티,
    `(주)한화방산` -> 한화에어로스페이스. 전부 별개 법인이라 확정되면 그 뒤가
    통째로 다른 회사 얘기가 된다.

    `'취득일자'` 처럼 회사명이 아닌 셀도 섞인다(라벨 옆이 값이 아니라 다음 헤더인 서식).

    코퍼스 없이 돈다 — 이 가드는 파일 몇 개 읽는 값이 아니라 **규칙**을 지킨다.
    """
    mod = _build_db_module()
    d = tmp_path / "doc"
    d.mkdir()
    (d / "a.xml").write_text(
        "<DOCUMENT><TABLE>"
        "<TR><TD>회 사 명</TD><TD>한화에어로스페이스 주식회사</TD></TR>"
        "<TR><TD>취득일자</TD><TD>2025-01-02</TD></TR>"
        "<TR><TD>회 사 명</TD><TD>(주)한화방산</TD></TR>"
        "</TABLE></DOCUMENT>", encoding="utf-8")

    got = mod.cover_name(d, mod.COVER_LABELS["major"])
    assert got == "한화에어로스페이스 주식회사", f"첫 매칭이 아니라 {got!r} 를 집었다"


def test_cover_name_rejects_an_overlong_cell(tmp_path):
    """라벨 옆이 문장인 서식에서 그 문장이 별칭이 되면 안 된다.

    **실측 최대 회사명은 25자다.** 이 표본은 그보다 훨씬 길다.
    """
    mod = _build_db_module()
    d = tmp_path / "doc"
    d.mkdir()
    long_cell = "본 보고서는 상기 회사명 및 관련 사항에 대하여 다음과 같이 기재하였습니다"
    assert len(long_cell) > mod.COVER_MAXLEN, "이 표본은 상한을 넘어야 의미가 있다"
    (d / "a.xml").write_text(
        f"<DOCUMENT><TABLE><TR><TD>회사명</TD><TD>{long_cell}</TD></TR></TABLE></DOCUMENT>",
        encoding="utf-8")

    assert mod.cover_name(d, mod.COVER_LABELS["major"]) is None


def test_holding_cover_label_stays_narrow():
    """holding 표지는 `발행회사명` **만** 본다. `회사명`·`상호` 를 받으면 안 된다.

    대량보유보고서에는 보고자(주주)의 상호도 실린다. 라벨을 넓히고 첫 매칭을
    취하면 주주 이름이 발행회사의 별칭이 될 수 있다.

    **다만 이 코퍼스에서는 넓혀도 결과가 같다 — 1,083건 전부 차이 0건이다.**
    즉 지금 깨지는 상황은 아니고, 라벨 순서에 기대는 구조를 안 만들려고 좁혀둔
    것이다. 근거가 측정이 아니라 방어이므로 가드도 동작이 아니라 **패턴 자체**를
    본다. 동작으로 가드를 쓰면 넓혀도 초록불이라 아무것도 못 지킨다.
    """
    mod = _build_db_module()
    holding = mod.COVER_LABELS["holding"]
    assert holding.match("발행회사명"), "발행회사명 을 못 읽으면 holding 별칭이 통째로 빈다"
    for leak in ("회사명", "회 사 명", "상호", "상 호"):
        assert not holding.match(leak), f"holding 라벨이 {leak!r} 까지 받는다"

    assert mod.COVER_LABELS["major"].match("회 사 명"), "major 자간 표기를 놓쳤다"
    assert set(mod.COVER_LABELS) == {"major", "holding"}, \
        "표지 스캔 대상이 바뀌었다 — periodic 을 넣었다면 비용을 재고 문서를 고쳐라"


# ------------------------------------------- 3~5. 코퍼스가 있어야 도는 것
@pytest.fixture(scope="module")
def corpus(db):
    try:
        return corpus_root()
    except SystemExit:
        pytest.skip("코퍼스가 없습니다")


def _doc(db, corpus, rcept_no):
    r = db.execute("SELECT file_path FROM documents WHERE rcept_no=?", (rcept_no,)).fetchone()
    if not r:
        pytest.skip(f"{rcept_no} 가 DB 에 없습니다")
    files = sorted((corpus / r["file_path"]).glob("*.xml"))
    if not files:
        pytest.skip(f"{rcept_no} 의 xml 이 없습니다")
    return parse(files[0])


def test_recovered_cells_are_found(db, corpus):
    """복구 파서가 셀 안에 넣은 셀을 찾는가.

    신한지주 상각형조건부자본증권 서식은 직계 셀이 2개인데 실제는 40개다.
    직계만 보면 `6. 이자지급방법` 같은 필드가 통째로 안 읽힌다.
    """
    from lib.dart import own_rows
    root = _doc(db, corpus, "20230116000238")
    best = 0
    for tbl in root.iter("TABLE"):
        for tr in own_rows(tbl):
            direct = sum(1 for x in tr if isinstance(x.tag, str) and x.tag in T.CELL_TAGS)
            nested = len(row_cell_elements(tr))
            if nested > direct:
                best = max(best, nested)
    assert best >= 20, f"셀 안의 셀을 못 찾았다 (최대 {best}개)"


def test_te_unit_table_is_detected(db, corpus):
    """단위 표의 셀이 `TE` 로 오는 경우. 놓치면 단위 결합이 깨진다.

    **이 테스트는 한때 실패할 수 없었다.** 하나도 못 찾으면 skip 으로 끝나서,
    `single_cell` 이나 `is_unit_table` 이 TE 에서 깨져도 초록불이었다. 이번
    PR 의 핵심이 "TE/TU 라서 놓치던 것" 인데 그걸 지키는 가드가 무방비였다.

    이제 **후보와 검출을 따로 센다.** 후보(1행 1셀 + UNIT_RE + TE/TU)가 있는데
    하나도 안 잡히면 실패다. 후보 자체가 없을 때만 skip 한다.
    """
    rows = db.execute(
        "SELECT file_path FROM documents WHERE corp_name='LG이노텍' "
        "AND doc_group='periodic' AND body_source='xml' ORDER BY rcept_no").fetchall()
    cand = hit = 0
    for r in rows:
        files = sorted((corpus / r["file_path"]).glob("*.xml"))
        if not files:
            continue
        root = parse(files[0])
        for tbl in root.iter("TABLE"):
            cell = T.single_cell(tbl)
            if cell is None or cell.tag not in ("TE", "TU"):
                continue
            txt = T.cell_text(cell)
            if not T.UNIT_RE.search(txt) or txt.startswith("※") or txt.startswith("주)"):
                continue
            cand += 1
            hit += T.is_unit_table(tbl)
    if not cand:
        pytest.skip("표본에 TE/TU 단위 표 후보가 없습니다")
    assert hit, f"TE/TU 후보 {cand}건이 전부 단위 표로 안 잡혔다"


PROSE = "당기말 현재 연결회사가 체결하고 있는 주요 약정사항은 다음과 같습니다.(단위 : 천원, USD, EUR, INR)"
REAL_UNITS = [
    "(단위 : 백만원)",
    "[2025년 상반기] (단위 : 백만원)",
    "[기준일 : 2023. 3. 31] (단위 : 백만원, 천미불, 천엔, 천유로)",
]
# 코퍼스가 쓰는 셀 태그 전부. **`TD` 만 넣고 테스트하면 TE 경로가 무방비다** —
# 이번 PR 이 늘린 3,181건이 정확히 TE/TU 다.
CELL_TAGS = ("TD", "TH", "TE", "TU")


def _fake_table(text: str, tag: str = "TD"):
    from lxml import etree
    return etree.fromstring(f"<TABLE><TR><{tag}>{text}</{tag}></TR></TABLE>")


@pytest.mark.parametrize("tag", CELL_TAGS)
def test_prose_is_not_a_unit_table(tag):
    """**본문 문장이 단위 표로 잡히면 그 문장이 청크에서 사라진다.**

    블록이 안 만들어지고 `pending_unit` 으로만 삼켜진다. 단위를 못 붙이는 것보다
    나쁘다 — 단위는 못 붙어도 텍스트는 1x1 표로 남는다.
    """
    assert not T.is_unit_table(_fake_table(PROSE, tag)), f"본문이 단위 표로 잡혔다({tag})"


@pytest.mark.parametrize("tag", CELL_TAGS)
@pytest.mark.parametrize("text", REAL_UNITS)
def test_real_unit_tables_survive(text, tag):
    """접두사가 붙은 진짜 단위 표를 잃으면 안 된다. 상한을 조이다 실제로 밟았다."""
    assert T.is_unit_table(_fake_table(text, tag)), f"진짜 단위 표를 놓쳤다({tag}): {text}"


@pytest.mark.parametrize("text", [
    "당기와 전기 중 기본주당이익의 계산내역은 다음과 같습니다.(단위:주,백만원)",
    "보고기간종료일 현재 투자부동산의 공정가치는 다음과 같습니다(단위: 백만원).",
    "회사는 전기 이전에 신종자본증권을 발행하였으며, 그 내역은 다음과 같습니다(단위: 백만원).",
    # 종결어미가 **마침표가 아닌** 형태. `[.。]\s*$` 대안만으로는 안 걸린다.
    "연결실체가 체결하고 있는 주요 약정사항은 다음과 같습니다(단위 : 천원)",
])
def test_sentence_end_beats_length(text):
    """**길이 60 은 통과시키고 문장종결은 걸러내는 것들.** 규칙을 바꾼 이유가 이것이다.

    넷 다 60자 이하라 예전 상한으로는 단위 표가 됐다 — 즉 문장이 사라졌다.
    """
    assert len(text) <= 60, "이 표본은 길이 상한으로는 안 걸리는 것이어야 한다"
    assert not T.is_unit_table(_fake_table(text)), f"본문 문장이 단위 표로 잡혔다: {text}"


def test_period_without_korean_ending_is_prose():
    """`_SENTENCE_END` 의 **마침표 대안**을 지킨다.

    종결어미(`니다`)가 없고 마침표로만 끝나는 문장이다. 전수에서 이 형태가
    단독으로 걸리는 건 0건이라 **뮤테이션을 넣어도 아무 테스트가 안 깨졌다.**
    방어용으로 남기기로 한 규칙이니 가드도 남긴다 — 없으면 다음 사람이
    "쓰이지 않는다" 며 지운다.
    """
    t = "당분기 중 회사가 인식한 손상차손은 아래와 같다.(단위 : 백만원)"
    assert not T.is_unit_table(_fake_table(t)), "마침표로 끝나는 본문이 단위 표로 잡혔다"


@pytest.mark.parametrize("text", [
    "(3) 당기말 현재 연결실체의 연간 온실가스 배출량 추정치는 1,657,664(단위: tCO2-eQ)입니다.",
    "(3) 당반기말 현재 당사의 연간 온실가스 배출량 추정치는 1,236,210(단위: tCO2-eQ)입니다.",
])
def test_sentence_end_after_the_unit_notation(text):
    """**종결어미가 단위 표기 뒤에 오는 형태.** 앞만 보면 못 잡는다.

    앞부분은 `...추정치는 1,657,664` 로 끝나 문장 종결이 아니다. 전수에서 6건인데,
    전부 온실가스 배출량 문장이다. 앞만 보던 때는 이게 단위 표가 되어 문장이
    청크에서 사라졌다.
    """
    assert not T.is_unit_table(_fake_table(text)), f"후치 종결 본문이 단위 표로 잡혔다: {text}"


def test_trailing_period_unit_table_survives():
    """뒤쪽은 **종결어미만** 본다. 마침표까지 보면 이게 죽는다.

    `_ENDS_AFTER` 에 `[.。]\\s*$` 대안을 넣으면 이 표를 잃는다. 앞쪽 규칙과
    비대칭인 이유가 이것이다.
    """
    assert T.is_unit_table(_fake_table("[2025년 상반기] (단위 : 백만원).")), \
        "마침표가 붙은 진짜 단위 표를 잃었다"


def test_shell_table_is_not_a_unit_table():
    """**껍데기 표.** 직계로는 1행 1셀인데 그 셀 안에 표가 들어 있다.

    `single_cell` 이 행은 `own_rows`, 셀은 `tbl.iter()` 로 세는 비대칭이 이걸
    막는다. 셀을 직계로만 세면 바깥 `TD` 하나가 잡혀 **문서 한 덩어리가 통째로
    단위 표로 삼켜진다.** docstring 이 경고하는 상황인데 가드가 없었다 —
    `.//TR/*` 로 바꾸는 뮤테이션이 통과했다.
    """
    from lxml import etree
    shell = etree.fromstring(
        "<TABLE><TR><TD>(단위 : 백만원)"
        "<TABLE><TR><TD>매출액</TD></TR></TABLE>"
        "</TD></TR></TABLE>")
    # 바깥 행의 **직계** 셀은 1개다. 여기 속으면 안 된다.
    outer = T.own_rows(shell)[0]
    direct = [x for x in outer if isinstance(x.tag, str) and x.tag in T.CELL_TAGS]
    assert len(direct) == 1, "이 표본은 직계 1셀이어야 의미가 있다"
    assert T.single_cell(shell) is None, "껍데기 표에서 셀 하나를 돌려줬다"
    assert not T.is_unit_table(shell), "껍데기 표가 단위 표로 잡혔다"


def test_nested_row_does_not_break_single_row_check():
    """행을 `.//TR` 로 세면 **중첩 표의 행까지 세어** 1행 판정이 깨진다.

    코퍼스에서 이 차이로 늘어난 검출은 0건이다(그래서 뮤테이션이 안 잡혔다).
    그래도 원리적으로 깨지는 자리라 `own_rows` 를 쓰기로 했으니, 그 이유를
    실행 가능한 형태로 남긴다. 셀이 없는 중첩 행이면 전체 셀 수는 여전히 1이다.
    """
    from lxml import etree
    t = etree.fromstring(
        "<TABLE><TR><TD>[2025년 상반기] (단위 : 백만원)"
        "<TABLE><TR></TR></TABLE></TD></TR></TABLE>")
    assert len(t.findall(".//TR")) == 2, "이 표본은 .//TR 이 2여야 의미가 있다"
    assert len(T.own_rows(t)) == 1
    assert T.is_unit_table(t), "중첩 행 때문에 진짜 단위 표를 놓쳤다"


def test_note_prefix_goes_to_notes_not_unit():
    """`※` 로 시작하면 각주다. 단위가 섞여 있어도 각주로 보낸다.

    단위 표로 잡으면 그 문장이 사라지고, 각주로 보내면 `notes` 에 보존된다.
    배율은 `blocks_from_section` 이 따로 챙긴다.
    """
    t = _fake_table("※ 전체 수출 중 반도체 비중 (단위: 백만 USD, %)")
    assert not T.is_unit_table(t)
    assert T.is_note_table(t)


# ------------------------------------------------- 별칭 파생 순서가 빌드를 결정한다
def test_alias_variants_order_is_stable_and_prefers_the_original():
    """**`set` 을 돌려주면 빌드가 비결정적이 된다.** 실제로 그랬다.

    파생 표기 여럿이 **같은 `alias_key` 로 접힌다** — `'Hyundai-Rotem Co.'` 와
    `'Hyundai-RotemCo.'` 는 키가 둘 다 `hyundai-rotemco.` 다. 적재부가
    `seen.setdefault((alias_key, corp_code), r)` 로 **먼저 온 것을 남기는데**,
    `set` 순회는 파이썬 문자열 해시가 프로세스마다 달라 매번 바뀐다.

    같은 커밋·같은 입력으로 두 번 빌드해 확인했다 — 368행 중 **5행이 갈렸다.**
    `companies`·`documents` 는 두 번 다 같았고, 고친 뒤 세 번 돌려 전부 같다.

    **`corp_code` 매핑은 안 바뀌므로 조회 결과가 달라지지는 않는다.** 그래서
    눈에 안 띄었다. 그래도 **"같은 코드가 같은 산출물을 낸다" 가 제출 요건의
    재현성 주장**이라 고쳐야 한다.

    이 테스트는 두 가지를 건다 — **순서가 있는 자료형인가**, 그리고 **원본
    표기가 파생보다 앞서는가**(사람이 읽는 값이 남아야 한다).
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "build_db", ROOT / "preprocessing" / "10_build_db.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # **실제로 갈렸던 입력을 쓴다.** 'Hyundai-Rotem Co.' 로 잡았다가 바꿨다 —
    # 그 문자열은 `despace_chars` 도 `strip_legal` 도 안 건드려서 파생이 하나뿐이고,
    # 순서를 뒤집는 뮤테이션이 안 걸린다(확인했다). 접히는 짝이 나오는 입력이라야
    # 이 테스트가 일한다.
    got = mod.alias_variants("JYP Ent")
    assert isinstance(got, list), (
        "set 을 돌려주면 순회 순서가 프로세스마다 달라져 빌드가 비결정적이 된다")
    assert got == ["JYP Ent", "JYPEnt"], (
        f"원본 표기가 먼저여야 한다 — 지금 {got}")

    from lib.text import alias_key
    assert len({alias_key(v) for v in got}) == 1, (
        f"같은 키로 접히지 않으면 이 테스트가 겨누는 상황이 아니다 — {got}")
