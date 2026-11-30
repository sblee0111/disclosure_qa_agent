"""문서에 박힌 `파일:줄` 인용이 **파일 밖을 가리키면 빨개진다.**

`08-29` 전체 점검의 「문서 간 상충 검사」 여섯째 짝을 기계가 할 수 있는 만큼 막는다.
**이 라운드에 두 번 물렸다.**

    #109  ->  infra.md      T9 인용이 밀렸다      (두 줄을 넣어서)
    #113  ->  evidence md   T10 인용 넷이 밀렸다  (28줄을 넣어서)

**둘 다 "줄을 넣은 그 PR" 이 밀었다.** 넣는 사람은 자기가 무엇을 밀었는지 모른다 —
인용은 다른 파일에 있으니까. 사람이 못 막는다.

## 이 테스트가 막는 것과 못 막는 것

    막는다     파일이 없다 · 줄 번호가 파일 길이를 넘는다
    ★못 막는다★ 줄 번호가 범위 안인데 다른 내용을 가리킨다

**못 막는 쪽이 실제로 더 자주 난다.** `T10` 의 `app/agent.py` 인용 다섯이 전부
그 형태였다 — 줄은 살아 있는데 내용이 딴 데로 갔다. 그건
`analysis/v02_check_citations.py` 가 표로 뽑아 주고 **판정은 사람이 한다.**

    python analysis/v02_check_citations.py --context 2

**그래서 인용을 넣을 때 절 제목이나 함수 이름을 같이 단다** — 밀려도 이름으로
찾는다. `T10` 이 그 형태로 고쳐졌다 (`_force_next` 의 반환문 (`:285-287`)).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))

import importlib.util

_spec = importlib.util.spec_from_file_location(
    "v02_check_citations", ROOT / "analysis" / "v02_check_citations.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


def test_every_citation_resolves_and_is_in_range():
    bad = []
    for c in _mod.collect():
        rel = c["doc"].relative_to(ROOT)
        where = f"{rel}:{c['doc_line']} -> {c['raw']}:{c['lo']}"
        if c["target"] is None:
            bad.append(f"{where}   파일을 못 찾았다")
            continue
        n = len(c["target"].read_text(encoding="utf-8", errors="replace").splitlines())
        if c["hi"] > n:
            bad.append(f"{where}   그 파일은 {n}줄뿐이다")
    assert not bad, (
        "문서의 줄 번호 인용이 파일 밖을 가리킨다\n  " + "\n  ".join(bad)
        + "\n\n  python analysis/v02_check_citations.py --context 2  로 전체를 본다"
    )


def test_checker_reports_its_own_blind_spot():
    """**검사기가 못 보는 인용이 있으면 그 개수를 알려야 한다.**

    `test_every_citation_resolves_and_is_in_range` 는 `collect()` 가 돌려준 것만
    본다. **정규식이 못 본 인용은 검사 대상에 아예 안 들어가서 초록불이 된다** —
    그러면 "다 맞다" 로 읽힌다 (A 지적).

    파일명 없이 줄 번호만 적은 형태가 그렇다.

        `app/agent.py` 의 `40009` 주석 (`:419-420`)
        evidence md 「남는 것」 (`:122-123`)

    **어느 파일인지 못 정하니 기계는 확인할 수 없다.** 잡지는 못하고 **센다** —
    `v02` 가 그 개수를 찍고, 여기서는 세는 기능이 살아 있는지만 본다.

    **이 형태를 내가 만들었다** — `T10` 인용이 밀렸을 때 절 제목을 붙이면서
    파일명을 앞 문장으로 옮겼다. 찾기는 쉬워졌는데 기계가 못 보게 됐다.
    """
    bare = _mod.count_bare()
    # 지금 저장소에 그 형태가 실제로 있다. 0 이 되면 세는 기능이 죽은 것이다.
    assert bare, "count_bare() 가 아무것도 못 센다 — 정규식이 죽었는지 볼 것"
    assert all(":" in b for b in bare)
