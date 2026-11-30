"""`(근거: 접수번호 …)` 줄이 답변의 출처를 못 가리키는 회차를 전수로 센다.

    python analysis/v07_skew_cites.py [측정 JSON 경로]

기본 입력은 `analysis/evidence/ask_commits234_abeee56_20260904_213055.json`
(`60회차 = run 1·2 × 30문항`). 인자로 다른 측정 JSON 을 줄 수 있다.

**CLOVA 0회.** 툴을 `trace` 대로 다시 돌려 `results` 를 복원하고 `_evidence()` 로
인용을 재생한다. DB 는 각 툴이 `mode=ro` 로 연다. 위 입력에는 `search_chunks`
호출이 `0건`이라 **BM25 인덱스를 안 읽는다** (읽으면 상주 3.5GB — `CLAUDE.md §2`).

판정 (2026-09-05 B 확정)
------------------------
**틀어진 회차** = 답변이 본문 지표 수치를 말하고, 그 수치의 **출처 doc 의
`rcept_no` 가 `(근거: 접수번호 …)` 줄에 하나도 없다.**

- 전제 — `(근거:)` 줄이 있어야 한다. `is_refusal_only` 면 애초에 안 붙는다(제외).
- 출처 doc 은 둘이다.

      ㄱ  `read_section` 이 `ok ∧ text` 로 성공한 doc
      ㄴ  `parsed_figures` 가 붙고 **그 문장이 답변에 살아있는** doc
          (`trace` 에 `[표]` 가 있고 `[출처]` 제거가 없는 회차)
      ㄴ' **보충 뒤** — **`[출처]` 가 발동했고 `parsed_figures` 가 있는** 회차까지
          넓힌다. 커밋 `C` 는 `_BODY_SUB` 를 놓는 그 자리에서 갈리고
          (`code_fill_spec_20260904.md` `:59`–`:63`), **마커를 안 본다.**
          `is_refusal_only` 도 깨져 근거 줄이 새로 붙는다.

          정정 (2026-09-05) — 처음에는 `ㄴ'` 을 `[표:미사용]` 로 잡았다.
          **그건 채택 게이트지 회차 발동 조건이 아니다**(같은 사양 `:3` 대 `:59`).
          마커로 잡으면 `_ANSWER_MONEY` 확장에 수가 흔들린다 — `ㄴ` 을 마커에서
          떼어낸 것과 같은 이유로 `ㄴ'` 도 뗀다.
      ㄴ'' **`#174` 머지 뒤** — `[표:사용] ∧ [출처]` 인 회차까지 넓힌다

**★판정 대상은 늘기만 한다★** — `#174` 도 커밋 `C` 도 **지워진 문장을 되살리는**
쪽이라 `ㄴ` 이 커진다. `[표:사용]` 은 후처리 **앞**에서 찍히므로(`932a7c7` —
`app/agent.py:1587` 루프가 `:1596` 보다 앞이다) **`사용 ∧ [출처]` 는 "모델이 쓴
문장을 커밋 2 가 지웠다"** 는 뜻이고, `#174` 의 구제 분기가 정확히 그 자리다.

**`ㄴ` 을 `_uses_parsed_figure` 로 재지 않는다.** 판정은 계측기 상태가 아니라
**문장이 살아있는가**로 갈라야 한다 — 그래서 `trace` 를 본다.

    정정 (2026-09-05) — 처음 근거는 "`_HAS_NUM`·`_ANSWER_MONEY` 에 `십억` 이
    없어 `M09` 의 "653십억 원" 을 못 읽는다" 였다. `db30ac3`(`#174`)이
    `_ANSWER_MONEY`·`_PART`·`_SCALE` 에 `십억`·`백만`·`천` 을 넣어 **반나절 만에
    갈렸다**. `_HAS_NUM`(`:614`)은 아직 그대로다. 계측기가 이렇게 움직이므로
    판정에 안 쓰는 결정이 맞다 — 이 스크립트의 수는 그 변경에 안 흔들린다.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(errors="replace")

from app.agent import _DOC_ID, _evidence  # noqa: E402
from app.tools import call  # noqa: E402

DEFAULT = ROOT / "analysis/evidence/ask_commits234_abeee56_20260904_213055.json"

_CALL = re.compile(r"^\[\d+\] (\w+)\((\{.*\})\) -> ok=(True|False)", re.M)
_HINT = re.compile(r"^\[힌트\] 섹션 \S+ \([^)]*\) doc=(\S+)", re.M)
_CITE = re.compile(r"\(근거: 접수번호 ([^)]+)\)")


def rcept(doc_id: str) -> str | None:
    m = _DOC_ID.match(doc_id or "")
    return m.group(1) if m else None


def replay(trace: str) -> tuple[list[dict], set[str]]:
    """`trace` 의 툴 호출을 순서대로 다시 돌려 `results` 와 성공한 read 를 낸다."""
    results: list[dict] = []
    reads: set[str] = set()
    for name, raw, _ok in _CALL.findall(trace):
        try:
            args = json.loads(raw)
        except json.JSONDecodeError:
            continue
        try:
            res = call(name, **args)
        except Exception as exc:            # 툴은 예외를 안 던져야 한다 — 나면 적는다
            print(f"    ★툴 예외★ {name}({raw}) -> {exc!r}")
            continue
        results.append(res)
        if name == "read_section" and res.get("ok") and res.get("text") and args.get("doc_id"):
            reads.add(args["doc_id"])
    return results, reads


def fmt(hits: list[tuple[int, str]]) -> str:
    by: dict[str, list[int]] = {}
    for run, qid in hits:
        by.setdefault(qid, []).append(run)
    return " · ".join(f"{q}×{len(v)}" if len(v) > 1 else f"{q} r{v[0]}"
                      for q, v in sorted(by.items()))


def main(argv: list[str]) -> int:
    src = Path(argv[1]) if len(argv) > 1 else DEFAULT
    if not src.exists():
        print(f"★입력이 없다★ {src}")
        print("  PR #174 미머지 상태면 그 브랜치의 파일을 인자로 준다.")
        return 2
    data = json.loads(src.read_text(encoding="utf-8"))
    rows = data["rows"]
    print(f"입력 {src.name} · {data.get('label')} · {len(rows)}회차 "
          f"(run {sorted({r['run'] for r in rows})} × {len({r['id'] for r in rows})}문항)\n")

    mismatch: list[tuple] = []
    base_hits: list[tuple[int, str]] = []
    hits_174: list[tuple[int, str]] = []
    supp_hits: list[tuple[int, str]] = []
    n_printed = n_calc_ok = 0

    for r in rows:
        trace, answer = r["trace"], r["answer"]
        results, reads = replay(trace)
        cites_calc = _evidence(results)[:5]
        m = _CITE.search(answer)
        cites_printed = [c.strip() for c in m.group(1).split(",")] if m else []

        # ── 검산 ① — 재생한 인용이 답변에 실제로 붙은 줄과 같은가
        if cites_printed:
            n_printed += 1
            if cites_calc == cites_printed:
                n_calc_ok += 1
            else:
                mismatch.append((r["run"], r["id"], cites_printed, cites_calc))

        hint = _HINT.search(trace)
        hint_doc = hint.group(1) if hint else None
        alive = "[표] " in trace and "[출처]" not in trace     # ㄴ
        # ㄴ' — 커밋 `C` 는 `_BODY_SUB` 자리에서 갈린다. **마커를 안 본다.**
        fillable = "[표] " in trace and "[출처]" in trace
        # ── `#174` 가 살릴 문장 — `[표:사용]` 은 **후처리 앞**에서 찍힌다
        #    (`932a7c7`, `app/agent.py:1587` 루프가 `:1596` 보다 앞이다).
        #    그래서 `사용 ∧ [출처]` 는 **모델이 쓴 문장을 커밋 2 가 지웠다**는 뜻이고,
        #    `#174` 의 구제 분기가 정확히 그 자리를 살린다.
        rescued = "[표:사용]" in trace and "[출처]" in trace

        src_b = set(reads) | ({hint_doc} if (alive and hint_doc) else set())
        src_174 = set(src_b) | ({hint_doc} if (rescued and hint_doc) else set())
        src_s = set(src_b) | ({hint_doc} if (fillable and hint_doc) else set())
        rc_b = {x for x in map(rcept, src_b) if x}
        rc_174 = {x for x in map(rcept, src_174) if x}
        rc_s = {x for x in map(rcept, src_s) if x}

        if rc_b and cites_printed and not (rc_b & set(cites_printed)):
            base_hits.append((r["run"], r["id"]))
        # `#174` 뒤 — 구제로 거절 전용이 깨지면 근거 줄이 새로 붙는다
        cites_174 = cites_printed or (cites_calc if rescued else [])
        if rc_174 and cites_174 and not (rc_174 & set(cites_174)):
            hits_174.append((r["run"], r["id"]))
        cites_s = cites_printed or cites_calc      # 보충 뒤엔 거절 전용이 깨진다
        if rc_s and cites_s and not (rc_s & set(cites_s)):
            supp_hits.append((r["run"], r["id"]))

    print(f"검산 ① 재생 인용 == 답변의 근거 줄 : {n_calc_ok}/{n_printed}")
    for run, qid, printed, calc in mismatch[:8]:
        print(f"  ★불일치★ r{run} {qid}\n     붙은 것 {printed}\n     재생   {calc}")

    print(f"\n★기저 틀어진 회차 {len(base_hits)} / {len(rows)}★")
    print(f"   {fmt(base_hits)}")
    print(f"★#174 머지 뒤   {len(hits_174)} / {len(rows)}★")
    print(f"   {fmt(hits_174)}")
    print(f"★보충 뒤        {len(supp_hits)} / {len(rows)}★")
    print(f"   {fmt(supp_hits)}")
    added = [h for h in supp_hits if h not in base_hits]
    print(f"   증가 {len(added)}건 — {fmt(added)}")

    # ── 검산 ② — 보충은 회차를 늘리기만 한다
    assert set(base_hits) <= set(hits_174), "검산 실패: #174 뒤가 기저를 안 포함한다"
    assert set(base_hits) <= set(supp_hits), "검산 실패: 보충 뒤가 기저를 안 포함한다"
    print("\n검산 ② 통과 — #174 뒤 ⊇ 기저 · 보충 뒤 ⊇ 기저 (판정 대상은 늘기만 한다)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
