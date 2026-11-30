"""에이전트가 부르는 툴.

레퍼런스 아키텍처의 7개 중 3개다. 나머지 4개(`list_filings` · `list_sections`
· `read_section` · `search_chunks`)는 정기공시 청크 위에서 도는 것들이라
`chunks` 적재 뒤에 붙는다.

    resolve_company   기업명 -> corp_code          내부 툴의 입구(모델에는 미노출)
    query_events      정형 이벤트 조회             is_latest=1 기본
    get_history       정정 체인 전체               is_latest 를 무시하는 유일한 툴

**툴은 예외를 던지지 않는다.** 실패도 `{"ok": false, "reason": ...}` 로 돌려준다.
에이전트가 그 이유를 사용자에게 옮겨야 하기 때문이다 (평가지표 ⑦).

`TOOL_SPECS` 는 HCX function calling 에 그대로 넣는 스키마다. 실제 배선은
에이전트 루프 쪽에서 한다 — 루프는 공동 소유라 여기서 건드리지 않는다.

    from app.tools import call, TOOL_SPECS
    call("resolve_company", name="현대차")
"""

from __future__ import annotations

from typing import Any

from .get_history import SPEC as _HISTORY_SPEC
from .get_history import get_history
from .list_filings import SPEC as _FILINGS_SPEC
from .list_filings import list_filings
from .list_sections import SPEC as _SECTIONS_SPEC
from .list_sections import list_sections
from .query_events import SPEC as _EVENTS_SPEC
from .query_events import query_events
from .read_section import SPEC as _READ_SPEC
from .read_section import read_section
from .resolve_company import resolve_company
from .search_chunks import SPEC as _SEARCH_SPEC
from .search_chunks import search_chunks

REGISTRY = {
    "resolve_company": resolve_company,
    "query_events": query_events,
    "get_history": get_history,
    "list_filings": list_filings,
    "list_sections": list_sections,
    "read_section": read_section,
    "search_chunks": search_chunks,
}

# `resolve_company`는 REGISTRY에 남겨 내부 호출·직접 호출 계약을 지키되 모델의
# 도구 목록에서는 뺀다. 6문항×2팔×5회에서 40009 사망이 20/30 -> 0/30이었다.
#
# **★`resolve_company.SPEC` 은 지운 게 아니라 여기서 안 쓸 뿐이다★** — 모듈에
# 그대로 있고, `tests/test_tool_contract.py` 가 그것을 따로 import 해서
# **일곱 전부의 `SPEC` ↔ 시그니처를 잰다.** 노출을 끊은 것이지 계약이 아니다.
#
# **여기에 되돌려 넣지 마라** — 그게 `40009` 를 되살리는 한 줄이다
# (`analysis/evidence/resolve_tool_ab_20260904.md`).
TOOL_SPECS = [_EVENTS_SPEC, _HISTORY_SPEC,
              _FILINGS_SPEC, _SECTIONS_SPEC, _READ_SPEC, _SEARCH_SPEC]

__all__ = ["REGISTRY", "TOOL_SPECS", "call", "get_history", "query_events", "resolve_company"]


def call(tool: str, /, **kwargs: Any) -> dict[str, Any]:
    """이름으로 부른다. 모델이 없는 툴을 지어내도 죽지 않게 한다.

    첫 인자는 **위치 전용**이다. `resolve_company` 의 인자가 `name` 이라
    키워드로 두면 `call("resolve_company", name="현대차")` 가 충돌한다.
    """
    fn = REGISTRY.get(tool)
    if fn is None:
        return {"ok": False, "reason": f"'{tool}' 툴은 없습니다.",
                "available": sorted(REGISTRY)}
    try:
        return fn(**kwargs)
    except TypeError as e:
        return {"ok": False, "reason": f"인자가 맞지 않습니다: {e}"}
    except Exception as e:
        # **툴은 예외를 던지지 않는다** (`docs/architecture.md`). 계약이 문서에만
        # 있고 코드가 안 지키고 있었다.
        #
        # 예외가 올라가면 `answer()` 바깥 try/except 가 받아 NO_ANSWER 를 내고
        # **그 문항을 통째로 잃는다.** 이유를 돌려주면 모델이 제대로 된 한계
        # 고지를 쓸 수 있고(지표 ⑦) think_trace 에도 이유가 남는다.
        #
        # SQLite 잠김·디스크 이슈·예상 못 한 행 — 평가 중에 물릴 자리가 실제로 있다.
        return {"ok": False,
                "reason": f"{tool} 실행 중 오류: {type(e).__name__}: {e}"}
