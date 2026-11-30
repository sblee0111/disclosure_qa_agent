"""경로를 한 곳에서 결정한다.

배포 zip 최상위가 `3.공시/corpus/` 라 압축 해제 결과가 사람마다 갈렸다.
`00_extract.py` 가 `data/corpus/` 로 표준화하고, 여기서 그 위치만 본다.

    <repo>/data/corpus/     manifest.jsonl  universe.csv  raw/
    <repo>/data/interim/    파싱 중간 산출물
    <repo>/data/agent.db    SQLite
    <repo>/data/bm25_index.pkl  BM25 인덱스 (11_build_index 산출 / search_chunks 로드)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / "data"
INTERIM = DATA / "interim"
DB_PATH = DATA / "agent.db"

# BM25 인덱스. `preprocessing/11_build_index.py` 가 만들고 `app/tools/search_chunks.py`
# 는 로드만 한다. **두 곳이 이름을 따로 들면 조용히 어긋난다** — 인덱스는 만들어졌는데
# 툴은 "인덱스가 없다"고 답하고, 그 응답은 0건과 달리 ok:false 라 질의가 통째로 죽는다.
# DB 와 같은 자리(data/)인 이유는 같다: 서버가 파이프라인으로 만드는 산출물이고
# 저장소에 올리지 않는다.
BM25_INDEX_PATH = DATA / "bm25_index.pkl"


def corpus_root() -> Path:
    """CORPUS_DIR > data/corpus > data/ 아래 manifest.jsonl 탐색."""
    env = os.environ.get("CORPUS_DIR")
    if env:
        p = Path(env).expanduser().resolve()
        if (p / "manifest.jsonl").is_file():
            return p
        raise SystemExit(f"CORPUS_DIR 에 manifest.jsonl 이 없습니다: {p}")

    std = DATA / "corpus"
    if (std / "manifest.jsonl").is_file():
        return std

    if DATA.is_dir():
        for m in sorted(DATA.rglob("manifest.jsonl")):
            print(f"[paths] 비표준 위치에서 코퍼스를 찾았습니다: {m.parent}", file=sys.stderr)
            print("[paths] data/corpus/ 로 옮기는 것을 권장합니다.", file=sys.stderr)
            return m.parent

    raise SystemExit(
        "코퍼스를 찾지 못했습니다.\n"
        f"  기대 위치: {std}\n"
        "  해결: python preprocessing/00_extract.py <배포zip> data/\n"
        "        또는 CORPUS_DIR 환경변수로 지정"
    )


def setup_stdout() -> None:
    """Windows 기본 콘솔(cp949)에서 인코딩 불가 문자로 print 가 죽는 것을 막는다."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
