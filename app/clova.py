"""CLOVA Studio 클라이언트.

인증·엔드포인트는 실제 호출로 확인했다 (2026-08-10, 테스트 앱 키).

    채팅   POST /v3/chat-completions/{model}     Authorization: Bearer nv-...
    임베딩  POST /v1/api-tools/embedding/v2       벡터 1024차원

**요청당 텍스트를 크게 넣을수록 유리하다.** 지연이 크기에 비례하지 않는다.
    200자 0.095s(1,398 tok/s) / 1,000자 0.091s(7,329) / 4,000자 0.141s(18,930)

**한도는 요청 수가 아니라 누적 토큰으로 걸린다.** 느리게 쏴도 예산을 넘기면 429다.
테스트 앱 기준 분당 10만~15만 토큰 수준이었다.

**서비스 앱 실측: 분당 약 77만 토큰.** 테스트 앱의 5~7배다.

    65초 관측 (d06)      73만~96만/분   버스트일 수 있다고 적어뒀었다
    5.4분 지속 (12_embed) **76.8만/분**  35초 구간의 102%. 429 는 0건

**버스트가 아니라 지속 처리율이다.** 보수적으로 70만/분을 잡던 것을 실측으로
바꿨다 — 전량 92,701건이 약 6.8시간이다.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

DEFAULT_BASE = "https://clovastudio.stream.ntruss.com"


def load_env(path: Path | None = None) -> dict[str, str]:
    """.env 를 읽는다. 이미 환경변수에 있으면 그쪽이 우선."""
    out: dict[str, str] = {}
    p = path or Path(__file__).resolve().parents[1] / ".env"
    if p.is_file():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    for k in list(out):
        if os.environ.get(k):
            out[k] = os.environ[k]
    return out


@dataclass
class Usage:
    prompt: int = 0
    completion: int = 0
    # **임베딩은 단가가 달라 따로 센다** (0.2원 vs 입력 1.25원). prompt 에 더하면
    # 6배로 잡힌다. 여기 안 세면 반대로 0원으로 찍힌다 — 그게 원래 상태였다.
    embedding: int = 0
    # **리랭커는 입력·출력을 나눠 센다.** 단가가 채팅과 같지만(1.25 / 5원)
    # 질의당 리랭커 비용을 따로 알아야 #33 #1 판정이 선다 — 채팅에 섞으면
    # "이 답에 리랭커가 얼마 들었나" 를 못 가른다.
    #
    # **출력이 실제로 든다.** budget.md 가 "산정은 입력 기준" 이라 적었는데
    # 이 API 는 재배열이 아니라 **생성**을 한다(RAG 답변). A 실측 평균 201토큰.
    # 다만 비용은 입력이 전부다 — 입력 13,000토큰 16.4원 vs 출력 201토큰 1.0원(6%).
    rerank_in: int = 0
    rerank_out: int = 0

    @property
    def total(self) -> int:
        """**채팅 토큰만.** `spike_q1` 이 `prompt + completion = total` 로 찍는다.

        **임베딩도 리랭커도 여기 안 들어간다.** 넣으면 그 등식이 깨진다.
        비용은 `cost_won()` 이 다섯 필드를 다 본다 —
        `prompt` · `completion` · `embedding` · `rerank_in` · `rerank_out`.
        """
        return self.prompt + self.completion

    def cost_won(self) -> float:
        """per 1K 토큰 (docs/budget.md 요금표).

            채팅 입력 1.25  출력 5      임베딩v2 0.2
            리랭커 입력 1.25  출력 5

        **단가가 다른 다섯을 여기서 섞는 건 의도된 것이다.** 이건 토큰 수가 아니라
        원(₩)이고, 예산 11만원은 채팅·임베딩·리랭커를 가리지 않고 한 지갑에서
        빠진다. 토큰 수를 세는 자리는 `total` 이고 거기는 채팅만 본다.

        **다섯 다 2026-08-12 공식 요금표 값이다. 추정이 아니다.** 채팅 출력 5원은
        계산기 합산 6,250원에서 1:4로 역산했던 추정이 요금표로 확인된 것이고,
        리랭커도 입력 1.25 / 출력 5원이 요금표에 있다 — `docs/budget.md` 단가표가
        `CLOVA 리랭커 입력 / 출력 | 1.25원 / 5원` 한 행으로 적고 있다.

        한 번 "리랭커 출력은 검증이 덜 됐다" 로 약하게 고쳤다가 되돌렸다.
        요금표를 안 보고 고쳤는데 출력 행은 거기 있었다. **확인된 것을 확인
        안 된 것처럼 적는 것도 틀린 기록이다** — 리뷰를 받아 고칠 때도 근거를
        먼저 봐야 한다.
        """
        return (self.prompt / 1000 * 1.25
                + self.completion / 1000 * 5.0
                + self.embedding / 1000 * 0.2
                + self.rerank_in / 1000 * 1.25
                + self.rerank_out / 1000 * 5.0)


class ClovaClient:
    def __init__(self, env: dict[str, str] | None = None, timeout: float = 60.0):
        self.env = env or load_env()
        key = self.env.get("CLOVA_API_KEY", "")
        if not key:
            raise RuntimeError(".env 의 CLOVA_API_KEY 가 비어 있습니다.")
        self.base = self.env.get("CLOVA_BASE_URL", DEFAULT_BASE).rstrip("/")
        self.model = self.env.get("CLOVA_MODEL", "HCX-005")
        self._h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        if self.env.get("CLOVA_REQUEST_ID"):
            self._h["X-NCP-CLOVASTUDIO-REQUEST-ID"] = self.env["CLOVA_REQUEST_ID"]
        self._cli = httpx.Client(timeout=timeout)
        self.usage = Usage()
        # 직전 chat_message 의 finishReason. 루프가 "왜 멈췄나" 를 볼 때 쓴다.
        self.last_finish_reason: str | None = None

    # ---------------------------------------------------------------- chat
    def chat(
        self,
        messages: list[dict],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.1,
        top_p: float = 0.8,
        top_k: int = 0,
        repeat_penalty: float = 1.1,
        retries: int = 4,
    ) -> str:
        """생성 파라미터는 호출자가 조정한다.

        공시 질의는 사실 응답이라 temperature 를 낮게 둔다. 주최 측이 HCX-005
        파라미터 조정을 권했으므로 값은 골드셋으로 측정해 정한다 (docs/agent-policy.md).
        """
        return self.chat_message(
            messages, max_tokens=max_tokens, temperature=temperature, top_p=top_p,
            top_k=top_k, repeat_penalty=repeat_penalty, retries=retries,
        ).get("content") or ""

    def chat_message(
        self,
        messages: list[dict],
        *,
        tools: list[dict] | None = None,
        tool_choice: str | dict = "auto",
        timeout: float | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.1,
        top_p: float = 0.8,
        top_k: int = 0,
        repeat_penalty: float = 1.1,
        retries: int = 4,
    ) -> dict:
        """`result.message` 를 통째로 돌려준다. function calling 은 이쪽을 쓴다.

        **`tools` 와 `maxTokens` 는 같이 못 보낸다.** 함께 넣으면 400 이다.

            {"code":"40001","message":"Invalid parameter: tools, maxTokens. ..."}

        그래서 `tools` 가 있으면 `maxTokens` 를 뺀다. 출력 길이 상한을 못 거는
        대신 프롬프트로 통제한다 (docs/agent-loop.md).
        """
        body: dict = {
            "messages": messages,
            "temperature": temperature,
            "topP": top_p,
            "topK": top_k,
            "repeatPenalty": repeat_penalty,
        }
        if tools:
            body["tools"] = tools
            body["toolChoice"] = tool_choice
        else:
            body["maxTokens"] = max_tokens

        url = f"{self.base}/v3/chat-completions/{self.model}"
        j = self._post(url, body, retries, timeout=timeout)
        res = j["result"]
        u = res.get("usage") or {}
        self.usage.prompt += u.get("promptTokens", 0)
        self.usage.completion += u.get("completionTokens", 0)
        # **`finishReason` 을 보관한다.** 원래는 여기서 버렸는데, 그게 없으면
        # "왜 도구를 안 불렀나" 를 못 가른다.
        #
        #     tool_calls  정상적으로 도구 호출을 냈다
        #     stop        모델이 스스로 끝냈다      -> toolChoice 강제가 듣는다
        #     length      토큰이 모자라 잘렸다      -> 강제해도 같은 자리에서 잘린다
        #
        # 골드셋 Q1 진단에서 이 값이 두 번 갈랐다 — maxTokens 미지정 가설을
        # 기각했고(전부 stop 이었다), 측정용 질의가 애초에 그 경로를 안 탔다는
        # 것도 여기서 보였다.
        #
        # **메시지에 얹지 않는다.** 루프가 `messages.append(msg)` 로 이 dict 를
        # 그대로 돌려보내므로, 모르는 필드를 넣으면 다음 요청이 400 이 될 수 있다.
        self.last_finish_reason = res.get("finishReason") or res.get("stopReason")
        return res["message"]

    @staticmethod
    def tool_args(fn: dict) -> dict:
        """tool call 의 인자를 dict 로.

        **HCX 는 `arguments` 를 dict 로 준다.** OpenAI 는 JSON 문자열이라
        그대로 `json.loads` 하면 터진다. 양쪽을 받는다.
        """
        raw = fn.get("arguments")
        if isinstance(raw, str):
            return json.loads(raw or "{}")
        return dict(raw or {})

    # ----------------------------------------------------------- embedding
    def embed(self, text: str, *, engine: str = "v2", retries: int = 4) -> list[float]:
        """**응답의 `inputTokens` 를 그대로 센다. 추정하지 않는다.**

        한동안 여기서 `usage` 를 안 건드려서 임베딩 비용이 통째로 0원으로 찍혔다.
        400건을 돌린 실행이 "0.0원" 으로 끝났다. 400건이면 300원이라 넘어갈 수도
        있지만, **전량 임베딩은 62,150원이고 그게 0원으로 보이면 한도 초과를
        사후에 안다** — 약 6.8시간짜리 배치다.

        `engine` 은 `v2` · `clir-emb-dolphin` 등. 단가는 v2 기준으로 잡는다.
        """
        url = f"{self.base}/v1/api-tools/embedding/{engine}"
        res = self._post(url, {"text": text}, retries)["result"]
        self.usage.embedding += res.get("inputTokens", 0)
        return res["embedding"]

    # ------------------------------------------------------------ reranker
    def rerank(self, query: str, documents: list[dict], *,
               max_tokens: int = 1024, retries: int = 2) -> dict:
        """**재배열이 아니라 RAG 답변 생성이다.** 공식 문서가 그렇게 적고 있다.

            요청  {"query", "documents": [{"id", "doc"}...], "maxTokens"}
            응답  result            생성된 답변 (<docN> 인용 태그가 박힌다)
                  citedDocuments    인용한 문서의 부분집합
                  suggestedQueries  **답을 못 찾았을 때만** 나온다
                  usage             promptTokens / completionTokens

        **점수도 순위도 top_n 도 없다.** 설계 §8-3 의 "상위 25 -> 리랭커 -> 상위 5"
        는 이 API 로는 성립하지 않는다 — 가져올 순서 정보가 없다.

        **`citedDocuments` 를 관련도 신호로 쓰면 안 된다.** A 가 같은 후보 25건을
        순서만 뒤집어 두 번 불렀더니 인용 집합 자체가 바뀌었다. 내용이 같은 중복쌍에서
        **앞에 온 쪽**이 인용됐다. 즉 "인용 안 됨" 이 "관련 없음" 이 아니다.

        그래서 **평가 경로에는 안 태운다** (`agent.py` 가 툴에 client 를 안 내려주므로
        지금도 안 탄다). 이 메서드는 `analysis/` 측정용이다.

        `Usage` 를 반드시 지난다 — `embed()` 가 한동안 집계를 안 해서 임베딩 400건이
        "0.0원" 으로 찍혔던 자리가 이 파일이다.
        """
        url = f"{self.base}/v1/api-tools/reranker"
        body = {"query": query, "documents": documents, "maxTokens": max_tokens}
        res = self._post(url, body, retries)["result"]
        u = res.get("usage") or {}
        self.usage.rerank_in += u.get("promptTokens", 0)
        self.usage.rerank_out += u.get("completionTokens", 0)
        return res

    # ---------------------------------------------------------------- util
    def _post(self, url: str, body: dict, retries: int,
              timeout: float | None = None) -> dict:
        """429 는 토큰 예산 초과다. 지수 백오프로 기다린다.

        **`timeout` 은 남은 예산이다.** 호출자가 마감을 갖고 있으면 그걸 내려준다.
        백오프까지 합쳐 이 값을 넘기지 않는다 — 넘기면 평가 서버가 먼저 끊는다.
        """
        import time as _t
        start = _t.monotonic()
        delay = 2.0
        last = None
        for attempt in range(retries + 1):
            if timeout is not None:
                left = timeout - (_t.monotonic() - start)
                if left <= 0:
                    break
            r = self._cli.post(url, headers=self._h, json=body,
                               timeout=timeout if timeout is None else max(1.0, left))
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code}: {r.text[:200]}"
            if r.status_code == 429 and attempt < retries:
                if timeout is not None and (_t.monotonic() - start) + delay > timeout:
                    break          # 백오프를 기다리면 예산을 넘긴다
                time.sleep(delay)
                delay *= 2
                continue
            break
        raise RuntimeError(f"CLOVA 호출 실패 — {last}")

    def close(self) -> None:
        self._cli.close()
