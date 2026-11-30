"""코퍼스 경로를 한 곳에서 결정한다.

배포 zip 최상위가 `3.공시/corpus/` 라서 압축 해제 결과 경로가 사람마다 갈렸다.
스크립트마다 ROOT 를 하드코딩하면 그때마다 깨지므로 여기서만 정한다.

**확정 레이아웃**

    <repo>/data/corpus/
        manifest.jsonl
        universe.csv
        universe.xlsx
        raw/{periodic,major,exchange,holding}/...

`preprocessing/00_extract.py` 가 이 형태로 풀어준다.

우선순위:
  1. 환경변수 CORPUS_DIR
  2. <repo>/data/corpus
  3. <repo>/data/ 아래에서 manifest.jsonl 을 찾아 그 디렉터리 (구버전 레이아웃 구제)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INTERIM = REPO / "data" / "interim"


def corpus_root() -> Path:
    env = os.environ.get("CORPUS_DIR")
    if env:
        p = Path(env).expanduser().resolve()
        if (p / "manifest.jsonl").is_file():
            return p
        raise SystemExit(f"CORPUS_DIR 에 manifest.jsonl 이 없습니다: {p}")

    std = REPO / "data" / "corpus"
    if (std / "manifest.jsonl").is_file():
        return std

    data = REPO / "data"
    if data.is_dir():
        for m in sorted(data.rglob("manifest.jsonl")):
            print(f"[_paths] 비표준 위치에서 코퍼스를 찾았습니다: {m.parent}\n"
                  f"[_paths] data/corpus/ 로 옮기는 것을 권장합니다.", file=sys.stderr)
            return m.parent

    raise SystemExit(
        "코퍼스를 찾지 못했습니다.\n"
        f"  기대 위치: {std}\n"
        "  해결: python preprocessing/00_extract.py <배포zip> data/\n"
        "        또는 CORPUS_DIR 환경변수로 직접 지정"
    )


def setup_stdout() -> None:
    """Windows 기본 콘솔(cp949)에서 인코딩 불가 문자로 print 가 죽는 것을 막는다."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
