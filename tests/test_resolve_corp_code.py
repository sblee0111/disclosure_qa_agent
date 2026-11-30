"""**`resolve_company` 가 자기가 발급한 `corp_code` 를 되받는다.**

SPEC 이 `company: "기업명 또는 corp_code"` 라고 약속하는데 **안 지키고 있었다.**
그래서 이런 일이 났다 (2026-08-27 실측, 60문항 세트).

    [1] resolve_company({"name": "HMM"}) -> ok=True   corp_code=00164645
    [2] query_events({"company": "00164645", ...})    -> ★ok=False★
        "'00164645' 은 코퍼스에 없습니다"

모델은 그 문장을 그대로 옮겨 **"현대오토에버는 코퍼스에 포함되지 않은 70개 기업
중 하나입니다"** 라고 답했다. **존재하는 기업을 없다고 하는 거짓말**이고 지표
④·⑦ 을 동시에 깎는다. `largest_deal` 오답 2건이 전부 이 경로였다.

**모델 행동이 잘못된 게 아니다** — 코드를 받아 다음 툴에 넘기는 것은 우리가
SPEC 에 적어둔 사용법이다. **계약을 코드가 안 지켰다.**
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from lib.paths import DB_PATH  # noqa: E402

pytestmark = pytest.mark.skipif(not Path(DB_PATH).is_file(), reason="agent.db 가 없다")

NAMES = ["HMM", "현대오토에버", "삼성전자", "KB금융"]


@pytest.mark.parametrize("name", NAMES)
def test_resolve_accepts_its_own_corp_code(name):
    from app.tools.resolve_company import resolve_company

    first = resolve_company(name)
    assert first.get("ok"), f"{name} 을 못 찾았다"
    code = first["corp_code"]

    again = resolve_company(code)
    assert again.get("ok"), (
        f"자기가 발급한 corp_code {code} 를 되받지 못했다 — SPEC 이 약속한 계약이다\n"
        f"  {again.get('reason')}"
    )
    assert again["corp_code"] == code
    assert again.get("matched_by") == "corp_code"


@pytest.mark.parametrize("name", NAMES)
def test_query_events_accepts_corp_code(name):
    """**다음 툴로 넘겼을 때가 진짜 경로다.**"""
    from app.tools.query_events import query_events
    from app.tools.resolve_company import resolve_company

    code = resolve_company(name)["corp_code"]
    by_code = query_events(company=code, limit=1)
    by_name = query_events(company=name, limit=1)
    assert by_code.get("ok"), f"corp_code 로 부르면 실패한다\n  {by_code.get('reason')}"
    assert by_code.get("total") == by_name.get("total"), (
        f"이름과 코드의 결과가 다르다: {by_name.get('total')} vs {by_code.get('total')}")


def test_unknown_corp_code_says_so_without_guessing():
    """**8자리 숫자인데 없으면 별칭 탐색으로 안 넘긴다.** 엉뚱한 부분일치를 막는다."""
    from app.tools.resolve_company import resolve_company

    r = resolve_company("99999999")
    assert not r.get("ok")
    assert "corp_code" in (r.get("reason") or ""), r.get("reason")
