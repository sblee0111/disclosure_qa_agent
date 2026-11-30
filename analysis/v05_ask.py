"""**질문을 그대로 에이전트에 던지고 답변 전문을 돌려준다.**

`v04` 와 다르다 — **채점을 안 한다.** 정답을 아는 쪽과 문항을 만드는 쪽을
갈라두려고 만들었다(외부 채점용 `v5` 세트). 우리 채점기가 여섯 번 틀렸으니
**우리 자를 안 태우고 답변만 내는 경로**가 따로 있어야 한다.

## 쓰는 법

```
# 파일에 든 질문 전부 (# 로 시작하는 줄과 [A] 같은 구획은 건너뛴다)
python analysis/v05_ask.py analysis/eval_v5_questions.txt

# 두 벌
python analysis/v05_ask.py analysis/eval_v5_questions.txt --runs 2

# 질문 하나만
python analysis/v05_ask.py --q "카카오의 2023년 사업보고서 배당금총액은?"

# 결과 파일 이름 붙이기
python analysis/v05_ask.py <파일> --label v5
```

**문항 파일 형식** — 한 줄에 하나, `아이디  질문` 이다. 아이디가 없으면
줄 번호로 자동으로 붙인다.

```
A01  카카오의 2023년 사업보고서에 나온 당기 현금배당금총액은 얼마인가?
```

## 내는 것

```
analysis/_out/ask_<label>_<시각>.json    id · question · answer · trace · 소요
analysis/_out/ask_<label>_<시각>.md      ★사람이 읽는 판★ — 그대로 복사해서 보내면 된다
```

**`.md` 를 그대로 출제자에게 보내면 된다.** 답변 전문이 들어 있고 우리 판정이
안 들어 있다.

## 비용

문항당 약 `4원` · 12초다. 30문항 두 벌이면 **240원 · 12분**이다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from lib.paths import setup_stdout  # noqa: E402

setup_stdout()

from app.agent import answer  # noqa: E402

OUT = ROOT / "analysis" / "_out"

# **구획 제목과 주석을 건너뛴다.** `[A] 본문 읽기` 같은 줄은 문항이 아니다.
_SKIP = re.compile(r"^\s*(#|\[[A-Z]\]|$)")
# `A01  질문...` 에서 아이디를 뗀다. 없으면 줄 번호를 쓴다.
_ID = re.compile(r"^\s*([A-Za-z]\w{0,7})\s{2,}(.+)$")


def load_questions(path: Path) -> list[tuple[str, str]]:
    """**★들여쓴 줄은 앞 문항의 이어짐이다★** (2026-08-29).

    처음엔 줄마다 한 문항으로 셌는데, 출제자가 긴 질문을 두 줄로 쓰면
    **문항이 하나 더 생기고 원래 질문은 잘려 나간다.**

        X11  삼성바이오로직스는 2023년 사업보고서 기준 최근 3개 사업연도 중
             현금배당을 실시한 해가 있는가?          <- ★L022 라는 새 문항★

    `X` 12문항이 13문항으로 읽혔고 `X11` 이 반쪽만 던져질 뻔했다.
    **아이디가 없고 들여쓴 줄이면 앞에 붙인다.**
    """
    out: list[tuple[str, str]] = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if _SKIP.match(line):
            continue
        m = _ID.match(line)
        if m:
            out.append((m.group(1), m.group(2).strip()))
        elif out and line[:1].isspace():
            # 이어짐 — 앞 문항에 붙인다
            qid, q = out[-1]
            out[-1] = (qid, f"{q} {line.strip()}")
        else:
            out.append((f"L{i:03d}", line.strip()))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("questions", nargs="?", help="문항 파일. --q 를 쓰면 생략한다")
    ap.add_argument("--q", help="질문 하나만 던진다")
    ap.add_argument("--runs", type=int, default=1, help="회차 수 (기본 1)")
    ap.add_argument("--label", default="ask")
    args = ap.parse_args()

    if args.q:
        qs = [("Q01", args.q)]
    elif args.questions:
        qs = load_questions(Path(args.questions))
    else:
        ap.error("문항 파일이나 --q 중 하나가 필요하다")

    print(f"{len(qs)}문항 × {args.runs}벌 = {len(qs) * args.runs}회 "
          f"(약 {len(qs) * args.runs * 4:,}원 · {len(qs) * args.runs * 12 // 60}분)\n")

    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    rows = []
    for run in range(1, args.runs + 1):
        for i, (qid, q) in enumerate(qs, 1):
            t0 = time.time()
            try:
                res = answer(q, question_id=qid)
                a = res.get("answer") or ""
                tr = res.get("think_trace") or ""
            except Exception as e:                          # noqa: BLE001
                a = f"__ERROR__ {type(e).__name__}: {e}"
                tr = ""
            rows.append({"run": run, "id": qid, "question": q, "answer": a,
                         "trace": tr, "seconds": round(time.time() - t0, 1)})
            print(f"  [{run}벌] {i:>3}/{len(qs)} {qid}  {a[:64]}", flush=True)

    jf = OUT / f"ask_{args.label}_{stamp}.json"
    jf.write_text(json.dumps({"label": args.label, "asked_at": stamp, "rows": rows},
                             ensure_ascii=False, indent=2), encoding="utf-8")

    # **사람이 읽는 판을 같이 낸다.** 그대로 복사해서 보내면 된다.
    md = [f"# 답변 전문 — `{args.label}` ({stamp})", "",
          f"{len(qs)}문항 × {args.runs}벌. **우리 채점을 안 붙였다.**", ""]
    for qid, q in qs:
        md += [f"## {qid}", "", f"**질문** {q}", ""]
        for r in [x for x in rows if x["id"] == qid]:
            head = f"**{r['run']}벌** ({r['seconds']}초)"
            tools = re.findall(r"\[\d+\]\s*(\w+)\(", r["trace"])
            if tools:
                head += f" · 도구 {' → '.join(tools)}"
            md += [head, "", "```", r["answer"].strip() or "(빈 답변)", "```", ""]
    mf = OUT / f"ask_{args.label}_{stamp}.md"
    mf.write_text("\n".join(md), encoding="utf-8")

    print(f"\n  JSON  {jf}")
    print(f"  ★사람이 읽는 판  {mf}★  — 그대로 보내면 된다")


if __name__ == "__main__":
    main()
