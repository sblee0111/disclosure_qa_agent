"""임베딩 입력에서 표 문법을 빼도 **검색이 안 나빠지는가**를 잰다.

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다


`d05` 는 그게 얼마나 싼지만 말한다. **비용만 보고 고르면 안 된다.**
스트립은 셀 경계를 지운다.

    | 삼성전자 | 1,000 |   ->   삼성전자 1,000

행·열 구조가 사라지므로 표 안의 수치를 찾는 질의에서 불리할 수 있다.
판단 기준은 **검색 순위 변화**여야 한다.

## ⚠ 이 하네스의 절대값으로 문턱을 정하면 안 된다 (`--scaling` 실측)

`#33` 합의 `#1` 로 "정답을 상위 5에 못 올린 비율 30% 이상이면 임베딩을 켠다" 를
제안했다가 재보고 **그 문장이 그대로는 성립하지 않는 걸 확인했다.**

    풀      table recall@5      prose recall@5
     50         0.740              0.860
    100         0.700              0.820
    200         0.580              0.720
    400         0.520              0.640

같은 청크·같은 질의 50개다(벡터를 한 번 만들어 앞에서부터 잘랐다). 풀만 8배가
됐는데 table recall@5 가 0.74 -> 0.52 로 내려가고 **400 에서도 평평해지지 않는다.**
실제 청크는 92,701개, 400의 232배다.

즉 **"상위 5 미포함 30%" 는 풀을 안 정하면 판정할 수 없다.** 풀 400에서 이미
table 이 48% 라 문턱을 항상 넘고, 그렇다고 92,701 로 외삽할 수도 없다 — 배가할
때마다 -0.04/-0.12/-0.06 로 일정하지 않고 선형 외삽은 음수로 간다.

**문턱을 쓰려면 검색 범위를 같이 박아야 한다** — "`list_filings`·`list_sections`
로 좁힌 뒤의 후보 안에서" 처럼. 그 범위가 정해지면 같은 하네스로 잴 수 있다.

`--sample` 버그가 정확히 이 성질이었다. 그때는 버그로 나타났고 여기서는 측정
대상이다. **조건 간 비교에는 쓸 수 있고 절대값 문턱에는 못 쓴다.**

## 정답 라벨이 없어서 자기검색(self-retrieval)으로 잰다

청크에서 한 조각을 떼어 질의로 쓰고, **그 조각의 출처 청크가 1등으로 돌아오는지**
본다. 라벨이 필요 없고 조건 간 비교에는 충분하다.

    recall@1   출처 청크가 1등인 비율
    MRR        1/순위의 평균. 1등을 놓쳐도 몇 등인지가 반영된다

질의는 두 종류를 만든다. **표 질의가 이 판단의 핵심**이다.

    prose   표가 아닌 문장 한 덩어리
    table   표 행 하나 (셀 경계가 지워지는 바로 그 대상)

## 엔진 이름 — **`v1` 이라는 경로는 없다**

요금표의 "임베딩 0.1원" 은 구 모델이고 경로 이름이 다르다. 실측(2026-08-12):

    v2                 1024차원  norm 26.9   0.2원/1K   <- 현재 사용
    clir-emb-dolphin   1024차원  norm 29.1   0.1원/1K   <- 요금표의 '임베딩'
    clir-sts-dolphin   1024차원  norm 30.1   단가 미확인

`/embedding/v1` 은 `40080 Model not found` 다. 처음에 `401 No Service App` 을 보고
"서비스 앱에 미등록" 으로 진단했는데 **그건 등록 전 상태였고, 등록 후에는 경로
이름이 문제였다.** 오류 코드가 바뀐 것을 보고 알았다.

**`clir-sts-dolphin` 을 0.1원으로 가정하지 말 것.** 요금표에는 '임베딩v2 0.2원' 과
'임베딩 0.1원' 둘뿐이고 sts 가 어느 쪽인지 적혀 있지 않다. 용도도 다르다 —
STS 는 문장쌍 유사도용이고 청크 검색은 `clir-emb` 계열이 맞다.

**차원은 셋 다 1024로 같다. 그런데 그게 결정적인 값이 아니었다.**

    v2                 요청 상한 약 19,533자   <- 실측(산문 청크로 이분탐색)
    clir-emb-dolphin   요청 상한 약    876자   <- 실측. 22배 차이

**자릿수는 실측이고 토큰 수는 파생값이다.** 상한은 토큰으로 걸리므로 표가 많은
텍스트에서는 위 자릿수가 더 낮아진다. 토큰 환산은 v2 가 8,192 로 떨어져 실제
스펙으로 보이지만, `clir-emb-dolphin` 의 약 367 은 **HCX-003 토크나이저 기준**이고
그건 임베딩 모델과 다르다(d05 실측 1.2배 차이). 선언 상한은 512 같은 값일 수 있다.

**v1 은 드롭인 교체가 아니다.** 평균 청크가 7,072자라 v1 로 넣으려면 청크마다
**8.1조각**으로 쪼개야 한다. 벡터가 75,078개에서 **약 606,000개**로 늘고,
청크 1 : 벡터 N 매핑이 생기며, 검색 시 조각 점수를 청크 단위로 합치는 로직이
따로 필요하다. 저장·인덱스 구조가 통째로 달라진다.

**차원이 같은 것만 보고 "교체 단순" 이라고 적었다가 상한을 재고 뒤집었다.**
비용 31,000원을 아끼려고 마감 3주 전에 검색 구조를 바꿀 값어치는 없다.
**v1 은 접는다.**

**norm 이 1이 아니다.** 코사인 유사도를 쓰면 무관하지만, **내적으로 인덱스를 만들면
모델을 바꿀 때 점수 스케일이 달라진다.** 검색 구현에서 정규화를 어디서 하는지
정해둘 것.

## 하네스를 두 군데 고쳤다 (2026-08-14)

스트립 축에서 표본을 12에서 60으로 늘리자 **부호가 뒤집혔다.** 원인을 보니
하네스 쪽 문제가 둘이었다.

**① 표본 수가 곧 검색 풀 크기였다.** `--sample N` 하나가 질의 수와 풀 크기를
동시에 정해서, N 을 바꾸면 **문제의 난이도가 같이 바뀌었다.**

    표본 12   12개 중에서 1등 맞히기
    표본 60   60개 중에서 1등 맞히기   <- 훨씬 어렵다

**두 실행의 MRR 은 애초에 비교 가능한 값이 아니었다.** 조건이 아니라 난이도가
달라진 것이다. 이제 `--corpus`(풀)와 `--queries`(질의 수)를 나눈다. 풀을 고정하면
실행 간 비교가 선다.

**② 평균 차이만 봤다.** 질의별로 짝지어 승패를 세고 **부호검정**을 붙였다.
"MRR 이 0.02 올랐다" 는 표본이 작으면 아무 뜻이 없다 — 몇 대 몇으로 이겼는지가
판정의 근거다. p >= 0.05 면 **판정 불가**로 찍는다.

    python analysis/d07_embed_quality.py --corpus 200
    python analysis/d07_embed_quality.py --corpus 200 --queries 100
    python analysis/d07_embed_quality.py --corpus 200 --engines v2,clir-emb-dolphin

**`--sample` 은 구 동작이라 경고를 찍는다.** 실행 간 비교가 필요 없을 때만 쓴다.

## 결과 (풀 200 · 질의 200 · 2026-08-14)

    v2                원본 table MRR 0.433  ->  스트립 0.404   승53 패80  p=0.024
                      원본 prose MRR 0.549  ->  스트립 0.546   승53 패52  p=1.00
    clir-emb-dolphin  원본 table MRR 0.324  ->  스트립 0.351   승79 패60  p=0.13
                      원본 prose MRR 0.321  ->  스트립 0.338   승73 패61  p=0.34

**스트립은 v2 표 질의에서 유의하게 나쁘다. 채택하지 않는다.**

### ⚠ 두 엔진의 숫자를 나란히 놓고 비교하면 안 된다

`v2` 는 청크를 13,000자까지 넣고 `clir-emb-dolphin` 은 **560자까지만** 넣는다
(요청 상한이 22배 차이라 그렇게 자를 수밖에 없다). 즉 위 표의 v1 행은
**"v1 의 품질"이 아니라 "앞 560자만 본 v1 의 품질"** 이다.

실제로 v1 을 쓴다면 청크를 6.5조각으로 쪼개 각각 임베딩하고 조각 점수를 청크로
합칠 것이므로, 이 측정보다 나을 것이다. **이 수치로 "v1 이 v2 보다 나쁘다" 고
결론내면 안 된다.**

v1 을 접은 근거는 품질이 아니라 **구조**다 — 벡터가 6.5배로 늘고 청크 1 : 벡터 N
매핑과 조각 점수 합산 로직이 새로 필요하다(위 §"v1 은 드롭인 교체가 아니다").

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다
"""

from __future__ import annotations

import argparse
import math
import random
import re
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from app.clova import ClovaClient, load_env  # noqa: E402
from lib.paths import DB_PATH, setup_stdout  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from d05_embedding_tokens import strip_table_syntax  # noqa: E402

# 임베딩 상한(8,192토큰) 아래로 자른다. 최악 1.80자/토큰 기준.
# 엔진마다 요청 상한이 다르다. **v1 은 v2 의 1/22 다.**
# 상한은 **토큰** 기준이라 문자 수로 잡을 때 최악 자/토큰(1.62)을 써야 한다.
# 산문 기준(876자)으로 잡았다가 표 밀집 청크에서 그대로 40003 을 맞았다.
ENGINE_MAX_CHARS = {"v2": 13_000, "clir-emb-dolphin": 560, "clir-sts-dolphin": 560}
SAFE_CHARS = 13_000   # 표본 뽑을 때 쓰는 기본값 (v2 기준)


def embed(cli: ClovaClient, text: str, engine: str, tries: int = 6) -> list[float]:
    """**42901(레이트리밋)과 40003(컨텍스트 초과)을 구분한다.**

    풀 200 × 2조건 × 2엔진이면 800회를 연달아 쏘게 되는데, `_post` 의 기본 백오프로는
    부족해서 실제로 중간에 죽었다. 여기서 더 길게 기다린다. 컨텍스트 초과는 기다려도
    안 풀리므로 그대로 올린다 — 둘을 같이 재시도하면 상한 문제가 지연으로 위장된다.

    **`cli._post` 를 직접 부르지 않고 `cli.embed` 를 쓴다.** 직접 부르면 토큰이
    안 세어져 실행 끝에 비용이 0원으로 찍힌다 — 실제로 그 상태로 400건을 돌렸다.
    """
    lim = ENGINE_MAX_CHARS.get(engine, SAFE_CHARS)
    for i in range(tries):
        try:
            return cli.embed(text[:lim], engine=engine, retries=0)
        except Exception as e:
            m = re.search(r'"code":"(\d+)"', str(e))
            if (m.group(1) if m else "") != "42901" or i == tries - 1:
                raise
            time.sleep(5 * (i + 1))
    raise RuntimeError("unreachable")


def _sign_test(win: int, lose: int) -> float:
    """양측 부호검정 p 값. 동점은 버린다 (표준 처리).

    **평균 차이만으로는 노이즈와 신호를 못 가른다.** 표본 12에서 "낫다",
    60에서 "나쁘다" 가 나왔던 것이 그 예다. 몇 대 몇으로 이겼는지를 봐야
    "그럴듯한 차이" 와 "우연" 이 갈린다.
    """
    n = win + lose
    if n == 0:
        return 1.0
    k = min(win, lose)
    # 이항분포 B(n, 0.5) 의 누적. 양측이므로 2배, 1.0 에서 자른다.
    total = sum(math.comb(n, i) for i in range(k + 1))
    return min(1.0, 2 * total / (2 ** n))


def cos(a, b) -> float:
    d = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return d / (na * nb) if na and nb else 0.0


_ROW = re.compile(r"^\s*\|(?![\s\-:|]*\|\s*$).+\|\s*$", re.M)   # 구분행 제외한 표 행


def make_queries(text: str, rnd: random.Random) -> dict[str, str]:
    """청크에서 질의 조각을 뽑는다. **뽑은 조각은 원문에 그대로 남겨둔다** —
    빼면 자기검색이 아니라 다른 문제를 재게 된다."""
    out: dict[str, str] = {}

    rows = [r.strip() for r in _ROW.findall(text) if len(r.strip()) > 25]
    if rows:
        out["table"] = rnd.choice(rows)[:400]

    prose = [ln.strip() for ln in text.splitlines()
             if "|" not in ln and len(ln.strip()) > 40]
    if prose:
        out["prose"] = rnd.choice(prose)[:400]
    return out


def sample(conn, corpus_n: int, seed: int):
    """검색 풀을 뽑는다. **질의 수와 풀 크기를 분리하는 것이 이 함수의 요점이다.**

    예전에는 `--sample N` 하나가 둘을 동시에 정했다 — N 개를 뽑아 그 N 개 안에서
    서로를 찾게 했다. 그러면 **N 이 바뀔 때 문제의 난이도가 같이 바뀐다.**

        표본 12   12개 중에서 1등 맞히기
        표본 60   60개 중에서 1등 맞히기   <- 훨씬 어렵다

    MRR 을 두 실행 사이에 비교하면 안 되는 값이었다. 스트립 판정에서 부호가
    뒤집힌 것이 이것 때문일 수 있다 — 조건이 아니라 난이도가 달라진 것이다.

    이제 풀 크기를 고정하고 질의 수만 늘린다. 풀이 같으면 MRR 이 비교 가능하다.
    """
    want = max(corpus_n * 4, 400)
    rows = conn.execute(
        "SELECT chunk_id, text FROM chunks WHERE length(text) BETWEEN 2000 AND ? "
        "ORDER BY random() LIMIT ?", (SAFE_CHARS, want)).fetchall()
    rnd = random.Random(seed)
    picked = []
    for cid, t in rows:
        q = make_queries(t, rnd)
        if len(q) == 2:            # 두 종류가 다 나오는 청크만 쓴다
            picked.append((cid, t, q))
        if len(picked) >= corpus_n:
            break
    return picked


def scaling(cli, picked, engine: str, n_q: int) -> None:
    """**절대 recall 은 풀 크기에 딸린 값이다.** 그걸 눈으로 보이는 모드.

    `#33` 합의 `#1` 이 "정답을 상위 5에 못 올린 비율 30% 이상이면 임베딩을 켠다"
    인데, 그 30% 를 이 하네스의 숫자로 정하면 안 된다. 여기 recall 은 풀 200개
    안에서의 값이고 실제 검색은 청크 92,701개를 상대한다.

    `--sample` 버그가 바로 이 성질이었다 — 풀이 커지면 같은 질의가 어려워진다.
    그때는 그게 **버그로** 나타났고, 여기서는 **측정 대상**이다.

    벡터는 한 번만 만들고 앞에서부터 잘라 여러 풀 크기를 본다. 같은 청크·같은
    질의라 표본 잡음이 섞이지 않는다 — 순수하게 풀 크기 효과만 남는다.
    """
    vecs = []
    for i, (_cid, text, _q) in enumerate(picked, 1):
        vecs.append(embed(cli, text, engine))
        if i % 20 == 0:
            print(f"  [{engine}] 코퍼스 {i}/{len(picked)}", flush=True)

    # 질의 출처는 앞 n_q 개다. 모든 프리픽스 풀에 반드시 들어 있어야 순위가 정의된다.
    qvec = {"table": [], "prose": []}
    for _cid, _t, q in picked[:n_q]:
        for k in qvec:
            qvec[k].append(embed(cli, q[k], engine))

    print(f"\n=== {engine} · 풀 크기별 (질의 {n_q}개 고정) ===")
    print(f"{'풀':>6}{'질의':>8}{'recall@1':>10}{'recall@5':>10}{'MRR':>8}{'평균순위':>9}")
    for pool in sorted({p for p in (50, 100, 200, 400, len(picked)) if n_q <= p <= len(picked)}):
        for qk, qs in qvec.items():
            ranks = []
            for i, qv in enumerate(qs):
                sims = sorted(range(pool), key=lambda j: -cos(qv, vecs[j]))
                ranks.append(sims.index(i) + 1)
            n = len(ranks)
            r1 = sum(1 for r in ranks if r == 1) / n
            r5 = sum(1 for r in ranks if r <= 5) / n
            mrr = sum(1 / r for r in ranks) / n
            print(f"{pool:>6}{qk:>8}{r1:>10.3f}{r5:>10.3f}{mrr:>8.3f}{sum(ranks)/n:>9.2f}")

    print("\n  **이 값을 '실제 검색 recall' 로 인용하면 안 된다.** 두 가지가 다르다.")
    print("    · 풀이 실제(92,701)보다 훨씬 작다 — 위 표가 그 민감도를 보여준다")
    print("    · 질의가 청크에서 그대로 떼어낸 조각이라 실제 사용자 질문보다 쉽다")
    print("  조건 간 비교(스트립 등)에는 쓸 수 있고, 절대값 문턱을 정하는 데는 못 쓴다.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scaling", action="store_true",
                    help="풀 크기별 recall@1/@5/MRR. 스트립 조건은 안 잰다(이미 닫혔다)")
    ap.add_argument("--corpus", type=int, default=200,
                    help="검색 풀 크기. **이 값이 난이도를 정한다** — 실행 간 비교하려면 고정할 것")
    ap.add_argument("--queries", type=int, default=0,
                    help="질의 수 (기본: 풀 전체). 풀보다 작으면 앞에서부터 쓴다")
    ap.add_argument("--sample", type=int, default=0,
                    help="(구) --corpus 와 --queries 를 같이 정한다. 실행 간 비교 불가")
    ap.add_argument("--seed", type=int, default=20260812)
    ap.add_argument("--engines", default="v2", help="쉼표로. 예 v2,clir-emb-dolphin")
    args = ap.parse_args()

    setup_stdout()
    conn = sqlite3.connect(str(DB_PATH))
    cli = ClovaClient(load_env())

    corpus_n = args.sample or args.corpus
    picked = sample(conn, corpus_n, args.seed)
    n_q = min(args.queries or len(picked), len(picked))
    if args.sample:
        print("!! --sample 은 풀과 질의를 같이 정해 실행 간 비교가 안 된다. "
              "--corpus/--queries 를 쓸 것\n")
    print(f"검색 풀 {len(picked)}개 / 질의 {n_q}개 "
          f"(표 행·본문 문장이 둘 다 있는 청크)\n")

    for engine in args.engines.split(","):
        try:
            embed(cli, "연결 확인", engine)
        except Exception as e:
            print(f"[{engine}] 사용 불가 — {str(e)[:110]}\n")
            continue

        if args.scaling:
            scaling(cli, picked, engine, n_q)
            continue

        # 두 조건의 코퍼스 벡터
        corpus = {"원본": [], "스트립": []}
        for i, (cid, text, _) in enumerate(picked, 1):
            corpus["원본"].append(embed(cli, text, engine))
            corpus["스트립"].append(embed(cli, strip_table_syntax(text), engine))
            if i % 20 == 0:
                print(f"  [{engine}] 코퍼스 {i}/{len(picked)}", flush=True)

        # 질의는 조건과 무관하게 원문 조각이다. 사용자가 치는 것에 해당한다.
        # **풀 전체가 아니라 앞 n_q 개만 질의로 쓴다** — 나머지는 방해 문서로 남아
        # 난이도를 유지한다.
        qvec = {"table": [], "prose": []}
        for cid, _, q in picked[:n_q]:
            for k in qvec:
                qvec[k].append(embed(cli, q[k], engine))

        print(f"\n=== {engine} ===")
        print(f"{'조건':>8}{'질의':>8}{'recall@1':>10}{'MRR':>8}{'평균순위':>9}")
        res = {}
        allranks = {}
        for cond, vecs in corpus.items():
            for qk, qs in qvec.items():
                ranks = []
                for i, qv in enumerate(qs):
                    sims = sorted(range(len(vecs)), key=lambda j: -cos(qv, vecs[j]))
                    ranks.append(sims.index(i) + 1)
                n = len(qs)
                hit = sum(1 for r in ranks if r == 1)
                rr = sum(1 / r for r in ranks)
                allranks[(cond, qk)] = ranks
                res[(cond, qk)] = (hit / n, rr / n, sum(ranks) / n)
                print(f"{cond:>8}{qk:>8}{hit/n:>10.3f}{rr/n:>8.3f}{sum(ranks)/n:>9.2f}")

        # **평균 차이만 보면 노이즈를 신호로 읽는다.** 질의별로 짝지어 세고
        # 부호검정을 붙인다 — 이겼다/졌다가 몇 대 몇인지가 판정의 근거다.
        print()
        for qk in qvec:
            a, b = res[("원본", qk)], res[("스트립", qk)]
            ra, rb = allranks[("원본", qk)], allranks[("스트립", qk)]
            win = sum(1 for x, y in zip(ra, rb) if y < x)     # 스트립이 더 앞선다
            lose = sum(1 for x, y in zip(ra, rb) if y > x)
            tie = len(ra) - win - lose
            p = _sign_test(win, lose)
            d = b[1] - a[1]
            if p >= 0.05:
                verdict = f"**판정 불가** (p={p:.2f})"
            elif d > 0:
                verdict = f"스트립이 낫다 (p={p:.3f})"
            else:
                verdict = f"**스트립이 나쁘다** (p={p:.3f})"
            print(f"  {qk:6} MRR {a[1]:.3f} -> {b[1]:.3f} ({d:+.3f})  "
                  f"승 {win} 패 {lose} 무 {tie}   {verdict}")

    print(f"\n누적 채팅 토큰 {cli.usage.total:,} · 임베딩 토큰 {cli.usage.embedding:,} "
          f"(약 {cli.usage.cost_won():.1f}원)")
    cli.close()
    conn.close()


if __name__ == "__main__":
    main()
