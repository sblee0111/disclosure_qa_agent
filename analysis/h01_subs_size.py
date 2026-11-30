"""`read_section` 의 `subs` 블록이 응답을 얼마나 키우는가.

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다


**A 와 최대값이 안 맞아서 축을 박아 둔다. 원인은 단위였다** (2026-08-20 확정).

    배열 최대   5,093자 = 7,440바이트     최대에서 비 1.46 (한글 제목)
    A 가 5,274 를 "바이트" 로 적었는데 그것도 자다 — `#63` 본문과 §3 을 고쳐야 한다

**모집단은 처음부터 같았다** — 아래 기준으로 7,277개고 A 값과 일치한다. 축이
어긋난 게 아니라 **같은 축에 다른 단위 이름이 붙어 있었다.**

**이 스크립트는 `heading_no` 이전 모양을 잰다.** `#67` 이 `subs` 행에 `heading_no`
를 더하면 최대는 7,440 으로 같지만(그 assoc 에 번호가 없다) **95% 가 1,721 ->
2,009 로 움직인다.** `#67` 머지 뒤에는 `compact` 를 손으로 흉내내지 말고
`read_section` 을 직접 부르도록 바꿔야 문서 표와 안 어긋난다.

여기서 재는 축을 전부 적어 둔다.

    무엇을    `subs` 배열만 / 응답 dict 에 키까지 붙었을 때의 증가분
    단위      **자와 바이트를 둘 다 낸다.** 하나만 내면 이 혼동이 다시 난다
    인코딩    `ensure_ascii=False` (실제로 나가는 모양)
              비교용으로 `ensure_ascii=True` 도 같이 낸다
    모집단    청크 2개 이상이면서 **실제로 페이지가 갈리는** (doc, assoc)
              청크가 2개여도 합이 `PAGE_LIMIT` 안이면 `subs` 가 안 붙는다 — 1,414개
    페이지    `subs` 는 페이지마다 같다. 첫/중간/마지막이 다르지 않다

`ensure_ascii` 가 답이 아닌 것은 확인했다 — 그쪽은 오히려 커진다(최대 11,958).

    python analysis/h01_subs_size.py

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다
"""
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from lib.paths import DB_PATH, setup_stdout  # noqa: E402

setup_stdout()

from app.tools._common import compact  # noqa: E402
from app.tools.list_sections import section_title  # noqa: E402
from app.tools.read_section import PAGE_LIMIT, _sub_title  # noqa: E402


def _rows():
    # **읽기 전용으로 연다.** 쓰기로 열면 배치가 도는 중에 잠겨서 못 돌린다 —
    # A 가 그래서 못 돌렸다. 재는 스크립트가 재는 대상을 막으면 안 된다.
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return con.execute(
            "SELECT c.doc_id, c.assoc, c.sub_index, c.title, c.path, c.n_chars "
            "FROM chunks c JOIN (SELECT doc_id, assoc FROM chunks "
            "  GROUP BY doc_id, assoc HAVING COUNT(*) > 1) m "
            "  ON c.doc_id = m.doc_id AND c.assoc = m.assoc "
            "ORDER BY c.doc_id, c.assoc, c.sub_index").fetchall()
    finally:
        con.close()


def _stat(vals: list[int], label: str) -> None:
    v = sorted(vals)
    n = len(v)
    print(f"  {label:<38} n={n:,}  중앙 {v[n // 2]:,}  "
          f"95% {v[int(n * .95)]:,}  최대 {v[-1]:,}")


def main() -> None:
    groups: dict[tuple[str, str], list] = defaultdict(list)
    for r in _rows():
        groups[(r["doc_id"], r["assoc"])].append(r)

    only, delta, ascii_, skipped = [], [], [], 0
    only_c, delta_c = [], []          # 같은 것을 자로도 센다 (단위 혼동 방지)
    big_b = big_c = (0, None)
    for (doc, assoc), rs in groups.items():
        # `read_section` 이 이어붙이는 구분자가 "\n\n" 라 2자씩 붙는다.
        total = sum(r["n_chars"] for r in rs) + 2 * (len(rs) - 1)
        if total <= PAGE_LIMIT:
            skipped += 1          # 한 페이지에 다 들어가면 subs 가 안 붙는다
            continue

        sect = section_title(assoc, rs[0]["title"])
        subs = [compact({"sub": r["sub_index"],
                         "title": _sub_title(sect, r["path"]),
                         "n_chars": r["n_chars"]}) for r in rs]

        s = json.dumps(subs, ensure_ascii=False)
        b, c = len(s.encode()), len(s)
        only.append(b)
        only_c.append(c)
        ascii_.append(len(json.dumps(subs).encode()))
        # 응답 dict 에 키가 붙어서 늘어난 양. `"subs":` 와 쉼표만큼 더 든다.
        with_ = json.dumps({"x": 1, "subs": subs}, ensure_ascii=False)
        base = json.dumps({"x": 1}, ensure_ascii=False)
        delta.append(len(with_.encode()) - len(base.encode()))
        delta_c.append(len(with_) - len(base))
        # **최대 자리가 단위마다 다르다.** 한글 제목이 길면 자당 3바이트라
        # 행이 적은 assoc 이 행 많은 것을 바이트에서 이긴다. 둘 다 낸다.
        if b > big_b[0]:
            big_b = (b, (doc, assoc, len(rs)))
        if c > big_c[0]:
            big_c = (c, (doc, assoc, len(rs)))
    print(f"PAGE_LIMIT = {PAGE_LIMIT:,}")
    print(f"청크 2개 이상 {len(groups):,}  그중 한 페이지에 다 들어가 "
          f"subs 가 안 붙는 것 {skipped:,}\n")
    _stat(only_c, "subs 배열만 · 자")
    _stat(only, "subs 배열만 · UTF-8 바이트")
    _stat(delta_c, "응답 증가분(키 포함) · 자")
    _stat(delta, "응답 증가분(키 포함) · 바이트")
    _stat(ascii_, "subs 배열만 · ensure_ascii=True")
    print()
    for label, (v, (doc, assoc, n)) in (("자", big_c), ("바이트", big_b)):
        print(f"  최대({label:<4}) {v:>6,}  {doc} {assoc}  {n}행")
    print(f"  최대에서 바이트/자 = {big_b[0] / big_c[0]:.2f}")


if __name__ == "__main__":
    main()
