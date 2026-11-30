"""툴 3개를 실제 DB 에 돌려 눈으로 확인한다.

    python -m app.tools

골드셋 질의와 함정 케이스를 함께 넣었다. 숫자가 눈에 보여야 회귀를 잡는다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.tools import call  # noqa: E402
from lib.paths import setup_stdout  # noqa: E402

setup_stdout()


def show(*args, **kw) -> dict:
    """show(설명, 툴이름, **인자). 툴 인자에 name 이 있어 위치인자로 받는다."""
    title, tool = args
    print(f"\n{'=' * 70}\n{title}\n  {tool}({', '.join(f'{k}={v!r}' for k, v in kw.items())})")
    r = call(tool, **kw)
    print(json.dumps(r, ensure_ascii=False, indent=2)[:1800])
    return r


def main() -> int:
    fail = 0

    # ------------------------------------------------------------ resolve
    r = show("통용명 -> 법인명", "resolve_company", name="현대차")
    if r.get("corp_name") != "현대자동차":
        print("  FAIL"); fail += 1

    r = show("영문 소문자", "resolve_company", name="naver")
    if not r.get("ok"):
        print("  FAIL"); fail += 1

    r = show("여럿에 걸리는 이름 — 되물어야 한다", "resolve_company", name="삼성")
    if r.get("ok") or not r.get("ambiguous"):
        print("  FAIL: 후보를 돌려줘야 한다"); fail += 1

    r = show("코퍼스 밖 기업 — '없다' 가 아니라 '범위 밖'", "resolve_company", name="쿠팡")
    if r.get("ok"):
        print("  FAIL"); fail += 1

    # ------------------------------------------------------------- events
    r = show("가장 큰 계약", "query_events", category="계약", order="amount_desc", limit=3)
    if not r.get("ok") or not r["events"]:
        print("  FAIL"); fail += 1
    else:
        top = r["events"][0]
        print(f"\n  -> 최대 계약 {top['corp_name']} {top['amount']['text']} ({top['rcept_no']})")

    r = show("기간 필터 — '2025' 는 그 해 전체", "query_events",
             company="삼성전자", date_from="2025", date_to="2025", limit=3)
    if not r.get("ok"):
        print("  FAIL"); fail += 1
    else:
        bad = [e for e in r["events"] if not (e.get("event_date") or e["rcept_dt"]).startswith("2025")]
        print(f"\n  -> 총 {r['total']}건, 2025년 밖 {len(bad)}건")
        if bad:
            print("  FAIL: 기간 밖이 섞였다"); fail += 1

    r = show("금액 하한 — 1조 이상 계약", "query_events",
             category="계약", amount_min=1_000_000_000_000, order="amount_desc", limit=3)
    if r.get("ok") and any(e["amount"]["won"] < 10 ** 12 for e in r["events"]):
        print("  FAIL: 하한 미만이 섞였다"); fail += 1

    r = show("기업을 못 정하면 조회하지 않는다", "query_events", company="없는회사이름")
    if r.get("ok"):
        print("  FAIL: 빈 결과 대신 실패를 돌려줘야 한다"); fail += 1

    # ------------------------------------------------------------ history
    r = show("최장 체인 (현대건설, 13단계)", "get_history", rcept_no="20260120800597", max_items=3)
    if not r.get("ok"):
        print("  FAIL"); fail += 1
    else:
        ch = r["chain"]
        print(f"\n  -> 체인 {ch['size']}건 / 정정 {ch['n_corrections']}건 / "
              f"루트 {ch['root_rcept_no']} / 분기 {ch['branched']}")
        print(f"     최신본 {r['latest_rcept_no']}")
        if ch["size"] < 14:
            print("  FAIL: 체인이 잘렸다"); fail += 1
        if not ch["branched"]:
            print("  주의: 이 체인은 분기가 있어야 한다"); fail += 1

    r = show("원본으로 물어도 같은 체인", "get_history", rcept_no="20230626800002", max_items=1)
    if r.get("ok") and r["chain"]["root_rcept_no"] != "20230626800002":
        print("  FAIL"); fail += 1

    r = show("대비표 없음 — 한계 고지", "get_history", rcept_no="20260619000667", max_items=2)
    if not r.get("limitations"):
        print("  FAIL: limitations 가 있어야 한다"); fail += 1

    r = show("없는 접수번호", "get_history", rcept_no="99999999999999")
    if r.get("ok"):
        print("  FAIL"); fail += 1

    r = show("없는 툴", "nope")
    if r.get("ok"):
        print("  FAIL"); fail += 1

    print(f"\n{'=' * 70}")
    print("검증 통과 — 실패 0건" if not fail else f"검증 실패 — {fail}건")
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
