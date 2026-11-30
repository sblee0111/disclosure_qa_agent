"""임베딩 분당 토큰 한도를 실측한다. **전량 임베딩 일정이 여기서 나온다.**

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다


테스트 앱은 분당 10~15만 토큰 수준이었다(`app/clova.py` 주석). 서비스 앱으로
바꿨으니 다시 재야 한다. 3.16억 토큰을 이 값으로 나눈 것이 소요 시간이다.

    10만/분  ->  약 53시간
    15만/분  ->  약 35시간
    50만/분  ->  약 11시간

**한도는 요청 수가 아니라 누적 토큰으로 걸린다.** 그래서 큰 요청을 연달아 쏘고
첫 429 까지의 누적 토큰과 경과 시간을 본다. 느리게 쏘면 한도에 안 걸려서 측정이
안 된다 — 일부러 빠르게 쏜다.

**429 는 실패가 아니라 측정값이다.** 거부된 요청은 과금되지 않는다.

    python analysis/d06_embed_rate_limit.py
    python analysis/d06_embed_rate_limit.py --chars 8000 --seconds 180

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다
"""

from __future__ import annotations

import argparse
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

CHARS_PER_TOKEN = 2.01   # d05 실측 (크기 가중 표본 100개)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chars", type=int, default=10000, help="요청당 문자 수")
    ap.add_argument("--seconds", type=int, default=150, help="최대 관측 시간")
    ap.add_argument("--max-429", type=int, default=3, help="429 를 이만큼 보면 멈춘다")
    args = ap.parse_args()

    setup_stdout()
    conn = sqlite3.connect(str(DB_PATH))
    cli = ClovaClient(load_env())

    # 실제 청크로 쏜다. 합성 텍스트는 토큰 비율이 달라 환산이 어긋난다.
    texts = [r[0][:args.chars] for r in conn.execute(
        "SELECT text FROM chunks WHERE length(text) > ? ORDER BY random() LIMIT 400",
        (args.chars,))]
    if not texts:
        print("표본 청크가 없다"); return

    t0 = time.time()
    sent = ok = hit429 = 0
    chars = 0
    first429 = None
    print(f"요청당 {args.chars:,}자 (~{args.chars/CHARS_PER_TOKEN:,.0f}토큰) 로 연속 발사\n")

    while time.time() - t0 < args.seconds and hit429 < args.max_429:
        t = texts[sent % len(texts)]
        sent += 1
        try:
            cli.embed(t, retries=0)
            ok += 1
            chars += len(t)
        except Exception as e:
            code = (re.search(r'"code":"(\d+)"', str(e)) or [None, "?"])[1]
            if code == "42901":
                hit429 += 1
                el = time.time() - t0
                if first429 is None:
                    first429 = (el, chars, ok)
                    print(f"  첫 429  {el:6.1f}s 경과 / 성공 {ok}건 / "
                          f"{chars:,}자 (~{chars/CHARS_PER_TOKEN:,.0f}토큰)")
                time.sleep(5)
                continue
            if code == "40003":
                print(f"  40003 — {args.chars:,}자가 상한을 넘는다. --chars 를 줄일 것")
                break
            raise

    el = time.time() - t0
    tok = chars / CHARS_PER_TOKEN
    print(f"\n관측 {el:.1f}s / 발사 {sent} / 성공 {ok} / 429 {hit429}")
    print(f"통과 토큰 {tok:,.0f}  ->  분당 환산 **{tok/el*60:,.0f} 토큰/분**")

    if first429:
        e1, c1, o1 = first429
        print(f"첫 429 까지: {c1/CHARS_PER_TOKEN:,.0f}토큰 / {e1:.1f}s "
              f"-> {c1/CHARS_PER_TOKEN/e1*60:,.0f} 토큰/분")
    else:
        print("**429 를 한 번도 안 봤다.** 이 값은 한도가 아니라 하한이다 — "
              "더 빠르게 쏘거나 더 오래 관측해야 진짜 한도가 나온다.")

    total = 316_000_000
    rate = tok / el * 60
    if rate > 0:
        print(f"\n전량 {total/1e6:.0f}M 토큰 소요: 약 {total/rate/60:.1f}시간")
    cli.close()
    conn.close()


if __name__ == "__main__":
    main()
