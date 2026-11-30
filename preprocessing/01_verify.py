"""압축 해제된 코퍼스를 manifest / universe 와 조인해 검증한다.

00_extract.py 가 NFD -> NFC 정규화를 끝낸 다음 단계다. 여기서 하는 일은
"파일이 실제로 다 있는가"를 확인하는 것으로, 특히 리눅스에서 반드시 한 번
돌려야 한다. NFD 문제는 Windows/macOS 에서는 파일시스템이 차이를 흡수해
재현되지 않고 리눅스 서버에서만 검색 결과가 조용히 비기 때문이다.

조인이 깨지면 예외가 나지 않고 '결과 0건'이 나온다. 그래서 명시적으로 센다.

사용법:
    python preprocessing/01_verify.py data/
"""

from __future__ import annotations

import csv
import json
import sys
import unicodedata
from collections import Counter
from pathlib import Path


# Windows 기본 콘솔은 cp949 라서 인코딩 불가 문자가 있으면 print 가 예외로 죽는다.
# 검증 결과보다 출력 문제로 스크립트가 실패하는 쪽이 훨씬 나쁘다.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def find_corpus_root(start: Path) -> Path:
    """manifest.jsonl 이 있는 디렉터리를 찾는다.

    배포 zip 의 최상위가 `corpus/` 인 경우와 바로 `raw/` 인 경우를 모두 받는다.
    """
    if (start / "manifest.jsonl").is_file():
        return start
    for p in sorted(start.rglob("manifest.jsonl")):
        return p.parent
    raise SystemExit(f"manifest.jsonl 을 찾지 못했습니다: {start}")


def verify(root: Path) -> int:
    """실패 건수를 반환한다. 0이면 통과."""
    failures = 0
    print(f"corpus root: {root}\n")

    rows = [
        json.loads(line)
        for line in (root / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    print(f"manifest.jsonl: {len(rows)} rows")

    # 조인의 핵심. NFD 가 남아 있으면 여기서 대량으로 '없음'이 뜬다.
    missing = [r for r in rows if not (root / r["file_path"]).exists()]
    print(f"  file_path 존재하지 않음: {len(missing)}")
    if missing:
        failures += len(missing)
        for r in missing[:5]:
            print(f"    - {r['doc_id']}  {r['file_path']}")

    non_nfc = [r for r in rows if nfc(r["corp_name"]) != r["corp_name"]]
    print(f"  manifest corp_name 중 non-NFC: {len(non_nfc)}")

    groups = Counter(r["doc_group"] for r in rows)
    corrections = sum(1 for r in rows if r.get("is_correction"))
    print(f"  doc_group: {dict(groups)}")
    print(f"  정정공시(is_correction=true): {corrections} ({corrections / len(rows):.1%})")

    # periodic 만 2026-06 까지 간다 (2026년 1분기 보고서가 5월 접수).
    # 접수일로 일괄 필터링하면 이 78건이 통째로 날아간다.
    for group in sorted(groups):
        dates = [r["rcept_dt"] for r in rows if r["doc_group"] == group]
        print(f"    {group:<9} rcept_dt {min(dates)} ~ {max(dates)}")

    universe = root / "universe.csv"
    if universe.is_file():
        with universe.open(encoding="utf-8-sig", newline="") as fh:
            companies = list(csv.DictReader(fh))
        print(f"\nuniverse.csv: {len(companies)} companies")

        raw_dirs = {
            nfc(p.name)
            for group_dir in (root / "raw").iterdir()
            if group_dir.is_dir()
            for p in group_dir.iterdir()
            if p.is_dir()
        }
        unmatched = [c["corp_name"] for c in companies if c["corp_name"] not in raw_dirs]
        print(f"  raw/ 하위 폴더와 매칭 실패: {len(unmatched)}")
        if unmatched:
            failures += len(unmatched)
            print(f"    {unmatched[:10]}")
    else:
        print("\nuniverse.csv 없음 — 건너뜀")

    fs_non_nfc = [str(p) for p in (root / "raw").rglob("*") if nfc(p.name) != p.name]
    print(f"\n파일시스템에 남은 non-NFC 경로: {len(fs_non_nfc)}")
    if fs_non_nfc:
        failures += len(fs_non_nfc)
        for p in fs_non_nfc[:5]:
            print(f"    - {p}")

    return failures


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    failures = verify(find_corpus_root(Path(sys.argv[1])))
    print("\n" + ("검증 통과: 조인 실패 0건" if failures == 0 else f"검증 실패 {failures}건"))
    sys.exit(0 if failures == 0 else 1)
