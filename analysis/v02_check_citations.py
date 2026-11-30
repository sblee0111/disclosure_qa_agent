"""문서에 박힌 `파일:줄` 인용이 **지금도 그 줄을 가리키는지** 훑는다.

`08-29` 전체 점검의 「문서 간 상충 검사」 여섯째 짝이다. **이 라운드에 두 번 물렸다.**

```
#109  ->  infra.md      T9 인용이 밀렸다      (내가 두 줄을 넣어서)
#113  ->  evidence md   T10 인용 넷이 밀렸다  (내가 28줄을 넣어서)
```

**둘 다 "줄을 넣은 그 PR" 이 밀었다.** 넣는 사람은 자기가 무엇을 밀었는지 모른다 —
인용은 다른 파일에 있으니까. 그래서 사람이 못 막는다.

## 무엇을 기계가 하고 무엇을 사람이 하나

```
기계   파일이 있나 · 줄 번호가 파일 길이 안인가       tests/test_doc_citations.py 가 막는다
사람   그 줄이 인용한 내용을 여전히 담고 있나          이 스크립트가 표로 뽑아준다
```

**"내용이 맞나" 는 기계가 못 판정한다** — 인용문에 원문이 안 적힌 경우가 대부분이고,
적혀 있어도 표현이 조금 다르다. `h03` 이 대조 로직을 0줄로 둔 것과 같은 이유다.
**대신 눈으로 볼 것을 한 화면에 모아준다.**

## 쓰는 법

```
python analysis/v02_check_citations.py            표를 낸다
python analysis/v02_check_citations.py --context 2  앞뒤 2줄까지
```

**절 제목이 같이 적힌 인용은 밀려도 찾을 수 있다** — `T10` 이 그 형태다
(`evidence md 「남는 것」 (:122-123)`). 새로 인용을 넣을 때 절 제목을 같이 다는
습관을 들이면 이 표가 빨개져도 복구가 싸다.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from lib.paths import setup_stdout  # noqa: E402

setup_stdout()

# 인용을 찾는다. 백틱 안이든 밖이든 잡는다.
CITE = re.compile(
    r"(?P<path>[A-Za-z0-9_][A-Za-z0-9_/.-]*\.(?:md|py|sh|sql|yaml|yml|json|txt))"
    r":(?P<lo>\d+)(?:-(?P<hi>\d+))?"
)

# **파일명 없이 줄 번호만 적은 인용.** 앞 문장이 파일을 말하고 괄호로 줄만 다는
# 형태다 — `app/agent.py 의 40009 주석 (:419-420)`. **내가 T10 을 고치면서 만든
# 형태이기도 하다**(절 제목 + 줄 번호). 파일을 못 정하니 **검사할 수 없다.**
#
# 그래서 잡지는 못하고 **센다.** 검사기가 자기 사각지대를 모르면 초록불이
# "다 맞다" 로 읽힌다 — A 가 짚은 자리다.
BARE = re.compile(r"\(\s*`?:(\d+)(?:-\d+)?`?\s*\)|`:(\d+)(?:-\d+)?`")

# 상대 경로로 적힌 인용을 풀 자리. 앞에서부터 찾는다.
SEARCH_DIRS = ["", "docs", "app", "app/tools", "analysis", "analysis/evidence",
               "preprocessing", "preprocessing/lib", "deploy", "tests"]

# 훑을 문서. **코드 주석도 인용을 담는다** — 세 번째 결함이 거기 있었다.
SCAN = sorted(
    [p for p in (ROOT / "docs").glob("*.md")]
    + [p for p in (ROOT / "analysis" / "evidence").glob("*.md")]
    + [ROOT / "deploy" / "README.md", ROOT / "app" / "agent.py"]
)


def resolve(raw: str) -> Path | None:
    """인용에 적힌 경로를 실제 파일로 푼다."""
    direct = ROOT / raw
    if direct.is_file():
        return direct
    for d in SEARCH_DIRS:
        cand = ROOT / d / raw
        if cand.is_file():
            return cand
    # 마지막 수단 — 파일명만으로 찾는다. 여러 개면 포기한다(모호하다).
    hits = [p for p in ROOT.rglob(Path(raw).name)
            if ".git" not in p.parts and "__pycache__" not in p.parts]
    return hits[0] if len(hits) == 1 else None


def count_bare() -> list[str]:
    """**검사 못 하는 인용을 센다.** 파일명이 없어 어느 파일인지 못 정한다."""
    out = []
    for doc in SCAN:
        if not doc.is_file():
            continue
        for n, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), 1):
            for m in BARE.finditer(line):
                out.append(f"{doc.relative_to(ROOT)}:{n}  {m.group(0)}  …{line.strip()[:60]}")
    return out


def collect() -> list[dict]:
    out = []
    for doc in SCAN:
        if not doc.is_file():
            continue
        for n, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), 1):
            for m in CITE.finditer(line):
                raw = m.group("path")
                lo = int(m.group("lo"))
                hi = int(m.group("hi") or lo)
                out.append({"doc": doc, "doc_line": n, "raw": raw, "lo": lo, "hi": hi,
                            "target": resolve(raw)})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--context", type=int, default=0, help="인용 줄 앞뒤로 더 보여줄 줄 수")
    args = ap.parse_args()

    cites = collect()
    print(f"인용 {len(cites)}건 · 훑은 문서 {len(SCAN)}개\n")

    broken, unresolved = [], []
    for c in sorted(cites, key=lambda x: (str(x["doc"]), x["doc_line"])):
        rel = c["doc"].relative_to(ROOT)
        head = f"{rel}:{c['doc_line']}  ->  {c['raw']}:{c['lo']}"
        if c["hi"] != c["lo"]:
            head += f"-{c['hi']}"

        if c["target"] is None:
            print(f"  ?? {head}   ★파일을 못 찾았다★")
            unresolved.append(head)
            continue

        lines = c["target"].read_text(encoding="utf-8", errors="replace").splitlines()
        if c["hi"] > len(lines):
            print(f"  !! {head}   ★파일이 {len(lines)}줄뿐이다★")
            broken.append(head)
            continue

        print(f"  ok {head}")
        a = max(1, c["lo"] - args.context)
        b = min(len(lines), c["hi"] + args.context)
        for i in range(a, b + 1):
            mark = "|" if c["lo"] <= i <= c["hi"] else " "
            print(f"       {i:>5} {mark} {lines[i - 1][:96]}")

    bare = count_bare()
    if bare:
        print()
        print(f"  ★파일명 없는 줄 번호 인용 {len(bare)}건 — 검사 대상 밖★")
        print("  앞 문장이 파일을 말하고 괄호로 줄만 단 형태다. 어느 파일인지 못 정해")
        print("  기계가 확인할 수 없다. **사람이 절 제목으로 찾아 확인한다.**")
        for line in bare:
            print(f"    {line}")

    print()
    if broken:
        print(f"  ★줄 번호가 파일 밖 {len(broken)}건★")
    if unresolved:
        print(f"  ★경로를 못 푼 것 {len(unresolved)}건★ — 오타이거나 파일이 옮겨졌다")
    if not broken and not unresolved:
        print(f"  기계로 볼 수 있는 것은 전부 맞다 ({len(cites)}건).")
    if bare:
        print(f"  ★다만 {len(bare)}건은 기계가 아예 못 본다★ — 위 목록.")
    print("  ★여기서 끝내지 말 것★ — 그 줄이 인용한 내용을 담고 있는지는 사람이 본다.")
    print("  (--context 2 로 앞뒤를 같이 보면 빠르다)")


if __name__ == "__main__":
    main()
