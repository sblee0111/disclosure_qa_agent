"""**우리 정책이 오답이라 못 박은 답을 예시로 쓰면 빨개진다.**

`docs/agent-policy.md` §1 이 이렇게 적어 둔다.

    2차전지 3사 모두 2025년 `신규시설투자등` 공시가 0건인데 실제 설비투자는
    사업보고서에 있다. `query_events` 만 보고 "확인할 수 없음" 을 내면 **오답**이다.

그런데 그 답이 **세 자리에서 모범 예시로 쓰이고 있었다** (2026-08-26).

    docs/proposal.md:190     "다만 설비투자 규모는 확인할 수 없습니다"
    docs/proposal.md 6.3     근거절이 "조회할 도구가 없어" 였다
    app/agent.py             is_refusal_only docstring   <- ★문서만 훑어서는 안 나온다★

**셋째가 코드 안에 있었다.** "도구가 없" · "조회할 도구" 로 grep 했을 때 안 걸렸고,
문서만 대조했을 때도 안 걸렸다. 그래서 가드를 코드로 둔다.

**금지하는 것은 문자열이 아니라 조합이다** — "설비투자/CAPEX 를 확인할 수 없다"
고 답하는 예시. 정책을 인용하며 *"이건 오답이다"* 라고 적는 것은 막지 않는다.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 훑을 자리. **코드도 본다** — 셋째가 거기 있었다.
TARGETS = [
    ROOT / "docs" / "proposal.md",
    ROOT / "app" / "agent.py",
    ROOT / "app" / "tools" / "query_events.py",
    ROOT / "deploy" / "README.md",
]

# 같은 줄(또는 이어지는 한 줄) 안에서 이 둘이 같이 나오면 의심한다.
_CAPEX = re.compile(r"설비투자|CAPEX")
_REFUSE = re.compile(r"확인할 수 없|찾을 수 없|확인하지 못")

# **정책을 설명하는 문장은 예외다.** 오답이라고 적는 것 자체는 막지 않는다.
_ABOUT_POLICY = re.compile(r"오답|갈아끼웠|전에는|금지|위반|안 된다|못 박")


def _suspect_lines(text: str) -> list[tuple[int, str]]:
    lines = text.splitlines()
    out = []
    for i, line in enumerate(lines):
        # 예시가 두 줄로 접히는 경우가 있어 다음 줄까지 붙여 본다
        window = line + " " + (lines[i + 1] if i + 1 < len(lines) else "")
        if _CAPEX.search(window) and _REFUSE.search(window):
            if _ABOUT_POLICY.search(window):
                continue
            out.append((i + 1, line.strip()))
    return out


def test_no_capex_refusal_example():
    bad = []
    for p in TARGETS:
        if not p.is_file():
            continue
        for n, line in _suspect_lines(p.read_text(encoding="utf-8")):
            bad.append(f"{p.relative_to(ROOT)}:{n}  {line[:90]}")
    assert not bad, (
        "설비투자를 '확인할 수 없다' 로 답하는 예시가 있다 — agent-policy.md §1 이 "
        "오답으로 못 박은 답이다.\n  " + "\n  ".join(bad)
    )
