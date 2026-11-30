"""BM25 상위 5 적중률을 재고 **임베딩 도입 갈래를 판정한다** (#33 #1, 62,000원).

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다


    python analysis/h02_retrieval_probe.py
    python analysis/h02_retrieval_probe.py --out data/interim/h02_before.json

**★이 스크립트만 BM25 pickle 을 로드한다.★** 530MB · 로드 11.1초 · 상주 +3,325MB
(2026-08-21 실측). `e05`·`e06` 은 반대로 **절대 안 탄다** — 후보를 BM25 로 모으면
BM25 가 못 찾는 정답이 세트에 애초에 못 들어가서다. 여기는 다 모아 둔 세트를
**채점하는** 자리라 인덱스를 열어야 한다.

**인덱스는 한 번만 로드한다.** `search_chunks._load_index()` 가 모듈 전역
(`_INDEX`)에 캐시하므로 42건을 같은 프로세스에서 돌리면 첫 호출만 11초를 낸다.
프로세스를 나누면 42×11초에 3.3GB 를 42번 잡았다 놓는다.

**CLOVA 를 안 탄다.** `client` 를 안 넘기므로 리랭커 단계가 통째로 빠지고
(`_reranker` 가 사유를 돌려준다) **BM25 상위 5가 그대로 최종**이다. 리랭커가 붙은
뒤의 수치는 이 파일과 다른 측정이라 `--out` 을 갈라 남긴다.

**DB 는 `mode=ro` 로 연다.** `app/tools/_common.connect` 는 `mode` 없이 열어 없는
파일을 만들 수 있으므로, 여기서 만든 커넥션을 `con=` 으로 넘겨 그 경로를 안 탄다.

**판정은 any-hit 이다** — 정답 집합 중 하나라도 상위 5에 들면 성공(파일 머리 ③).

**`out_of_index` 를 boolean 으로 안 읽는다.** `n_chars >= min_chars` 로 계산하고
선언과 대조해 어긋나면 죽는다. 선언을 그대로 쓰면 구제율 분모가 저자의 실수를
따라간다.

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(Path(__file__).resolve().parent), str(ROOT), str(ROOT / "preprocessing")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _paths import INTERIM, setup_stdout  # noqa: E402
from lib.paths import DB_PATH  # noqa: E402

# **`app.tools` 를 import 해도 pickle 은 안 열린다** — `_load_index()` 가 첫 검색
# 때 로드한다(모듈 임포트 시가 아니다, `search_chunks._load_index` docstring).
from app.tools.search_chunks import _allowed_docs, _load_index, search_chunks  # noqa: E402

setup_stdout()

PROBES = ROOT / "tests" / "retrieval_probes.yaml"
TYPES = Path(__file__).resolve().parent / "h02_failure_types.yaml"
OUT_JSON = INTERIM / "h02_retrieval_probe.json"
OUT_FAIL = INTERIM / "h02_failures.md"

# ★정답 집합 완전성 재료. `OUT_FAIL` 과 **일부러 다른 파일**이다.★
# 섹션 도달을 유형 재료 옆에 두면 "1위가 이미 같은 섹션이었다" 를 보고 `U` 나 `E1` 로
# 기운다 — 직전 라운드에 `구제(h03)` 칸이 사실상 E1 라벨로 작동한다는 지적을 받았고
# 같은 일이 반복된다. 파일 경계가 "이건 유형이 아니다" 를 강제한다.
# **`OUT_FAIL` 은 이 파일을 가리키지 않는다** — "자세한 건 저쪽" 이라고 적으면 분류
# 중에 열어보게 되고 가른 이유가 없어진다. 읽는 순서는 yaml 머리(절차의 정본)에 있다.
OUT_INTEG = INTERIM / "h02_case_integrity.md"

# ★2026-08-23 오염 목록.★ 이번 회차는 분류를 시작하기 전에 섹션 도달 7건과 그 id 가
# 대화에 이미 나왔다. 파일을 갈라도 이번 회차는 안 막힌다.
# 도달이 끌어당기는 오분류는 `U` 인데, `U` 는 정답 점수 0 이면 판정 순서 (2)가 원리적으로
# 배제한다. 그래서 도달 7건 중 **정답 점수 0 인 P-32·P-39 는 뺐다** — 위험이 없는 자리에
# 경고를 붙이면 경고가 흔해져 안 읽힌다.
# ★계산으로 뽑지 않는다★ — 오염은 대화에서 일어난 사건이지 데이터의 성질이 아니다.
# 계산으로 두면 오염이 없는 다음 회차에도 경고가 자동으로 붙는다.
# 코퍼스·골드셋이 바뀌면 다시 정한다 — 실측과 갈리면 `write_failures` 가 주의를 찍는다.
CONTAMINATED_2026_08_23 = ("P-01", "P-10", "P-20", "P-35", "P-37")

# 토크나이저 실험 결과. **재료에 인용만 한다 — 없어도 h02 는 돈다.**
H03_JSON = INTERIM / "h03_tokenizer.json"
H03_ORDER = ("Ap", "D", "B2", "Km", "Kc", "Kj")
H03_LABEL = {"Ap": "A′", "D": "D", "B2": "B2", "Km": "Km", "Kc": "Kc", "Kj": "Kj"}

TOP_K = 5            # 판정선. 설계 §8-3 의 최종 M 과 같은 값이다
Z = 1.959963984540054  # 95% 양측

# KWIC 폭. `e06_probe_pick` 과 같은 값이고 **복제한 것이다** — 그 파일은 실행 시
# stdout 을 UTF-8 로 재설정하므로 import 하면 여기 출력 인코딩이 바뀐다.
KWIC_BEFORE, KWIC_AFTER = 60, 90
_WS = re.compile(r"\s+")


def wilson(f: int, n: int, z: float = Z) -> tuple[float, float]:
    """이항비율 Wilson 95% 구간. 정규근사(Wald)는 F 가 작을 때 하한이 음수가 된다."""
    if not n:
        return 0.0, 0.0
    p = f / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def threshold_for(n: int) -> int:
    """분모 `n` 에서 유형 관문의 문턱. ★고른 값이 아니라 유도값이다.★

    갈래 A 규칙이 "실패율 Wilson 95% **상한**이 20%p 문턱 아래면 닫는다" 이고
    (`BRANCHES` 첫 항목), 완전구제 상한의 분자는 `F` 가 아니라 `E` 다. 그래서 문턱은
    **`E/n` 의 Wilson 상한이 20%p 를 처음 넘는 `E`** 다.

    ★분자에 무엇을 넣느냐로는 안 움직인다. 분모가 바뀌면 움직인다.★
    `SKIP` 이 분모를 깎을 때 이 함수가 새 문턱을 만든다 — 사람이 고르지 않는다.
    """
    for e in range(n + 1):
        if wilson(e, n)[1] >= 0.20:
            return e
    return n + 1


# ★표와 코드가 갈리지 않게 여기서 못 박는다.★ yaml 머리의 유도표가 이 값을 인용한다.
assert threshold_for(40) == 4, threshold_for(40)
assert threshold_for(39) == 3, threshold_for(39)
assert threshold_for(38) == 3, threshold_for(38)


# 갈래 — 1단계 계획에서 확정된 네 구간. **F 로만 갈린다.**
# `ceil(800/F)` 는 2차 표본 물량이고, F<=7 이면 115~200건이라 감당 못 한다.
BRANCHES = (
    (0, 3, "A", "구제율을 안 잰다. 상한 논증으로 닫는다",
     "실패율 Wilson 95% 상한이 20%p 문턱 아래라, 임베딩이 구제할 여지 자체가 "
     "상한으로 막힌다. 유형 관문도 구제율 측정도 하지 않고 62,000원을 잠근 채 닫는다."),
    (4, 7, "D", "2차 측정이 불가능하다. 유형 관문만으로 판정한다",
     "구제율을 재려면 2차 표본이 ceil(800/F)=115~200건 필요한데 그 물량을 만들 수 "
     "없다. 실패 F건을 전수로 읽어 유형만 세고, E>=4 이면 지출하고 아니면 닫는다."),
    (8, 19, "C", "유형 관문 통과 후 2차 물량 ceil(800/F) 로 구제율을 잰다",
     "실패 F건을 전수로 읽어 유형을 센다. E>=4 이면 2차 표본 ceil(800/F)건을 더 만들어 "
     "구제율을 재고, E<4 이면 거기서 닫는다."),
    (20, None, "B", "유형 관문 통과 후 구제율을 바로 잰다",
     "실패가 충분히 많아 1차 실패 집합만으로 구제율의 Wilson 반폭이 ±0.21 안에 든다. "
     "유형 관문(E>=4)을 통과하면 2차 표본 없이 그 F건으로 구제율을 잰다."),
)


def branch_of(f: int) -> tuple[str, str, str]:
    for lo, hi, name, action, detail in BRANCHES:
        if f >= lo and (hi is None or f <= hi):
            return name, action, detail
    raise AssertionError(f"갈래에 안 걸리는 F={f}")


def connect_ro() -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{Path(DB_PATH).as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def tokenize_query(q: str) -> list[str]:
    """★`search_chunks` 의 질의 토큰화를 그대로 복제한다.★

    거기(`search_chunks.py:395`)는 `q.replace("|", " ").split()` 이다. 인덱스 쪽
    `11_build_index.tokenize` 는 `strip_table_syntax(text).split()` 이라 **구분행 제거가
    하나 더 붙는데**, 질의에는 표 구분행이 없어 결과가 같다. 겹침 지표를 실제 검색과
    같은 토큰으로 재야 하므로 인덱스 쪽이 아니라 **툴 쪽**을 복제한다.
    """
    return q.replace("|", " ").split()


def kwic(text: str, tokens: list[str]) -> str:
    """질의 토큰이 처음 나오는 자리 주변 150자. 없으면 앞머리."""
    t = _WS.sub(" ", text or "")
    hit = [t.find(w) for w in tokens if t.find(w) >= 0]
    if not hit:
        return t[:KWIC_BEFORE + KWIC_AFTER] + ("…" if len(t) > KWIC_BEFORE + KWIC_AFTER else "")
    p = min(hit)
    return ("…" if p > KWIC_BEFORE else "") + t[max(0, p - KWIC_BEFORE):p + KWIC_AFTER] + "…"


def pool_mask(idx, con, s: dict, np):
    """★`search_chunks` 의 필터 적용을 그대로 복제한다.★ (같은 파일 429~435행)

    거기서 함수로 빠져 있지 않아 복제한다 — `_allowed_docs` 는 import 해서 쓰므로
    **필터 SQL 자체는 갈리지 않는다.** 여기서 다시 만드는 것은 문서 id 를 인덱스
    위치 마스크로 바꾸는 세 줄뿐이다.
    """
    docs = _allowed_docs(con, s.get("corp_code"), s.get("doc_subtype"),
                         s.get("base_year"), bool(s.get("include_superseded")))
    ok_doc = np.zeros(len(idx["doc_index"]), dtype=bool)
    for d in docs:
        k = idx["doc_index"].get(d)
        if k is not None:
            ok_doc[k] = True
    return ok_doc[idx["doc_at"]]


def measure(case: dict, idx, con, floor: int, np) -> dict:
    """한 케이스의 판정과 진단 지표."""
    s = dict(case["search"])
    tokens = tokenize_query(s["query"])

    # ── 판정: **실제 툴이 내는 상위 5** 다. 여기서 재구현하면 판정이 툴과 갈린다.
    res = search_chunks(**s, top_k=TOP_K, con=con)
    assert res.get("ok"), f"{case['id']}: search_chunks 가 실패했다 — {res.get('reason')}"
    hit_ids = [h["chunk_id"] for h in res["hits"]]

    answers = case["answer_chunks"]
    sizes = [a["n_chars"] for a in answers]

    # ── ★선언이 아니라 계산으로 인덱스 밖을 정한다.★ 어긋나면 죽는다
    actual_out = all(n < floor for n in sizes)
    declared_out = bool(case.get("out_of_index"))
    assert declared_out == actual_out, (
        f"{case['id']}: out_of_index 선언={declared_out} 인데 n_chars={sizes} · "
        f"min_chars={floor} 로 계산하면 {actual_out} 다")

    ranks = [hit_ids.index(a["chunk_id"]) + 1 for a in answers if a["chunk_id"] in hit_ids]
    best_rank = min(ranks) if ranks else None

    # ── 진단: 필터 안 전수에서의 순위·점수·겹침
    #
    # **BM25 를 한 번 더 돌린다.** `search_chunks` 는 `scores` 를 안 돌려주는데
    # 상위 5 밖의 순위·점수·겹침이 실패 진단의 본체라 그 배열이 필요하다. 툴을
    # 고쳐 내부를 노출시키는 대신(B 소유·계약 변경) 여기서 다시 계산한다 —
    # 짧은 질의 39ms 라 42건 두 번이 몇 초다.
    scores = idx["bm25"].get_scores(tokens)
    mask = pool_mask(idx, con, s, np)
    masked = np.where(mask, scores, 0.0)
    pool_size = int(mask.sum())

    pos = {cid: i for i, cid in enumerate(idx["chunk_ids"])}
    qset = set(tokens)
    freqs = idx["bm25"].doc_freqs

    def overlap_at(i: int) -> float:
        """질의 토큰 중 그 청크에 실제로 있는 비율. **토큰화를 다시 안 한다** —
        인덱스가 이미 청크별 토큰 빈도(`doc_freqs`)를 들고 있다."""
        df = freqs[i]
        return sum(1 for t in qset if t in df) / len(qset)

    top1_score = float(masked.max()) if pool_size else 0.0
    indexed = [(a, pos[a["chunk_id"]]) for a in answers if a["chunk_id"] in pos]
    not_indexed = [a["chunk_id"] for a in answers if a["chunk_id"] not in pos]

    rec = {
        "id": case["id"], "query": s["query"],
        "filters": {k: v for k, v in s.items() if k != "query"},
        "n_answers": len(answers), "answer_n_chars": sizes,
        "out_of_index": actual_out,
        "indexed": len(indexed), "not_indexed": not_indexed,
        "not_indexed_reason": (
            f"n_chars < min_chars({floor})" if not_indexed and all(
                a["n_chars"] < floor for a in answers if a["chunk_id"] in not_indexed)
            else ("인덱스에 없음(사유 미확인)" if not_indexed else None)),
        "hit": bool(ranks), "best_rank": best_rank,
        "query_tokens": len(tokens), "pool_size": pool_size,
        "total_scored": res["total"], "returned": res["returned"],
        "top1_score": round(top1_score, 4),
        "top5": [{"chunk_id": h["chunk_id"], "score": h["score"]} for h in res["hits"]],
    }

    if not indexed:
        rec.update({"answer_rank_full": None, "answer_score": None, "score_ratio": None,
                    "overlap": None, "overlap_percentile": None, "overlap_lift": None})
        return rec

    # 정답 중 **전체 순위가 가장 좋은** 것을 대표로 삼는다. 동점은 좋은 쪽으로 센다
    # (`>` 기준) — 순위를 나쁘게 세면 "밀렸다" 와 "동점이다" 가 섞인다.
    ranked = [(int((masked > masked[i]).sum()) + 1, i, a) for a, i in indexed]
    rank_full, ai, _ = min(ranked)
    ans_score = float(masked[ai])

    # 겹침은 **정답 중 최대**를 쓴다. 자기충족은 "정답 집합이 유별나게 겹치는가" 라
    # 대표 하나가 아니라 집합의 최대가 그 질문에 답한다.
    ov_answers = [(overlap_at(i), a["chunk_id"]) for a, i in indexed]
    ov, ov_cid = max(ov_answers)

    # ★대조군은 **필터 안 전수**다.★ BM25 상위 N 으로 잡지 않는다 —
    #   ① 실패 케이스는 정의상 상위 5 밖이라 상위 N 을 풀로 쓰면 값이 안 나온다
    #   ② 상위 N 은 BM25 점수로 자른 집합이고 BM25 점수가 곧 겹침의 함수라,
    #      "BM25 가 못 찾는 것" 을 재는 지표가 BM25 로 오염된다
    #   ③ 필터 안 전수가 곧 `search_chunks` 가 실제로 경쟁시킨 모집단이다
    pool_ov = np.fromiter((overlap_at(i) for i in np.flatnonzero(mask)),
                          dtype=np.float64, count=pool_size)
    less = int((pool_ov < ov).sum())
    equal = int((pool_ov == ov).sum())
    mean_ov = float(pool_ov.mean()) if pool_size else 0.0

    rec.update({
        "answer_rank_full": rank_full,
        "answer_chunk_id": idx["chunk_ids"][ai],
        "answer_score": round(ans_score, 4),
        "score_ratio": round(ans_score / top1_score, 4) if top1_score else None,
        "overlap": round(ov, 4), "overlap_chunk_id": ov_cid,
        # midrank 백분위 — 동점을 절반으로 센다. 겹침은 값이 뭉치므로(질의 토큰이
        # 적으면 0·0.5·1 뿐) 동점을 한쪽으로 몰면 백분위가 0 이나 100 으로 붙는다.
        "overlap_percentile": round((less + 0.5 * equal) / pool_size * 100, 2),
        "overlap_pool_mean": round(mean_ov, 4),
        "overlap_lift": round(ov / mean_ov, 3) if mean_ov else None,
    })
    return rec


def load_h03() -> dict[str, dict[str, dict]]:
    """토크나이저 실험에서 **케이스별 구제 여부**를 읽는다. 없으면 빈 dict 다.

    ★h03 은 `search_chunks` 의 상위 5 결정 경로를 복제하고, `--scheme A` 로 h02 와
    케이스 단위 전수 대조해 복제가 맞다는 것을 먼저 증명했다★(h03 파일 머리, 7필드
    불일치 0건). 그래서 그 `hit` 을 여기서 그대로 인용할 수 있다.

    **이 값은 유형이 아니다.** "다른 토크나이저로는 상위 5에 들었다" 는 사실일 뿐이고,
    그것이 E1 인지 U 인지는 사람이 정한다.
    """
    if not H03_JSON.is_file():
        return {}
    d = json.loads(H03_JSON.read_text(encoding="utf-8"))
    sch = d.get("schemes") or {}
    return {k: {c["id"]: c for c in (sch.get(k) or {}).get("cases") or []}
            for k in H03_ORDER if k in sch}


def swallowed_by(df, t: str) -> list[str]:
    """그 청크의 **인덱스 토큰** 중 질의 토큰을 부분문자열로 삼킨 것.

    ★재토큰화하지 않는다.★ `doc_freqs[i]` 가 곧 그 청크가 인덱스에 넣은 낱말 집합이라,
    여기서 나온 낱말이 **BM25 가 실제로 본 낱말**이다. 본문을 다시 쪼개면 인덱스와
    갈리고, 갈린 줄 모른 채 "삼켰다/안 삼켰다" 를 읽게 된다.

    `타법인 출자` 가 `타법인출자` 에 삼켜진 자리를 이 함수가 낸다 — E1(복합어 결합)과
    E2(동의어)를 가르는 입력이다.
    """
    return sorted(w for w in df if t in w and w != t)


def rescue_row(h03: dict, case_id: str) -> str:
    """안별 구제 여부 한 줄. `○3` 은 그 안에서 상위 5의 3위였다는 뜻이다."""
    if not h03:
        return "(h03 결과 파일이 없다 — `python analysis/h03_tokenizer_probe.py` 를 먼저 돌린다)"
    out = []
    for k in H03_ORDER:
        c = h03.get(k, {}).get(case_id)
        if c is None:
            out.append(f"{H03_LABEL[k]} ?")
        elif c.get("hit"):
            out.append(f"**{H03_LABEL[k]} ○{c.get('best_rank')}**")
        else:
            out.append(f"{H03_LABEL[k]} ×")
    return " · ".join(out)


def write_failures(recs: list[dict], cases: dict, idx, con, path: Path) -> tuple[int, dict]:
    """★사람이 읽고 E/N/U 를 판정할 재료.★ **자동 분류는 하지 않는다.**

    형식은 마크다운이다 — 표로는 KWIC 이 안 들어가고(한 줄 150자), 사람이 케이스마다
    정답과 경쟁자를 나란히 읽어야 한다. `e05` 의 `probe_menu.md` 와 같은 자리·같은 관례다.

    **여기서 BM25 를 한 번 더 돌린다.** `measure()` 는 판정에 쓰는 값만 `rec` 에 남기고
    점수 배열을 안 들고 있는데 **동점 무리 크기·정답별 순위·필터 통과 여부**가 전부 그
    배열에서 나온다. ★`measure()` 에 필드를 늘리지 않는 이유는 그 함수가 판정 자리이고,
    판정 자리를 재료 때문에 건드리면 다음 사람이 무엇이 판정이고 무엇이 진단인지 못
    가리기 때문이다.★ 다시 만든 점수는 `measure()` 가 남긴 값과 대조해 어긋나면 죽는다.

    **재료가 사람 대신 판정하지 않게 쓴다.** 여기 적는 것은 전부 관측값이고, 유형을
    말하는 문장은 **배제형**("이 조건에서 그 유형은 원리적으로 불가능하다")만 쓴다.
    긍정형("겨뤄서 밀렸다" 같은)은 그 자체가 유형 판정이라 안 쓴다.

    **★섹션 도달은 여기서 계산만 하고 이 파일에 안 적는다.★** `write_integrity()` 가
    별도 파일로 낸다 — 유형 재료 옆에 두면 `U`·`E1` 로 기운다. 두 번째 반환값이 그 값이다.

    반환: `(실패 건수, 섹션 도달 dict)`.
    """
    import numpy as np

    fails = [r for r in recs if not r["hit"] and not r["out_of_index"]]
    if not fails:
        path.write_text("# 실패 0건\n\n상위 5 미포함 케이스가 없다.\n", encoding="utf-8")
        return 0, {}

    freqs = idx["bm25"].doc_freqs
    idfs = idx["bm25"].idf
    floor = int(idx["min_chars"])
    pos = {cid: i for i, cid in enumerate(idx["chunk_ids"])}
    h03 = load_h03()
    reach: dict[str, dict] = {}

    head = [
        "# 실패 케이스 — 유형 분류용 재료",
        "",
        f"생성: `python analysis/h02_retrieval_probe.py` · 실패 {len(fails)}건",
        "",
        "**★자동 분류가 아니다. 이 파일은 관측값만 낸다.★**",
        "",
        "**유형 정의와 판정 순서는 `analysis/h02_failure_types.yaml` 머리에 있다.**",
        "거기를 읽고 거기에 적는다. 정의를 여기에 두 벌로 적으면 두 자리가 갈리므로",
        "여기에는 **읽는 법만** 적는다. 유형 코드는 `E1` `E2` `N1` `N3` `U` `SKIP` 이다.",
        "",
        "**★E/N/U 는 「BM25 가 왜 실패했나」의 분류다. 「임베딩이 고치나」의 분류가 아니다.★**",
        "임베딩이 E 를 고친다는 것은 **가설**이고 이 측정은 그 가설을 검증하지 않는다.",
        "구제율은 관문을 통과한 뒤 2차 측정에서 따로 잰다.",
        "",
        "## 재료 읽는 법 — 오독하기 쉬운 자리 열하나",
        "",
        "1. **`필터 안 순위` 는 동점을 앞에서 센 자리다.** 점수가 0 이면 0점짜리 무리의",
        "   맨 앞자리가 곧 그 순위라, 4위여도 실제로는 수십 청크와 동점이다.",
        "   **`동점 N청크` 를 같이 봐라.** 이걸 놓치면 `U`(경쟁 탈락)로 오분류한다.",
        "   ★이 순위의 분모는 코퍼스 78,801 이 아니라 그 케이스의 **풀**이다.★",
        "2. **`정답 점수 0` 은 `U` 를 원리적으로 배제한다.** BM25 점수가 0 이라는 것은 질의",
        "   토큰이 정답 청크에 **하나도** 없다는 뜻이고, 밀린 게 아니라 애초에 겨루지 않았다.",
        "   ★그 반대는 성립하지 않는다★ — 점수 0 은 `E1`·`E2`·`N1` 을 전혀 안 가른다.",
        "3. **`정답: 토큰` 과 `정답: 글자` 는 다른 질문이다.** 글자로는 있는데 토큰으로 없으면",
        "   **낱말 경계 문제**이고 `삼킨 낱말` 칸에 그 낱말이 찍힌다. 글자로도 없으면 표기",
        "   문제가 아니다. ★E1 과 E2·N1 을 가르는 자리가 정확히 여기다.★",
        "4. **`삼킨 낱말` 은 부분문자열 스캔이라 우연히 걸린 것이 섞인다.** `그룹` 이",
        "   `(주)에스엠라이프디자인그룹` 에 걸리는 식이다. ★그 낱말이 질의어와 뜻이",
        "   이어지는지는 사람이 본다.★ 칸이 비어 있지 않다는 사실만으로 E1 이 되지 않는다.",
        "5. **`idf` 가 낮은 토큰은 있어도 힘이 없다.** 코퍼스에 흔한 낱말이라 ○ 가 찍혀도",
        "   점수를 거의 안 만든다. `(코퍼스 0건)` 은 그 낱말이 78,801청크 어디에도 없다는 뜻이다.",
        "6. **`토크나이저 구제` 는 사실이지 유형이 아니다.** 다른 토크나이저로 상위 5에",
        "   들었다는 h03 실측일 뿐이다. 그 안들은 **채택되지 않았다** — 현재 인덱스는 여전히",
        "   공백 분리다(`preprocessing/11_build_index.py`). 이 칸이 ○ 라고 유형이 정해지지 않는다.",
        "7. **제목(`title`)과 경로(`path`)는 BM25 가 본 적이 없다.** 인덱스는 `chunks.text`",
        "   만 담는다. 그래서 제목에 질의어가 있는데 토큰 표가 전부 × 인 일이 생긴다 —",
        "   모순이 아니다.",
        "8. **`겹침`·`풀 백분위`·`lift` 는 판정 순서에 안 쓴다.** 점수가 아니라 **겹침**",
        "   기준이고, 질의 토큰 수마다 눈금이 달라 케이스끼리 비교가 안 된다. 겹침이 0 이면",
        "   백분위는 \"풀에 0 이 얼마나 많은가\"를 잴 뿐이라 높을수록 좋은 값이 아니다.",
        "9. **본문 발췌가 `[앞머리]` 로 표시되면** 질의어가 그 청크에 하나도 없어서 그냥",
        "   청크 첫머리를 보여준 것이다. 매치 자리가 아니다.",
        "10. **`제목·경로: 글자` 열** — 질의 토큰이 본문에는 없는데 제목·경로에는 있는가.",
        "    ★이 열이 켜졌다는 사실만으로 `SKIP` 이 아니다.★ 판정 순서 (0) 의 입력일 뿐이고,",
        "    본문을 읽고 「정답이 질의 주제와 아예 무관한가」를 사람이 정한다.",
        "11. **`정답 섹션 청크 전부` 로스터** — 정답이 속한 `(doc_id, assoc)` 의 형제 청크다.",
        "    정답 조각이 그 섹션 어디에 박혀 있는지, 인덱스 밖 형제가 있는지가 보인다.",
        "    ★상위 5(BM25 출력)와는 무관한 정답 쪽 사실이다.★",
        "",
        "본문 전문이 필요하면 (읽기 전용):",
        "",
        "```",
        'python -c "import sqlite3,sys;sys.path.insert(0,\'preprocessing\');'
        "from lib.paths import DB_PATH;from pathlib import Path;"
        "c=sqlite3.connect(f'file:{Path(DB_PATH).as_posix()}?mode=ro',uri=True);"
        "print(c.execute('SELECT text FROM chunks WHERE chunk_id=?',['<chunk_id>'])"
        '.fetchone()[0])"',
        "```",
        "",
        "★`read_section` 으로 읽지 마라★ — `PAGE_LIMIT` 이 12,000자라 긴 청크를 자르고,",
        "`_common.connect` 로 열어 `mode=ro` 가 아니다.",
        "",
        "## 적는 곳 — `analysis/h02_failure_types.yaml`",
        "",
        "**`tests/retrieval_probes.yaml` 에 적지 마라.** 거기는 판정 대상이라 판정 결과를",
        "적으면 순환이다. 분류는 저장소 안 별도 파일에 두어 git 이 이력을 남기게 한다",
        "(`data/interim/` 은 재실행하면 덮어써져 사람이 적은 것이 날아간다).",
        "",
        "그 파일이 없으면 아래를 복사해 만든다 — **머리 주석은 그 파일 쪽이 정본이다.**",
        "",
        "```yaml",
        "# 케이스 id: 유형. 뒤에 근거를 덧붙여도 된다 — 앞 두 글자로 센다.",
        *[f"{r['id']}: \"\"   # E1 | E2 | N1 | N3 | U | SKIP" for r in fails],
        "```",
        "",
        "---",
        "",
    ]
    body: list[str] = []
    index: list[str] = []

    for r in fails:
        case = cases[r["id"]]
        sd = dict(case["search"])
        toks = tokenize_query(sd["query"])
        answers = case["answer_chunks"]

        # ★판정에 쓰는 배열을 여기서 다시 만든다★ (docstring 참조). measure() 와 같은
        # 호출·같은 필터라 값이 갈리지 않는다 — 갈리면 아래 검산이 죽는다.
        scores = idx["bm25"].get_scores(toks)
        mask = pool_mask(idx, con, sd, np)
        masked = np.where(mask, scores, 0.0)

        # 필터가 정답 문서를 걸렀는가 — `N3`(필터 탈락) 판정의 입력이다.
        allowed = set(_allowed_docs(con, sd.get("corp_code"), sd.get("doc_subtype"),
                                    sd.get("base_year"), bool(sd.get("include_superseded"))))
        ans_docs = sorted({a["chunk_id"].split("#", 1)[0] for a in answers})
        blocked = [d for d in ans_docs if d not in allowed]

        ai = pos.get(r.get("answer_chunk_id"))
        ans_score = float(masked[ai]) if ai is not None else None
        if ai is not None:
            # 허용오차 5e-5 는 **저장값이 4자리 반올림이라서**다(`measure()` 가
            # `round(..., 4)` 로 넣는다). 더 좁게 잡으면 반올림 자체를 불일치로 읽는다 —
            # 실제로 1e-6 으로 잡아 P-01 에서 죽었다. 진짜 어긋남은 이 폭보다 크다.
            assert abs(ans_score - float(r["answer_score"])) <= 5e-5, (
                f"{r['id']}: 재계산 점수 {ans_score} != 판정 기록 {r['answer_score']}")
        # ★동점은 **풀 안에서만** 센다.★ 전체 코퍼스로 세면 필터 밖 청크가 전부 0 으로
        # 덮여 있어 `코퍼스 - 점수>0` 이 그대로 나온다 — 코퍼스에 대해 아무 말도 안 하는 수다.
        tie_pool = int((masked[mask] == ans_score).sum()) if ai is not None else None
        pool_zero = int((masked[mask] == 0.0).sum())

        # ★`assoc` 은 DB 열로 읽는다.★ chunk_id 절단은 저장소가 `doc_id` 에만 보증을
        # 달았고 assoc 을 자르는 코드는 0곳이다. 정본을 따른다.
        rows = con.execute(
            "SELECT chunk_id, doc_id, assoc, sub_index, title, path, n_chars, text "
            "FROM chunks WHERE chunk_id IN ("
            + ",".join("?" * (len(answers) + len(r["top5"])))
            + ")", [a["chunk_id"] for a in answers]
            + [h["chunk_id"] for h in r["top5"]]).fetchall()
        by = {x["chunk_id"]: x for x in rows}
        a_row = by.get(r.get("answer_chunk_id"))
        a_text = (a_row["text"] or "") if a_row else ""

        # ── 섹션 도달. **여기서 계산만 하고 이 파일에는 안 적는다** (write_integrity 가 낸다).
        gold_sec: dict[tuple, list[int]] = {}
        for a in answers:
            x = by.get(a["chunk_id"])
            if x is not None:
                gold_sec.setdefault((x["doc_id"], x["assoc"]), []).append(x["sub_index"])
        hits = []
        for rank, h in enumerate(r["top5"], 1):
            x = by.get(h["chunk_id"])
            if x is None:
                continue
            k = (x["doc_id"], x["assoc"])
            if k in gold_sec:
                # ★Δsub 는 **같은 assoc 안의** 정답 sub 하고만 잰다.★ 정답이 두 assoc 에
                # 걸친 케이스가 있어(P-01·P-11) 섞으면 거리가 뜻을 잃는다.
                hits.append({"rank": rank, "assoc": x["assoc"], "sub": x["sub_index"],
                             "dsub": min(abs(x["sub_index"] - g) for g in gold_sec[k]),
                             "title": x["title"] or ""})
        secs = {}
        for (d, a_) in gold_sec:
            n_c, n_ch = con.execute(
                "SELECT count(*), sum(n_chars) FROM chunks WHERE doc_id=? AND assoc=?",
                (d, a_)).fetchone()
            secs[a_] = {"chunks": n_c, "chars": n_ch}
        reach[r["id"]] = {
            "gold_sections": {a_: sorted(v) for (d, a_), v in gold_sec.items()},
            "section_sizes": secs, "hits": hits,
            "reached": bool(hits), "top1": any(h["rank"] == 1 for h in hits),
            "adjacent": any(h["dsub"] <= 1 for h in hits),
            "answer_score": r["answer_score"],
        }

        body += [f"## {r['id']}", "",
                 f"- 질의 `{r['query']}` (토큰 {len(toks)}개) · 필터 `{r['filters']}`",
                 f"- 원 질문 — {case.get('question') or '(없음)'}",
                 f"- 골드셋 note — {case.get('note') or '(없음)'}",
                 f"- 풀 {r['pool_size']:,}청크 중 점수>0 이 {r['total_scored']:,}건 "
                 f"(점수 0 이 {pool_zero:,}건)"]

        if r["id"] in CONTAMINATED_2026_08_23:
            body.append(
                "- ⚠ ★이 케이스는 분류자가 **섹션 도달 사실을 먼저 본 상태**다"
                "(2026-08-23 오염). `U` 로 적으려면 근거를 **질의 토큰과 점수로만** 대라 — "
                "\"상위 5에 같은 섹션이 있었다\" 는 `U` 의 근거가 아니다.★")

        if ans_score == 0.0:
            body.append(
                "- ★**정답 점수 0** — 질의 토큰이 정답 청크에 하나도 없다. 밀린 것이 아니라 "
                "겨루지도 않았다. **`U`(경쟁 탈락)는 원리적으로 불가능하다.** "
                "(E1·E2·N1 은 이 사실로 안 갈린다.)★")

        body.append(
            f"- **필터 안 순위 {r['answer_rank_full']}** / 풀 {r['pool_size']:,} · "
            f"점수 {r['answer_score']} / 1위 {r['top1_score']} (비 {r['score_ratio']})")
        if tie_pool and tie_pool > 1:
            body.append(
                f"  - ★**동점 {tie_pool:,}청크**(풀 안, 정답 포함)★ — 순위 "
                f"{r['answer_rank_full']} 는 앞선 {r['answer_rank_full'] - 1:,}건 다음이라는 "
                f"뜻일 뿐이고, 같은 점수가 뒤로 {tie_pool - 1:,}건 더 있다")
        else:
            body.append("  - 풀 안에 같은 점수가 없다 (동점 무리 1)")

        body += [
            f"- 겹침 {r['overlap']} · 풀 백분위 {r['overlap_percentile']} · "
            f"lift {r['overlap_lift']}  (읽는 법 8 — 판정에 안 쓴다)",
            f"- 필터: 정답 문서 {len(ans_docs)}개 중 걸러진 것 **{len(blocked)}개**"
            + (f" — `{blocked}`" if blocked else " (전부 통과)"),
            f"- 토크나이저 구제(h03): {rescue_row(h03, r['id'])}",
            "",
        ]

        # ── 질의 토큰별 존재표. ★E1 과 E2 를 가르는 자리다.★
        if len(answers) > 1:
            body += [f"토큰 표는 **대표 정답** `{r.get('answer_chunk_id')}` 기준이다 "
                     f"(정답 {len(answers)}개 중 필터 안 순위가 가장 좋은 것. 동점이면 목록 "
                     f"순서로 정해지므로 **임의다**). 나머지는 아래 로스터를 봐라.", ""]
        a_tp = ((a_row["title"] or "") + " " + (a_row["path"] or "")) if a_row else ""
        body += ["| 질의 토큰 | idf | 정답: 토큰 | 정답: 글자 | 제목·경로: 글자 | "
                 "삼킨 낱말 | 1위: 토큰 |",
                 "| --- | ---: | --- | --- | --- | --- | --- |"]
        t1 = pos.get(r["top5"][0]["chunk_id"]) if r["top5"] else None
        bucket = [0, 0, 0]      # [토큰으로 있음, 삼켜짐(글자로만), 글자로도 없음]
        n_tp = 0                # 본문엔 없는데 제목·경로에는 있는 토큰
        for t in toks:
            has_tok = ai is not None and t in freqs[ai]
            has_chr = t in a_text
            in_tp = (not has_chr) and (t in a_tp)
            if in_tp:
                n_tp += 1
            sw = swallowed_by(freqs[ai], t) if ai is not None else []
            sw_s = ("`" + "`, `".join(sw[:4]) + "`" + (f" 외 {len(sw) - 4}" if len(sw) > 4 else "")
                    ) if sw else "—"
            v = idfs.get(t)
            idf_s = f"{v:.2f}" if v is not None else "**(코퍼스 0건)**"
            b = "○" if t1 is not None and t in freqs[t1] else "×"
            tp_s = "—"
            if in_tp:
                where = [w for w, txt in (("제목", a_row["title"] or ""),
                                          ("경로", a_row["path"] or "")) if t in txt]
                tp_s = "**" + "·".join(where) + "**"
            body.append(f"| `{t}` | {idf_s} | {'○' if has_tok else '**×**'} | "
                        f"{'○' if has_chr else '**×**'} | {tp_s} | {sw_s} | {b} |")
            # ★색인용 세 갈래.★ 유형이 아니라 **토큰이 어디까지 닿았나**의 세기다.
            bucket[0 if has_tok else (1 if (has_chr or sw) else 2)] += 1
        assert sum(bucket) == len(toks), f"{r['id']}: 부분합 {bucket} != 토큰 {len(toks)}"
        body.append("")
        reach[r["id"]]["title_path_only_tokens"] = n_tp

        index.append(
            f"| `{r['id']}` | {r['query']} | "
            + ("**0**" if ans_score == 0.0 else f"{ans_score:.3g}") + " | "
            + (f"{tie_pool:,}" if tie_pool and tie_pool > 1 else "—") + " | "
            + f"{bucket[0]}/{len(toks)} | {bucket[1]} | {bucket[2]} | "
            + (f"**{n_tp}**" if n_tp else "—") + " | "
            + ("통과" if not blocked else f"**탈락 {len(blocked)}**") + " | "
            + (" ".join(H03_LABEL[k] for k in H03_ORDER
                        if (h03.get(k, {}).get(r["id"]) or {}).get("hit")) or "—") + " |")

        # 대표 말고 다른 정답 청크가 그 토큰을 들고 있으면 그것만 따로 적는다.
        others = [pos[a["chunk_id"]] for a in answers
                  if a["chunk_id"] in pos and pos[a["chunk_id"]] != ai]
        o_text = " ".join((by[a["chunk_id"]]["text"] or "") for a in answers
                          if a["chunk_id"] in by and pos.get(a["chunk_id"]) != ai)
        extra = []
        for t in toks:
            if ai is not None and t in freqs[ai]:
                continue
            if any(t in freqs[i] for i in others):
                extra.append(f"`{t}`(토큰)")
            elif t not in a_text and t in o_text:
                extra.append(f"`{t}`(글자)")
        if extra:
            body += [f"- ⚠ 대표에는 없지만 **다른 정답 청크에는 있는** 질의어: "
                     f"{', '.join(extra)}", ""]

        # ── 정답 섹션 로스터. ★정답 쪽 사실이라 BM25 편향을 안 만든다.★
        gold_ids = {a["chunk_id"] for a in answers}
        for (d, a_), subs in sorted(gold_sec.items()):
            sz = secs[a_]
            body += [f"**정답 섹션 `{d}#{a_}`** — {sz['chunks']}청크 {sz['chars']:,}자 "
                     f"· 정답 sub {sorted(subs)}", ""]
            for x in con.execute(
                    "SELECT chunk_id, sub_index, n_chars, path, text FROM chunks "
                    "WHERE doc_id=? AND assoc=? ORDER BY sub_index", (d, a_)):
                cnt = " ".join(f"{t}{(x['text'] or '').count(t)}" for t in toks)
                inout = "인덱스 안" if x["n_chars"] >= floor else f"**인덱스 밖(<{floor}자)**"
                mark = " ←정답" if x["chunk_id"] in gold_ids else ""
                if x["chunk_id"] == r.get("answer_chunk_id"):
                    mark = " ←정답(대표)"
                body.append(f"- sub {x['sub_index']} · {x['n_chars']:,}자 · {inout} · "
                            f"{cnt} · `{x['path'] or ''}`{mark}")
            body.append("")

        if a_row:
            flat = _WS.sub(" ", a_row["text"] or "")
            miss = not any(t in flat for t in toks)
            body += ["**정답 청크(대표) 본문**", "",
                     f"- `{a_row['chunk_id']}` · {a_row['n_chars']:,}자",
                     f"  - 경로 `{a_row['path'] or '(없음)'}`",
                     f"  - 머리 — {flat[:400]}{'…' if len(flat) > 400 else ''}"]
            if len(flat) > 800:
                body.append(f"  - 꼬리 — …{flat[-400:]}")
            body += [f"  - {'**[앞머리 — 질의어가 본문에 없다]**' if miss else 'KWIC — ' + kwic(a_row['text'], toks)}",
                     ""]
        body += [f"**상위 5에 실제로 든 것** ({len(r['top5'])}건"
                 + (f" — 점수>0 이 {r['total_scored']}건뿐이라 5개가 안 된다"
                    if len(r["top5"]) < TOP_K else "") + ")", ""]
        for n, h in enumerate(r["top5"], 1):
            x = by.get(h["chunk_id"])
            if not x:
                continue
            flat = _WS.sub(" ", x["text"] or "")
            miss = not any(t in flat for t in toks)
            body += [f"- {n}. `{x['chunk_id']}` (점수 {h['score']}) — "
                     f"{x['title'] or '(제목 없음)'} · {x['n_chars']:,}자",
                     f"  - {'**[앞머리]** ' if miss else ''}{kwic(x['text'], toks)}"]
        body += ["", "---", ""]

    # ★상수와 실측이 갈리면 죽이지 않고 주의만 찍는다★ — 골드셋이 정당하게 바뀔 수 있다.
    live = {k for k, v in reach.items() if v["reached"] and v["answer_score"] != 0.0}
    if live != set(CONTAMINATED_2026_08_23):
        print(f"  ⚠ 오염 목록이 실측과 갈렸다 — 상수 {sorted(CONTAMINATED_2026_08_23)} · "
              f"실측(도달 & 점수>0) {sorted(live)}. CONTAMINATED_2026_08_23 을 다시 정해라.")

    n_zero = sum(1 for r in fails if r["answer_score"] == 0.0)
    lines = head + [
        f"## {len(fails)}건 한눈에 — ★관측값이지 유형이 아니다★",
        "",
        "질의 토큰이 **어디까지 닿았나**를 센 표다. `토큰 있음` + `삼켜짐` + `글자로도 없음`",
        "이 곧 질의 토큰 수다(케이스마다 검산한다). ★세 열은 판정 순서의 입력이지 답이",
        "아니다★ — `삼켜짐`은 우연 일치를 거르지 않았고(읽는 법 4), `글자로도 없음`은",
        "E2 와 N1 을 안 가른다. `제목·경로` 열은 (0) 의 입력이고 그 자체가 `SKIP` 이 아니다.",
        "",
        "| id | 질의 | 정답점수 | 동점 | 토큰 있음 | 삼켜짐 | 글자로도 없음 | 제목·경로 | 필터 | 구제(h03) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |",
        *index,
        "",
        f"검산 — 전체 {len(fails)}건 · 정답 점수 0 이 {n_zero}건 "
        f"(그 {n_zero}건은 `U` 가 원리적으로 불가능하다) · 점수>0 이 {len(fails) - n_zero}건 · "
        f"{n_zero} + {len(fails) - n_zero} = {len(fails)} · "
        f"`제목·경로` 열이 켜진 케이스 {sum(1 for v in reach.values() if v['title_path_only_tokens'])}건",
        "",
        "---",
        "",
    ] + body

    path.write_text("\n".join(lines), encoding="utf-8")
    return len(fails), reach


def write_integrity(reach: dict, path: Path) -> int:
    """★정답 집합 완전성 재료 — 섹션 도달.★ **분류가 끝난 뒤에만 만든다.**

    `write_failures` 와 **일부러 다른 파일**이다(`OUT_INTEG` 주석 참조). 그리고
    `main()` 이 분류 파일의 빈 칸이 0 일 때만 이 함수를 부른다 — 순서를 산문이 아니라
    코드가 지킨다.

    여기 수는 **실패를 구제하는 값이 아니라 임베딩의 한계 가치를 깎는 값**이다.
    그 문장을 파일 머리에 박는다 — 없으면 다음 사람이 "그럼 정답 집합을 고치자" 로
    읽고, 그건 순환이라 금지다.
    """
    n = len(reach)
    reached = [k for k, v in reach.items() if v["reached"]]
    top1 = [k for k in reached if reach[k]["top1"]]
    adj = [k for k in reached if reach[k]["adjacent"]]
    miss = [k for k in reach if not reach[k]["reached"]]
    z = [k for k in reached if reach[k]["answer_score"] == 0.0]
    nz = [k for k in reached if reach[k]["answer_score"] != 0.0]
    sizes = [s2["chars"] for v in reach.values() for s2 in v["section_sizes"].values()
             if v["reached"]]
    chunks = [s2["chunks"] for v in reach.values() for s2 in v["section_sizes"].values()
              if v["reached"]]

    L = [
        "# 정답 집합 완전성 — 섹션 도달",
        "",
        f"생성: `python analysis/h02_retrieval_probe.py` · 실패 {n}건 · **분류가 끝난 뒤에 나온다**",
        "",
        "## ★이 수가 무엇인가 — 먼저 읽어라★",
        "",
        "**이 파일의 수는 실패를 구제하는 값이 아니다. 임베딩의 한계 가치를 깎는 값이다.**",
        "BM25 가 이미 맞는 섹션에 닿았다면 임베딩이 더할 수 있는 것은 「새 섹션에 닿기」가",
        "아니라 「이미 닿은 섹션 안에서 조각 고르기」다. 그래서 F 가 시사하는 것보다",
        "임베딩이 살 수 있는 몫이 작다.",
        "",
        "**★그러니 「정답 집합을 고치자」로 읽으면 안 된다.★** 상위 5는 BM25 출력이고,",
        "그것으로 정답을 보강하면 **BM25 가 자기 정답을 고르는 순환**이다. 금지다.",
        "보강이 필요하면 `analysis/e06_probe_pick.py` 의 목차·like 경로로 다시 모은다",
        "(그 경로는 BM25 를 안 탄다). ★그렇게 보강하면 F 가 바뀌므로 이번 판정에는 못 쓰고",
        "재측정 대상이 된다.★",
        "",
        "**★관문 결과를 뒤집는 근거도 아니다(R9).★** 관문이 열리면 도달과 무관하게 2차",
        "45건으로 간다. 도달이 뜻하는 바는 **2차에서 구제율로 재는 대상**이지 1차를 건너뛰는",
        "근거가 아니다. 관문이 닫히면 도달과 무관하게 닫힌다.",
        "",
        "## 수",
        "",
        f"- **상위 5 중 하나라도 정답과 같은 `(doc_id, assoc)` — {len(reached)}/{n}건** ★주 지표★",
        f"  - 그중 **1위**가 그 섹션 — {len(top1)}건 · `{' '.join(sorted(top1))}`",
        f"  - 그중 정답과 **조각 거리 1 이내** — {len(adj)}건 · `{' '.join(sorted(adj))}`",
        f"- 상위 5가 정답 섹션에 **한 번도 안 닿음** — {len(miss)}/{n}건 · `{' '.join(sorted(miss))}`",
        "",
        f"검산 — 도달 {len(reached)} + 미도달 {len(miss)} = {len(reached) + len(miss)} == {n} · "
        f"도달 중 정답 점수 0 이 {len(z)}건 `{' '.join(sorted(z))}` + 점수>0 이 {len(nz)}건 "
        f"`{' '.join(sorted(nz))}` = {len(z) + len(nz)}",
        "",
        "**왜 주 지표가 「상위 5」인가** — 판정선이 상위 5 any-hit 이다. 도달의 눈금도 상위 5",
        "여야 판정과 같은 축에 놓인다. 1위만 세면 두 수가 서로 비교 불가능해진다.",
        "",
        "**왜 「1위 `doc_id` 가 정답과 같다」를 안 세나** — `corp_code`·`base_year`·",
        f"`doc_subtype` 필터가 문서를 확정하므로 그 값은 {n}/{n} 이다. 필터의 항등식이지",
        "검색의 성취가 아니다. **정보량 0.**",
        "",
        "## ★「닿았다」는 「가깝다」가 아니다★",
        "",
        f"도달한 섹션의 그릇은 {min(chunks) if chunks else 0}~{max(chunks) if chunks else 0}청크 · "
        f"{min(sizes):,}~{max(sizes):,}자다. `read_section` 의 `PAGE_LIMIT` 이 12,000자라",
        "(`app/tools/read_section.py:78`) 큰 섹션은 **한 번에 읽지도 못한다.**",
        "조각 거리를 같이 보고, 순위와 거리를 **하나로 합친 점수를 만들지 마라** — 1위가",
        "먼 조각이고 인접은 4위가 만드는 케이스가 있어서 합치면 거짓 문장이 생긴다.",
        "",
        "| id | 정답 섹션 | 그릇 | 정답 sub | 닿은 자리 (순위·sub·거리) |",
        "| --- | --- | ---: | --- | --- |",
    ]
    for k in sorted(reached):
        v = reach[k]
        sec = " ".join(f"`{a}`" for a in sorted(v["section_sizes"]))
        sz = " / ".join(f"{d['chunks']}청크 {d['chars']:,}자"
                        for _, d in sorted(v["section_sizes"].items()))
        gs = " ".join(f"{a}{g}" for a, g in sorted(v["gold_sections"].items()))
        hs = " · ".join(f"{h['rank']}위 sub {h['sub']} (Δ{h['dsub']})" for h in v["hits"])
        L.append(f"| `{k}` | {sec} | {sz} | {gs} | {hs} |")

    L += [
        "",
        "## 못 잡는 것",
        "",
        "**연결/별도 쌍은 이 지표가 원리적으로 못 잡는다.** `(연결)` 표기는 `assoc` 이 아니라",
        "`title`·`path` 에만 있어 두 판이 다른 `assoc` 으로 갈린다. 같은 제목을 부분문자열로",
        "맞추는 지표도 재봤지만 **버렸다** — `title` 은 섹션 단위가 아니라 청크 라벨이고,",
        "부분문자열 휴리스틱은 `삼킨 낱말` 과 같은 우연 일치를 되풀이한다. 실측 1건이었고",
        "그 1건도 이미 위 도달 목록 안에 있어 얻는 것이 0 이었다.",
        "",
        f"미도달 {len(miss)}건이 **임베딩이 새로 닿게 해야 할 자리**다.",
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(L), encoding="utf-8")
    return len(reached)


def load_types() -> dict | None:
    """사람이 적은 유형 분류. **없으면 없다고 말한다 — 추정하지 않는다.**"""
    if not TYPES.is_file():
        return None
    return yaml.safe_load(TYPES.read_text(encoding="utf-8")) or {}


def main() -> int:
    ap = argparse.ArgumentParser(
        description="BM25 상위 5 적중률 판정 (#33 #1 임베딩 도입 갈래)")
    ap.add_argument("--out", type=Path, default=OUT_JSON, help=f"결과 JSON. 기본 {OUT_JSON}")
    ap.add_argument("--failures", type=Path, default=OUT_FAIL,
                    help=f"실패 유형 분류용 마크다운. 기본 {OUT_FAIL}")
    ap.add_argument("--top-k", type=int, default=TOP_K, help="판정선. 기본 5")
    ap.add_argument("--integrity", type=Path, default=OUT_INTEG,
                    help=f"정답 집합 완전성 재료. 분류가 끝나야 나온다. 기본 {OUT_INTEG}")
    args = ap.parse_args()

    import numpy as np

    cases = yaml.safe_load(PROBES.read_text(encoding="utf-8"))
    print(f"케이스 {len(cases)}건  ({PROBES})")

    t0 = time.time()
    idx, why = _load_index()
    assert idx is not None, f"인덱스를 못 열었다 — {why}"
    load_s = time.time() - t0

    # ★소스와 pickle 의 문턱이 같은지 대조한다.★ 다르면 인덱스를 다시 안 만든 것이고,
    # 그러면 "인덱스 밖" 계산이 실제 인덱스와 어긋난다. **여기가 그 사고를 잡는 자리다.**
    src = (ROOT / "preprocessing" / "11_build_index.py").read_text(encoding="utf-8")
    m = re.search(r"^MIN_CHARS\s*=\s*(\d+)", src, re.M)
    assert m, "11_build_index.py 에서 MIN_CHARS 를 못 찾았다"
    src_floor, idx_floor = int(m.group(1)), int(idx["min_chars"])
    assert src_floor == idx_floor, (
        f"★인덱스를 다시 안 만들었다★ — 소스 MIN_CHARS={src_floor} 인데 pickle "
        f"min_chars={idx_floor} 다. preprocessing/11_build_index.py 를 다시 돌려야 한다")
    print(f"인덱스 로드 {load_s:.1f}초 · {idx['bm25'].corpus_size:,}청크 · "
          f"min_chars {idx_floor} (소스와 일치) · version {idx['version']}")

    con = connect_ro()
    try:
        t1 = time.time()
        recs = [measure(c, idx, con, idx_floor, np) for c in cases]
        run_s = time.time() - t1
        n_fail, reach = write_failures(
            recs, {c["id"]: c for c in cases}, idx, con, args.failures)
    finally:
        con.close()

    judged = [r for r in recs if not r["out_of_index"]]
    excluded = [r for r in recs if r["out_of_index"]]
    n, f = len(judged), sum(1 for r in judged if not r["hit"])
    lo, hi = wilson(f, n)
    name, action, detail = branch_of(f)
    types = load_types()
    # ★분류가 끝났나.★ 이 값이 섹션 도달 재료의 문지기다 — 미분류 상태에서 도달 수를
    # 보면 `U`·`E1` 로 기운다(R9·읽는 순서). 순서를 산문이 아니라 코드가 지킨다.
    blank = n_skip = None
    if isinstance(types, dict):
        blank = sum(1 for v in types.values() if not (isinstance(v, str) and v.strip()))
        n_skip = sum(1 for v in types.values()
                     if isinstance(v, str) and v.strip().upper().startswith("SKIP"))
    done = isinstance(types, dict) and not blank

    result = {
        "measured_at": datetime.now().isoformat(timespec="seconds"),
        "probes": str(PROBES.relative_to(ROOT)),
        "chunks_sha256": idx["chunks_sha256"],
        "index_version": idx["version"],
        "min_chars": {"index": idx_floor, "source": src_floor},
        "corpus_size": idx["bm25"].corpus_size,
        "n_chunks_total": idx["n_chunks_total"],
        "top_k": args.top_k,
        "reranker": "미사용 (client 없음 — BM25 상위 5가 최종)",
        "denominator": n, "failures": f, "hits": n - f,
        "hit_rate": round((n - f) / n, 4) if n else None,
        "fail_rate": round(f / n, 4) if n else None,
        "wilson95": {"low": round(lo, 4), "high": round(hi, 4)},
        "excluded_out_of_index": [r["id"] for r in excluded],
        "branch": {"name": name, "action": action, "detail": detail},
        "failure_types": types if types is not None else "미분류 (analysis/h02_failure_types.yaml 없음)",
        # ★분류 전에는 안 담는다★ — 이 파일을 열어 도달 수를 먼저 보면 순서를 강제한
        # 뜻이 없어진다. 값 자체는 재실행하면 언제든 나온다.
        "section_reach": reach if done else "분류를 끝낸 뒤에 낸다 (R9 · 읽는 순서)",
        "cases": recs,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n판정 {run_s:.1f}초 · 분모 {n} (인덱스 밖 {len(excluded)}건 제외: "
          f"{', '.join(r['id'] for r in excluded) or '없음'})")
    print(f"  적중 {n - f} · 실패 F = {f} · 실패율 {f / n * 100:.1f}% "
          f"(Wilson 95% [{lo * 100:.1f}%p, {hi * 100:.1f}%p])")
    print(f"\n  갈래 {name} — {action}")
    print(f"  {detail}")

    # ★종결 문장을 코드가 만든다.★ 숫자를 손으로 채우면 틀린다 — 분모·F·상한이
    # 재실행마다 바뀌는데 문장은 안 바뀌기 때문이다.
    print("\n종결 문장 (숫자는 이번 실행값이다):")
    print(f"  주제 질의 {n}건 중 BM25 상위 {args.top_k} 미포함이 {f}건이다"
          f"(실패율 {f / n * 100:.1f}%, Wilson 95% 상한 {hi * 100:.1f}%p). "
          f"갈래 {name} 에 해당하므로 {action}.")
    if name == "A":
        print(f"  상한 {hi * 100:.1f}%p 가 20%p 아래이므로 임베딩 예산 62,000원을 잠근 채 닫는다.")
    else:
        e = e2 = None
        if isinstance(types, dict):
            # **앞 두 글자로 센다.** 사람이 `E1 (국내설비 vs 국내 시설)` 처럼 근거를
            # 덧붙이는데, 완전일치로 세면 그런 줄이 조용히 0으로 빠진다.
            e = sum(1 for v in types.values()
                    if isinstance(v, str) and v.strip().upper()[:2] in ("E1", "E2"))
            # ★R3 이 요구하는 E2 단독 값.★ 규칙이 있는데 코드가 안 세고 있었다.
            e2 = sum(1 for v in types.values()
                     if isinstance(v, str) and v.strip().upper()[:2] == "E2")
        thr = threshold_for(n)
        print(f"  유형 관문: E1+E2 = {e if e is not None else '미분류'} / 문턱 {thr}"
              f"  (분모 {n} 에서 유도한 값이다)."
              f"  재료는 {args.failures} 에 있다 ({n_fail}건).")
        if e2 is not None:
            print(f"  E2 단독 = {e2} (R3). E1+E2 가 문턱을 넘는데 E2 가 못 넘으면 그 지출은 "
                  f"★E1 가설에 걸린 것★이다.")
        if blank:
            # ★빈 칸을 따로 센다.★ 스켈레톤만 만들어 둔 상태에서는 위 e 가 0 인데,
            # 그 0 은 "E 가 없다" 가 아니라 "아직 안 적었다" 다.
            print(f"  ★미분류 {blank}/{len(types)}건 — 위 E1+E2 는 확정값이 아니다.★ "
                  f"{TYPES.name} 의 빈 칸을 채운 뒤 다시 읽어라.")
        if name == "C":
            print(f"  관문을 통과하면 2차 표본 ceil(800/{f}) = {math.ceil(800 / f)}건을 더 만든다.")
        elif name == "B":
            lo2, hi2 = wilson(f // 2, f)
            print(f"  1차 실패 {f}건만으로 구제율을 잰다 — p=0.5 에서 Wilson 반폭 "
                  f"±{(hi2 - lo2) / 2:.3f}.")

        # ── ★SKIP 이중 눈금.★ 갈리는 자리를 미리 박아 사람이 결과를 보고 고민하지 않게 한다.
        if n_skip:
            print(f"\n  ★SKIP {n_skip}건 — 분모·문턱이 갈리는 자리를 미리 박아 둔다★")
            rows = [nn for nn in (n, n - 1, n - 2) if nn > 0]
            for nn in rows:
                t = threshold_for(nn)
                here = "  <- 지금 SKIP 을 다 반영하면 여기" if nn == n - n_skip else ""
                print(f"    분모 {nn} (문턱 {t})  E<={t - 1} 이면 닫는다"
                      f"({wilson(t - 1, nn)[1] * 100:.1f}%p) · "
                      f"E>={t} 이면 2차로 간다({wilson(t, nn)[1] * 100:.1f}%p){here}")
            base, adj = threshold_for(n), threshold_for(max(1, n - n_skip))
            split = sorted({x for x in range(0, n + 1) if (x >= base) != (x >= adj)})
            print(f"    -> ★결론이 갈리는 자리: E = {split or '없음'}★"
                  f"  (분모 {n} 이면 닫고, {n - n_skip} 이면 연다)")
            if split:
                nn = max(1, n - n_skip)
                print(f"    ★n={nn} 의 E={min(split)} 은 "
                      f"{wilson(min(split), nn)[1] * 100:.1f}%p 로 20%p 를 "
                      f"{wilson(min(split), nn)[1] * 100 - 20:.1f}%p 차로 넘는다 — 튼튼하지 않다.")
                print(f"      ★문턱은 안 움직인다★ — 20%p 도 분모도 결과를 보기 전에 박았다. "
                      f"아슬아슬함은 문턱을 고칠 이유가 아니라 근거를 두껍게 할 이유다.")
                print(f"      E 가 정확히 {min(split)} 이면 ★거기서 멈추고 SKIP 판정을 2차 "
                      f"세션이 독립으로 재확인한다★ (R10 ⑥). 케이스 본문만 주고 분모·문턱 "
                      f"얘기는 뺀다 — 분모 계산을 근거로 SKIP 을 정하면 R10 ②를 어긴다.")
            print(f"    ★실제 분모 축소는 tests/retrieval_probes.yaml 변경이라 별도 PR 이다.★")
            print(f"      지금 JSON 의 denominator 는 {n} 그대로다. 확정하려면 그 파일에서 "
                  f"빼고 다시 측정한다 (F {f}->{f - n_skip} · 2차 물량 "
                  f"{math.ceil(800 / f)}->{math.ceil(800 / max(1, f - n_skip))}건).")

        # ── ★섹션 도달은 분류가 끝난 뒤에만 찍는다.★ 먼저 보면 `U`·`E1` 로 기운다.
        if done and reach:
            rc = [k for k, v in reach.items() if v["reached"]]
            t1 = [k for k in rc if reach[k]["top1"]]
            ad = [k for k in rc if reach[k]["adjacent"]]
            ms = [k for k in reach if not reach[k]["reached"]]
            sz = [d["chars"] for k in rc for d in reach[k]["section_sizes"].values()]
            ck = [d["chunks"] for k in rc for d in reach[k]["section_sizes"].values()]
            print(f"\n  섹션 도달 — 실패 {len(reach)}건 중 {len(rc)}건은 상위 {args.top_k} 안에 "
                  f"정답과 같은 (doc_id, assoc) 섹션의 다른 청크가 들어 있었다 "
                  f"(1위가 그 섹션 {len(t1)}건 · 정답과 조각 거리 1 이내 {len(ad)}건).")
            print(f"  나머지 {len(ms)}건은 상위 {args.top_k}가 정답 섹션에 한 번도 안 닿았다. "
                  f"그 {len(rc)}건의 섹션은 {min(ck)}~{max(ck)}청크 · {min(sz):,}~{max(sz):,}자다.")
            print(f"  검산: 도달 {len(rc)} + 미도달 {len(ms)} = {len(rc) + len(ms)} == {len(reach)}")
            print(f"  뜻: 임베딩이 새로 닿게 해야 할 자리는 {len(ms)}건이고, {len(rc)}건에서 "
                  f"임베딩이 더할 수 있는 것은 이미 닿은 섹션 안에서 조각을 바꾸는 것이다. "
                  f"그 값은 이 측정이 말하지 않는다.")
            print(f"  ★이 {len(rc)}건도 실패로 센다 — 분자에도 분모에도 안 들어가고, "
                  f"관문 결과를 뒤집는 근거도 아니다(R9).★")

    if done and reach:
        n_reach = write_integrity(reach, args.integrity)

    print(f"\n-> {args.out}")
    print(f"-> {args.failures}  (실패 {n_fail}건)")
    if done and reach:
        print(f"-> {args.integrity}  (섹션 도달 {n_reach}건) "
              f"★분류를 끝낸 뒤에 읽는 파일이다★")
    else:
        print(f"   ({args.integrity.name} 는 분류를 끝내야 나온다 — R9 · 읽는 순서)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
