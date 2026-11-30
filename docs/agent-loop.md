# HCX function calling — 실측

2026-08-11. `app/spike_tools.py` 로 테스트 앱 키를 써서 직접 호출한 결과다.
정책이 아니라 **API 가 실제로 어떻게 동작하는가**를 적는다. 규칙은 [agent-policy.md](agent-policy.md).

## 결론 — 쓴다

`HCX-005` 가 function calling 을 지원한다. `app/tools/TOOL_SPECS` (OpenAI 호환 스키마)를
**변형 없이 그대로** 받는다. 프롬프트 기반 JSON 호출로 우회할 필요가 없다.

## 걸린 것 — `tools` 와 `maxTokens` 는 같이 못 쓴다

```json
{"status":{"code":"40001","message":"Invalid parameter: tools, maxTokens.
 Please refer to API documentation for the compatibility between parameters
 that conflict each other"},"result":null}
```

처음에 `maxTokens: 512` 를 같이 보냈다가 400 을 받았다. **`tools` 를 쓰면 출력 길이 상한을
못 건다.** 답변이 길어지는 것을 프롬프트로만 통제해야 한다.

`temperature` · `topP` · `repeatPenalty` 는 함께 보내도 된다.

## 요청

```python
POST /v3/chat-completions/HCX-005
{
  "messages": [...],
  "temperature": 0.1, "topP": 0.8, "repeatPenalty": 1.1,
  "tools": TOOL_SPECS,        # [{"type":"function","function":{name,description,parameters}}]
  "toolChoice": "auto"
}
```

## 응답 — `result.message.toolCalls`

```json
{
  "role": "assistant",
  "content": "",
  "toolCalls": [{
    "id": "call_JG9tontjrNBmPYUQoDQAWuS6",
    "type": "function",
    "function": {
      "name": "query_events",
      "arguments": {"company":"삼성전자","category":"계약","order":"amount_desc"}
    }
  }]
}
```

**`arguments` 가 dict 다.** OpenAI 는 JSON *문자열*로 주는데 여기는 이미 파싱된 객체다.
그대로 `json.loads` 하면 터진다. 양쪽을 받도록 짠다.

```python
raw = fc.get("arguments")
args = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
```

## 결과 반환

`role="tool"` + `toolCallId` 로 되돌린다. 첫 시도에서 200 이 나왔다.

```python
{"role": "tool", "toolCallId": tc["id"], "content": json.dumps(result, ensure_ascii=False)}
```

어시스턴트 메시지(`toolCalls` 를 담은 것)를 **그대로 히스토리에 넣은 뒤** tool 메시지를 붙인다.

## 실제 왕복

> Q. 삼성전자가 체결한 계약 중 금액이 가장 큰 것은?

```
1) 모델 -> query_events(company="삼성전자", category="계약", order="amount_desc")
2) 코드 -> {"total":1, "events":[{"corp_name":"삼성전자","amount":{"text":"22조 7,647억원"}, ...}]}
3) 모델 -> "삼성전자가 체결한 계약 중 금액이 가장 큰 건은 '반도체 위탁생산 공급계약'으로,
           계약 금액은 22조 7,647억 원입니다. 상대방 테슬라(Tesla, Inc.), 매출액 대비 7.6%,
           기간 2025-07-24 ~ 2033-12-31"
```

**툴 스키마만 보고 인자를 정확히 골랐다.** `order="amount_desc"` 까지 맞췄다.

토큰은 왕복 한 번에 **385 + 122** 였다. 8스텝이면 대략 3~4천 토큰, 질의당 5원 안쪽이다.

## 주의 — 모델이 투자 전망을 덧붙인다

같은 응답 끝에 이런 문장이 붙었다.

> "이 계약은 삼성전자의 반도체 사업에 매우 중요한 의미를 가지며, 향후 두 회사의 협력 관계를
> 더욱 강화할 것으로 예상됩니다. … 투자 심리에 큰 영향을 줄 것입니다."

`agent-policy.md` §6 이 **투자 의견·미래 예측 생성을 금지**한다. 규칙상 금지 항목이라
평가에서 직접 깎인다. 시스템 프롬프트에 명시적으로 넣어야 한다 — 툴만 붙이면 알아서
막히지 않는다.

## 루프 설계에 반영할 것

| 실측 | 설계 |
| --- | --- |
| `maxTokens` 사용 불가 | 길이는 프롬프트로 통제. 응답 길이를 코드에서 자르지 않는다 |
| `arguments` 가 dict | 양쪽(문자열/객체)을 받는다 |
| 한 번에 툴 1개 호출 관측 | 다중 호출도 대비해 `toolCalls` 를 리스트로 순회한다 |
| 모델이 전망을 덧붙임 | 시스템 프롬프트에 금지 문구. 후처리로도 한 번 더 확인 |
| 왕복당 ~500토큰 | 8스텝 상한이면 질의당 5원 안쪽 |
