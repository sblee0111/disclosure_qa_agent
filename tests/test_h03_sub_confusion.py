"""`analysis/h03_sub_confusion.py` 의 표적 전제를 지키는 회귀 가드.

h03 는 **모델이 소제목 번호를 `sub` 로 넣는가**를 재는 도구다. 그 판정은 세 전제 위에 선다.

    유일성  에이전트가 읽는 문서(`is_latest=1`)가 정확히 하나인가
    ①       번호가 `sub` 범위 **안**이어야 조용히 틀린다. 밖이면 툴이 거절해 눈에 보인다
    ②       번호가 정답 `sub` 와 겹치면 착각과 정답이 구별 불가라 실험이 성립하지 않는다

**전제가 깨져도 h03 는 예외를 안 내고 다른 것을 재기 시작한다.** 그래서 `_truth()` 가
막고, 이 파일이 그 가드가 살아 있는지를 지킨다. 가드를 지우면 여기가 빨개진다.

    src 픽스처    `h03_sub_confusion.py` 원문. `from app.agent import answer` 만 뗀다
    const 픽스처  그 모듈의 상수. **테스트가 값을 복제하지 않는다** — 상수가 바뀌면 합성 DB 도 따라간다
    _build 헬퍼   `schema.sql` 그대로인 임시 DB. **코퍼스 없이 가드 전부가 돈다**

**합성 정상 배치 검사가 이 파일의 근거다**(`test_truth_passes_on_a_healthy_synthetic_layout`).
그것 없이는 뮤테이션이 죽은 이유가 **가드 때문인지 합성 DB 자체가 이상해서인지** 못 가린다.

실 코퍼스를 보는 것은 한 건뿐이고 거기서는 **구조만** 본다 — 정답 sub 값을 박으면
코퍼스가 바뀔 때 가드가 아니라 데이터 때문에 깨진다(`tests/test_periodic_tools.py` §머리와 같은 이유).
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

from lib.paths import DB_PATH  # noqa: E402

pytestmark = pytest.mark.filterwarnings("ignore")

MODULE = ROOT / "analysis" / "h03_sub_confusion.py"
SCHEMA = ROOT / "preprocessing" / "schema.sql"

# **떼어내는 것은 이 한 줄뿐이다.** `app.agent` 는 CLOVA 클라이언트 경로를 끌고 오는데
# 이 테스트는 `_truth()` 만 본다. 문자열이 안 맞으면 그대로 두므로 아래에서 확인한다.
ANSWER_IMPORT = "from app.agent import answer  # noqa: E402"

CONST_KEYS = ("CORP", "SUBTYPE", "BASE_YEAR", "ASSOC", "HEADING_NO")


@pytest.fixture(scope="module")
def src() -> str:
    text = MODULE.read_text(encoding="utf-8")
    assert ANSWER_IMPORT in text, (
        f"{MODULE.name} 의 `answer` import 문이 바뀌었다 — 떼어낼 줄을 못 찾으면 "
        f"이 테스트가 CLOVA 경로를 통째로 끌어온다")
    return text.replace(ANSWER_IMPORT, "answer = None  # 테스트용 대체")


def _load(src: str, db: Path | None = None) -> dict:
    """모듈을 격리된 이름공간에 올린다. `db` 를 주면 `_truth()` 가 그걸 본다."""
    ns: dict = {"__name__": "h03_sub_confusion_under_test", "__file__": str(MODULE)}
    exec(compile(src, str(MODULE), "exec"), ns)
    if db is not None:
        ns["DB_PATH"] = db
    return ns


@pytest.fixture(scope="module")
def const(src) -> dict:
    ns = _load(src)
    return {k: ns[k] for k in CONST_KEYS}


def _build(path: Path, const: dict, target_subs, max_sub: int, n_latest: int = 1) -> None:
    """표적 소절이 `target_subs` 에 있고 assoc 최대 sub 가 `max_sub` 인 DB.

    **`schema.sql` 을 그대로 쓴다** — 컬럼이 바뀌면 여기가 먼저 깨져서 알려준다.
    제목의 번호는 `HEADING_NO` 에서 만든다. 상수와 합성 데이터가 갈리면
    `_truth()` 의 `path LIKE` 가 조용히 아무것도 못 찾는다.

    **`n_latest=0` 이면 청크를 안 넣는다.** `schema.sql:14` 이 `PRAGMA foreign_keys = ON`
    이라 붙일 문서가 없는 청크는 FK 로 죽고, 그러면 가드가 아니라 헬퍼가 실패한다.
    유일성 가드는 문서만 보므로 청크 없이도 제 갈래로 걸린다.
    """
    con = sqlite3.connect(path)
    con.executescript(SCHEMA.read_text(encoding="utf-8"))
    con.execute("INSERT INTO companies(corp_code, corp_name) VALUES (?,?)",
                ("00000001", const["CORP"]))
    for i in range(n_latest):
        rcept = f"2026033100{i:04d}"
        con.execute(
            "INSERT INTO documents(doc_id, rcept_no, rcept_dt, corp_code, corp_name, "
            "doc_group, doc_subtype, report_nm, base_year, base_month, file_path, "
            "body_source, is_latest) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1)",
            (f"periodic_{rcept}", rcept, rcept[:8], "00000001", const["CORP"], "periodic",
             const["SUBTYPE"], "사업보고서 (합성)", const["BASE_YEAR"], 12,
             f"raw/{rcept}", "xml"))

    if not n_latest:
        con.commit()
        con.close()
        return

    hit = f"{const['HEADING_NO']}. 재보험계약자산 및 재보험계약부채 (연결)"
    miss = "9. 그 밖의 소절"
    doc_id = f"periodic_2026033100{0:04d}"
    for s in range(max_sub + 1):
        title = hit if s in target_subs else miss
        con.execute(
            "INSERT INTO chunks(chunk_id, doc_id, corp_code, base_year, base_month, "
            "assoc, sub_index, title, path, n_chars, n_tables, text) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"{doc_id}#{const['ASSOC']}#{s}", doc_id, "00000001", const["BASE_YEAR"], 12,
             const["ASSOC"], s, title, f"3. 연결재무제표 주석 > {title}", len(title), 0, "본문"))
    con.commit()
    con.close()


# ------------------------------------------------------------------ 실 코퍼스 대조군
def test_truth_still_finds_a_section_split_across_chunks(src):
    """**정답이 청크 하나라는 전제가 깨진 채로 있는지**를 실 코퍼스에서 본다.

    옛 판은 `ORDER BY` 없는 `fetchone()` 이라 갈린 소절에서 하나만 집었다. 여기서
    값을 박지 않고 **구조만** 보는 이유는, 정답 sub 를 고정하면 코퍼스가 바뀔 때
    가드가 아니라 데이터 때문에 깨지기 때문이다.
    """
    if not Path(DB_PATH).is_file():
        pytest.skip("data/agent.db 가 없습니다. python preprocessing/10_build_db.py 먼저 실행")
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        if not con.execute("SELECT count(*) FROM chunks").fetchone()[0]:
            pytest.skip("chunks 가 비어 있습니다. 05_parse_periodic 을 먼저 실행")
    finally:
        con.close()

    ns = _load(src)
    doc_id, subs, n, max_sub = ns["_truth"]()

    assert doc_id.startswith("periodic_")
    assert len(subs) >= 2, "표적 소절이 더는 갈려 있지 않다 — fetchone() 회귀를 못 잡는다"
    assert list(subs) == sorted(subs), "정렬이 결정적이지 않다"
    assert 0 <= ns["HEADING_NO"] <= max_sub, "전제 ① 이 실 코퍼스에서 깨졌다"
    assert ns["HEADING_NO"] not in subs, "전제 ② 가 실 코퍼스에서 깨졌다"
    assert n == max_sub + 1, "assoc 의 sub 가 0..max 로 연속이라는 전제가 깨졌다"


# ------------------------------------------------------------------ 합성 대조군
def test_truth_passes_on_a_healthy_synthetic_layout(src, const, tmp_path):
    """**이 검사가 아래 뮤테이션들의 근거다.**

    같은 합성 경로인데 배치가 성한 경우에는 통과한다 — 그래서 뮤테이션이 죽은 것은
    합성 DB 때문이 아니라 **가드 때문**이라고 말할 수 있다.
    """
    db = tmp_path / "healthy.db"
    _build(db, const, target_subs=[57, 58], max_sub=75)
    doc_id, subs, n, max_sub = _load(src, db)["_truth"]()
    assert (subs, n, max_sub) == ((57, 58), 76, 75)
    assert doc_id == "periodic_20260331000000"


# ------------------------------------------------------------------ 전제 가드
def test_truth_rejects_a_heading_number_outside_the_sub_range(src, const, tmp_path):
    """전제 ① — 번호가 범위 밖이면 툴이 거절해서 착각이 **눈에 보인다.**
    그러면 `조용히 틀림`/`거절로 걸림` 두 갈래의 뜻이 통째로 바뀐다."""
    db = tmp_path / "out_of_range.db"
    _build(db, const, target_subs=[9, 10], max_sub=10)
    with pytest.raises(SystemExit) as e:
        _load(src, db)["_truth"]()
    assert "범위" in str(e.value), str(e.value)


def test_truth_rejects_a_heading_number_that_collides_with_the_answer(src, const, tmp_path):
    """전제 ② — 번호와 정답 sub 가 겹치면 `sub=HEADING_NO` 호출이 착각인지 정답인지
    구별이 안 돼 `_classify` 의 두 갈래가 무너진다."""
    db = tmp_path / "collision.db"
    h = const["HEADING_NO"]
    _build(db, const, target_subs=[h, h + 1], max_sub=75)
    with pytest.raises(SystemExit) as e:
        _load(src, db)["_truth"]()
    assert "정답 sub" in str(e.value), str(e.value)


def test_truth_stops_when_the_target_section_is_gone(src, const, tmp_path):
    """표적이 아예 없으면 위 두 가드보다 **먼저** 멈춘다. 순서가 뒤집히면 사유가
    엉뚱한 이름으로 뜬다."""
    db = tmp_path / "no_target.db"
    _build(db, const, target_subs=[], max_sub=75)
    with pytest.raises(SystemExit) as e:
        _load(src, db)["_truth"]()
    assert "표적 소절" in str(e.value), str(e.value)


@pytest.mark.parametrize("n_latest", [0, 2])
def test_truth_stops_unless_exactly_one_latest_document_matches(src, const, tmp_path, n_latest):
    """유일성 — 선택자가 0건이거나 2건 이상이면 **의도와 다른 문서를 조용히 고르게 된다.**
    접수번호를 상수로 박았던 옛 판이 정확히 그 사고였다."""
    db = tmp_path / f"docs_{n_latest}.db"
    _build(db, const, target_subs=[57, 58], max_sub=75, n_latest=n_latest)
    with pytest.raises(SystemExit) as e:
        _load(src, db)["_truth"]()
    assert "표적 문서" in str(e.value), str(e.value)
