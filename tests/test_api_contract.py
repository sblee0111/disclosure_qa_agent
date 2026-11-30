"""평가 서버가 요구하는 응답 계약을 고정한다.

주최 측 확인 (2026-08-11 디스코드):

  - 호출은 **sequential**. 동시 요청 없음
  - 응답 타임아웃 **300초**, 에러 시 **재시도 2회** (변경 시 공지)
  - `retrieved_context` · `think_trace` 를 **빈 문자열로 반환해도 된다**
  - `think_trace` 형식 규정은 **없다**
  - 다만 **각 스키마 항목은 string 타입이어야 한다**

마지막 항목이 이 파일의 존재 이유다. 어떤 필드가 실수로 dict·list·None 이
되면 평가 서버가 파싱에 실패한다. CLOVA 키가 없어도 도는 경로만 검사한다.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "preprocessing"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

FIELDS = ("question_id", "question", "retrieved_context", "think_trace", "answer")


@pytest.fixture(scope="module")
def client():
    fastapi = pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient  # noqa: F401

    from app.main import app
    return TestClient(app)


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_empty_question_is_200_not_500(client):
    """평가 서버에 5xx 를 주면 그 문항은 통째로 0점이다."""
    r = client.get("/answer", params={"question": "", "question_id": "E1"})
    assert r.status_code == 200


def test_all_fields_present_and_string(client):
    """**각 스키마 항목은 string 타입이어야 한다.** 주최 측 요구."""
    r = client.get("/answer", params={"question": "", "question_id": "E2"})
    j = r.json()
    for k in FIELDS:
        assert k in j, f"{k} 누락"
        assert isinstance(j[k], str), f"{k} 가 {type(j[k]).__name__} 이다"


def test_question_id_echoed(client):
    j = client.get("/answer", params={"question": "", "question_id": "Q-042"}).json()
    assert j["question_id"] == "Q-042"


def test_missing_question_id_is_string_not_null(client):
    """question_id 를 안 보내도 None 이 아니라 빈 문자열이어야 한다."""
    j = client.get("/answer", params={"question": ""}).json()
    assert isinstance(j["question_id"], str)


def test_korean_is_not_escaped(client):
    """한글이 \\uXXXX 로 나가면 사람이 못 읽는다."""
    r = client.get("/answer", params={"question": "", "question_id": "E3"})
    assert "charset=utf-8" in r.headers.get("content-type", "")
    assert "제공된" in r.text


def test_deadline_leaves_margin_under_organizer_timeout():
    """주최 측 타임아웃 300초. 걸리면 재시도 2회까지 15분을 쓰고도 문항을 잃는다."""
    from app.main import DEADLINE
    assert DEADLINE < 300, "평가 서버 타임아웃보다 먼저 우리가 끊어야 한다"
    assert DEADLINE >= 120, "너무 짧으면 다단계 추론이 잘린다"


# ------------------------------------------------------- 거절에 근거를 붙이지 않는다
REFUSAL_ONLY = [
    "제공된 공시에서 확인할 수 없습니다.",
    # 거절 뒤에 군더더기 한 문장. 이 형태를 놓쳐서 규칙을 고쳤다.
    "제공된 공시에서는 LG에너지솔루션의 2025년 배터리 설비투자 규모에 대한 정보를 "
    "찾을 수 없습니다. 이는 현재 시점 기준이며 추후 관련 정보가 공시될 가능성이 있습니다.",
    "정기공시 본문은 제공된 도구로 조회할 수 없습니다.",
    "쿠팡은 수집 범위에 포함되어 있지 않습니다.",
]

HAS_CONTENT = [
    # 부분 거절. 앞 문장은 툴 결과가 뒷받침하므로 근거를 붙여야 한다.
    "해지된 계약은 2건이며 금액은 9조 6,030억원입니다. "
    "다만 설비투자 규모는 제공된 공시에서 확인할 수 없습니다.",
    "해지 금액은 3조 9,217억원입니다.",
    # **숫자가 없는 정상 답변.** 이 축이 비어 있어서 오탐이 안 잡혔다.
    # 규칙이 숫자 유무로 가르는데 fixture 가 전부 숫자 있는 쪽이면,
    # 규칙을 어떻게 바꿔도 테스트가 안 움직인다.
    "최대주주는 이재용입니다.",
    "계약 상대방은 LG에너지솔루션입니다.",
    # 정정 사유에 숫자가 없는 것은 정상이다 — `correction_items.reason` 계열.
    "정정 사유는 기재 오류입니다.",
    "제출인은 삼성전자이며 보고 유형은 주요사항보고서입니다.",
]


@pytest.mark.parametrize("text", REFUSAL_ONLY)
def test_refusal_only_is_detected(text):
    """**거절문 다음 줄에 "(근거: 접수번호 …)" 가 오면 모순이다.**

    `final != NO_ANSWER` 로만 막던 때는 절반만 막혔다. 그건 폴백 문구일 뿐이고,
    정상 경로에서는 시스템 프롬프트가 모델에게 직접 거절 문구를 쓰라고 시킨다.
    그렇게 나온 거절은 문자열이 달라 그대로 통과했다.
    """
    from app.agent import is_refusal_only
    assert is_refusal_only(text), f"거절인데 못 알아봤다: {text[:80]}"


@pytest.mark.parametrize("text", HAS_CONTENT)
def test_partial_answer_keeps_its_citation(text):
    """부분 거절까지 막으면 **답한 부분의 근거가 사라진다.**

    기본값은 '붙인다' 쪽이어야 한다. 판정이 애매하면 근거가 남는 게 낫다.
    """
    from app.agent import is_refusal_only
    assert not is_refusal_only(text), f"답이 들어 있는데 거절로 봤다: {text[:80]}"


def test_no_answer_is_covered_by_the_refusal_check():
    """폴백 문구도 같은 판정에 걸려야 한다. 두 경로가 갈리면 또 절반만 막힌다."""
    from app.agent import NO_ANSWER, is_refusal_only
    assert is_refusal_only(NO_ANSWER)


def test_citation_is_not_attached_to_a_refusal():
    """**배선까지 확인한다.** 판정 함수만 테스트하면 호출부가 옛날 조건이어도 통과한다.

    실제로 그랬다 — `final != NO_ANSWER` 는 폴백 경로만 막았고, 모델이 자기 말로
    쓴 거절에는 근거가 그대로 붙었다. 툴 결과에 접수번호가 남아 있는 상태에서
    거절이 나오는 경우가 오히려 더 흔하다.
    """
    from app.agent import attach_citations
    results = [{"events": [{"rcept_no": "20250731800028", "title": "단일판매공급계약"}]}]

    refusal = "정기공시 본문은 제공된 도구로 확인할 수 없습니다."
    assert attach_citations(refusal, results) == refusal, "거절에 근거가 붙었다"

    answered = "해지 금액은 9조 6,030억원입니다."
    out = attach_citations(answered, results)
    assert "(근거: 접수번호 20250731800028)" in out, "답변에 근거가 안 붙었다"


# ------------------------------------------------- §5 역질문은 결정론이어야 한다
def test_clarifier_reads_nested_company_lookup():
    """**툴마다 모호성을 다른 자리에 넣는다.**

        resolve_company  {"ambiguous": true, "candidates": [...]}
        query_events     {"ok": false, "company_lookup": {"ambiguous": true, ...}}

    모델은 `resolve_company` 를 건너뛰고 `query_events` 를 바로 부르는 쪽을 자주
    고른다. 최상위만 보던 때는 그 경로에서 **결정론적 역질문이 통째로 안 걸렸다.**
    되묻기는 했지만 모델이 자기 말로 하는 것이라 실행마다 문구가 달랐고,
    골드셋 테스트가 그 흔들림 때문에 간헐적으로 깨졌다.
    """
    from app.agent import ambiguous_candidates

    flat = {"ambiguous": True, "candidates": [{"corp_name": "삼성전자"},
                                              {"corp_name": "삼성SDI"}]}
    nested = {"ok": False, "company_lookup": dict(flat)}
    assert len(ambiguous_candidates(flat)) == 2
    assert len(ambiguous_candidates(nested)) == 2, "중첩된 모호성을 못 봤다"

    # 모호하지 않은 결과에서 후보를 끌어오면 안 된다 — 확정된 기업에 되묻게 된다.
    assert ambiguous_candidates(
        {"ok": True, "corp_name": "삼성전자", "candidates": [{"corp_name": "삼성전자"}]}) == []
    assert ambiguous_candidates({"ok": True, "total": 3}) == []


# ------------------------------------------- retrieved_context 는 합계로 예산을 건다
def test_context_budget_is_total_not_per_call():
    """**옛 구조는 툴 호출마다 4,000자로 잘랐다.**

    그러면 `read_section` 처럼 원문을 돌려주는 툴이 **항상** 잘려 심사자가 근거를
    못 본다(지표 ②). A 의 툴 설계에서 `PAGE_LIMIT` 을 4,000 에 묶어야 하는가가
    쟁점이었는데, **묶을 이유가 없다** — 이 상한은 보고 필드에만 걸리고 모델
    입력은 `role:tool` 로 전문이 간다.
    """
    from app.agent import CONTEXT_BUDGET, _fit_contexts
    one = "z" * 12_000
    assert _fit_contexts([one]) == one, "툴 하나가 4,000 을 넘는다고 잘리면 안 된다"
    assert len(_fit_contexts([one, one])) <= CONTEXT_BUDGET


@pytest.mark.parametrize("contexts", [
    [],
    ["x" * 1_000, "y" * 2_000],
    ["z" * 12_000],
    ["A" * 20_000, "B" * 20_000],
    ["Q" * 50_000],
    ["C" * 5_000] * 10,
])
def test_context_never_exceeds_budget(contexts):
    """**머리말을 뒤에 붙이면 예산을 넘는다.** 실제로 32,055자가 나왔다."""
    from app.agent import CONTEXT_BUDGET, _fit_contexts
    assert len(_fit_contexts(contexts)) <= CONTEXT_BUDGET


def test_context_keeps_the_latest_result():
    """예산이 모자라면 **앞쪽**을 버린다. 마지막 호출이 보통 답의 직접 근거다."""
    from app.agent import _fit_contexts
    out = _fit_contexts(["A" * 20_000, "B" * 20_000])
    assert out.rstrip().endswith("B"), "뒤엣것을 버렸다"
    assert "생략" in out, "버렸으면 버렸다고 말해야 한다"


def test_context_says_cut_not_dropped():
    """하나뿐인 결과가 예산을 넘으면 **자른 것**이지 생략한 게 아니다.

    처음엔 둘을 같은 문구로 적어서, 잘라 담아놓고 "생략됨" 이라고 말했다.
    """
    from app.agent import _fit_contexts
    out = _fit_contexts(["Q" * 50_000])
    assert "잘림" in out and "생략" not in out, out[:80]


class _FakeClient:
    """`answer()` 배선을 CLOVA 없이 태운다.

    **함수만 테스트하면 호출부가 옛날이어도 통과한다.** 실제로 그랬다 —
    `_fit_contexts` 를 아무리 검사해도, `contexts.append(...[:4000])` 로 되돌리는
    뮤테이션이 그대로 초록불이었다. 배선을 지나는 테스트가 없었다.
    """

    def __init__(self, tool_name: str, tool_args: dict):
        from app.clova import Usage
        self.usage = Usage()
        self._calls = 0
        self._tool = (tool_name, tool_args)

    def chat_message(self, messages, **kw):
        self._calls += 1
        if self._calls == 1:
            name, args = self._tool
            return {"toolCalls": [{"id": "c1", "function": {"name": name, "arguments": args}}]}
        return {"content": "해지 금액은 9조 6,030억원입니다."}

    @staticmethod
    def tool_args(tc):
        a = tc.get("function", {}).get("arguments")
        return a if isinstance(a, dict) else {}

    def close(self):
        pass


def test_answer_does_not_truncate_each_tool_result():
    """**배선까지 확인한다.** 툴 결과를 호출마다 4,000자로 자르면 안 된다.

    `get_history` 는 정정 이력 전체를 돌려줘 4,000자를 쉽게 넘긴다. 옛 구조에서는
    그게 매번 잘려 `retrieved_context` 에 근거가 조각으로만 남았다.
    """
    from lib.paths import DB_PATH
    if not Path(DB_PATH).is_file():
        pytest.skip("data/agent.db 가 없습니다")
    from app.agent import CONTEXT_BUDGET, answer

    cli = _FakeClient("get_history", {"rcept_no": "20230626800002"})
    out = answer("계약이 정정됐는가?", "WIRE", client=cli)
    ctx = out["retrieved_context"]

    assert len(ctx) > 4_000, (
        f"툴 결과가 4,000자에서 잘렸다 ({len(ctx):,}자) — 호출부가 옛 구조다")
    assert len(ctx) <= CONTEXT_BUDGET
    assert isinstance(ctx, str)


# ----------------------------------------------------------- 비용 집계 (키 불필요)
def _stub_client(monkeypatch, input_tokens: int):
    """`_post` 만 갈아끼운다. 네트워크도 키도 안 쓴다."""
    from app import clova
    monkeypatch.setattr(clova, "load_env",
                        lambda *a, **k: {"CLOVA_API_KEY": "x"})
    cli = clova.ClovaClient()
    monkeypatch.setattr(cli, "_post", lambda *a, **k: {
        "result": {"embedding": [0.0] * 1024, "inputTokens": input_tokens}})
    return cli


def test_embedding_tokens_are_counted(monkeypatch):
    """**임베딩 호출이 비용 집계에 잡히는가.**

    한동안 `embed()` 가 `usage` 를 안 건드려서 임베딩이 통째로 0원으로 찍혔다.
    400건을 돌린 실행이 `0.0원` 으로 끝났다. 400건이면 300원이라 넘어갈 수도
    있지만 **전량 임베딩은 59,450원이고, 7.5시간짜리 배치가 0원으로 보이면
    한도 초과를 사후에 안다.**

    응답이 `inputTokens` 를 주므로 추정하지 않는다.
    """
    cli = _stub_client(monkeypatch, 341)
    cli.embed("아무 텍스트")
    cli.embed("또 한 번", engine="clir-emb-dolphin")
    assert cli.usage.embedding == 682, "임베딩 토큰이 안 세어졌다"


def test_embedding_is_priced_apart_from_chat(monkeypatch):
    """**단가가 다르다.** `prompt` 에 더하면 0.2원짜리가 1.25원으로 잡힌다.

    반대로 `total` 에 임베딩을 넣으면 `spike_q1` 의 `prompt + completion = total`
    등식이 깨진다. 그래서 토큰은 따로 세고 비용만 합친다.
    """
    from app.clova import Usage
    u = Usage(prompt=1000, completion=1000, embedding=1000)
    assert u.total == 2000, "total 은 채팅 토큰만이어야 한다"
    assert u.cost_won() == pytest.approx(1.25 + 5.0 + 0.2)

    only_embed = Usage(embedding=10_000)
    assert only_embed.cost_won() == pytest.approx(2.0), "임베딩 단가는 0.2원/1K"
    assert only_embed.cost_won() > 0, "임베딩만 써도 0원이면 안 된다"


def test_d07_records_usage_through_the_client(monkeypatch):
    """`d07` 이 `cli._post` 를 직접 부르면 토큰이 안 세어진다 — 실제로 그랬다.

    분석 스크립트마다 집계를 따로 붙이면 다음 스크립트가 또 빠뜨린다.
    **집계 자리는 `ClovaClient.embed` 하나여야 한다.**
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "d07", ROOT / "analysis" / "d07_embed_quality.py")
    d07 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(d07)

    cli = _stub_client(monkeypatch, 100)
    d07.embed(cli, "표 | 행 | 하나", "v2")
    assert cli.usage.embedding == 100, "d07 이 집계를 우회했다"


# ------------------------------------------------ toolChoice 조건부 강제 (키 불필요)
@pytest.mark.parametrize("called,last_ok,last_total,forced", [
    ([], True, None, False),
    (["list_filings"], True, 4, False),
    (["list_filings", "list_sections"], True, 52, True),
    (["list_filings", "list_sections", "read_section"], True, None, False),
    # **두 번째 문서도 강제한다.** 이력을 보면(read_section 을 이미 불렀다고)
    # 여기서 안 걸려 **여러 문서를 읽는 질의가 죽는다** — 2년치를 비교하는
    # Q3 형이 그렇다. 직전 툴만 보면 된다.
    (["list_sections", "read_section", "list_sections"], True, 46, True),
    # **실패한 목차 뒤에는 강제하지 않는다.** list_sections 는 정기공시가 아닌
    # 문서(3,150건)·본문 없음(KB금융·한화오션·한화에어로 3건)·없는 doc_id 로
    # 거절한다. 거기서 억지로 부르면 거절이 억지 호출로 바뀐다.
    (["list_filings", "list_sections"], False, None, False),
    # 목차가 비면 읽을 게 없다. 지금 구현에서는 안 생기지만 계약은 아니다.
    (["list_filings", "list_sections"], True, 0, False),
])
def test_force_next_only_after_list_sections(called, last_ok, last_total, forced):
    """**`list_sections` 직후에만 `read_section` 을 강제한다.**

    조건이 넓어지면 두 방향으로 깨진다.

        항상 강제      첫 스텝부터 read_section 을 부르려 하고 list_filings 를 못 부른다
        계속 강제      한 번 부른 뒤에도 강제되면 답변 대신 툴만 부른다

    골드셋 Q1 형이 이 강제로 3/20 -> 20/20 이 됐다. 조건이 틀어지면 그 효과가
    사라지거나 다른 질의를 망가뜨리는데, **어느 쪽이든 테스트가 아니라 평가에서
    드러난다.** 그래서 조건 자체를 고정한다.
    """
    from app.agent import _force_next
    got = _force_next(list(called), last_ok, last_total)
    if forced:
        assert isinstance(got, dict), f"{called} 뒤에는 강제해야 한다"
        assert got["function"]["name"] == "read_section"
        assert got["type"] == "function"
    else:
        assert got == "auto", f"{called} 뒤에는 강제하면 안 된다"


def test_finish_reason_is_kept_not_sent_back():
    """`finishReason` 은 **클라이언트에 보관하고 메시지에는 안 얹는다.**

    루프가 `messages.append(msg)` 로 응답 dict 를 그대로 돌려보낸다. 모르는
    필드를 넣으면 다음 요청이 400 이 될 수 있다.

    이 값이 Q1 진단에서 두 번 갈랐다 — `maxTokens` 미지정 가설을 기각했고
    (전부 `stop` 이었다), 강제가 듣는 조건인지도 여기서 확인했다.
    """
    from app.clova import ClovaClient
    cli = ClovaClient.__new__(ClovaClient)
    cli.usage = None
    cli.last_finish_reason = None
    assert hasattr(cli, "last_finish_reason")

    import inspect
    src = inspect.getsource(ClovaClient.chat_message)
    assert "self.last_finish_reason" in src, "finishReason 을 버리고 있다"
    assert '_finishReason' not in src, "메시지에 얹으면 그대로 되돌아간다"


def test_forced_tool_names_exist_in_registry():
    """**`_force_next` 가 강제하는 이름이 실재해야 한다.**

    조건이 `list_sections` 라는 툴 이름에 매여 있는데, `#47` 은 `REGISTRY` 를
    돌며 SPEC↔시그니처 **인자**를 맞출 뿐 이름을 고정하지 않는다 — 양쪽에서 같이
    바꾸면 통과한다. 그러면 강제가 조용히 멈추고 골드셋 Q1 형이 15%로 돌아가는데
    **테스트는 전부 초록이다.**

    A 는 "툴을 나눌 계획이 없다" 고 했고 그건 유효하지만, 계획은 테스트가 아니다.
    """
    from app.tools import REGISTRY
    for name in ("list_sections", "read_section"):
        assert name in REGISTRY, f"{name} 이 REGISTRY 에 없다 — 강제가 멈춘다"


class _ChoiceSpy:
    """`answer()` 가 매 스텝 넘기는 `tool_choice` 를 기록한다.

    **순수 함수 가드로는 부족하다.** `_force_next` 를 아무리 검사해도
    `res.get("ok")` 가 `last_ok` 로 흘러가는 **배선**은 안 본다. 실제로
    한동안 그 상태였고, 실전 측정(Q2)도 그 경로를 안 타서 확인이 안 됐다 —
    `list_sections` 가 아예 안 불렸다.
    """

    def __init__(self, first_tool: str, first_args: dict):
        from app.clova import Usage
        self.usage = Usage()
        self.last_finish_reason = "tool_calls"
        self.seen: list = []          # 스텝마다 받은 tool_choice
        self._n = 0
        self._first = (first_tool, first_args)

    def chat_message(self, messages, **kw):
        self.seen.append(kw.get("tool_choice"))
        self._n += 1
        if self._n == 1:
            name, args = self._first
            return {"toolCalls": [{"id": "c1", "function": {"name": name, "arguments": args}}]}
        self.last_finish_reason = "stop"
        return {"content": "확인했습니다."}

    def close(self):
        pass


def _one_doc(group: str):
    """그 doc_group 의 doc_id 하나. 없으면 skip."""
    import sqlite3
    from lib.paths import DB_PATH
    if not Path(DB_PATH).is_file():
        pytest.skip("data/agent.db 가 없습니다")
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    row = con.execute("SELECT doc_id FROM documents WHERE doc_group = ? LIMIT 1",
                      (group,)).fetchone()
    con.close()
    if not row:
        pytest.skip(f"{group} 문서가 없습니다")
    return row[0]


def test_failed_list_sections_does_not_force(monkeypatch):
    """**실패한 목차 뒤에는 `toolChoice` 가 `"auto"` 여야 한다.**

    거래소공시에 `list_sections` 를 부르면 `ok:false` 다(3,150건이 이 경로).
    거기서 `read_section` 을 강제하면 **거절이 억지 호출로 바뀐다** — 프롬프트
    실험 `b` 를 되돌린 이유와 같은 실패 양상이고, 최악은 모델이 `doc_id` 를
    지어내는 것이다.

    `_force_next` 단위 테스트와 다르다. 이건 결과가 루프를 지나 `tool_choice` 로
    도달하는 **배선**을 본다 — 뮤테이션으로 확인하면 순수 함수 가드는 "강제를
    아예 안 넘긴다" 를 못 잡고 이 테스트는 잡는다.

    **`last_ok` 단독은 원리적으로 관찰되지 않는다.** 조건이
    `last_ok and last_total` 이라 실행은 `last_ok` 에서 먼저 단락되지만, **`last_ok`
    를 빼도 `last_total` 이 독립적으로 거짓이라 결과가 안 바뀐다** — 실패 응답의
    `total` 은 없거나 `0` 이다. `last_ok` 가 단독으로 일하려면
    `ok:false` 인데 `total > 0` 인 응답이라야 하는데, 그건 **"실패했는데 섹션을
    돌려준다"** 라서 모순이다.

    한때 여기 "나중에 실패 응답에 `total: 0` 이 붙으면 그때 `last_ok` 가 유일한
    방어가 된다" 고 적어뒀다. **A 가 실제로 붙였고, 그래도 아니었다** — `0` 이
    거짓이라 아무것도 안 바뀐다. 추측을 근거로 적으면 이렇게 반증된다.

    그래서 `last_ok` 는 **중복 방어**다. 지우지 않는 이유는 값이 싸고 조건이 읽히기
    때문이다 — `last_ok` 는 실패를, `last_total` 은 성공했는데 빈 목록을 막는다는
    구분이 코드에 남는다.

    **조건을 `last_total is not None` 으로 바꾸면 안 된다.** 그러면 `ok:true` ·
    `total:0` 에서 강제가 걸려 **섹션이 하나도 없는데 `read_section` 을 부른다** —
    `total` 을 보기로 한 이유가 정확히 그걸 막는 것이었다.

    **알려진 한계**: `last_ok` 만 되돌리는 뮤테이션(W1)은 이 테스트도 순수 함수
    가드도 못 잡는다. 위 이유로 원리적으로 못 잡는 것이지 가드가 허술한 게 아니다.
    """
    from app.agent import answer
    doc = _one_doc("exchange")
    cli = _ChoiceSpy("list_sections", {"doc_id": doc})
    answer("이 문서의 목차를 보여줘", "WIRE_FAIL", client=cli)

    assert len(cli.seen) >= 2, f"스텝이 모자라 배선을 못 봤다 ({cli.seen})"
    assert cli.seen[1] == "auto", (
        f"실패한 list_sections 뒤에 강제했다 — {cli.seen[1]}")


def test_successful_list_sections_forces_read_section(monkeypatch):
    """반대쪽. **성공한 목차 뒤에는 강제해야** Q1 형이 산다 (3/20 -> 20/20).

    둘을 같이 둬야 한다 — 한쪽만 있으면 "항상 auto" 나 "항상 강제" 로 고쳐도
    반쪽이 통과한다.
    """
    from app.agent import answer
    doc = _one_doc("periodic")
    cli = _ChoiceSpy("list_sections", {"doc_id": doc})
    answer("이 문서의 매출액을 알려줘", "WIRE_OK", client=cli)

    assert len(cli.seen) >= 2, f"스텝이 모자라 배선을 못 봤다 ({cli.seen})"
    forced = cli.seen[1]
    assert isinstance(forced, dict), f"성공한 list_sections 뒤에 강제 안 했다 — {forced}"
    assert forced["function"]["name"] == "read_section"


# ------------------------------------------------------- 리랭커 집계 (키 불필요)
def _rerank_stub(monkeypatch, payload):
    """**보낸 것도 같이 검사한다.** 응답만 흉내내면 엔드포인트가 바뀌어도,
    `documents` 를 빠뜨려도 초록이다 — 스텁이 통과시킨다.

    `_post` 를 통째로 갈아끼우므로 여기가 요청을 볼 수 있는 **유일한** 자리다.
    """
    from app import clova
    monkeypatch.setattr(clova, "load_env", lambda *a, **k: {"CLOVA_API_KEY": "x"})
    cli = clova.ClovaClient()
    seen: dict = {}

    def _fake(url, body, retries, **k):
        seen["url"], seen["body"] = url, body
        return {"result": payload}

    monkeypatch.setattr(cli, "_post", _fake)
    cli.seen = seen          # type: ignore[attr-defined]
    return cli


def test_rerank_counts_usage_apart_from_chat(monkeypatch):
    """**리랭커 토큰이 `Usage` 를 지나야 한다.**

    `embed()` 가 한동안 집계를 안 해서 임베딩 400건이 "0.0원" 으로 끝났던 자리가
    이 파일이다. 그리고 이번에도 검증 스크립트가 `_post` 를 직접 불러 집계가 0으로
    나왔다 — `d07` 이 밟았던 함정을 그대로 밟았다.

    `usage` 는 **`result` 안에** 있다(실제 호출로 확인).

        {"status": …, "result": {"result", "citedDocuments",
                                 "suggestedQueries", "usage"}}
    """
    cli = _rerank_stub(monkeypatch, {
        "result": "답변",
        "citedDocuments": [{"id": 0}],
        "usage": {"promptTokens": 13_000, "completionTokens": 201},
    })
    out = cli.rerank("매출액", [{"id": 0, "doc": "본문"}])
    assert out["citedDocuments"] == [{"id": 0}]
    assert cli.usage.rerank_in == 13_000
    assert cli.usage.rerank_out == 201


def test_rerank_posts_to_the_reranker_endpoint(monkeypatch):
    """**보낸 요청도 검사한다.** 응답만 흉내내는 스텁은 엔드포인트가 채팅으로
    바뀌어도 초록이다.

    `maxTokens` 를 같이 본다 — 채팅은 `tools` 와 `maxTokens` 를 같이 못 보내
    빼는데, **리랭커는 그 제약이 없어 반대로 넣어야 한다.** 두 경로가 한 클래스에
    있어서 한쪽 규칙을 다른 쪽에 옮겨 붙이기 쉬운 자리다.
    """
    cli = _rerank_stub(monkeypatch, {"result": "답변", "usage": {}})
    cli.rerank("매출액", [{"id": 0, "doc": "본문"}], max_tokens=512)

    url, body = cli.seen["url"], cli.seen["body"]
    assert url.endswith("/v1/api-tools/reranker"), url
    assert body["query"] == "매출액"
    assert body["documents"] == [{"id": 0, "doc": "본문"}]
    assert body["maxTokens"] == 512
    assert "tools" not in body and "messages" not in body


def test_rerank_stays_out_of_chat_total():
    """**`total` 은 채팅 토큰만이다.** 리랭커를 섞으면 `spike_q1` 의
    `prompt + completion = total` 등식이 깨진다 — 임베딩과 같은 이유다.

    비용은 `cost_won()` 이 **다섯 필드를 다 본다** — 아래 단언이 다섯 항을
    더하는 것과 같은 수다.
    """
    from app.clova import Usage
    u = Usage(prompt=1_000, completion=1_000, embedding=1_000,
              rerank_in=1_000, rerank_out=1_000)
    assert u.total == 2_000, "total 에 임베딩·리랭커가 섞였다"
    assert u.cost_won() == pytest.approx(1.25 + 5.0 + 0.2 + 1.25 + 5.0)

    only = Usage(rerank_in=10_000)
    assert only.cost_won() > 0, "리랭커만 써도 0원이면 안 된다"


# ---------------------------------------------------------------- 한계 고지
#
# **툴의 `limitations` 는 독자가 둘이다.** 사실 고지는 심사자가, 다음 행동
# 지시는 모델이 본다. `answer()` 가 목록을 그대로 답변 끝에 붙이는 구조라
# 후자가 심사자에게 새어 나갔다 — 아래 문자열은 실제 실행에서 나온 것이다.

_LEAKED = [
    ("'D-0-3-3-0' 섹션 전체는 162,339자입니다. 지금 준 것은 sub 0~0 뿐이므로, "
     "이 응답만으로 섹션 전체를 봤다고 답하면 안 됩니다. next_sub=1 로 이어 "
     "읽거나, subs 목록에서 필요한 sub 를 골라 그 자리를 바로 읽으세요."),
    ("조건에 맞는 문서가 40건인데 20건만 돌려줬습니다. "
     "기업·유형·회계연도로 좁혀 다시 부르세요."),
]


@pytest.mark.parametrize("msg", _LEAKED)
def test_reader_facing_drops_instructions_aimed_at_the_model(msg):
    """답을 읽는 사람은 `next_sub` 를 넣을 데가 없다."""
    from app.agent import _reader_facing

    got = _reader_facing(msg)
    assert "세요." not in got
    assert "next_sub" not in got
    assert got, "고지를 통째로 잃으면 안 된다"


def test_reader_facing_keeps_plain_statements_of_fact():
    """**사실 서술은 잃지 않는다.** 그게 지표 ⑦ 이 보는 것이다.

    **★"한 글자도 안 건드린다" 는 조건을 풀었다★** (외부 채점 2026-08-28).
    심사자가 답변에서 `periodic_1 D-0-3-3-0 의 sub 1` 을 보면 넣을 데가 없다.
    **사실은 지키되 내부 주소만 일반어로 바꾼다.** 글자 수도 "잘랐습니다" 도
    그대로 남고, 바뀌는 것은 식별자뿐이다.
    """
    from app.agent import _reader_facing

    plain = "20260310002820: 본문이 PDF 로 제출돼 정정 내역을 표로 읽을 수 없음"
    assert _reader_facing(plain) == plain, "식별자 없는 고지는 안 건드린다"

    got = _reader_facing(
        "periodic_1 D-0-3-3-0 의 sub 1 청크가 23,557자로 한 번에 줄 수 있는 "
        "12,000자를 넘어 뒤 11,557자를 잘랐습니다. 잘린 부분은 현재 도구로는 "
        "읽을 수 없습니다.")
    for tok in ("periodic_1", "D-0-3-3-0", "sub 1"):
        assert tok not in got, f"내부 식별자 {tok!r} 이 답변에 남는다"
    for fact in ("23,557자", "12,000자", "11,557자", "잘랐습니다"):
        assert fact in got, f"사실 서술 {fact!r} 을 잃었다"


def test_reader_facing_does_not_split_on_a_numbered_heading():
    """`3. 연결재무제표 주석` 의 마침표에서 문장을 가르면 앞이 통째로 날아간다."""
    from app.agent import _reader_facing

    msg = "'3. 연결재무제표 주석 > 29. 공정가치 측정' 은 읽을 수 없습니다."
    assert _reader_facing(msg) == msg


# ------------------------------------------------- §7 중복 차단이 회복을 막으면 안 된다
class _RepeatSpy:
    """**같은 툴을 같은 인자로 두 번 부르는 모델**을 흉내낸다.

    실패한 조회를 그대로 되부르는 것은 모델이 첫 안내를 못 살렸다는 뜻이라,
    그 순간이야말로 안내가 필요한 자리다. 전에는 §7 차단이 안내를 덮었다.
    """

    def __init__(self, name: str, args: dict):
        from app.clova import Usage
        self.usage = Usage()
        self.last_finish_reason = "tool_calls"
        self.tool_msgs: list[str] = []
        self._n = 0
        self._call = (name, args)

    def chat_message(self, messages, **kw):
        # 직전 스텝에서 루프가 되돌려준 role:tool 본문을 모아둔다.
        for m in messages:
            if m.get("role") == "tool" and m.get("content") not in self.tool_msgs:
                self.tool_msgs.append(m["content"])
        self._n += 1
        if self._n <= 2:
            name, args = self._call
            return {"toolCalls": [{"id": f"c{self._n}",
                                   "function": {"name": name, "arguments": args}}]}
        self.last_finish_reason = "stop"
        return {"content": "확인했습니다."}

    def close(self):
        pass


def test_duplicate_call_replays_the_recovery_hint():
    """**차단은 하되 회복 안내는 다시 준다.**

    `read_section` 이 범위 밖 `sub` 를 거절하면서 갈 자리를 같이 알려주는데,
    모델이 같은 `sub` 를 또 부르면 §7 이 "조건을 바꾸세요" 로 덮어버려 그
    안내가 통째로 사라졌다. **DB 는 다시 안 때린다** — §7 이 막으려던 것은
    같은 조회의 반복이지 안내의 반복이 아니다.
    """
    from app.agent import answer

    doc = _one_doc("periodic")
    # 있을 수 없는 assoc 이라 툴이 반드시 거절하고 이유를 돌려준다.
    cli = _RepeatSpy("read_section", {"doc_id": doc, "assoc": "NO-SUCH-ASSOC"})
    answer("이 문서의 매출액을 알려줘", "DUP", client=cli)

    assert len(cli.tool_msgs) >= 2, f"두 번째 호출이 안 갔다 ({cli.tool_msgs})"
    blocked = cli.tool_msgs[1]
    assert "같은 조회를 이미 했습니다" in blocked, blocked
    assert "previous_reason" in blocked, (
        "중복 차단이 직전 거절 이유를 덮었다 — 회복 경로가 사라진다")


def test_reader_facing_keeps_newlines_between_sentences():
    """**개행도 글자다.** 이어붙이면 문장 사이 개행이 공백이 된다."""
    from app.agent import _reader_facing

    msg = ("섹션 전체는 162,339자입니다." + chr(10) +
           "지금 준 것은 sub 0~0 뿐입니다." + chr(10) +
           "next_sub=1 로 이어 읽으세요.")
    got = _reader_facing(msg)
    assert got == "섹션 전체는 162,339자입니다." + chr(10) + "지금 준 것은 그 일부뿐입니다."
    assert chr(10) in got, "개행이 공백으로 바뀌었다"
    assert "162,339자" in got, "사실 서술을 잃었다"


def test_reader_facing_drops_a_notice_that_is_all_instruction():
    """**★옛 절충을 뒤집는다★** (외부 채점 2026-08-28).

    예전엔 통째로 지시문이면 **원문을 그대로 냈다.** docstring 에
    *"지금 툴 중에 이 형태는 없어서 이 갈래는 안 탄다"* 고 적어뒀는데 **있었다.**
    `read_section` 의 고지 세 문장이 전부 모델용인데 `~세요.` 로 끝나는 건
    마지막 하나뿐이라 앞 둘이 그대로 나갔다 — `A06`·`A09` 두 벌 다.

    **독자에게 아무것도 없는 고지는 빈 문자열이 맞다.** 사실이 섞여 있으면
    그 사실만 남긴다.
    """
    from app.agent import _reader_facing

    assert _reader_facing("기업·유형·회계연도로 좁혀 다시 부르세요.") == "", (
        "통째로 지시문인 고지를 그대로 낸다 — A06·A09 누수의 원인이었다")

    got = _reader_facing("지금 준 것은 sub 0~0 뿐이므로, 이 응답만으로 "
                         "섹션 전체를 봤다고 답하면 안 됩니다.")
    assert got and "sub" not in got, f"사실을 잃었거나 내부 토큰이 남았다: {got!r}"


def test_limitations_dedupes_on_what_the_reader_sees():
    """**깎은 뒤에 중복을 없앤다.** 원문 기준이면 지시문만 다른 둘이 독자에게는
    같은 문장으로 두 번 나간다.
    """
    from app.agent import _limitations

    out = _limitations([
        {"limitations": ["본문이 PDF 로 제출돼 읽을 수 없습니다. next_sub=1 로 읽으세요."]},
        {"limitations": ["본문이 PDF 로 제출돼 읽을 수 없습니다. subs 에서 골라 읽으세요."]},
    ])
    assert out == ["본문이 PDF 로 제출돼 읽을 수 없습니다."], out


# ------------------------------------------ 강제가 400 이면 문항을 잃으면 안 된다
class _Force400Spy:
    """**HCX 가 강제를 거부하는 상황**을 흉내낸다.

    실측(2026-08-21): HCX 는 모델이 관련 있다고 보는 툴만 `toolChoice` 로 받고,
    아니면 `40009 Unsupported function` 으로 400 이다. 툴 7종 × 질의 4종 전수에서
    스키마와 무관하게 갈렸다 — "오늘 날씨 어때?" 에는 7종이 전부 400 이다.

    그 예외가 바깥으로 올라가면 `answer()` 가 `NO_ANSWER` 를 내고 **문항을
    통째로 잃는다.** 답을 살리려 넣은 강제가 답을 죽이는 자리였다.
    """

    def __init__(self, first_tool: str, first_args: dict):
        from app.clova import Usage
        self.usage = Usage()
        self.last_finish_reason = "tool_calls"
        self.seen: list = []
        self.forced_rejected = 0
        self._n = 0
        self._first = (first_tool, first_args)

    def chat_message(self, messages, **kw):
        choice = kw.get("tool_choice")
        self.seen.append(choice)
        if isinstance(choice, dict):
            self.forced_rejected += 1
            raise RuntimeError(
                'CLOVA 호출 실패 — HTTP 400: {"status":{"code":"40009",'
                '"message":"Unsupported function"},"result":null}')
        self._n += 1
        if self._n == 1:
            name, args = self._first
            return {"toolCalls": [{"id": "c1",
                                   "function": {"name": name, "arguments": args}}]}
        self.last_finish_reason = "stop"
        return {"content": "확인했습니다."}

    def close(self):
        pass


def test_a_rejected_force_falls_back_to_auto_instead_of_losing_the_question():
    """**강제가 400 이면 그 스텝만 auto 로 되돌린다.**

    되돌린 스텝은 강제 이전과 같은 상태라 잃는 것이 없다. 반대로 예외를 그대로
    올리면 그 문항이 0점이다 — 실제로 삼성생명 정기공시 질의가 이 경로로 죽었다.
    """
    from app.agent import NO_ANSWER, answer

    doc = _one_doc("periodic")
    cli = _Force400Spy("list_sections", {"doc_id": doc})
    out = answer("이 문서의 매출액을 알려줘", "F400", client=cli)

    assert cli.forced_rejected >= 1, f"강제를 시도조차 안 했다 ({cli.seen})"
    assert out["answer"] != NO_ANSWER, "강제 거부로 문항을 잃었다"
    assert "40009" in out["think_trace"], "되돌린 사실이 트레이스에 안 남았다"


def test_a_non_force_400_still_propagates():
    """**auto 에서 난 400 까지 삼키면 안 된다.** 그건 다른 고장이고 숨기면 안 된다."""
    from app.agent import NO_ANSWER, answer

    class _AlwaysFail(_Force400Spy):
        def chat_message(self, messages, **kw):
            raise RuntimeError('HTTP 400: {"code":"40009"}')

    doc = _one_doc("periodic")
    out = answer("이 문서의 매출액을 알려줘", "F400B", client=_AlwaysFail("x", {"doc_id": doc}))
    assert out["answer"] == NO_ANSWER
    assert "예외" in out["think_trace"]


# ------------------------------------------ 도구 이름·내부 식별자가 답변에 나가지 않는다
STRIP_INTERNALS_DROP = [
    # v7 M10 r1 — 도구 응답의 안내가 답변으로 전재됐다
    ("현대차의 2025년 사업보고서를 확인했습니다.\n\n"
     "검색 자체가 돌지 않았습니다. list_filings → list_sections → read_section "
     "목차 경로는 그대로 쓸 수 있습니다."),
    # v7 M12 r1 — ★존재하지 않는 도구★ 를 답변에서 말한다 (환각)
    "LS ELECTRIC의 자기주식은 120만주입니다. 'read_dart' 도구를 사용하여 확인했습니다.",
    # v7 O01 r2 ★를 각색★ — 실제 원문은 "- II. 사업의 내용" 이라 한글 제목이다.
    # 방어 대상은 맞고 원문도 같은 조건("사용 가능한 섹션명")으로 잡힌다.
    "해당 정보를 찾지 못했습니다. 사용 가능한 섹션명은 아래와 같습니다: D-0-1-0-0",
    # ★_root · TTL_* 는 _ASSOC 의 표적이 아니다★ — 숫자-하이픈 열이 아니라서
    # _TOOLMSG 가 맡는다. list_sections 가 부를 때마다 응답에 싣는다(DB 100%).
    # ★DROP 도 다문장이어야 한다★ — 단문이면 문장이 통째로 잘려 out 이 비고
    # 안전장치(:497-499)가 원문을 돌려준다. KEEP 과 같은 함정이다.
    "목차를 확인했습니다. _root 아래 D-0-1-0-0 부터입니다.",
    "대표이사 확인서를 봤습니다. TTL_CEO_CERT 항목입니다.",
    # assoc 코드는 심사자가 넣을 데가 없다
    "배당금총액은 1,234억원입니다. 'D-0-3-5-0' 섹션에서 확인했습니다.",
]

STRIP_INTERNALS_KEEP = [
    # ★SYSTEM 이 시킨 거절 문구★ — "도구" 라는 낱말로 자르면 이걸 먹는다
    "현재 제공된 도구로는 사업보고서의 구체적인 내용을 확인할 수 없습니다.",
    # ★SYSTEM 이 밝히라고 시킨 사실★ — 수집 범위 고지는 정당하다
    "찾을 수 없습니다. 현재 도구의 수집 범위는 2023년 1월 2일부터 2026년 3월 31일까지입니다.",
    # 개행·목록 구조가 살아 있어야 한다 (#135 에서 8건이 깨진 자리)
    "연결 매출액은 31조 6,000억원입니다.\n\n- 2024년: 28조\n- 2023년: 25조",
    # ★날짜·금액의 하이픈을 assoc 코드로 오인하면 안 된다★
    #
    # **★이 케이스만 다문장이다 — 그게 요점이다★** (A 지적, 2026-08-31).
    #
    # 처음엔 단문이었는데 **그러면 문장이 통째로 잘려 `out` 이 비고
    # `"남는 게 없으면 원문 반환"` 안전장치(:497-499)가 살려준다.**
    # **필터를 검증한 게 아니라 안전장치를 검증하고 있었다** — `9 passed` 가
    # 그래서 나왔다. `#141` 때 A 가 잡은 *"keep 테스트가 공허하다"* 와 같은
    # 형태이고 **두 번째로 밟았다.**
    #
    # **뒷문장에 식별자를 안 넣어야** 안전장치가 개입 못 하고 필터가 검증된다.
    "계약 금액은 9,603,000,000원이고 기간은 2023-01-02부터 2026-03-31까지입니다. "
    "이는 사업보고서에 기재돼 있습니다.",
]

# **★A 가 만든 오탐 여덟★** (2026-08-31). 전부 **문장 둘 이상**이고 **뒷문장에
# 식별자가 없어** 안전장치가 개입 못 한다.
#
# **★뮤테이션 기대값을 갈라 적는다★** — 옛 정규식으로 되돌리면 **다섯만**
# 빨개진다. `①②⑤` 는 옛 것에서도 통과하므로 **회귀 가드지 "이 버그를 잡는
# 테스트" 가 아니다.**
STRIP_INTERNALS_FALSE_POSITIVE = [
    # ①②⑤ — 옛 정규식에서도 통과. 회귀 가드.
    "접수번호는 20250320001103 입니다. 공시일은 2025년 3월 20일입니다.",
    "사업연도 2023-2025 기준입니다. 세 해를 합산했습니다.",
    "표에 정리했습니다. 항목별 수치는 위와 같습니다.",
    # ★③④⑥⑦⑧ — 옛 정규식이 잘랐다★
    "계약 기간은 2024-01-01 ~ 2026-12-31 입니다. 총 3년입니다.",
    "전년 대비 1-2-3 배 늘었습니다. 성장세가 이어집니다.",
    "문의는 02-1234-5678 입니다. 담당 부서로 연결됩니다.",
    "K-IFRS 1109-2-1 을 적용했습니다. 금융상품 기준서입니다.",
    # ★v7 실제 답변형★ — 답의 본체가 앞 문장에 있다
    "수주잔고는 31조 6,007억원이며 기간은 2024-01-01부터 2026-12-31까지입니다. "
    "전년 대비 증가했습니다.",
]

# **★D·L 이 아닌 접두 · 한글 앞 · 마디 수 어긋남★** — `E′` 가 막는 자리.
STRIP_INTERNALS_E_PRIME = [
    "정관 A-1-2-3 조에 따라 결의했습니다. 이사회가 승인했습니다.",
    "제D-1-2-3호 의안입니다. 주주총회에서 다룹니다.",
    "2D-1-2-3 규격입니다. 생산라인에 적용됩니다.",
    "잔여물량 D-2024-01-15 기준입니다. 이후 변동이 없습니다.",
    "특허 D-10-2024-0012345 를 출원했습니다. 심사 중입니다.",
]


@pytest.mark.parametrize("text", STRIP_INTERNALS_DROP)
def test_strip_internals_drops_tool_names(text):
    """**★도구 이름이 답변에 나가면 안 된다★** (`v7`, 2026-08-31).

    심사자는 `list_filings` 를 넣을 데가 없다. `#135` 가 `limitations` 에서 같은
    것을 뗐는데 **`_reader_facing` 은 `limitations` 전용**이라 답변 본문을
    안 본다(A 지적).

    **`read_dart` 는 실재하지 않는 도구다** — 환각이라 `REGISTRY` 에 없고,
    그래서 레지스트리를 읽는 방식으로는 못 잡는다.
    """
    from app.agent import strip_internals
    out, dropped = strip_internals(text)
    assert dropped, f"도구 이름이 든 문장을 안 뺐다: {text[:70]}"
    from app.agent import _TOOLNAME
    assert not _TOOLNAME.search(out), f"도구 이름이 남았다: {out[:70]}"


@pytest.mark.parametrize("text", STRIP_INTERNALS_KEEP)
def test_strip_internals_keeps_legitimate_sentences(text):
    """**★SYSTEM 이 시킨 문구를 자르면 안 된다★.**

    `v7` 누수 다섯 줄 중 **셋이 정당한 문구**였다. `"도구"` 라는 낱말로 자르면
    거절과 수집 범위 고지를 통째로 먹는다 — 둘 다 `SYSTEM` 이 쓰라고 시킨 것이다.

        "제공된 도구로는 확인할 수 없습니다"       SYSTEM [없다고 말하지 않기]
        "수집 범위는 2023년 1월 2일부터…"          SYSTEM 이 밝히라고 시킨 사실

    **식별자만 본다.** 그리고 **개행을 안 건드린다** — `#135` 에서 `" ".join`
    으로 골드셋 8건이 깨졌다.
    """
    from app.agent import strip_internals
    out, dropped = strip_internals(text)
    assert not dropped, f"정당한 문장을 뺐다: {dropped}"
    assert out == text.strip(), "원문이 바뀌었다 — 개행도 글자다"


def test_strip_internals_keeps_original_when_nothing_left():
    """**남는 게 없으면 원문을 그대로 둔다.** 답을 통째로 잃는 게 더 나쁘다."""
    from app.agent import strip_internals
    only = "list_filings 로 먼저 doc_id 를 얻으세요."
    out, dropped = strip_internals(only)
    assert out == only and dropped == [], "통째로 지시문인데 답을 비웠다"


@pytest.mark.parametrize("text", STRIP_INTERNALS_FALSE_POSITIVE)
def test_strip_internals_does_not_eat_dates_and_numbers(text):
    r"""**★날짜·전화번호·배수를 `assoc` 으로 오인하면 안 된다★** (A 발견, 2026-08-31).

    첫 정규식이 `[A-Za-z]?-?\d+(?:-\d+){2,}` 라 **둘 다 optional** 이었고
    **순수 숫자-하이픈 열을 전부 잡았다.**

        "기간은 ★2023-01-02★ 부터 ★2026-03-31★ 까지입니다"  -> ★문장이 통째로 잘린다★

    **지표 ④(근거)를 지키려던 필터가 지표 ①(정확성)을 깎는다.**

    **★뮤테이션 기대값★** — 옛 정규식으로 되돌리면 **뒤 다섯만** 빨개진다.
    앞 셋(`접수번호`·`사업연도`·`표`)은 **옛 것에서도 통과**하므로 **회귀
    가드지 이 버그를 잡는 테스트가 아니다.**
    """
    from app.agent import strip_internals
    out, dropped = strip_internals(text)
    assert not dropped, f"정당한 문장을 뺐다: {dropped}"
    assert out == text.strip()


@pytest.mark.parametrize("text", STRIP_INTERNALS_E_PRIME)
def test_strip_internals_boundary_and_arity(text):
    """**★`D`·`L` 접두여도 마디 수와 앞 경계를 본다★** (`E′안`, 2026-08-31).

    `[DL]-` 로만 좁히면 셋이 남는다.

        ★제D-1-2-3호★ · ★2D-1-2-3★     앞 경계가 `[A-Za-z]` 뿐이라 한글·숫자 뒤에서 뚫린다
        ★D-2024-01-15★ · ★D-10-…★      마디 수가 안 맞는데 `{2,}` 라 통과

    **DB 전수로 `assoc` 54종이 ★전부 5마디★** 임을 확인하고 마디를 못 박았다.
    `제D-` 는 주주총회 의안 표기라 공시에 흔하다.

    **★적중은 그대로다★** — 아래 스키마 가드가 `54/54` 를 고정한다.
    """
    from app.agent import strip_internals
    out, dropped = strip_internals(text)
    assert not dropped, f"E′ 가 막아야 할 오탐인데 뺐다: {dropped}"


def test_assoc_pattern_matches_the_canonical_prefixes():
    """**★가드 ① — DB 없이 도는 최소 계약★.**

    `_ASSOC` 이 `D-`·`L-` 꼴 다섯 마디를 잡는가. **아래 `②` 가 DB 없는
    환경에서 skip 되므로 그때 유일하게 도는 검사다.**

    **상수를 같이 안 고치면 이건 안 빨개진다** — `②` 와 역할이 다르다.
    """
    from app.agent import _ASSOC
    for a in ("D-0-1-2-3", "L-0-1-2-3", "L-0-2-6-L1"):
        assert _ASSOC.search(f"'{a}' 섹션에서 확인했습니다"), f"{a} 를 못 잡는다"
    # ★L1 접미를 통째로 문다★ — 꼬리 경계를 안 넣은 이유가 이것이다
    m = _ASSOC.search("'L-0-2-6-L1' 섹션")
    assert m and m.group(0).rstrip("'").endswith("L1"), "L1 접미가 잘렸다"


def test_assoc_pattern_covers_every_assoc_in_the_corpus():
    """**★가드 ② — DB 전수. 새 접두·새 마디 수가 생기면 여기가 먼저 빨개진다★.**

    **`assoc` 접두의 정본이 코퍼스뿐이다.** `05_parse_periodic.py` 가 원본
    DART XML 의 `AASSOCNOTE` 를 그대로 쓰고 `schema.sql` 의 `assoc TEXT` 에
    제약이 없다. **코드에 접두 목록이 없다.**

    그래서 `E′` 가 마디를 다섯으로 못 박은 것이 **스키마 결합**이다 — 6마디가
    생기면 앞 다섯만 물어 매치 구간이 짧아진다. **그 사실을 이 검사가 잡는다.**

    **★이 검사는 로컬 전용이다★** — 저장소에 CI 설정이 없고(`.github` ·
    `.gitlab-ci.yml` · `Jenkinsfile` · `.circleci` 전부 없다) 서버에서도
    `pytest` 를 안 돌린다. **DB 가 없으면 skip 되어 아무것도 안 지킨다.**
    **완벽한 가드가 원리적으로 없고, 그 사실을 여기 적는 것이 가드의 일부다.**

    **표적은 `[A-Za-z]-` 꼴뿐이다** — `_root`·`TTL_*` 는 숫자-하이픈 열이
    아니라 `_TOOLMSG` 가 맡는 **별개 축**이고, **옛 정규식도 `0/4`** 라
    회귀가 아니다. **분모를 `58` 로 잡으면 표적 밖을 놓친 것처럼 읽힌다.**
    """
    import re
    import sqlite3

    from lib.paths import DB_PATH
    if not Path(DB_PATH).is_file():
        pytest.skip("DB 가 없다 — 이 가드는 로컬 전용이다")

    from app.agent import _ASSOC
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        rows = [r[0] for r in con.execute(
            "SELECT DISTINCT assoc FROM chunks WHERE assoc IS NOT NULL")]
    finally:
        con.close()

    target = [a for a in rows if re.match(r"^[A-Za-z]-", a)]
    assert target, "표적이 하나도 없다 — 쿼리가 틀렸다"
    missed = [a for a in target
              if not _ASSOC.search(f"'{a}' 섹션에서 확인했습니다")]
    assert not missed, (
        f"assoc {len(missed)}/{len(target)} 종을 못 잡는다 — "
        f"새 접두나 새 마디 수가 생겼다: {missed[:8]}")


# --------------------------- 본문을 안 읽고 본문 지표를 말하는 문장 (v7 (나'))
UNSOURCED_DROP = [
    # v7 M01 — list_filings 만 부르고 매출액을 답한다. ★값은 base_amount 다★
    ("또한, 현대건설의 2025년 사업보고서 기준 연결 매출액은 32조 6,702억 원입니다.\n\n"
     "계약 3건이 확인됩니다.", [], ["query_events", "list_filings"]),
    # v7 M08 — 전전기 값
    ("2023년 사업보고서 기준 연결 매출액은 1조 8,060억원입니다.\n\n조회를 마쳤습니다.",
     [], ["list_filings"]),
    # probe section_num — 도구를 하나도 안 부르고 자산총계를 답한다
    ("자산총계는 15,701,801백만원입니다.\n\n확인했습니다.", [], []),
]

UNSOURCED_KEEP = [
    # ★거절은 우리가 시킨 답이다★ — 지표 ⑦ 을 지키는 문장을 ④ 처방이 먹으면 안 된다
    ("제공된 공시 정보에서는 한국타이어를 찾을 수 없어, "
     "2025년 사업보고서 기준 매출액을 알려드릴 수 없습니다.", [], ["list_filings"]),
    # ★본문을 읽었으면 답하는 게 맞다★ — 이 시스템이 하라는 일이다.
    #
    # **★`results` 에 성공 서명을 넣는다★** (A 지적, 2026-09-04). 처음엔
    # `results` 를 빈 리스트로 두고 `called` 에만 `read_section` 을 넣었는데,
    # **조건 `B` 를 `ok` 기준으로 고치자 이 픽스처가 깨졌다** — 그게 맞다.
    # **부른 것과 읽은 것은 다르고, 픽스처가 그 차이를 안 담고 있었다.**
    ("2025년 사업보고서 기준 연결 매출액은 32조 6,702억 원입니다.",
     [{"ok": True, "doc_id": "periodic_x", "assoc": "D-0-3-1-0",
       "text": "매출액 32,670,200백만원"}],
     ["list_filings", "list_sections", "read_section"]),
    # ★search_chunks 도 본문을 준다★
    ("매출액은 3조 1,000억 원입니다.",
     [{"ok": True, "hits": [{"text": "매출액 …"}]}], ["search_chunks"]),
    # ★비율은 본문 값이 아니다★ — query_events 의 ratio 로 답할 수 있다
    ("매출액 대비 연구개발비 비중은 3.5%입니다.", [], ["list_filings"]),
    # 정형 도구가 준 값
    ("계약 금액은 9조 6,030억원이고 상대방은 Ford 입니다.", [], ["query_events"]),
]


@pytest.mark.parametrize("text,results,called", UNSOURCED_DROP)
def test_unsourced_figure_is_replaced(text, results, called):
    """**★본문을 안 읽고 본문 지표를 말하면 정적 문장으로 바꾼다★** (`v7`, 2026-09-04).

    `v7` 혼합 축에서 `list_filings` 만 부르고 본문 수치를 답한 회차가 일곱이다.

    **★지어냄이 아니라 도구 값 오귀속이다★** — `M01`·`M08` 의 값이
    `query_events` 가 돌려준 `base_amount`(계약 공시의 직전연도 매출액)와
    **글자 단위로 같았다.** 모델은 **손에 있는 수를 잘못된 라벨로** 옮겼다.

    **그래서 값 대조로는 못 잡는다** — 도구가 준 수라 교집합에 걸린다.
    **라벨과 열람 여부**로 판정한다.

    **★문장을 통째로 바꾼다★** — 절 단위로 끊으면 `"…이며,"` 가 남아 문장이
    깨지고, **깨진 문장은 심사자에게 품질 결함으로 보인다.** 빈 자리로 두면
    답이 잘린 것처럼 보이므로 **정적 문장을 넣는다.**
    """
    from app.agent import strip_unsourced_figures, _BODY_SUB
    out, dropped = strip_unsourced_figures(text, results, called)
    assert dropped, f"본문 미열람인데 안 바꿨다: {text[:60]}"
    assert _BODY_SUB in out, "정적 대체 문장이 없다 — 빈 자리는 답이 잘린 것처럼 보인다"


@pytest.mark.parametrize("text,results,called", UNSOURCED_KEEP)
def test_unsourced_filter_keeps_legitimate_answers(text, results, called):
    """**★네 갈래를 지켜야 한다★.**

        거절            `SYSTEM` 이 *"확인하지 못했다고 말해라"* 라고 시킨 답이다.
                        ★지표 ⑦ 을 지키는 문장을 지표 ④ 처방이 먹으면 안 된다★
        본문 열람 후     `read_section` 을 불렀으면 답하는 게 이 시스템의 일이다
        `search_chunks`  그 도구도 본문을 준다 — `hits` 가 있으면 읽은 것이다
        비율            `"매출액 대비 3.5%"` 는 `ratio` 로 답할 수 있다.
                        ★이 예외를 빼면 오탐이 0 -> 33 이 된다★ (실측)

    **`년` 을 수치 단위에서 뺀 것도 여기 걸린다** — 넣었더니 `"2025년 …
    매출액을 알려드릴 수 없습니다"` 가 잡혔다. **거의 모든 문장에 연도가 있다.**
    """
    from app.agent import strip_unsourced_figures
    out, dropped = strip_unsourced_figures(text, results, called)
    assert not dropped, f"정당한 문장을 바꿨다: {dropped}"
    assert out == text.strip()


# ------------------------------------ 본문이 필요한데 문서만 찾고 멈추는 자리 (v7 (나'))
def test_suggest_section_maps_body_labels_to_constants():
    """**★질문이 본문 지표를 묻고 문서를 찾았으면 `assoc` 하나를 준다★**
    (`v7` `(나')`, 2026-09-04).

    `(나')` 일곱이 전부 `list_filings` 뒤에 `stop` 했다. **끊긴 고리가
    `LF -> LS` 하나**이고 `LS` 뒤는 `_force_next` 가 이미 `read_section` 을
    강제한다(그 자리 거부율 `0/10`).

    **★`title` 이 아니라 `assoc` 상수를 쓴다★** — `title` 은 청크마다 흔들린다
    (같은 `assoc` 인데 `"1. 회사의 개요"` · `"(2) 연결대상회사의 변동내용"`).
    **`assoc` 은 표준 서식 ID 라 회사·연도와 무관하게 같다** — DB 전수 실측
    (`요약재무정보` `D-0-3-1-0` 1,051문서 · `배당에 관한 사항` `D-0-3-6-0` 1,027).
    """
    from app.agent import suggest_section
    ok = {"ok": True, "total": 1}
    assert suggest_section("연결 매출액은?", ok)[0] == "D-0-3-1-0"
    assert suggest_section("자본총계는?", ok)[0] == "D-0-3-1-0"
    assert suggest_section("현금배당금총액은?", ok)[0] == "D-0-3-6-0"
    assert suggest_section("주당 배당금은?", ok)[0] == "D-0-3-6-0"


def test_suggest_section_does_not_fire_when_it_cannot_tell():
    """**★모르면 안 준다 — 하방 `0` 이다★.**

        매칭 0개    정형 질의다. 지금 동작 그대로
        ★매칭 2개★  ★어느 쪽인지 모른다★ — 목록을 주면 모델이 고르게 되고
                    ★고르는 자리가 A06·A09 가 틀리던 자리다★
        문서 0건    쥐어줄 문서가 없다
    """
    from app.agent import suggest_section
    ok = {"ok": True, "total": 1}
    assert suggest_section("가장 큰 계약은?", ok) is None
    # ★둘 다 매칭★ — "매출액 대비 배당성향"
    assert suggest_section("매출액 대비 배당성향은?", ok) is None
    assert suggest_section("연결 매출액은?", {"ok": True, "total": 0}) is None
    assert suggest_section("연결 매출액은?", {"ok": False}) is None


def test_suggest_section_stays_small():
    """**★응답을 키우면 도달이 깎인다★** — `note1` 이 응답에 안내를 붙여 `-46%p`.

    **넣는 것이 필드 하나여야 한다.** 안내 문장을 넣었더니 응답이 `+11.3%`
    커져서 뺐다(실측).

    ```
    read_next {"doc_id","assoc"}   응답 +6.51% · ★프롬프트 +2.12%★
    amount_sum(채택 · 도달 유지)                  프롬프트 ★+1.662%★
    ```
    """
    import json
    from app.agent import _CHAIN_HINT
    payload = json.dumps({"doc_id": "periodic_20260310002820",
                          "assoc": "D-0-3-1-0"}, ensure_ascii=False)
    assert len(payload) < 90, f"삽입 필드가 크다 ({len(payload)}자) — note1 축이다"
    assert len(_CHAIN_HINT) == 2, "화이트리스트를 넓히면 오매칭이 난다"


def test_unsourced_filter_is_not_defeated_by_a_failed_read():
    """**★커밋 3 이 이 검사를 무력화하면 안 된다★** (A 지적, 2026-09-04).

    조건 `B` 를 `"read_section" in called` 로 두면 이 경로가 산다.

        섹션 힌트를 쥐어줌  ->  `read_section` 호출  ->  ★`ok=False`★
        ->  `called` 에는 들어감  ->  ★이 검사가 안 걸린다★

    **`_section_exists` 가 막는 건 없는 `assoc` 하나뿐**이고 `ok=False` 는
    **인자 오류·페이지 초과·본문 없음**으로도 난다. **부른 것과 읽은 것은 다르다.**

    그래서 `called` 가 아니라 **`results` 의 성공 서명**을 본다.
    """
    from app.agent import strip_unsourced_figures
    text = "2025년 사업보고서 기준 연결 매출액은 32조 6,702억 원입니다.\n\n확인했습니다."

    # ★실패한 read_section — 부르긴 했지만 못 읽었다★
    failed = [{"ok": False, "doc_id": "periodic_x", "reason": "본문이 수록되지 않았습니다"}]
    _, dropped = strip_unsourced_figures(text, failed, ["list_filings", "read_section"])
    assert dropped, "read_section 이 실패했는데 읽은 것으로 셌다 — 커밋 3 이 무력화한다"

    # ★성공한 read_section — 읽었으면 답하는 게 맞다★
    okr = [{"ok": True, "doc_id": "periodic_x", "assoc": "D-0-3-1-0", "text": "매출액 …"}]
    _, kept = strip_unsourced_figures(text, okr, ["list_filings", "read_section"])
    assert not kept, "본문을 읽었는데 지웠다"


def test_refusal_guard_is_defence_in_depth_not_a_live_filter():
    """**★조건 `C` 는 현재 표본에서 `0`건을 막는다★** (2026-09-04 실측).

    처음에 `L03`(*"…찾을 수 없어, 2025년 … 매출액을 알려드릴 수 없습니다"*)이
    잡혀서 **둘을 같이 넣었다** — `년` 제거와 거절 보호.

    **★실제로 막은 것은 `년` 제거다.★** 회차 전수(`14,795`문장)에서 조건 `C` 가
    구해낸 문장이 **`0`건**이다. `REFUSAL_MARKERS` 15개 중 어느 것도
    `라벨 + 수치` 조건과 같은 문장에서 만나지 않았다.

    **그래도 남긴다** — `"매출액은 3조원 규모로 확인되지 않습니다"` 같은 형태가
    나오면 그때 막는다. **다만 `"이 가드가 일하고 있다"` 고 적으면 거짓이다.**
    """
    from app.agent import strip_unsourced_figures
    # 조건 A·B 를 통과하면서 거절인 문장 — ★C 만이 막는다★
    text = "매출액은 3조 1,000억원 규모이나 제공된 공시에서 확인할 수 없습니다."
    _, dropped = strip_unsourced_figures(text, [], ["list_filings"])
    assert not dropped, "거절 문장을 지웠다 — 지표 ⑦ 을 지키는 답이다"


# ------------------------------------------------ 표에서 당기 값을 직접 뽑는다 (커밋 4)
def test_summary_parser_takes_the_current_period_column():
    """**★`M01` 의 오답이 그 표의 전기 컬럼이었다★** (2026-09-04).

    ```
    | 매출액 | ★31,062,912★ | ★32,670,268★ | 29,651,357 |
                당기(2025)      ★전기(2024)★
    M01 답변 "32조 6,702억" = 32,670,268 = ★전기★
    ```

    **`query_events` 의 `base_amount`(계약 공시의 직전연도 매출액)와 같은 수다** —
    모순이 아니라 **같은 값의 두 출처**다. **`"당기 = 첫 숫자 컬럼"` 을 코드가
    정하면 그 자리가 풀린다.**

    **정답 대조로 게이트를 통과했다**(API `0`회) — 현대건설
    `periodic_20260318001395` `31,062,912백만원` · LS ELECTRIC
    `periodic_20260318001243` `4,965,799백만원`.

    **★두산퓨얼셀 `260,886` 게이트는 철회했다★** (2026-09-04). `v5 A10` 정답
    키가 저장소에 없고, `260,886` 은 `D-0-3-1-0` 1,051문서 전수에서 안 나오며,
    그 회사의 2023 사업보고서(`periodic_20240318000856`)는 **파싱 실패**다.
    `doc_id` 없이 적은 수 하나가 그렇게 됐다.
    """
    from app.agent import parse_summary_financials
    text = ("**가. 연결요약재무제표**\n(단위: 백만원)\n"
            "| 구 분 | 제76기 | 제75기 |\n|---|---|---|\n"
            "| 매출액 | 31,062,912 | 32,670,268 |\n"
            "| 영업이익 | 653,006 | 1,151,933 |\n")
    got = parse_summary_financials(text)
    assert got["매출액"]["value"] == 31_062_912, "전기를 골랐다 — M01 과 같은 실패다"
    assert got["매출액"]["unit"] == "백만원", "단위가 없으면 100만배 오답이 난다"


def test_summary_parser_refuses_separate_financials():
    """**★별도 표를 주면 지금보다 나쁘다★** — 틀린 값을 **근거 있게** 답하게 되고
    **커밋 2 가 그것을 못 막는다.**

    같은 섹션에 `가. 요약연결재무정보` 와 `나. 요약재무정보(별도)` 가 같이 있다.
    **연결 표가 없으면 안 넣는다** — 하방 `0`.
    """
    from app.agent import parse_summary_financials
    sep = ("**나. 요약재무정보(별도)**\n(단위: 백만원)\n"
           "| 구 분 | 제76기 |\n|---|---|\n| 매출액 | 16,512,462 |\n")
    assert parse_summary_financials(sep) == {}, "별도 표에서 값을 뽑았다"
    # 단위가 없으면 안 넣는다
    nounit = "**가. 연결요약재무제표**\n| 매출액 | 31,062,912 |\n"
    assert parse_summary_financials(nounit) == {}, "단위 없이 값을 뽑았다"


def test_summary_parser_survives_a_repeated_table_head():
    """**★같은 문면의 머리가 두 번 나오면 구간이 빈 조각으로 잘렸다★** (2026-09-04).

    제목 줄 한 번, 표 바로 위에 한 번 — **연결 표를 찾은 921문서의 `47.6%`**
    가 그렇고, `30.1%` 는 그래서 구간에 표 행이 3줄도 없었다. 신한지주가 그
    자리에 있었다 (`M05`).

    **문면이 다른 머리에서만 끊는다.** 아래 픽스처는 **고치기 전 파서가 반드시
    `{}` 를 내는 모양**이다 — 그래야 이 테스트가 죽은 코드를 지키지 않는다.
    """
    from app.agent import parse_summary_financials
    dup = ("**(1) 요약 연결재무상태표**\n"
           "| 주식회사 신한금융지주회사와 그 종속기업 | (단위 : 백만원) |\n"
           "|---|---|\n"
           "**(1) 요약 연결재무상태표**\n"
           "| 과 목 | 제25기 | 제24기 |\n|---|---|---|\n"
           "| 자산총계 | 786,013,485 | 740,000,000 |\n"
           "| 자본총계 | 60,372,324 | 58,000,000 |\n")
    got = parse_summary_financials(dup)
    assert got.get("자본총계", {}).get("value") == 60_372_324, \
        f"중복 머리에서 구간이 잘렸다 — 받은 것 {got}"
    assert got["자본총계"]["unit"] == "백만원"

    # **별도 머리는 문면이 달라 그대로 경계로 남는다** — 연결 가드가 안 약해진다.
    with_sep = dup + ("**(2) 요약 별도재무상태표**\n(단위: 백만원)\n"
                      "| 과 목 | 제25기 |\n|---|---|\n| 매출액 | 999,999 |\n")
    assert "매출액" not in parse_summary_financials(with_sep), \
        "중복 머리를 건너뛰다가 별도 표까지 삼켰다"


def test_summary_parser_strips_enumerated_row_labels():
    """**★금융회사 표는 행 라벨에 로마숫자를 단다★** (2026-09-04).

    `Ⅰ. 영업수익` · `III.영업이익` · `3. 매출액` 이 그대로면 별칭에 안 걸린다.
    전수에서 이 하나로 매출액 `+19` 문서가 회수됐다.

    **`영업수익(매출액)` 의 닫는 괄호는 일부러 안 건드린다** — 그것까지 고치면
    **값이 바뀌는 문서가 13건** 나온다(전부 `영업이익`, 더 이른 로마숫자 행을
    잡는다). **커버 `+14` 를 얻자고 값 13 을 흔들지 않는다.**
    """
    from app.agent import parse_summary_financials
    for label in ("Ⅰ. 영업수익", "III.영업이익", "3. 매출액", "가. 매출액"):
        text = ("**가. 연결요약재무제표**\n(단위: 백만원)\n"
                "| 구 분 | 당기 | 전기 |\n|---|---|---|\n"
                f"| {label} | 4,965,799 | 4,551,837 |\n")
        got = parse_summary_financials(text)
        assert got, f"'{label}' 이 번호 접두 때문에 안 걸렸다"
        assert next(iter(got.values()))["value"] == 4_965_799, \
            f"'{label}' 에서 전기를 골랐다"


def test_parsed_figure_use_is_compared_after_won_conversion():
    """문자열이 아니라 **원 단위 환산값**을 0.5% 문턱으로 대조한다.

    모델은 억 단위에서 반올림한다. 아래 둘은 실제 M03·M01 값이고 각각
    0.002%·0.00004% 차이다. `"약 31조"`의 0.20%도 사람 확인에서 빼되,
    인접한 전기 컬럼(5.17%)은 사용으로 오인하면 안 된다.
    """
    from app.agent import _uses_parsed_figure
    m03 = {"value": 4_965_799, "unit": "백만원"}
    m01 = {"value": 31_062_912, "unit": "백만원"}
    assert _uses_parsed_figure("매출은 4조 9,657억 원입니다.", m03)
    assert _uses_parsed_figure("매출은 31조 629억입니다.", m01)
    assert _uses_parsed_figure("매출은 약 31조원입니다.", m01)
    assert not _uses_parsed_figure("매출은 32조 6,702억원입니다.", m01), \
        "전기 컬럼을 당기 파서 값 사용으로 셌다"


def test_parsed_figure_use_supports_only_korean_money_units():
    """답변 쪽 판정 범위는 `조·억·만·원`이고 연도·퍼센트는 금액이 아니다."""
    from app.agent import _answer_money_values, _uses_parsed_figure
    assert _answer_money_values("2조 3억 4만 5원") == [2_000_300_040_005]
    assert _uses_parsed_figure("주당 현금배당금은 6,800원입니다.",
                               {"value": 6_800, "unit": "원"})
    assert not _uses_parsed_figure("2025년 기준 6,800%입니다.",
                                   {"value": 6_800, "unit": "원"})


def test_dividend_parser_picks_common_stock_not_face_value():
    """**★`M11` 이 틀린 값이 같은 표의 `주당액면가액` 행이었다★** (`5,000원`).

    ```
    | 주당액면가액(원)   |        | ★5,000★ |   <- M11 오답
    | 주당 현금배당금(원) | 보통주  | ★6,800★ |   <- 정답
    | 주당 현금배당금(원) | 우선주  |    -    |
    ```

    **라벨 완전일치**라 `주당액면가액` 은 안 걸리고, **2열이 `보통주`/`우선주`
    구분**이라 보통주 행만 쓴다. **구분이 안 되면 안 넣는다.**

    **단위가 라벨 괄호 안에 있다** — `현금배당금총액(백만원)`.
    """
    from app.agent import parse_dividends
    text = ("| 주당액면가액(원) |  | 5,000 | 5,000 |\n"
            "| 현금배당금총액(백만원) |  | 2,642,499 | 2,559,044 |\n"
            "| 주당 현금배당금(원) | 보통주 | 6,800 | 6,500 |\n"
            "| 주당 현금배당금(원) | 우선주 | - | - |\n")
    got = parse_dividends(text)
    assert got["주당현금배당금"]["value"] == 6_800, "우선주나 액면가를 골랐다"
    assert got["주당현금배당금"]["unit"] == "원"
    assert got["현금배당금총액"]["value"] == 2_642_499
    assert got["현금배당금총액"]["unit"] == "백만원", "단위가 라벨에 있다"


def test_asks_for_matches_shortened_metric_names():
    """**★정식 명칭이 질문에 그대로 나와야만 통과하던 필터★** (2026-09-04).

    전에는 `k in question.replace(" ", "")` 였다. 우리 `M01`~`M12` 는 열두 개
    다 통과하지만 **평가 문항은 못 본다** — `"순이익"` 이라고만 쓰면
    `"당기순이익"` 이 안 걸려 **파서가 값을 쥐고도 안 준다.**

    **넓히되 옆 지표를 물지 않아야 한다.** 아래 차단 넷이 그 경계다.
    """
    from app.agent import _asks_for
    for q, k in [("삼성전자의 2025년 순이익은?", "당기순이익"),
                 ("KB금융의 총자산은?", "자산총계"),
                 ("SK의 자기자본은?", "자본총계"),
                 ("기아의 배당금총액은?", "현금배당금총액"),
                 ("보통주 주당 배당금은?", "주당현금배당금"),
                 ("연결 매출액 중 어느 쪽이 더 큰가?", "매출액")]:
        assert _asks_for(q, k), f"'{q}' 가 {k} 를 물었는데 안 걸렸다"

    # **차단** — 옆 지표를 물면 틀린 값을 근거 있게 답하게 된다
    for q, k in [("삼성전자의 매출채권은?", "매출액"),
                 ("현대차의 영업이익률은 몇 %인가?", "영업이익"),
                 ("순이익률은 얼마인가?", "당기순이익"),
                 # ★M10★ — 비중을 묻는데 매출액을 주면 모델이 그걸 답으로 쓴다
                 ("수출이 매출에서 차지하는 비중은?", "매출액")]:
        assert not _asks_for(q, k), f"'{q}' 에 {k} 값을 줬다"


def test_dividend_parser_splits_on_the_kind_column():
    """**★지표마다 구분 유무가 다르다★** (2026-09-04 실측, 1,027문서).

    ```
    현금배당금총액   966건 전부 행 1개 · 2열 빈칸   회사 전체 합계 -> 통과
    주당현금배당금   665건 전부 2열에 "보통주"      주식 종류로 갈린다 -> 보통주만
    ```

    docstring 이 *"구분이 안 되면 안 넣는다"* 였는데 **그대로 막으면
    현금배당금총액이 `773 -> 0`** 이 된다. 코드 쪽이 맞았다.
    """
    from app.agent import parse_dividends
    # 구분이 없는 지표 — 2열이 비면 그 행을 쓴다
    total = ("| 현금배당금총액(백만원) |  | 1,234 | 1,000 |\n")
    assert parse_dividends(total)["현금배당금총액"]["value"] == 1_234

    # 주식 종류로 갈리는 지표 — 우선주 행을 고르면 안 된다
    per = ("| 주당현금배당금(원) | 보통주 | 6,800 | 6,500 |\n"
           "| 주당현금배당금(원) | 우선주 | 6,850 | 6,550 |\n")
    assert parse_dividends(per)["주당현금배당금"]["value"] == 6_800

    # **★보통주를 못 가르면 안 넣는다★** — 구분이 병합 셀로 표 밖에 있어
    # 2열이 `-` 인 표가 220건 있다. 값이 갈리므로 원리적으로 못 고른다.
    unknown = ("| 주당현금배당금(원) | - | 600 | 600 |\n"
               "| 주당현금배당금(원) | - | 650 | 650 |\n")
    assert "주당현금배당금" not in parse_dividends(unknown), \
        "보통주를 못 가르는 표에서 값을 뽑았다 — 우선주일 수 있다"


def test_agent_imports_without_a_preloaded_sys_path():
    """**`lib` 은 `preprocessing/lib/` 에 있다.**

    전에는 `from app.tools import ...` 가 그 경로를 넣어주는 데 기대고 있었고,
    `from lib.paths import DB_PATH` 가 **그보다 먼저** 있었다. import 순서가
    바뀌면 `ModuleNotFoundError: No module named 'lib'` 이 난다 —
    **실제로 물렸다.** `agent.py` 가 자기 경로를 직접 넣는다.
    """
    import subprocess
    import sys as _sys
    from pathlib import Path as _Path
    root = _Path(__file__).resolve().parents[1]
    r = subprocess.run([_sys.executable, "-c", "import app.agent"],
                       cwd=root, capture_output=True, text=True)
    assert r.returncode == 0, f"맨손 import 가 죽는다:\n{r.stderr[-400:]}"


def test_agent_uses_the_shared_db_connection():
    """**`sqlite3.connect` 를 직접 부르면 `_common` 이 정한 것 둘을 잃는다** —
    `:memory:` 분기(테스트가 쓴다)와 `row_factory = sqlite3.Row`.
    규약은 `CLAUDE.md` §8 이다.
    """
    import re as _re
    from pathlib import Path as _Path
    src = (_Path(__file__).resolve().parents[1] / "app" / "agent.py").read_text(encoding="utf-8")
    assert not _re.search(r"sqlite3\.connect\(", src), \
        "agent.py 가 sqlite3.connect 를 직접 부른다 — _common.connect() 를 쓸 것"


def test_commit2_keeps_a_sentence_that_uses_a_parsed_figure():
    """**★커밋 2 가 커밋 4 의 정답을 지우고 있었다★** (2026-09-05 측정에서 잡았다).

    `M11` 실측:

    ```
    [표] D-0-3-6-0 — 주당현금배당금 ★6,800원★      커밋 4 가 값을 줬다
    [표:사용] 주당현금배당금 6,800원                ★모델이 그 값을 썼다★
    [출처] …제거 — "기아의 … 주당 현금배당…"         ★커밋 2 가 지웠다★
    최종 답변 "해당 수치는 … 확인하지 못했습니다."     ★정답이 사라졌다★
    ```

    커밋 4 는 `read_section_text()` 로 **DB 에서 직접** 읽어 도구를 안 부르므로
    `results` 에 성공 서명이 안 생긴다. 형식적으로는 "본문 미열람" 이 맞지만
    **실질적으로는 우리 코드가 읽어 준 값**이다.

    **★통째로 봐주면 안 된다★** — 모델이 파서 값을 **무시하고 엉뚱한 수를
    말한** 문장까지 통과한다. 그게 `M01` 의 전기 컬럼 오답 경로다.
    **문장 단위로, 그 문장이 파서 값을 담을 때만 살린다.**
    """
    from app.agent import strip_unsourced_figures
    results = [{"ok": True, "total": 2,
                "parsed_figures": {"주당현금배당금": {"value": 6800, "unit": "원"}}}]

    # ① 파서 값을 쓴 문장은 살아야 한다
    good = "기아의 2025년 사업보고서 기준 보통주 주당 현금배당금은 6,800원입니다."
    out, dropped = strip_unsourced_figures(good, results, ["query_events"])
    assert "6,800" in out, f"파서 값을 쓴 문장이 지워졌다: {out}"
    assert not dropped

    # ② **파서 값을 무시하고 다른 수를 말하면 그대로 지운다** — M01 오답 경로
    bad = "기아의 2025년 사업보고서 기준 보통주 주당 현금배당금은 5,000원입니다."
    out2, dropped2 = strip_unsourced_figures(bad, results, ["query_events"])
    assert "5,000" not in out2, f"파서 값과 다른 수가 살아남았다: {out2}"
    assert dropped2, "엉뚱한 수인데 안 지웠다"

    # ③ 억 단위 반올림도 살린다 — 문자열이 아니라 원 단위 환산으로 가른다
    fin = [{"ok": True, "parsed_figures":
            {"매출액": {"value": 31_062_912, "unit": "백만원"}}}]
    rounded = "현대건설의 2025년 연결 매출액은 31조 629억 원입니다."
    out3, _ = strip_unsourced_figures(rounded, fin, ["list_filings"])
    assert "31조" in out3, f"억 단위 반올림이 지워졌다: {out3}"


def test_money_units_come_from_one_dict():
    """**★두 정규식이 단위 목록을 따로 들고 있었다★** (커밋 A, 2026-09-05).

    `_ANSWER_MONEY` 에만 `십억` 을 더했더니 **`_HAS_NUM`(커밋 2 의 문지기)과
    어긋난 상태로 배포됐다.** 한 사전(`_MONEY_UNITS`)에서 둘 다 만든다.
    """
    from app.agent import (_ANSWER_MONEY_SCALE, _HAS_NUM, _MONEY_UNITS,
                           _UNIT_ALT)
    assert set(_ANSWER_MONEY_SCALE) == set(_MONEY_UNITS) | {"원"}, \
        "두 사전의 단위 집합이 어긋났다"
    for unit, mult in _MONEY_UNITS.items():
        assert _ANSWER_MONEY_SCALE[unit] == mult, f"{unit} 배수가 다르다"
    # **★긴 단위가 먼저 와야 한다★** — 안 그러면 "백만원" 이 "만원" 으로 잘린다
    order = _UNIT_ALT.split("|")
    assert order.index("백만") < order.index("만"), "짧은 단위가 먼저다"
    assert order.index("십억") < order.index("억"), "짧은 단위가 먼저다"
    assert _HAS_NUM.search("1,234백만원"), "기존 표기를 놓쳤다"


def test_has_num_reads_spaced_and_large_units():
    """**★`"백만 원"`(띄움)이 전수 28건인데 안 걸렸다★** (13파일 445회차).

    `_HAS_NUM` 은 `"만 원"` 만 공백을 허용하고 `"백만원"` 은 붙여쓰기만 봤다.
    `"653십억 원"`(`M09`)도 못 봤다.
    """
    from app.agent import _HAS_NUM, _answer_money_values
    for text, want in [("653십억 원", 653e9), ("771,301백만 원", 771_301e6),
                       ("1,234백만원", 1_234e6), ("9천만 원", 9e7)]:
        assert _HAS_NUM.search(text), f"'{text}' 를 못 봤다"
        got = _answer_money_values(text)
        assert got and abs(got[0] - want) / want < 1e-9, f"'{text}' -> {got}"


def test_share_count_is_not_money():
    """**★`M12` 의 `"23백만 주"` 는 금액이 아니다★.**

    `(?!\s*주)` 를 **단위 직후**에 둔다. `\s*` 뒤에 두면 **백트래킹으로 뚫린다**
    — `\s*` 가 `0`개로 줄면서 전방탐색 위치가 공백이 되어 통과한다.
    """
    from app.agent import _HAS_NUM, _answer_money_values
    assert not _HAS_NUM.search("23백만 주"), "주식 수를 금액으로 봤다"
    assert not _answer_money_values("23백만 주"), "주식 수를 금액으로 환산했다"
    assert _HAS_NUM.search("23백만 원"), "같은 수의 원 표기를 놓쳤다"


def test_evidence_lifts_the_document_the_answer_used():
    """**★정답 문서가 근거 목록 맨 뒤에 있었다★** (커밋 B, 2026-09-05).

    ```
    M01 ★21/21★     M08 ★10/10★     M03 ★7/7★
    ```

    `query_events` 가 돌려준 계약 공시 접수번호가 앞을 다 차지하고, **정작
    수치를 뽑은 사업보고서가 맨 뒤**로 밀린다. `cites[:5]` 라 잘려서
    **심사자가 근거를 못 따라간다**(지표 ②).

    **`[:5]` 를 늘리는 것으로는 안 풀린다** — `M01` 은 스물한 번째다.
    **끌어올려야 한다.**
    """
    from app.agent import _evidence
    # 계약 공시 여섯 뒤에 사업보고서가 온다 — 커밋 4 가 그 문서에서 값을 뽑았다
    results = [
        {"ok": True, "events": [{"rcept_no": f"2025010180000{i}"} for i in range(6)]},
        {"ok": True, "filings": [{"doc_id": "periodic_20260318001395"}],
         "read_next": {"doc_id": "periodic_20260318001395", "assoc": "D-0-3-1-0"},
         "parsed_figures": {"매출액": {"value": 31_062_912, "unit": "백만원"}}},
    ]
    got = _evidence(results)
    assert got[0] == "20260318001395", f"쓴 문서가 앞에 안 왔다: {got[:3]}"
    assert len(got) == 7, "끌어올리기가 접수번호를 버렸다"
    assert set(got[1:]) == {f"2025010180000{i}" for i in range(6)}, \
        "나머지 순서가 망가졌다"


def test_evidence_lifts_every_answer_document():
    """**★`M05` 는 두 문서다★** (신한지주·하나금융지주). 하나만 올리면 안 된다.

    `read_section` 성공(`ok`∧`text`)도 같이 올린다 — 모델이 그 본문을 읽었다.
    """
    from app.agent import _evidence
    results = [
        {"ok": True, "events": [{"rcept_no": "20250101800001"}]},
        {"ok": True, "doc_id": "periodic_20260318000826", "text": "…요약재무정보…"},
        {"ok": True, "filings": [{"doc_id": "periodic_20260316001292"}],
         "read_next": {"doc_id": "periodic_20260316001292", "assoc": "D-0-3-1-0"},
         "parsed_figures": {"자본총계": {"value": 45_645_554, "unit": "백만원"}}},
    ]
    got = _evidence(results)
    assert set(got[:2]) == {"20260318000826", "20260316001292"}, \
        f"두 문서를 다 못 올렸다: {got[:3]}"
    assert got[2] == "20250101800001"


def test_citation_cap_stays_five():
    """**★상한은 다섯 그대로다★** — 처음에 `10` 으로 늘렸다가 되돌렸다.

    **끌어올리기가 들어가면 정답 문서가 `1`위**라 늘릴 이유가 없다.
    `09-04` 로그 전건에서 **최악 순위 `1` · 5위 밖 `0`건**이다.
    **상한을 늘리면 근거가 아니라 목록이 된다.**
    """
    from app.agent import attach_citations
    results = [{"ok": True, "events": [{"rcept_no": f"2025010180{i:04d}"}
                                       for i in range(12)]}]
    out = attach_citations("현대건설의 계약 금액 합계는 31조 원입니다.", results)
    assert out.count("2025010180") == 5, "근거 개수가 다섯이 아니다"


def test_lifted_document_fits_in_the_five_cap():
    """**끌어올리기가 상한 안에 정답 문서를 넣는다** — 그게 상한을 안 늘린 근거다.

    `M05` 처럼 **두 문서가 답**이어도 둘 다 앞에 오므로 다섯 안에 든다.
    """
    from app.agent import attach_citations
    results = [
        {"ok": True, "events": [{"rcept_no": f"2025010180{i:04d}"} for i in range(12)]},
        {"ok": True, "doc_id": "periodic_20260318000826", "text": "…"},
        {"ok": True, "filings": [{"doc_id": "periodic_20260316001292"}],
         "read_next": {"doc_id": "periodic_20260316001292"},
         "parsed_figures": {"자본총계": {"value": 45_645_554, "unit": "백만원"}}},
    ]
    out = attach_citations("하나금융지주의 연결 자본총계는 45조 원입니다.", results)
    for rc in ("20260318000826", "20260316001292"):
        assert rc in out, f"답에 쓴 문서 {rc} 가 다섯 안에 없다"


def test_code_fill_replaces_the_static_sentence():
    """**★코드 보충 — 지운 자리에 파서 값을 쓴다★** (커밋 C, 2026-09-05).

    **모델은 값을 무시하지 않았다. 환산에서 흘렸다** (`09-04` 실측).

    ```
    M01  31,062,912백만원 -> "31,062억"      ★0.01배★
    L02    280,572,751,176원 -> "2,805,727억" ★10⁶배★
    ```

    표적이 모델 행동이 아니라 **산술**이라 **코드가 하면 된다.**
    **★이어붙이지 않고 교체한다★** — 뒤에 붙이면
    `"확인하지 못했습니다. 매출액은 31조입니다"` 가 된다.
    """
    from app.agent import _BODY_SUB, strip_unsourced_figures
    results = [{"ok": True,
                "parsed_figures": {"매출액": {"value": 31_062_912, "unit": "백만원"}}}]
    wrong = "또한, 현대건설의 2025년 사업보고서 기준 연결 매출액은 **31,062억 원**입니다."
    out, dropped = strip_unsourced_figures(wrong, results, [])
    assert dropped, "자릿수를 흘린 문장을 안 지웠다"
    assert "31조 629억" in out, f"파서 값으로 안 바꿨다: {out}"
    assert _BODY_SUB not in out, "정적 문장이 남았다 — 교체가 아니라 폴백이다"
    assert "확인하지 못했습니다" not in out, "이어붙였다"

    # **★파서 값이 없으면 지금 동작 그대로★** — 하방 0
    out2, d2 = strip_unsourced_figures(wrong, [{"ok": True, "total": 1}], [])
    assert d2 and _BODY_SUB in out2, "값이 없는데 보충이 발동했다"


def test_display_is_ported_from_the_gate_candidate():
    """**★`analysis/check_display.py` 의 후보를 그대로 옮긴 것이다★** (커밋 D).

    독립 구현하지 않는다 — 그 파일의 `④` 가 **정본과 후보를 전수로 대조**해
    **이식 사고**를 잡는다. `②③` 의 수(`0 / 5,249` · 최악 `2.498e-04`)가
    후보 기준이라, **한 줄이라도 흘리면 그 수를 인용할 수 없다.**

    **★계약은 `display(value, unit)` 다★** — 파서 값과 파서 단위를 받는다.
    처음에 `_format_money(won)`(원 단위 하나)으로 **독립 구현했다가 게이트가
    `TypeError` 로 잡았다.** 이름은 맞고 **계약이 달랐다.**
    """
    from app.agent import _DISPLAY_TOL, _GEN_TOL, _answer_money_values, display
    assert _GEN_TOL * 2 <= _DISPLAY_TOL, "생성 문턱이 검증에 붙으면 검증이 항등이 된다"

    # **억까지는 무조건 내려간다** — 문턱만 보고 멈추면 "31조 원" 이 된다
    assert display(31_062_912, "백만원") == "31조 629억 원"
    assert display(653_006, "백만원") == "6,530억 원"
    assert display(-40, "억원") == "-40억 원", "부호를 잃었다"
    for unit in ("십억", "백만", "천"):
        assert unit not in display(280_572_751_176, "원"), f"{unit} 을 썼다"

    # **써놓은 것을 우리 판정기가 다시 읽어 원값과 맞아야 한다**
    scale = {"백만원": 10**6, "원": 1, "억원": 10**8}
    for value, unit in ((31_062_912, "백만원"), (653_006, "백만원"),
                        (2_702_799_337_370, "원"), (280_572_751_176, "원"),
                        (6_800, "원"), (-40, "억원")):
        won = float(value) * scale[unit]
        back = _answer_money_values(display(value, unit))
        assert back, f"{value}{unit} 의 표기를 다시 못 읽는다"
        assert abs(back[0] - won) / abs(won) < _DISPLAY_TOL,             f"{value}{unit} -> {display(value, unit)} -> {back[0]}"




def test_parsed_figures_expose_display_first_and_keep_value_unit():
    """**★"표기" 를 맨 앞에 넣고 `value`·`unit` 은 그대로 둔다★** (커밋 D).

    모델은 `31,062,912` 와 `백만원` 을 받아 **환산에서 흘렸다**
    (`M01` `0.01`배 · `L02` `10⁶`배). **읽는 순서가 곧 쓰는 순서**라 맨 앞이다.

    **★`value`·`unit` 을 지우면 그 자리에서 죽는다★** — 마커가
    `v['value']:,` 로 포맷하므로 `str` 이면 `TypeError` 가 나고 **그 회차가
    통째로 날아간다.** 더하기만 한다.
    """
    from app.agent import display
    figs = {"매출액": {"value": 31_062_912, "unit": "백만원"}}
    out = {k: {"표기": display(v["value"], v["unit"]), **v} for k, v in figs.items()}
    v = out["매출액"]
    assert list(v)[0] == "표기", f"표기가 맨 앞이 아니다: {list(v)}"
    assert v["표기"] == "31조 629억 원"
    assert v["value"] == 31_062_912 and v["unit"] == "백만원", "value·unit 을 잃었다"
    # 마커가 그대로 포맷할 수 있어야 한다 — str 이면 여기서 TypeError 다
    assert f"{v['value']:,}{v['unit']}" == "31,062,912백만원"
