"""평가용 API — `GET /answer`.

    uvicorn app.main:app --host 127.0.0.1 --port 8000

앞단은 nginx 가 받는다 (deploy/nginx-agent.conf). 0.0.0.0:80 에 직접 붙이지 않는다 —
그러면 nginx 와 포트가 겹치고, HTTPS 가 필요해질 때 유닛을 다시 고쳐야 한다.

주최 측이 이 형태로 호출한다 (docs/competition-brief.md).

    GET /answer?question_id={id}&question={질의}
    -> {question_id, question, retrieved_context, think_trace, answer}

**500 을 내지 않는다.** 평가 서버에 에러를 주면 그 문항은 통째로 0점이다.
무슨 일이 있어도 200 + 한계 고지로 응답한다.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "preprocessing"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from fastapi import FastAPI, Query  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

from app.agent import NO_ANSWER, answer  # noqa: E402

app = FastAPI(title="공시 Agent", docs_url="/docs")

# 평가 호출 하나가 최대 이만큼만 쓴다. 평가 서버가 먼저 끊기 전에 우리가 끊고
# 그때까지의 근거로 답한다 — 타임아웃으로 응답을 통째로 잃는 것보다 낫다.
#
# **주최 측 타임아웃 300초, 에러 시 재시도 2회** (2026-08-11 디스코드 답변).
# 우리가 300초에 걸리면 재시도까지 15분을 쓰고도 그 문항을 잃는다. 240초로
# 잡아 60초 여유를 둔다. 호출은 sequential 이라 동시성은 고려하지 않는다.
DEADLINE = float(os.environ.get("ANSWER_DEADLINE", "240"))


@app.get("/health")
def health() -> dict:
    """배포 확인용. 코퍼스·DB 없이도 떠 있는지만 본다."""
    from lib.paths import DB_PATH
    return {"ok": True, "db": Path(DB_PATH).is_file()}


def _respond(out: dict) -> JSONResponse:
    """모든 응답이 여기를 지난다.

    **각 항목은 string 이어야 한다** (주최 측 요구). 어느 경로로 나가든
    여기서 한 번 더 강제한다 — 필드 하나가 None 이면 평가 서버가 파싱에 실패한다.
    """
    body = {k: ("" if v is None else v if isinstance(v, str) else str(v))
            for k, v in out.items()}
    # starlette 의 JSONResponse 는 ensure_ascii=False 라 한글이 그대로 나간다
    return JSONResponse(body, media_type="application/json; charset=utf-8")


@app.get("/answer")
def get_answer(
    question: str = Query("", description="평가 질의"),
    question_id: str = Query("", description="문항 ID"),
) -> JSONResponse:
    q = (question or "").strip()
    if not q:
        return _respond({
            "question_id": question_id, "question": question,
            "retrieved_context": "", "think_trace": "question 파라미터가 비어 있음",
            "answer": NO_ANSWER,
        })
    try:
        out = answer(q, question_id, deadline=DEADLINE)
    except Exception as e:  # agent 가 이미 막지만 한 겹 더 둔다
        out = {
            "question_id": question_id, "question": q,
            "retrieved_context": "", "think_trace": f"{type(e).__name__}: {e}",
            "answer": NO_ANSWER,
        }
    return _respond(out)
