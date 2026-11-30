"""수집 구간 상수가 **DB 실측과 어긋나면 빨개진다.**

이 값이 틀리면 도구가 모델에게 틀린 범위를 말하고, 모델은 범위 밖 질의를
**"범위 안인데 0건"** 으로 읽어 **"그런 공시가 없다"** 로 간다. `agent-policy.md`
가 금지한 답이고 평가지표 ④·⑦ 에 동시에 걸린다.

실제로 그랬다 (A 발견, 2026-08-26) — `CORPUS_END` 가 `20260630` 하나였는데
**어느 종류의 상한도 아니었다.** 정형 3종은 2026-03 에서 끝난다.

값을 손으로 적어두는 대신 **DB 에서 읽어 대조한다.** 코퍼스가 바뀌면 여기가
먼저 빨개져서, 도구 문면만 옛 값으로 남는 일이 안 생긴다.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from lib.paths import DB_PATH  # noqa: E402

pytestmark = pytest.mark.skipif(not Path(DB_PATH).is_file(), reason="agent.db 가 없다")


def _db_bounds() -> dict[str, tuple[str, str]]:
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    return {
        g: (lo, hi)
        for g, lo, hi in con.execute(
            "SELECT doc_group, min(rcept_dt), max(rcept_dt) FROM documents GROUP BY doc_group"
        )
    }


def test_corpus_bounds_match_db():
    from app.tools._common import CORPUS_BOUNDS

    db = _db_bounds()
    assert CORPUS_BOUNDS == db, (
        "수집 구간 상수가 DB 와 다르다\n"
        f"  상수 {CORPUS_BOUNDS}\n  DB   {db}"
    )


def test_corpus_range_narrows_to_the_groups_asked():
    """**전체 구간을 돌려주면 안 뒤진 종류의 상한이 딸려 나간다.**"""
    from app.tools._common import CORPUS_END, corpus_range

    lo, hi = corpus_range("exchange", "major", "holding")
    assert hi < CORPUS_END, (
        f"정형 3종 상한 {hi} 이 전체 상한 {CORPUS_END} 과 같다 — 좁혀지지 않았다"
    )
    assert corpus_range("periodic")[1] == CORPUS_END


def test_query_events_reports_the_structured_range_only():
    """0건 안내가 **정기공시 상한을 말하면 안 된다.**"""
    from app.tools._common import CORPUS_BOUNDS
    from app.tools.query_events import query_events

    r = query_events(company="LG에너지솔루션", category="계약", date_from="2026-04-01",
                     date_to="2026-06-30")
    assert r.get("total", 0) == 0, "이 구간에 정형 공시가 생겼다 — 상수를 다시 볼 것"
    # 0건 안내는 `note` 로 나간다 (`reason` 은 실패 갈래다)
    reason = (r.get("note") or "") + (r.get("reason") or "")
    periodic_hi = CORPUS_BOUNDS["periodic"][1]
    assert periodic_hi not in reason, (
        f"0건 안내가 정기공시 상한 {periodic_hi} 을 말한다 — 모델이 범위 안으로 읽는다\n  {reason}"
    )
    assert CORPUS_BOUNDS["exchange"][1] in reason, f"정형 상한이 안 적혔다\n  {reason}"


def test_list_filings_reports_the_periodic_range_only():
    """0건 안내가 **정형 3종의 넓은 하한을 말하면 안 된다.**

    위 `query_events` 와 반대 방향이다. 거기는 정기공시의 넓은 **상한**이 딸려
    나가는 것을 막고, 여기는 정형 3종의 넓은 **하한**이 딸려 나가는 것을 막는다 —
    정기공시는 2023년 1분기 보고서가 5월에 접수돼 하한이 넉 달 늦다. 그 넉 달을
    "범위 안" 으로 말하면 그 구간 질의에서 모델이 "없다" 로 간다.
    **값은 여기 안 적는다** — 전부 `CORPUS_BOUNDS` 에서 읽는다.

    **모듈에서 직접 꺼낸다** — `app.tools.list_filings` 는 패키지가 같은 이름의
    함수로 덮어써서 `from app.tools import list_filings` 로는 모듈이 안 온다.
    """
    from app.tools._common import CORPUS_BOUNDS, CORPUS_START
    from app.tools.list_filings import _LF_HI, _LF_LO, list_filings

    assert (_LF_LO, _LF_HI) == CORPUS_BOUNDS["periodic"]
    assert _LF_LO > CORPUS_START, f"하한 {_LF_LO} 이 전체 하한과 같다 — 좁혀지지 않았다"

    # 2026 회계연도 사업보고서는 2027-03 에 접수되므로 이 코퍼스에 있을 수 없다.
    # 연도·유형이 각각 어휘에는 있고 **조합만** 0건이라 `_empty_note` 의 마지막
    # 갈래(수집 범위를 말하는 자리)를 탄다. 앞 두 갈래는 범위를 안 말한다.
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    r = list_filings(base_year=2026, doc_subtype="annual", con=con)
    assert r.get("total", 0) == 0, "2026 회계연도 사업보고서가 생겼다 — 케이스를 다시 볼 것"
    note = r.get("note") or ""
    assert CORPUS_START not in note, (
        f"0건 안내가 전체 하한 {CORPUS_START} 을 말한다 — 정기공시는 {_LF_LO} 부터다\n  {note}"
    )
    assert _LF_LO in note, f"정기공시 하한이 안 적혔다\n  {note}"


def test_get_history_reports_the_chain_group_range():
    """체인 한계 고지가 **합집합 하한을 말하면 거짓말이 된다.**

    정기공시 체인에서 원본이 2023-03 접수면 합집합 하한(`20230102`) **이후**인데도
    "수집 시작일 이전이라 없다" 고 말하게 된다. 정기공시 하한은 넉 달 늦다.
    **값은 여기 안 적는다** — 전부 `CORPUS_BOUNDS` 에서 읽는다.
    """
    from app.tools._common import CORPUS_BOUNDS, CORPUS_START
    from app.tools.get_history import get_history

    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    row = con.execute(
        "SELECT d.rcept_no FROM corrections cr JOIN documents d ON d.rcept_no = cr.rcept_no "
        "WHERE cr.chain_root_available = 0 AND d.doc_group = 'periodic' LIMIT 1"
    ).fetchone()
    if row is None:
        pytest.skip("루트가 코퍼스 밖인 정기공시 체인이 없다")

    lo = CORPUS_BOUNDS["periodic"][0]
    line = next((s for s in (get_history(row["rcept_no"]).get("limitations") or [])
                 if "수집 시작일" in s), None)
    assert line, "체인 한계 고지가 안 나왔다"
    want = f"{lo[:4]}-{lo[4:6]}-{lo[6:]}"
    assert want in line, f"정기공시 하한 {want} 이 안 적혔다\n  {line}"
    bad = f"{CORPUS_START[:4]}-{CORPUS_START[4:6]}-{CORPUS_START[6:]}"
    assert bad not in line, f"합집합 하한 {bad} 을 말한다 — 정기공시 체인에서 거짓이다\n  {line}"


def test_get_history_unknown_rcept_no_lists_every_window():
    """종류를 모르는 자리에서는 **하한 하나만 주면 상한 밖을 못 가른다.**"""
    from app.tools._common import CORPUS_BOUNDS
    from app.tools.get_history import get_history

    reason = get_history("99999999999999").get("reason") or ""
    for grp, (lo, hi) in CORPUS_BOUNDS.items():
        assert lo in reason and hi in reason, f"{grp} 구간이 안 적혔다\n  {reason}"
