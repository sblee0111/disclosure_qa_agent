"""`11_build_index.probe_tokens` 가 프로세스마다 같은 탐침을 내는가.

**인덱스 pickle 도 DB 도 안 연다.** `tests/test_retrieval_probes_schema.py` 가
"이 파일은 BM25 인덱스를 안 탄다" 를 약속으로 못 박아 둔 것과 같은 층위라,
그 약속을 넓히지 않으려고 파일을 따로 냈다. 여기서 여는 것은 소스 한 벌뿐이다.

## 무엇을 잡나

`verify()` ⑥ 은 ①~③(길이·정렬)이 못 잡는 "매핑이 한 칸 밀림" 을 잡는 유일한
검사다. 그런데 탐침을 `sorted(set(...), key=-idf)` 로 뽑으면 **hapax 는 idf 가
전부 같은 float** 이라 동률의 승자가 `set` 순회 순서 — 즉 `PYTHONHASHSEED` —
에 딸린다. 실측(2026-08-26)에서 시드 1~7 이 **7종의 서로 다른 탐침**을 냈고,
진짜 `--verify` 도 시드 1·2 에서 다른 질의를 던졌다. **통과해도 무엇이 통과한
것인지 모른다.**

`preprocessing/10_build_db.py` 의 별칭 파생이 같은 형태였고(PR #79,
`tests/test_unit_and_alias.py::test_alias_variants_order_is_stable_and_prefers_the_original`),
숫자로 시작하는 전처리 모듈을 여는 방법도 거기서 그대로 가져왔다.

## 두 테스트가 다른 것을 본다

    ① 동률 규칙   누가 이기는지가 **코드에 적혀 있는가** (코드포인트 오름차순)
    ② 결정성      같은 토큰 집합이면 **어순이 달라도 같은 답**인가

★둘 다 완전 결정적 red 는 아니다.★ 한 프로세스 안에서는 해시 시드를 못 바꾸므로
옛 코드가 우연히 통과할 수 있다. ①은 동률 10종에서 1/(10·9·8·7·6) = 1/30,240,
②는 CPython `set` 순회가 해시뿐 아니라 **삽입 순서·충돌 해소**에도 딸려서
어순을 뒤집으면 옛 코드가 실제로 다른 답을 낼 가능성이 크다.
**변경 전 코드에서 둘 다 빨간 것을 확인하고 넣었다 (2026-08-26).**
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "preprocessing"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def _mod():
    """`11_build_index.py` 를 파일 경로로 연다 — 숫자로 시작해 평범한 import 가 안 된다.

    pickle 도 DB 도 안 열린다. 딸려 오는 것은 `lib.paths` 와 `rank_bm25` import,
    그리고 `setup_stdout()` 뿐이다(`hasattr` 가드가 있어 pytest capture 에서 안전).
    """
    spec = importlib.util.spec_from_file_location(
        "build_index", ROOT / "preprocessing" / "11_build_index.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# 동률 10종 + 흔한 낱말 하나. **접히는 짝이 있어야 이 테스트가 일한다** —
# 동률이 5종 이하면 순위 5 경계를 안 가로질러서 옛 코드도 통과한다.
TIED = "가나다라마바사아자차"
IDF = {w: 3.0 for w in TIED} | {"흔한": 0.1}


def test_probe_tokens_do_not_follow_set_iteration_order():
    """동률 규칙 — idf 가 같으면 코드포인트 오름차순으로 앞의 5개."""
    got = _mod().probe_tokens("차 자 아 사 바 마 라 다 나 가 흔한", IDF)
    assert got == ["가", "나", "다", "라", "마"], (
        f"동률 승자가 코드포인트 순서가 아니다 — 지금 {got}. 2차 키가 없으면 "
        f"set 순회 순서(= PYTHONHASHSEED)가 탐침을 정한다")


def test_probe_tokens_ignore_input_order():
    """결정성 — 같은 토큰 집합이면 어순이 달라도 같은 탐침이 나온다."""
    mod = _mod()
    a = mod.probe_tokens("차 자 아 사 바 마 라 다 나 가 흔한", IDF)
    b = mod.probe_tokens("가 흔한 나 다 라 마 바 사 아 자 차", IDF)
    assert a == b, f"어순만 바뀌었는데 탐침이 갈렸다 — {a} vs {b}"
    assert len(set(a)) == 5 and all(IDF[w] == 3.0 for w in a), (
        f"동률 무리에서 5종을 뽑은 상황이 아니면 이 테스트가 겨누는 자리가 아니다 — {a}")
