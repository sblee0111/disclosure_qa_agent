"""제출용 전처리 산출물을 묶고 무결성 값을 낸다.

**전처리 산출물은 제출 대상이다** (2026-08-11 주최 측 확인,
`docs/competition-brief.md:73`). 대용량은 클라우드 스토리지 링크로 대체할 수 있고,
`agent.db` 가 1GB 라 저장소에는 못 넣는다 — GitHub 은 파일 100MB 가 상한이다.

**이 스크립트가 하는 일은 셋뿐이다.**

    묶는다      interim/*.jsonl 을 tar.gz 하나로
    센다        각 산출물의 sha256 과 바이트 수
    적어준다    submission.md §4 에 그대로 붙일 표

**업로드는 하지 않는다.** 자격증명이 필요하고, 그건 사람이 콘솔에서 하는 일이다.
이 스크립트는 **올릴 것을 확정하고 받은 사람이 검증할 값을 만든다.**

## 무엇을 올리고 무엇을 빼는가

    agent.db                    올린다   정본. documents·events·corrections·chunks
    interim/periodic_toc.jsonl  올린다   정기공시 목차
    interim/holding·major·exchange.jsonl  올린다
    interim/company_alias.json  올린다

    interim/periodic_chunks.jsonl  **뺀다**  agent.db chunks 와 같은 내용이다.
        92,701행 · 필드 12개 · 표본 본문이 전부 일치하는 것을 확인했다(§4).
        둘 다 올리면 956MB 를 중복으로 올린다.
    embeddings.db                  **뺀다**  임베딩을 접었다(2026-08-25).
        디스크에 있는 8.9MB 는 400건 시험분이라 산출물이 아니다.

**총량이 한동안 1,475MB 로 적혀 있었는데 틀렸다.** 그 값에는 전량 임베딩을 했을
때의 `embeddings.db` 434MB 가 아직 들어 있었다. 임베딩을 접었으므로 빠진다.

    실측 (2026-08-25, 재업로드본. **서버 DB 기준**)
        원본     agent.db 1,011.2 + interim 30.3 = **1,041.5 MB**
        압축 후  agent.db.gz 208.7 + interim.tar.gz 1.2 = **209.9 MB**

    **여기는 합계고, 아래 build() 주석의 20.6% 는 `agent.db` 하나만의 비율이다.**
    분모가 달라서 두 값을 같은 것으로 읽으면 안 된다 — interim 은 30.3 -> 1.2MB
    로 4.0% 라, 합쳐서 세면 20.2% 다. 어느 쪽도 틀리지 않지만 같은 수가 아니다.

    1,010.9 로 적어둔 적이 있는데 그건 **로컬** DB 다. 제출본은 서버 것이라
    1,011.2 가 맞다.

## 쓰는 법

    python deploy/package_artifacts.py            묶고 표를 낸다
    python deploy/package_artifacts.py --verify   이미 만든 것의 sha256 만 다시 확인

**`agent.db` 는 서버에서 만든 것을 쓴다.** 제출한 코드로 재현된다는 것을 보이려면
그래야 하고, `#74`·`74b` 로 인덱스 형식이 바뀌었으므로 **`deploy.sh --db` 로 다시
만든 뒤의 DB** 가 정본이다.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import shutil
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = DATA / "submit"

# 올릴 것. `periodic_chunks.jsonl` 과 `embeddings.db` 는 위 docstring 의 이유로 뺀다.
INTERIM = ["periodic_toc.jsonl", "holding.jsonl", "major.jsonl",
           "exchange.jsonl", "company_alias.json"]
EXCLUDED = {"periodic_chunks.jsonl": "agent.db chunks 와 같은 내용 (§4 실측)",
            "embeddings.db": "임베딩을 접었다 (2026-08-25)"}


def sha256(path: Path, chunk: int = 1 << 20) -> str:
    """1MB 씩 읽는다. **통째로 읽으면 1GB 파일에서 메모리가 튄다.**"""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def _mb(n: int) -> float:
    return n / 1e6


def build() -> list[tuple[str, int, str]]:
    """`(이름, 바이트, sha256)` 목록. `interim` 은 tar.gz 하나로 묶는다."""
    missing = [n for n in INTERIM if not (DATA / "interim" / n).is_file()]
    if not (DATA / "agent.db").is_file():
        missing.append("agent.db")
    if missing:
        raise SystemExit(
            "산출물이 없다: " + ", ".join(missing) +
            "\n  preprocessing/ 파이프라인을 먼저 돌린다 (README '전처리' 절)")

    OUT.mkdir(parents=True, exist_ok=True)
    tgz = OUT / "interim.tar.gz"
    dbgz = OUT / "agent.db.gz"

    # **결정적으로 묶는다.** mtime 과 소유자가 들어가면 같은 입력에서도 sha256 이
    # 달라져, 받은 사람이 대조할 때 "다른 파일" 로 보인다.
    with tarfile.open(tgz, "w:gz") as tar:
        for name in INTERIM:
            src = DATA / "interim" / name
            info = tar.gettarinfo(str(src), arcname=f"interim/{name}")
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            with src.open("rb") as f:
                tar.addfile(info, f)

    # **`agent.db` 도 압축한다.** SQLite 는 잘 줄어든다 — 실측 **20.6%** 라
    # 1,011.2MB 가 208.7MB 가 된다. **이 비율은 `agent.db` 하나짜리다** —
    # 합계는 docstring 을 본다. 올리는 시간과 받는 사람의 시간이 같이 준다.
    #
    # **서버에서 받아온 것이 이미 있으면 그것을 쓴다.** 제출본은 서버가 만든
    # DB 여야 한다 — 우리 설계가 "제출한 코드로 재현됨을 증명" 으로 잡았고,
    # 실제로 두 DB 는 다르다(실측: 크기도 sha256 도). **비결정성 때문이 아니라
    # 로컬본이 08-15 산이라 그 뒤 파이프라인 변경(#74·74b·#79)이 안 들어 있어서다.**
    # #79 이후로는 같은 코드·같은 기계에서 바이트가 같다 — 3회 재빌드로 확인했다.
    if dbgz.is_file():
        print(f"  agent.db.gz 가 이미 있다 — 다시 만들지 않는다 "
              f"({_mb(dbgz.stat().st_size):,.1f} MB)")
    else:
        with (DATA / "agent.db").open("rb") as src, gzip.open(dbgz, "wb", 6) as dst:
            shutil.copyfileobj(src, dst, 1 << 20)

    rows = []
    for q in (dbgz, tgz):
        rows.append((q.name, q.stat().st_size, sha256(q)))
    return rows


def report(rows: list[tuple[str, int, str]]) -> None:
    total = sum(n for _, n, _ in rows)
    print(f"\n올릴 것 — 합계 **{_mb(total):,.1f} MB**\n")
    print("| 파일 | 크기 | sha256 | 링크 |")
    print("| --- | --- | --- | --- |")
    for name, n, h in rows:
        print(f"| `{name}` | {_mb(n):,.1f} MB | `{h}` | *(업로드 후 기입)* |")
    print("\n받는 쪽에서 푸는 법")
    print("  gzip -d agent.db.gz          # -> agent.db")
    print("  tar xzf interim.tar.gz       # -> interim/*.jsonl")
    print("\n뺀 것")
    for name, why in EXCLUDED.items():
        print(f"  {name:<26} {why}")
    print(f"\n산출물은 {OUT} 에 있다.")
    print("NCP Object Storage 에 올리고 위 표를 docs/submission.md §4 에 붙인다.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true",
                    help="묶지 않고 이미 만든 것의 sha256 만 다시 낸다")
    args = ap.parse_args()

    if args.verify:
        rows = [(q.name, q.stat().st_size, sha256(q))
                for q in (OUT / "agent.db.gz", OUT / "interim.tar.gz") if q.is_file()]
        if not rows:
            raise SystemExit(f"{OUT} 에 묶은 것이 없다. --verify 없이 먼저 돌린다")
    else:
        rows = build()
    report(rows)


if __name__ == "__main__":
    main()
