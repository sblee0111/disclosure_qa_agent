"""임베딩 물량·비용을 실측한다. `budget.md` 의 임베딩 항목 근거.

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다


세 가지를 한 배치에서 잰다. **같은 표본을 써야 비교가 성립한다.**

    1. 자/토큰 분포        66,000원 산정의 근거. 앞서 표본 2개로 잡았던 값을 넓힌다
    2. 표 문법 제거 효과   임베딩 입력에서 `|`·`-`·패딩을 빼면 얼마나 주는가
    3. 크기 가중 표본      큰 청크가 비용의 대부분이라 균등 표본은 기댓값을 흐린다

**토크나이저가 두 개다. 섞으면 안 된다.**

`chat-tokenize/HCX-003` 은 정확한 토큰 수를 공짜로 준다. 그런데 임베딩 모델의
토크나이저와 **같지 않다.** 임베딩 상한(8,192토큰)을 이분탐색으로 잡은 지점을
HCX-003 으로 세어 대조했다.

    산문 청크    19,515자 -> HCX-003 8,150토큰   임베딩 경계와 일치 (0.99)
    표 밀집 청크 13,281자 -> HCX-003 6,854토큰   임베딩 경계의 0.84

즉 **표가 많으면 임베딩 쪽이 약 1.2배 더 센다.** 마크다운 표의 `|`·`-` 를
임베딩 토크나이저가 더 잘게 쪼개는 것으로 보인다. 비용은 보정 후로 잡는다.

    python analysis/d05_embedding_tokens.py --sample 120
    python analysis/d05_embedding_tokens.py --sample 40 --no-strip   # 빠르게

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다
"""

from __future__ import annotations

import argparse
import random
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from app.clova import ClovaClient, load_env  # noqa: E402
from lib.paths import DB_PATH, setup_stdout  # noqa: E402

# 임베딩 요청 상한. 실측값이다 — 문자가 아니라 토큰이다.
EMBED_MAX_TOKENS = 8192

# HCX-003 토크나이저 -> 임베딩 토크나이저 보정.
#
# **최악값을 전량에 일괄 적용하면 안 된다.** 산문 청크는 보정이 거의 필요 없다.
# 임베딩 상한(8,192)을 이분탐색으로 잡은 지점을 HCX-003 으로 세어 두 점을 얻었다.
#
#   파이프 밀도 10.24%  ->  경계비 0.84  ->  보정 1.190   (표 1,072개 청크)
#   파이프 밀도  0.02%  ->  경계비 0.99  ->  보정 1.010   (표 2개 청크)
#
# 마크다운 표의 `|` 를 임베딩 토크나이저가 더 잘게 쪼개는 것으로 보이므로,
# **파이프 밀도로 선형 보간**한다. API 호출이 0이고 청크마다 다르게 걸린다.
_CAL = ((0.1024, 1.190), (0.0002, 1.010))
_SLOPE = (_CAL[0][1] - _CAL[1][1]) / (_CAL[0][0] - _CAL[1][0])


def tokenizer_factor(text: str) -> float:
    """이 텍스트의 HCX-003 토큰 수에 곱할 보정. 파이프 밀도로 정한다."""
    d = text.count("|") / max(len(text), 1)
    f = _CAL[1][1] + (d - _CAL[1][0]) * _SLOPE
    return min(max(f, 1.0), _CAL[0][1])   # 보정 구간 밖은 자른다

# 마크다운 표 문법. **셀 내용은 남기고 구분자만 지운다.**
_TABLE_SYNTAX = re.compile(r"^\s*\|[\s\-:|]*\|\s*$", re.M)   # 구분행 |---|---|
_PIPES = re.compile(r"[ \t]*\|[ \t]*")


def strip_table_syntax(text: str) -> str:
    """임베딩 입력에서 표 문법을 뺀다. **청크 정체성은 안 바꾼다.**

    `retrieved_context` 와 근거 원문은 마크다운 그대로 보여주고, **벡터를 만들 때만**
    이 평문을 쓴다. 검색 단위가 안 바뀌므로 "검색은 걸리는데 근거 원문이 안 맞는"
    위험이 없다.

    파이프와 구분선은 의미가 없는 토큰인데 입력의 상당 부분을 차지한다.
    비용도 비용이지만 **벡터가 희석된다.**
    """
    text = _TABLE_SYNTAX.sub("", text)
    return _PIPES.sub(" ", text).strip()


def tokenizer(cli: ClovaClient):
    """HCX-003 토크나이저. 요청당 길이 제한이 있어 조각내 더한다."""
    url = f"{cli.base}/v1/api-tools/chat-tokenize/HCX-003"

    def count(text: str, piece: int = 8000) -> int:
        total = 0
        for i in range(0, len(text), piece):
            j = cli._post(url, {"messages": [{"role": "user", "content": text[i:i + piece]}]}, 3)
            total += j["result"]["messages"][0]["count"]
        return total

    return count


def sample(conn, n: int, seed: int) -> list[tuple[str, str]]:
    """**크기 가중 표본.** 균등 표본은 기댓값을 흐린다.

    청크 75,078개 중 길이 중앙값 부근이 개수로는 다수지만, 총 글자수 기여는
    큰 청크가 가져간다. 비용은 글자수에 비례하므로 글자수 기준으로 뽑는다.
    """
    rows = conn.execute("SELECT chunk_id, length(text) FROM chunks").fetchall()
    total = sum(L for _, L in rows)
    rnd = random.Random(seed)
    picks = sorted(rnd.uniform(0, total) for _ in range(n))
    out, acc, k = [], 0, 0
    for cid, L in rows:
        acc += L
        while k < n and picks[k] <= acc:
            out.append(cid)
            k += 1
        if k >= n:
            break
    q = ",".join("?" * len(out))
    got = dict(conn.execute(f"SELECT chunk_id, text FROM chunks WHERE chunk_id IN ({q})", out))
    return [(cid, got[cid]) for cid in out if cid in got]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=120)
    ap.add_argument("--seed", type=int, default=20260812)
    ap.add_argument("--no-strip", action="store_true", help="표 문법 제거 효과는 재지 않는다")
    args = ap.parse_args()

    setup_stdout()
    conn = sqlite3.connect(str(DB_PATH))
    cli = ClovaClient(load_env())
    count = tokenizer(cli)

    rows = sample(conn, args.sample, args.seed)
    print(f"크기 가중 표본 {len(rows)}개\n")

    raw_c = raw_t = str_c = str_t = 0
    raw_e = str_e = 0.0          # 임베딩 토크나이저 환산 (청크별 보정)
    worst = (0.0, "")
    for i, (cid, text) in enumerate(rows, 1):
        t = count(text)
        raw_c += len(text)
        raw_t += t
        raw_e += t * tokenizer_factor(text)
        r = len(text) / t
        if worst[0] == 0 or r < worst[0]:
            worst = (r, cid)
        if not args.no_strip:
            p = strip_table_syntax(text)
            str_c += len(p)
            tp = count(p)
            str_t += tp
            str_e += tp * tokenizer_factor(p)
        if i % 20 == 0:
            print(f"  ... {i}/{len(rows)}", flush=True)

    print(f"\n원본        {raw_c:>12,}자  {raw_t:>12,}토큰  {raw_c/raw_t:.2f}자/토큰")
    print(f"최악 청크    {worst[0]:.2f}자/토큰  {worst[1][:60]}")

    tot = conn.execute("SELECT sum(length(text)) FROM chunks").fetchone()[0]
    scale = tot / raw_c

    def won(tokens: float, unit: float) -> float:
        return tokens / 1000 * unit

    print(f"\n전량 {tot:,}자 환산 (표본 {raw_c/tot*100:.2f}%)")
    est = raw_t * scale
    corr = raw_e * scale
    print(f"  HCX-003 기준     {est/1e6:>7.0f}M 토큰   v2 {won(est, 0.2):>9,.0f}원   <- 하한")
    print(f"  임베딩 보정      {corr/1e6:>7.0f}M 토큰   "
          f"v2 {won(corr, 0.2):>9,.0f}원   v1 {won(corr, 0.1):>9,.0f}원")
    print(f"  (평균 보정 ×{corr/est:.3f}. 최악 일괄 적용이면 ×1.190)")

    if not args.no_strip:
        cut_c = 1 - str_c / raw_c
        cut_t = 1 - str_t / raw_t
        est2 = str_e * scale
        print(f"\n표 문법 제거   글자 -{cut_c*100:.1f}%  토큰 -{cut_t*100:.1f}%")
        print(f"  임베딩 보정      {est2/1e6:>7.0f}M 토큰   v2 {won(est2, 0.2):>9,.0f}원   "
              f"v1 {won(est2, 0.1):>9,.0f}원")
        print(f"  절감            v2 {won(corr - est2, 0.2):>9,.0f}원")

    print(f"\n요청 상한 {EMBED_MAX_TOKENS:,}토큰 초과 청크(추정): "
          f"{conn.execute('SELECT count(*) FROM chunks WHERE length(text) > ?', (int(EMBED_MAX_TOKENS * worst[0]),)).fetchone()[0]:,}"
          f"  (최악 {worst[0]:.2f}자/토큰 기준 {int(EMBED_MAX_TOKENS*worst[0]):,}자)")
    cli.close()
    conn.close()


if __name__ == "__main__":
    main()
