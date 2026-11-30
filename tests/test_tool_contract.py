"""**등록된 모든 툴에 걸리는 계약.** 툴이 늘면 자동으로 검사 대상이 된다.

`tests/test_tools.py` 는 툴 셋을 이름으로 하나씩 검사한다. 그건 B 툴 3개를 위한
것이고, **A 의 4개가 `REGISTRY` 에 붙는 순간 검사가 안 늘어난다.** 새 툴마다
누가 테스트를 손으로 추가해야 하는 구조라, 안 하면 조용히 안 걸린다.

여기 있는 것들은 `REGISTRY` 를 순회하므로 **등록하는 것만으로 대상이 된다.**

    스키마 ↔ 시그니처   SPEC 이 선언한 인자를 함수가 실제로 받는가
    예외 계약           어떤 인자를 줘도 예외가 안 올라오는가
    기업 특정 실패       company 를 받는 툴이 company_lookup 을 돌려주는가

셋 다 **틀려도 테스트가 안 깨지고 동작만 조용히 틀어지는** 종류다.
"""

from __future__ import annotations

import inspect
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "preprocessing"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from app.tools import REGISTRY, TOOL_SPECS, call  # noqa: E402
from app.tools.resolve_company import SPEC as _RESOLVE_SPEC  # noqa: E402
from lib.paths import DB_PATH  # noqa: E402

# **★모델에 노출된 여섯이 아니라 일곱 전부를 잰다★** (2026-09-04).
#
# `abeee56` 이 `resolve_company` 를 `TOOL_SPECS` 에서 빼면서 이 표를
# `TOOL_SPECS` 로 만들었더니 **`resolve_company` 의 `SPEC` ↔ 시그니처 검사가
# 조용히 사라졌다.** 그 툴은 `REGISTRY` 에 남아 **내부·직접 호출로 여전히 돌고**,
# 스키마가 시그니처와 어긋나면 `call()` 이 `"인자가 맞지 않습니다"` 를 낸다.
# **노출을 끊은 것이지 계약을 끊은 게 아니다.**
SPEC_BY_NAME = {s["function"]["name"]: s
                for s in [*TOOL_SPECS, _RESOLVE_SPEC]}
EXPOSED = {s["function"]["name"] for s in TOOL_SPECS}


def test_spec_table_covers_every_registry_tool():
    """**표가 `REGISTRY` 전건을 덮어야 한다.**

    이 검사가 없으면 **툴을 `TOOL_SPECS` 에서 빼는 것만으로 그 툴의 계약 검사가
    사라진다** — 실제로 한 번 그렇게 사라졌다. 노출 여부와 계약 검사는 별개다.
    """
    assert set(SPEC_BY_NAME) == set(REGISTRY), \
        f"계약 검사에서 빠진 툴 {sorted(set(REGISTRY) - set(SPEC_BY_NAME))}"
    assert EXPOSED == set(REGISTRY) - {"resolve_company"}, \
        "모델에 노출되는 툴이 여섯이 아니다 — 40009 측정 전제가 깨졌다"

# `db`·`con` 은 테스트·내부 배선용이라 스키마에 없다. 모델이 줄 인자가 아니다.
INTERNAL = {"db", "con"}


def _params(fn):
    sig = inspect.signature(fn)
    return {n for n, p in sig.parameters.items()
            if n not in INTERNAL and p.kind is not inspect.Parameter.VAR_KEYWORD}


def _accepts_kwargs(fn):
    return any(p.kind is inspect.Parameter.VAR_KEYWORD
               for p in inspect.signature(fn).parameters.values())


@pytest.mark.parametrize("name", sorted(SPEC_BY_NAME))
def test_spec_params_match_the_function(name):
    """**SPEC 이 선언한 인자를 함수가 실제로 받아야 한다.**

    스키마에 `base_year` 라고 적어놓고 함수가 `year` 로 받으면, 모델은 스키마대로
    부르고 `call()` 은 `"인자가 맞지 않습니다"` 를 돌려준다. 모델은 그걸 보고
    인자를 고쳐 다시 부르는데, **스키마가 틀린 거라 몇 번을 고쳐도 안 맞는다.**
    스텝 예산만 태우고 그 문항을 잃는다.

    테스트도 배포도 안 깨진다 — 모델만 조용히 헤맨다.
    """
    fn = REGISTRY[name]
    spec = SPEC_BY_NAME.get(name)
    assert spec is not None, f"{name} 의 SPEC 을 못 찾았다"

    declared = set(spec["function"]["parameters"].get("properties", {}))
    if _accepts_kwargs(fn):
        pytest.skip(f"{name} 이 **kwargs 를 받아 시그니처로 검사할 수 없다")

    unknown = declared - _params(fn)
    assert not unknown, f"{name}: 스키마에 있는데 함수가 안 받는 인자 {sorted(unknown)}"

    required = set(spec["function"]["parameters"].get("required", []))
    assert required <= declared, \
        f"{name}: required 인데 properties 에 없다 {sorted(required - declared)}"


@pytest.mark.parametrize("name", sorted(REGISTRY))
def test_tool_never_raises(name):
    """**툴은 예외를 던지지 않는다** (`docs/architecture.md`).

    예외가 올라가면 `answer()` 바깥 try/except 가 받아 NO_ANSWER 를 내고
    **그 문항을 통째로 잃는다.** 모르는 인자·빈 값·타입 불일치 전부 확인한다.
    """
    for kwargs in ({}, {"없는인자": 1}, {"name": None}, {"limit": "숫자아님"}):
        r = call(name, **kwargs)
        assert isinstance(r, dict), f"{name}{kwargs} 가 dict 를 안 돌려줬다"
        assert "ok" in r, f"{name}{kwargs} 응답에 ok 가 없다"


def _db_ready() -> str:
    """기업 조회가 실제로 되는 DB 인가. 아니면 skip 사유를 돌려준다.

    **이 가드가 없어서 A 환경에서 오진을 냈다.** `sqlite3.connect` 는 파일이 없으면
    **빈 DB 를 새로 만든다** — 예외를 안 낸다. 그래서 `resolve_company` 가
    `no such table: company_aliases` 로 죽고, `call()` 이 그 예외를 잡아
    `{ok:false, reason}` 만 돌려준다. **`company_lookup` 이 빠진 것처럼 보인다.**

        DB 있음   keys = ['company_lookup', 'ok', 'reason']
        DB 없음   keys = ['ok', 'reason']            <- 계약 위반과 같은 모양

    툴은 멀쩡한데 테스트가 툴을 지목한다. 실제로 A 가 이 실패를 보고 자기 툴을
    고치려 했다 — **실패 메시지가 엉뚱한 곳을 가리키면 멀쩡한 코드를 고치게 된다.**
    """
    if not Path(DB_PATH).is_file():
        return "data/agent.db 가 없습니다"
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        n = con.execute("SELECT count(*) FROM company_aliases").fetchone()[0]
    except sqlite3.OperationalError as e:
        return f"company_aliases 를 못 읽습니다: {e}"
    finally:
        con.close()
    return "" if n else "company_aliases 가 비어 있습니다"


@pytest.mark.parametrize("name", sorted(REGISTRY))
def test_company_taking_tools_return_company_lookup(name):
    """**기업을 못 정하면 빈 결과가 아니라 `company_lookup` 을 돌려준다.**

    루프가 `agent.ambiguous_candidates()` 로 **최상위와 `company_lookup` 두 자리만**
    본다. 다른 키에 넣으면 §5 역질문이 그 툴에서 안 걸린다.

    **증상이 약해서 안 보인다** — 루프가 못 걸어도 모델이 알아서 되묻는 경우가
    많아 대체로 멀쩡해 보이고, 문구가 흔들릴 때만 깨진다. `query_events` 가
    며칠 그 상태였다.

    `company` 인자를 받는 툴에만 걸린다 — `list_filings` 도 받으니 붙는 순간
    대상이 된다.
    """
    fn = REGISTRY[name]
    if _accepts_kwargs(fn) or "company" not in _params(fn):
        pytest.skip(f"{name} 은 company 를 안 받는다")
    why = _db_ready()
    if why:
        pytest.skip(f"{why} — 기업 조회 계약은 DB 가 있어야 확인된다")

    r = call(name, company="세상에없는회사이름XYZ")
    assert r.get("ok") is not True, f"{name}: 없는 기업인데 성공으로 답했다"

    lookup = r.get("company_lookup")
    assert isinstance(lookup, dict), \
        f"{name}: company_lookup 이 없다 — 루프가 역질문을 못 건다. 받은 키 {sorted(r)}"
    assert lookup.get("ok") is not True


def _bool_params(spec) -> list[str]:
    props = spec["function"]["parameters"].get("properties", {})
    return [k for k, v in props.items() if v.get("type") == "boolean"]


@pytest.mark.parametrize("name", sorted(REGISTRY))
def test_boolean_params_reject_truthy_strings(name):
    """**`bool("false")` 는 True 다.** 모델이 boolean 을 문자열로 보내면 필터가 꺼진다.

    이 함정은 다른 것들과 **방향이 반대라 더 나쁘다.**

        보통의 실수   조건이 좁아진다  ->  "못 찾았다"      사용자가 안다
        이 실수      필터가 꺼진다    ->  틀린 값이 실린다   사용자가 모른다

    실제로 둘 다 물려 있었다.

        query_events(category='계약', include_superseded='false')   834 -> 1,126
        list_filings('메리츠금융지주', include_superseded='false')    13 -> 33

    **표본을 잘못 고르면 안 보인다.** `list_filings` 를 삼성전자로 재면 정정본이
    없어 13 = 13 이라 "안전하다" 는 결론이 나온다. 그래서 여기서는 **필터를 켠
    결과와 끈 결과가 다른 조건**을 쓴다.

    `SPEC` 이 `"type": "boolean"` 으로 선언한 인자를 순회하므로 **새 툴에도
    자동으로 걸린다.**
    """
    spec = SPEC_BY_NAME.get(name)
    flags = _bool_params(spec) if spec else []
    if not flags:
        pytest.skip(f"{name} 은 boolean 인자가 없다")
    why = _db_ready()
    if why:
        pytest.skip(f"{why} — 필터 동작은 DB 가 있어야 확인된다")

    # 필터가 실제로 걸리는 조건으로 부른다. 안 걸리면 참·거짓이 같아 무의미하다.
    # **필수 인자가 있는 툴은 여기 없으면 호출 자체가 실패해 skip 된다.**
    # A 가 그 구멍을 찾았다 — `search_chunks` 가 `query` 를 요구하는데 빈 dict 로
    # 부르니 `TypeError` 가 나고, 아래 `ok` 검사에서 skip 으로 빠졌다.
    # "새 툴에도 자동으로 걸린다" 가 **필수 인자가 있으면 성립하지 않는다.**
    #
    # 표본은 실측으로 고른다. `search_chunks` 는 축이 하나 더 있어서
    # 검색어가 안 걸리면 필터를 켜든 끄든 0이다 (A 실측).
    #
    #     {"query": "소송"}                          2,348 -> 2,787   쓴다
    #     {"query": "소송", corp_code=메리츠금융지주}      0 -> 0       무의미
    base = {"query_events": {"category": "계약"},
            "list_filings": {"company": "메리츠금융지주"},
            "search_chunks": {"query": "소송"}}.get(name, {})

    # **인자가 모자란 것과 표본이 무의미한 것을 갈라 놓는다.** 둘을 한 문장으로
    # skip 하면 "표본을 바꾸면 되겠지" 로 읽히는데, 실제로는 위 base 에 한 줄을
    # 추가해야 하는 경우다. 사유가 뭉개지면 -rs 로 봐도 뭘 해야 할지 모른다.
    required = set(spec["function"]["parameters"].get("required", []))
    missing = required - set(base)
    if missing:
        pytest.fail(
            f"{name} 의 필수 인자 {sorted(missing)} 가 이 테스트의 base 표본에 없다 — "
            f"이 검사가 조용히 skip 된다. base 에 한 줄 추가할 것")

    for flag in flags:
        off = call(name, **base, **{flag: False})
        on = call(name, **base, **{flag: True})
        if not (off.get("ok") and on.get("ok")):
            pytest.skip(f"{name}.{flag} 호출이 실패했다 — {off.get('reason') or on.get('reason')}")
        if off.get("total") == on.get("total"):
            pytest.skip(f"{name}.{flag} 가 이 조건에서 결과를 안 바꾼다 — 표본을 바꿔야 한다")

        for s in ("false", "False", "0", "no", "off"):
            got = call(name, **base, **{flag: s})
            assert got.get("total") == off.get("total"), (
                f"{name}.{flag}={s!r} 이 필터를 껐다 "
                f"({off.get('total')} -> {got.get('total')}) — bool('{s}') 는 True 다")
