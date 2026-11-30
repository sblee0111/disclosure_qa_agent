"""청크를 임베딩해 `data/embeddings.db` 에 쌓는다. **중단·재개가 되는 게 요점이다.**

    python preprocessing/12_embed.py --dry-run     # 얼마나 남았나 (API 안 부름)
    python preprocessing/12_embed.py               # 남은 것만 이어서
    python preprocessing/12_embed.py --limit 500   # 500건만
    python preprocessing/12_embed.py --verify      # 적재 상태 검사

## 왜 캐시가 먼저인가

`docs/budget.md:373` 이 **"어차피 캐시를 두므로 중단·재개가 자유롭다"** 를 전제로
예산을 짰는데 그 캐시가 없었다. 전량이 92,701건 · 약 6.8시간 · **62,150원**이고
여유가 37,000원이라 **두 번은 못 돌린다.** 중간에 429·네트워크·재부팅으로 끊기면
처음부터 다시 결제하는 구조였다.

그래서 이 스크립트는 **매 배치마다 커밋한다.** `kill -9` 로 죽어도 그때까지가 남고
다시 부르면 남은 것만 한다. 배치가 끝날 때까지 메모리에 들고 있다가 마지막에 쓰면
몇 시간짜리 작업에서 그게 제일 큰 위험이다.

## 파이프라인에 아직 안 넣는다

`deploy.sh --db` 의 `PIPELINE` 에 넣지 않았다. **임베딩을 쓸지가 `#33` `#1` 로
아직 안 정해졌다.** 넣어두면 배포할 때마다 62,150원짜리 배치가 돈다.

정해지면 `06` 뒤에 한 줄 추가하고 `tests/test_deploy_config.py` 의 `PIPELINE`
상수에도 같이 넣는다 — 그 가드가 목록을 본다.

## 별도 파일에 쌓는 이유

`agent.db` 는 이미 수백 MB 이고 제출 산출물로 올린다. 벡터는 float32 로
92,701 × 1024 × 4 = **약 380MB** 라 합치면 두 배가 된다. 벡터 없이도 정형 툴은
전부 도므로 나눠 두는 편이 낫다.

## 텍스트가 바뀌면 무효화된다

키가 `chunk_id` 만이면 재청킹 후에도 옛 벡터를 그대로 쓴다. **`text_hash` 를 같이
저장하고 다르면 다시 만든다.** `chunk_id` 규칙은 `schema.sql:245` 의
`{doc_id}#{assoc}#{sub_index}` 다 — 이게 바뀌면 전량 재생성이다.

## 13,000자에서 자른다 — 그리고 **잘랐다는 걸 기록한다**

v2 요청 상한이 실측 약 19,533자(산문)인데 표가 많으면 토큰이 먼저 찬다. `d07` 이
쓰던 13,000 을 그대로 쓴다.

    13,000자 초과   364건 (0.39%)   버리는 문자 0.60%
    최대            115,812자

**조용히 자르지 않는다.** `truncated` 열에 버린 글자 수를 남기고 `--verify` 가 센다.
쪼개서 여러 벡터로 만드는 방법도 있지만 그러면 청크 1 : 벡터 N 매핑이 생긴다 —
`clir-emb-dolphin` 을 접은 이유가 그것이라 같은 구조를 여기서 만들지 않는다.

> 이 364건은 `05` 청킹의 잔존 건과 같은 집합이다. A 가 그쪽을 다시 자르면
> `text_hash` 가 달라져 자동으로 다시 임베딩된다.
"""

from __future__ import annotations

import argparse
import array
import hashlib
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.paths import DB_PATH, setup_stdout  # noqa: E402

setup_stdout()

EMBED_DB = Path(DB_PATH).parent / "embeddings.db"

# v2 실측 상한은 산문 19,533자지만 표 밀집 텍스트는 토큰이 먼저 찬다. d07 값.
MAX_CHARS = 13_000
DEFAULT_ENGINE = "v2"

# 몇 건마다 커밋할지. **작을수록 죽었을 때 잃는 게 적다.**
# sqlite 커밋이 배치당 한 번이라 100 이면 오버헤드가 무시할 수준이다.
BATCH = 100

SCHEMA = """
CREATE TABLE IF NOT EXISTS embeddings (
    chunk_id   TEXT NOT NULL,
    engine     TEXT NOT NULL,
    text_hash  TEXT NOT NULL,   -- 원문이 바뀌면 무효. 재청킹 후 자동 재생성된다
    dim        INTEGER NOT NULL,
    vec        BLOB NOT NULL,   -- float32 little-endian. float64 로 두면 두 배다
    tokens     INTEGER NOT NULL DEFAULT 0,   -- 응답의 inputTokens. 비용 추적용
    truncated  INTEGER NOT NULL DEFAULT 0,   -- 상한에서 버린 글자 수
    created_at TEXT NOT NULL,
    PRIMARY KEY (chunk_id, engine)
);
CREATE INDEX IF NOT EXISTS idx_embed_engine ON embeddings(engine);
"""


def text_hash(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def open_store(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.executescript(SCHEMA)
    # 배치마다 커밋하므로 WAL 이 유리하다. 죽어도 커밋된 것은 남는다.
    con.execute("PRAGMA journal_mode = WAL")
    return con


def pending(src: sqlite3.Connection, store: sqlite3.Connection, engine: str) -> list[tuple[str, str]]:
    """아직 임베딩이 없거나 **원문이 바뀐** 청크를 돌려준다."""
    done = {cid: h for cid, h in store.execute(
        "SELECT chunk_id, text_hash FROM embeddings WHERE engine = ?", (engine,))}
    out = []
    for cid, text in src.execute("SELECT chunk_id, text FROM chunks ORDER BY chunk_id"):
        if done.get(cid) != text_hash(text):
            out.append((cid, text))
    return out


# 청크 200건 실측(733,396자 -> 441,110토큰). 저장소가 비었을 때만 쓰는 초기값이고,
# 한 번이라도 돌리면 아래 함수가 실제 데이터로 갈아탄다.
#
# **1.5 를 어림으로 박았다가 전량 추정이 70,369원으로 나왔다.** 실측은 63,470원이라
# 10.8% 과대였다. 근거 없는 상수로 예산을 말하지 않는다.
SEED_CHARS_PER_TOKEN = 1.663


def chars_per_token(src: sqlite3.Connection, store: sqlite3.Connection,
                    engine: str, min_rows: int = 100) -> tuple[float, str]:
    """이미 넣은 것에서 자당 토큰을 계산한다. 표본이 적으면 초기값을 쓴다."""
    store.execute(f"ATTACH DATABASE '{Path(DB_PATH).as_posix()}' AS src")
    try:
        n, chars, tokens = store.execute(
            "SELECT count(*), sum(min(length(c.text), ?)), sum(e.tokens) "
            "FROM embeddings e JOIN src.chunks c USING(chunk_id) "
            "WHERE e.engine = ? AND e.tokens > 0", (MAX_CHARS, engine)).fetchone()
    finally:
        store.execute("DETACH DATABASE src")
    if n and n >= min_rows and tokens:
        return chars / tokens, f"실측 {n:,}건"
    return SEED_CHARS_PER_TOKEN, "초기값"


def run(args) -> int:
    src = sqlite3.connect(str(DB_PATH))
    store = open_store(args.store)

    total_chunks = src.execute("SELECT count(*) FROM chunks").fetchone()[0]
    todo = pending(src, store, args.engine)
    already = total_chunks - len(todo)
    if args.limit:
        todo = todo[:args.limit]

    print(f"저장소   {args.store}")
    print(f"엔진     {args.engine}")
    print(f"청크     {total_chunks:,}건   이미 완료 {already:,}건   남은 것 {len(todo):,}건")

    over = sum(1 for _cid, t in todo if len(t) > MAX_CHARS)
    if over:
        print(f"         이번 회차에 {MAX_CHARS:,}자 초과 {over}건 — 잘라서 넣고 truncated 에 기록한다")

    if not todo:
        print("\n남은 것이 없다.")
        return 0

    chars = sum(min(len(t), MAX_CHARS) for _c, t in todo)
    ratio, src_label = chars_per_token(src, store, args.engine)
    est_tokens = chars / ratio
    print(f"         입력 약 {chars:,}자 / {ratio:.3f}자당토큰({src_label}) "
          f"-> 추정 {est_tokens/1e6:.1f}M 토큰 = 약 {est_tokens/1000*0.2:,.0f}원")

    if args.dry_run:
        print("\n--dry-run — API 를 부르지 않았다.")
        return 0

    from app.clova import ClovaClient, load_env
    cli = ClovaClient(load_env())

    t0 = time.time()
    buf: list[tuple] = []
    done = 0
    for cid, text in todo:
        cut = max(0, len(text) - MAX_CHARS)
        before = cli.usage.embedding
        vec = cli.embed(text[:MAX_CHARS], engine=args.engine)
        buf.append((cid, args.engine, text_hash(text), len(vec),
                    array.array("f", vec).tobytes(),
                    cli.usage.embedding - before, cut,
                    time.strftime("%Y-%m-%dT%H:%M:%S")))
        done += 1

        if len(buf) >= BATCH or done == len(todo):
            # **여기서 커밋한다.** 끝까지 들고 있다가 쓰면 몇 시간짜리가 통째로 날아간다.
            store.executemany(
                "INSERT OR REPLACE INTO embeddings "
                "(chunk_id, engine, text_hash, dim, vec, tokens, truncated, created_at) "
                "VALUES (?,?,?,?,?,?,?,?)", buf)
            store.commit()
            buf.clear()

            # **경과가 0 일 수 있다.** Windows 의 time.time() 해상도가 약 15.6ms 라
            # 배치가 그보다 빨리 끝나면 el 이 정확히 0.0 이 되고 done/el 이 터진다.
            # 재개 후 남은 게 몇 건뿐일 때 실제로 밟는다 — 일을 다 해놓고 죽는다.
            el = max(time.time() - t0, 1e-6)
            rate = done / el
            left = (len(todo) - done) / rate if rate else 0
            print(f"  {done:>7,}/{len(todo):,}  {rate:5.1f}건/s  "
                  f"경과 {el/60:6.1f}분  남은 예상 {left/60:6.1f}분  "
                  f"{cli.usage.cost_won():8,.0f}원", flush=True)

    print(f"\n완료 {done:,}건 / {time.time()-t0:.0f}초 / "
          f"임베딩 토큰 {cli.usage.embedding:,} = 약 {cli.usage.cost_won():,.0f}원")
    return 0


def verify(args) -> int:
    src = sqlite3.connect(str(DB_PATH))
    if not args.store.is_file():
        print(f"{args.store} 가 없다. 아직 한 번도 안 돌렸다.")
        return 1
    store = open_store(args.store)
    fail = 0

    total = src.execute("SELECT count(*) FROM chunks").fetchone()[0]
    rows = store.execute("SELECT count(*), sum(tokens), sum(truncated), count(DISTINCT dim) "
                         "FROM embeddings WHERE engine = ?", (args.engine,)).fetchone()
    n, tokens, cut, dims = rows[0], rows[1] or 0, rows[2] or 0, rows[3]
    print(f"=== {args.engine} ===")
    print(f"  청크 {total:,} 중 임베딩 {n:,}건 ({n/total*100:.1f}%)")
    print(f"  누적 토큰 {tokens:,} = 약 {tokens/1000*0.2:,.0f}원")

    if dims and dims != 1:
        print(f"  FAIL: 차원이 섞였다 ({dims}종)")
        fail += 1
    elif n:
        d = store.execute("SELECT dim FROM embeddings WHERE engine=? LIMIT 1",
                          (args.engine,)).fetchone()[0]
        print(f"  차원 {d}")

    stale = len(pending(src, store, args.engine))
    print(f"  아직 없거나 원문이 바뀐 것 {stale:,}건")

    n_cut = store.execute("SELECT count(*) FROM embeddings WHERE engine=? AND truncated > 0",
                          (args.engine,)).fetchone()[0]
    print(f"  {MAX_CHARS:,}자에서 잘린 청크 {n_cut}건 (버린 글자 {cut:,})")
    if n_cut:
        print("    조용한 손실이 아니다 — 여기 적힌다. 05 청킹 잔존 건과 같은 집합이다")

    # 벡터가 실제로 읽히는지 한 건 확인한다. BLOB 길이가 dim×4 여야 한다.
    row = store.execute("SELECT chunk_id, dim, length(vec) FROM embeddings "
                        "WHERE engine=? LIMIT 1", (args.engine,)).fetchone()
    if row:
        cid, d, blen = row
        ok = blen == d * 4
        print(f"  BLOB 길이 {blen} == dim×4 {d*4}  {'OK' if ok else 'FAIL'}")
        fail += not ok

    print("\n" + ("검증 통과 — 실패 0건" if fail == 0 else f"검증 실패 {fail}건"))
    return 0 if fail == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", type=Path, default=EMBED_DB)
    ap.add_argument("--engine", default=DEFAULT_ENGINE)
    ap.add_argument("--limit", type=int, default=0, help="이번 회차 최대 건수")
    ap.add_argument("--dry-run", action="store_true", help="남은 건수와 추정 비용만")
    ap.add_argument("--verify", action="store_true", help="적재 상태 검사")
    args = ap.parse_args()

    if not Path(DB_PATH).is_file():
        print(f"DB 가 없다: {DB_PATH}\n  해결: python preprocessing/10_build_db.py")
        return 1
    return verify(args) if args.verify else run(args)


if __name__ == "__main__":
    raise SystemExit(main())
