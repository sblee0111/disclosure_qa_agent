"""한 문항이 TPM 을 얼마나 먹는가 — **스텝별 input 토큰 실측.**

주최 측이 준 조건이 이렇다 (2026-08-20).

    HCX-005 서비스앱   300회 / 180,000 TPM
    TPM 은 실제 소비 토큰이 아니라 **input + maxTokens** 로 계산된다

**우리는 `maxTokens` 를 못 보낸다.** `tools` 와 같이 보내면 400 이고
(`app/clova.py` 실측) 에이전트 루프는 매 스텝 `tools` 를 보낸다. 그래서 남은
축이 `input` 하나고, `retrieved_context` 32,000자와 `subs` 크기가 전부 여기로
들어온다. A 가 `subs` 상한을 정하려면 **한 문항이 input 으로 얼마를 먹는지**를
알아야 한다.

**`subs` 를 켠 상태로 잰다.** `#67` 이 main 에 있으므로 자동으로 그렇게 된다 —
끄고 재서 나중에 더하면 두 번 계산하게 된다.

여기서 재는 것과 **못 재는 것**을 갈라 적는다.

    잰다     스텝마다의 `promptTokens` (응답이 준 값. 추정 아님)
             한 문항의 누적 input
             `finishReason` 분포

**`maxTokens` 몫도 쟀다. 429 를 안 걸어도 된다** (2026-08-21).

CLOVA 응답 헤더가 한도와 잔량을 준다 — 이걸 몰라서 429 를 걸 생각을 했었다.

    x-ratelimit-limit-requests    300        <- 서비스앱 값이다. 테스트앱은 60
    x-ratelimit-limit-tokens      180000     <- 테스트앱은 60000
    x-ratelimit-remaining-tokens  …

창을 70초 비우고 한 요청만 쏘면 `limit - remaining` 이 그 요청의 소비다.

    tools 없음 · 긴 입력 · maxTokens=256      예상 2,006+256=2,262   실측 2,262  차 0
    tools 있음 · 긴 입력 · maxTokens 미전송     예상 2,006+1024=3,030  실측 3,030  차 0

**셋이 확정된다.**

    ① TPM 소비 = promptTokens + maxTokens.      주최 측 설명 그대로다
    ② maxTokens 미전송이면 **정확히 1,024** 가 잡힌다. 기본값과 같다
    ③ **툴 정의는 TPM 에 안 잡힌다.** 같은 메시지에 tools 를 붙여도
       promptTokens 가 2,006 으로 같다

②가 제일 중요하다 — **못 보내서 손해 보는 게 아니다.** 안 보내면 1,024 가
잡히는데 그건 우리가 보내려던 기본값과 같다. 주최 측이 권한 "타이트하게 잡기"
로 얻을 수 있었던 것은 1,024 아래로 내리는 몫뿐이고, 그건 문항당 8스텝이라도
8,192 토큰이다 — 한도의 4.6% 다.

**400 도 TPM 을 먹는다** (maxTokens=16384 요청이 400 이면서 16,393 을 소비했다).
강제 거부(40009) 가 났을 때 되돌린 호출은 **두 번 과금된다.**

    python analysis/h04_tpm_input.py
    python analysis/h04_tpm_input.py --runs 3
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from lib.paths import setup_stdout  # noqa: E402

setup_stdout()

from app.agent import answer  # noqa: E402
from app.clova import ClovaClient, load_env  # noqa: E402

TPM_LIMIT = 180_000          # 주최 측이 준 서비스앱 한도
RPM_LIMIT = 300

# 깊은 본문을 타는 질의. `subs` 가 실제로 실리는 경로여야 의미가 있다.
QUESTIONS = [
    # **깊은 본문을 실제로 타는 질의.** h03 에서 read_section 도달이 확인된 것이다.
    ("삼성생명 2025년 사업보고서 연결재무제표 주석의 "
     "'16. 재보험계약자산 및 재보험계약부채' 항목 내용을 알려줘"),
    ("삼성전자 2025년 사업보고서 연결재무제표 주석에서 "
     "'29. 공정가치 측정' 항목의 내용을 알려줘"),
    # 정형 경로. 본문을 안 읽어 input 이 작은 쪽의 하한을 준다.
    "LG에너지솔루션이 체결한 계약 중 해지된 것이 있는가?",
]


class _Probe(ClovaClient):
    """**스텝마다 `promptTokens` 를 따로 잡는다.**

    `Usage.prompt` 는 누적이라 그것만 보면 스텝별 값이 안 나온다. TPM 은 요청
    단위로 걸리므로 **한 요청이 얼마를 실었는지**가 필요하다.
    """

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.steps: list[tuple[int, int, str | None]] = []

    def chat_message(self, messages, **kw):
        before_in = self.usage.prompt
        before_out = self.usage.completion
        msg = super().chat_message(messages, **kw)
        self.steps.append((self.usage.prompt - before_in,
                           self.usage.completion - before_out,
                           self.last_finish_reason))
        return msg


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1,
                    help="질의 목록을 몇 바퀴 돌 것인가")
    args = ap.parse_args()

    env = load_env()
    rows: list[tuple[str, list[tuple[int, int, str | None]]]] = []

    for r in range(args.runs):
        for qi, q in enumerate(QUESTIONS, 1):
            cli = _Probe(env)
            try:
                answer(q, f"TPM-{r}-{qi}", client=cli)
            finally:
                cli.close()
            rows.append((q, cli.steps))

    print(f"한도  {RPM_LIMIT}회 / {TPM_LIMIT:,} TPM   (주최 측, 서비스앱)")
    print("**maxTokens 는 안 실린다** — tools 와 같이 못 보낸다\n")

    worst = 0
    for q, steps in rows:
        total_in = sum(s[0] for s in steps)
        worst = max(worst, total_in)
        print(f"  {q[:44]}…")
        for i, (tin, tout, fr) in enumerate(steps, 1):
            print(f"    [{i}] input {tin:>7,}  output {tout:>5,}  {fr}")
        print(f"    스텝 {len(steps)}  **누적 input {total_in:>7,}**\n")

    print(f"최대 누적 input  {worst:,}")
    if worst:
        print(f"  input 만으로 TPM 한도를 채우는 문항 수   {TPM_LIMIT / worst:.1f}")
        print(f"  (maxTokens 몫은 아직 모른다 — 별도 측정 (1))")


if __name__ == "__main__":
    main()
