"""`probe_run` 회차 목록을 만든다 (A 요청, 2026-08-29).

**§6 집계 때 서로 다른 부분집합을 세서 오탐 수가 갈렸다** — 내가 `1,280건` 중
오탐 1건, A 가 `720건` 중 오탐 0건이었다. 두 수가 다른 회차 집합이었고
그 사이에 `_OFFSITE` 를 문장 단위로 좁혔다.

**A 가 `ls` 를 못 돌린다** — 프로젝트 검색이 파일 조각만 주고 목록을 안 준다.
그래서 목록 자체를 저장소에 둔다.

    python analysis/evidence/gen_run_labels.py
"""
from __future__ import annotations

import glob
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "analysis" / "_out"
EV = ROOT / "analysis" / "evidence"

rows = []
total = 0
for f in sorted(OUT.glob("probe_run_*.json")):
    n = len(json.loads(f.read_text(encoding="utf-8"))["rows"])
    total += n
    m = re.match(r"probe_run_(.+?)_(\d{8}_\d{6})\.json", f.name)
    where = "evidence" if (EV / f.name).exists() else "_out only"
    rows.append(f"{m.group(1):<14} {m.group(2)}  {n:>2}행  {where}")

ask = []
for f in sorted(OUT.glob("ask_*.json")):
    d = json.loads(f.read_text(encoding="utf-8"))
    m = re.match(r"ask_(.+?)_(\d{8}_\d{6})\.json", f.name)
    ask.append(f"{m.group(1):<14} {m.group(2)}  {len(d['rows']):>2}행")

body = [
    "# `probe_run` · `ask` 회차 목록 (2026-08-29)",
    "",
    "**§6 집계 때 서로 다른 부분집합을 세서 오탐 수가 갈렸다.** 내가 `1,280건`",
    "중 오탐 1건, A 가 `720건` 중 오탐 0건이었는데 **회차 집합이 달랐고 그 사이에",
    "`_OFFSITE` 를 문장 단위로 좁혔다.** 둘 다 참이었다.",
    "",
    "**같은 일이 두 번째다** — `section_num-07` 을 내가 `10/12`, A 가 `11/12` 로",
    "쟀을 때도 회차 집합이 달랐다. **그때 A 가 \"회차 집합을 명시하고 세자\" 고",
    "했는데 안 지켰다.** 그래서 목록을 저장소에 둔다.",
    "",
    "**다시 만들려면** `python analysis/evidence/gen_run_labels.py`",
    "",
    "## `probe_run` — 60문항 세트",
    "",
    "```",
    *rows,
    "",
    f"합계 {len(rows)}벌 · {total}행",
    "```",
    "",
    "**`_out only` 는 커밋이 안 된 회차라 A 가 못 본다.**",
    "",
    "## `ask` — `v05_ask.py` 로 던진 회차",
    "",
    "```",
    *ask,
    "```",
]
(EV / "probe_run_labels.md").write_text("\n".join(body) + "\n", encoding="utf-8")
print(f"  {len(rows)}벌 · {total}행 · ask {len(ask)}벌")
