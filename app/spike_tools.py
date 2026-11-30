"""HCX function calling 이 실제로 도는지 확인한다.

    python app/spike_tools.py

에이전트 루프를 짜기 전에 이것부터 확인한다. 지원 형태에 따라 설계가 갈린다.

    1. /v3/chat-completions/{model} 이 tools 를 받는가
    2. TOOL_SPECS 형식(OpenAI 호환)을 그대로 받는가
    3. 응답에서 tool call 을 어디서 꺼내는가
    4. 결과를 되돌릴 때 role 이 무엇인가
    5. 한 번에 여러 툴을 부르는가

**지원하지 않으면 프롬프트 기반 JSON 호출로 간다.** 그 경우 루프가 달라지므로
여기서 갈린다. 결과는 docs/agent-loop.md 에 적는다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from app.clova import ClovaClient, load_env  # noqa: E402
from app.tools import TOOL_SPECS, call  # noqa: E402
from lib.paths import setup_stdout  # noqa: E402

setup_stdout()

QUESTION = "삼성전자가 체결한 계약 중 금액이 가장 큰 것은 무엇인가?"

SYSTEM = (
    "너는 공시 분석 에이전트다. 사용자 질문에 답하려면 제공된 도구를 호출해라. "
    "도구 결과에 없는 수치나 접수번호를 지어내지 마라."
)


def show(title: str, obj) -> None:
    print(f"\n--- {title}")
    print(json.dumps(obj, ensure_ascii=False, indent=2)[:1200])


def main() -> int:
    env = load_env()
    if not env.get("CLOVA_API_KEY"):
        print(".env 의 CLOVA_API_KEY 가 비어 있습니다.")
        return 1

    cli = ClovaClient(env)
    url = f"{cli.base}/v3/chat-completions/{cli.model}"
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": QUESTION}]

    # **maxTokens 를 같이 보내면 400 이다.**
    #   {"code":"40001","message":"Invalid parameter: tools, maxTokens.
    #    Please refer to API documentation for the compatibility between
    #    parameters that conflict each other"}
    # tools 를 쓸 때는 길이 제한을 못 건다.
    body = {
        "messages": messages,
        "temperature": 0.1,
        "topP": 0.8,
        "repeatPenalty": 1.1,
        "tools": TOOL_SPECS,
        "toolChoice": "auto",
    }

    print(f"모델   {cli.model}")
    print(f"엔드포인트 {url}")
    print(f"툴 {len(TOOL_SPECS)}개 전달: {[s['function']['name'] for s in TOOL_SPECS]}")

    # 1) tools 를 받는가
    r = cli._cli.post(url, headers=cli._h, json=body)
    print(f"\n[1] HTTP {r.status_code}")
    if r.status_code != 200:
        print("    본문:", r.text[:600])
        print("\n=> tools 미지원. 프롬프트 기반 JSON 호출로 간다.")
        cli.close()
        return 2

    j = r.json()
    res = j.get("result", {})
    msg = res.get("message", {})
    show("[2] result.message 원형", msg)

    # 3) tool call 을 어디서 꺼내는가 — 이름을 모르니 후보를 훑는다
    calls = msg.get("toolCalls") or []
    print(f"\n[3] result.message.toolCalls  {len(calls)}건")

    if not calls:
        print("    모델이 도구를 부르지 않고 바로 답했다:")
        print("   ", (msg.get("content") or "")[:300])
        print("\n=> tools 는 받지만 호출을 안 한다. 프롬프트를 조정하거나 toolChoice 를 강제한다.")
        cli.close()
        return 3

    show("[4] tool call 내용", calls)

    # 5) 실제로 우리 툴을 돌려서 결과를 되돌려준다
    fc = calls[0]["function"]
    name = fc["name"]
    # **arguments 가 dict 다.** OpenAI 는 JSON 문자열로 주는데 여기는 파싱된 객체다.
    raw_args = fc.get("arguments")
    args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args or {})
    print(f"\n[5] 실행: {name}({args})")
    result = call(name, **args)
    print("   ", json.dumps(result, ensure_ascii=False)[:400])

    messages.append(msg)
    messages.append({
        "role": "tool",
        "toolCallId": calls[0].get("id"),
        "content": json.dumps(result, ensure_ascii=False),
    })
    body["messages"] = messages
    r2 = cli._cli.post(url, headers=cli._h, json=body)
    print(f"\n[6] 결과 반환 후 HTTP {r2.status_code}")
    if r2.status_code != 200:
        print("    본문:", r2.text[:600])
        print("\n=> role='tool' 형식이 다르다. 위 본문에서 기대 형식을 확인할 것.")
        cli.close()
        return 4
    m2 = r2.json()["result"]["message"]
    print("    최종 답변:", (m2.get("content") or "")[:400])

    u = r2.json()["result"].get("usage") or {}
    print(f"\n토큰 {u.get('promptTokens')} + {u.get('completionTokens')}")
    print("\n=> function calling 동작 확인. 루프를 이 형식으로 짠다.")
    cli.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
