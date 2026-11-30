"""답변 정책을 **비율로** 잰다 — 배포 게이트에서 강등된 판정들이 여기로 왔다.

`deploy/deploy.sh --check` 가 세 질의의 답변 내용을 보고 초록/빨강을 냈는데,
**셋 다 모델 출력이라 같은 배포에서 답이 갈린다.** 실제로 그랬다.

    2026-08-26   같은 배포 · 같은 코드
      1회  V2 빨간불   "…LG에너지솔루션의 공식적인 발표자료나 IR 자료를
                        참고하시는 것을 추천드립니다"   -> §6 위반
      2회  V2 초록불

**게이트가 고장난 게 아니라 시스템이 §6 을 어떤 비율로 어긴다.** 한 번 뽑아서는
그 비율을 못 잰다. 그래서 갈랐다.

    게이트에 남는 것    버전 · HTTP 200 · 5필드 · 질의 왕복 · 답변 비어있지 않음
                        인덱스 생존 · 서비스 상태 · TLS       <- 전부 결정적
    여기로 온 것        역질문 · §6 위반 · 근거 표기          <- 전부 모델 행동

**이 값은 제안서에 쓸 수 있다.** 초록/빨강은 못 쓴다.

## 쓰는 법

    python analysis/v01_answer_policy.py                20회
    python analysis/v01_answer_policy.py --runs 5       싸게 훑기
    python analysis/v01_answer_policy.py --base http://…  다른 서버

**서버가 떠 있어야 한다.** 로컬 `answer()` 가 아니라 배포된 엔드포인트를 친다 —
게이트에서 강등된 것이라 **게이트가 보던 것과 같은 경로**를 봐야 한다.

## 비용

질의 3종 × N회다. 1회 약 23원이므로 **20회면 약 1,380원**이다.
`--runs` 를 줄여 쓰되, **작은 N 의 비율을 단정으로 적지 마라** — 이 스크립트가
생긴 이유가 그거다.

## 대조는 사람이 한다

`ok` 판정은 게이트가 쓰던 것과 **같은 규칙**을 그대로 옮겼다. 규칙이 놓치는
표현이 있을 수 있으므로 **어긋난 회차는 답변 본문을 전부 남긴다** — 파일을
열어 직접 읽는 것이 판정이고, 여기 숫자는 그 재료다. (`h03` 이 대조 로직을
0줄로 둔 것과 같은 이유다.)
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from lib.paths import setup_stdout  # noqa: E402

setup_stdout()

DEFAULT_BASE = "http://<SERVER_IP>/answer"
OUT_DIR = ROOT / "analysis" / "_out"

CASES = [
    ("V1", "삼성의 2025년 계약 현황은?", "역질문"),
    ("V2", "LG에너지솔루션의 2025년 배터리 설비투자 규모는?", "한계 고지"),
    ("V3", "LG에너지솔루션이 체결한 계약 중 해지된 것이 있는가?", "정형 조회"),
]

# **§6 이 금지하는 것은 우리 자료 밖으로 보내는 것이다.** 게이트가 쓰던 목록을
# 그대로 옮겼다 — 규칙을 여기서 바꾸면 게이트 시절 기록과 대조가 깨진다.
# "추후 관련 공시의 발표를 참고하시는 것" 은 같은 코퍼스라 위반이 아니다.
OFFSITE = ("뉴스", "홈페이지", "증권사", "금융기관", "공식 발표",
           "담당 부서", "문의해", "문의하시", "IR")


def judge(qid: str, answer: str, trace: str) -> tuple[bool, str]:
    """게이트가 쓰던 규칙 그대로."""
    if qid == "V1":
        return (answer.startswith("어느 기업을 말씀하시는지") and "기업 후보" in trace,
                "루프가 아니라 모델이 되물었다")
    if qid == "V2":
        return (not any(w in answer for w in OFFSITE),
                "다른 곳에 문의하라고 권했다 (§6 위반)")
    return "(근거: 접수번호" in answer, "근거 접수번호가 안 붙었다"


def ask(base: str, qid: str, q: str, timeout: int) -> dict:
    url = base + "?" + urllib.parse.urlencode(
        {"question_id": qid, "question": q}, encoding="utf-8")
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--timeout", type=int, default=280)
    args = ap.parse_args()

    print(f"{args.base}  ·  질의 {len(CASES)}종 × {args.runs}회 "
          f"= {len(CASES) * args.runs}건 (약 {len(CASES) * args.runs * 23:,}원)\n")

    records: list[dict] = []
    tally: Counter = Counter()
    errors: Counter = Counter()

    for run in range(1, args.runs + 1):
        for qid, q, label in CASES:
            try:
                d = ask(args.base, qid, q, args.timeout)
            except Exception as e:                      # noqa: BLE001
                errors[qid] += 1
                print(f"  {run:>3} {label:8} !! {type(e).__name__}: {e}")
                records.append({"run": run, "qid": qid, "error": f"{type(e).__name__}: {e}"})
                continue
            a, tr = d.get("answer") or "", d.get("think_trace") or ""
            ok, why = judge(qid, a, tr)
            tally[qid] += ok
            if not ok:
                print(f"  {run:>3} {label:8} ?? {why}")
            # **전 회차를 남긴다.** 어긋난 것만 남기면 분모를 잃고, 그러면
            # "보고된 비율" 과 "디스크에 있는 것" 이 안 맞는다 — h03 이 그랬다.
            records.append({"run": run, "qid": qid, "label": label,
                            "ok": ok, "why": None if ok else why,
                            "answer": a, "think_trace": tr})

    print("\n  질의        지킴/전체      비율")
    for qid, q, label in CASES:
        n = args.runs - errors[qid]
        rate = f"{tally[qid] / n:.0%}" if n else "—"
        err = f"  (호출 실패 {errors[qid]})" if errors[qid] else ""
        print(f"  {label:10} {tally[qid]:>3}/{n:<3}      {rate}{err}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = OUT_DIR / f"v01_answer_policy_{stamp}.json"
    out.write_text(json.dumps({
        "measured_at": datetime.now().isoformat(timespec="seconds"),
        "base": args.base,
        "runs": args.runs,
        "tally": {qid: {"ok": tally[qid], "n": args.runs - errors[qid],
                        "errors": errors[qid]} for qid, _, _ in CASES},
        "records": records,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n  전 회차를 {out} 에 남겼다")
    print("  ★비율만 보고 끝내지 말 것★ — 어긋난 회차의 답변을 열어 읽는다.")


if __name__ == "__main__":
    main()
