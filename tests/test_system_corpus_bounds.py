"""SYSTEM 프롬프트의 수집 구간이 **DB 실측과 어긋나면 빨개진다.**

이 값이 틀리면 모델이 **"범위 안인데 0건" 으로 읽고 "그런 공시가 없다" 로 간다.**
`agent-policy.md` 가 금지한 답이고 평가지표 ④·⑦ 에 동시에 걸린다.

실제로 그랬다 — SYSTEM 이 상한을 `2026-06-30` 하나로 적어뒀는데 거래소공시는
`2026-03-31` 에서 끝난다. **2026년 4~6월 계약 질의가 그 구멍이다** (A 발견).

값을 손으로 적어두는 대신 **DB 에서 읽어 대조한다.** 코퍼스가 바뀌면 여기가
먼저 빨개져서, 프롬프트만 옛 값으로 남는 일이 안 생긴다.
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

# SYSTEM 문면의 종류 이름 -> DB 의 doc_group
GROUPS = {
    "거래소공시(계약·자기주식)": "exchange",
    "지분공시": "holding",
    "주요사항보고서": "major",
    "정기공시(사업·반기·분기)": "periodic",
}


def _fmt(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:]}"


@pytest.mark.skipif(not Path(DB_PATH).is_file(), reason="agent.db 가 없다")
def test_system_bounds_match_db():
    from app.agent import SYSTEM

    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    wrong = []
    for label, grp in GROUPS.items():
        lo, hi = con.execute(
            "SELECT min(rcept_dt), max(rcept_dt) FROM documents WHERE doc_group = ?",
            (grp,),
        ).fetchone()
        line = f"{label}"
        want = f"{_fmt(lo)} ~ {_fmt(hi)}"
        # 같은 줄에 종류 이름과 구간이 같이 있어야 한다
        for row in SYSTEM.splitlines():
            if line in row:
                if want not in row:
                    wrong.append(f"{label}: SYSTEM={row.strip()!r} DB={want}")
                break
        else:
            wrong.append(f"{label}: SYSTEM 에 그 줄이 없다 (DB={want})")
    assert not wrong, "SYSTEM 수집 구간이 DB 와 다르다:\n  " + "\n  ".join(wrong)


@pytest.mark.skipif(not Path(DB_PATH).is_file(), reason="agent.db 가 없다")
def test_no_single_lumped_upper_bound():
    """**상한을 하나로 뭉뚱그린 옛 문면이 돌아오면 빨개진다.**

    `2026-06-30` 은 어느 종류의 실제 상한도 아니다 — 정기공시가 `2026-06-19`,
    나머지 셋이 `2026-03-30`·`2026-03-31` 이다. 어디서 온 값인지 근거가 없다.
    """
    from app.agent import SYSTEM

    assert "2026-06-30" not in SYSTEM, (
        "SYSTEM 에 2026-06-30 이 남아 있다 — 어느 종류의 상한도 아니다"
    )
