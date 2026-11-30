"""테스트 전체에 거는 안전장치.

`tests/test_tools.py` 안에 두면 그 파일만 덮는다. 툴을 부르는 테스트는
`test_api_contract.py` 에도 `test_goldset_answers.py` 에도 있다.
"""

from __future__ import annotations

import gc
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "preprocessing"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from lib.paths import DB_PATH  # noqa: E402


@pytest.fixture(autouse=True)
def _no_accidental_db(request):
    """**테스트가 빈 `agent.db` 를 만들면 안 된다.**

    `sqlite3.connect` 는 없는 파일을 **생성한다.** `con` 픽스처 없이 툴을 부르면
    빈 DB 가 생기고, 뒤따르는 테스트가 skip 대신 `no such table` 에러가 된다.

    실제로 밟았다. 증상이 "내 테스트 1 failed" 가 아니라 **무관해 보이는
    18 errors** 로 나타나서 원인을 찾는 데 두 라운드를 썼다.

    `con` 픽스처는 그걸 막지만, **"DB 를 만지는 테스트는 `con` 을 받아야
    한다" 는 규칙 자체는 아무것도 강제하지 않는다.** 다음에 누가 픽스처 없이
    툴을 부르면 같은 일이 반복된다.

    이건 실수를 막는 게 아니라 **실수가 제 이름으로 드러나게** 한다.
    `ARG_ERRORS` 표가 "검증은 `connect` 위" 를 못 박은 것과 같은 층위다.

    만들어진 빈 DB 는 지운다. 안 지우면 **다음 실행이 조용히 오염된 상태로
    시작한다** — 파일이 있으니 `con` 픽스처가 skip 하지 않는다.

    **함수 스코프인 것이 요점이다.** 세션 스코프로 뒀더니 teardown 이 전부
    끝난 뒤에 돌아서, 막으려던 오염이 이미 다 일어난 다음이었다.

        session   19 errors + 마지막 테스트 이름에 실패가 매달림
        function  19 skips  + **범인 이름이 뜬다**

    매 테스트 teardown 에서 지우니 다음 테스트는 DB 없는 정상 상태로 시작하고
    `con` 픽스처가 제대로 skip 한다. 오염이 전파되지 않는다. 비용은 테스트당
    `stat()` 한 번이고 `gc.collect()` 는 실패 경로에서만 돈다.
    """
    existed = Path(DB_PATH).is_file()
    yield
    if existed or not Path(DB_PATH).is_file():
        return

    # **삭제가 실패해도 실패는 보고한다.** Windows 는 열린 sqlite 연결이 파일을
    # 잠근다. `con` 픽스처가 에러로 죽으면 teardown 이 안 돌아 연결이 남는데,
    # 그때 unlink 가 PermissionError 를 내고 **그 예외가 pytest.fail 을 가로챈다.**
    # 그러면 원인이 또 엉뚱한 이름으로 뜬다 — 이 픽스처를 만든 이유가 그것이다.
    gc.collect()
    try:
        Path(DB_PATH).unlink()
        note = "지웠다"
    except OSError as e:
        note = f"지우지 못했다({type(e).__name__}) — **직접 지울 것**, 안 지우면 다음 실행이 조용히 오염된다"
    pytest.fail(f"{request.node.name} 이 빈 agent.db 를 만들었다 "
                f"— con 픽스처 없이 툴을 불렀다. {note}")
