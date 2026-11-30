"""배포 zip을 NFC 파일명으로 압축 해제하고 경로 레이아웃을 표준화한다.

배포 원본 zip의 한글 경로는 NFD(자모 분리)로 저장돼 있다.
여기서 NFC로 통일해 두면 이후 모든 코드는 정규화 없이
NFC 리터럴과 manifest.jsonl의 file_path를 그대로 쓸 수 있다.

**확정 레이아웃** — zip 내부 구조가 무엇이든 아래 형태로 맞춘다.

    <dest>/corpus/
        manifest.jsonl
        universe.csv
        universe.xlsx
        raw/{periodic,major,exchange,holding}/...

배포된 `3.공시.zip`은 최상위가 `3.공시/corpus/` 라서 그냥 풀면 경로가
`data/3.공시/corpus/` 가 된다. 사람마다 zip이 다르면 경로가 갈리므로
공통 접두 디렉터리를 벗겨내고 항상 `<dest>/corpus/` 아래로 넣는다.
`analysis/_paths.py` 와 `preprocessing` 전체가 이 위치를 가정한다.

사용법:
    python preprocessing/00_extract.py <배포 zip 경로> <출력 디렉토리>
예:
    python preprocessing/00_extract.py 3.공시.zip data/
    # -> data/corpus/{manifest.jsonl, universe.csv, raw/...}
"""
import sys
import unicodedata
import zipfile
from pathlib import PurePosixPath
from pathlib import Path

MARKERS = ("manifest.jsonl", "universe.csv", "raw")


def _strip_prefix(names: list[str]) -> str:
    """zip 엔트리들이 공유하는 선행 디렉터리를 찾는다.

    `3.공시/corpus/raw/...` 처럼 감싸인 경우 `3.공시/corpus/` 를 돌려준다.
    manifest.jsonl 이 있는 디렉터리를 코퍼스 루트로 본다.
    """
    for n in names:
        p = PurePosixPath(n)
        if p.name == "manifest.jsonl":
            return str(p.parent) + "/" if str(p.parent) != "." else ""
    # manifest 가 없으면 raw/ 의 부모를 루트로 본다
    for n in names:
        parts = PurePosixPath(n).parts
        if "raw" in parts:
            i = parts.index("raw")
            return "/".join(parts[:i]) + "/" if i else ""
    return ""


def extract_nfc(zip_path: str | Path, dest: str | Path) -> int:
    """zip을 <dest>/corpus/ 아래로 풀면서 모든 엔트리명을 NFC로 정규화한다.

    추출한 파일 수를 반환한다.
    """
    dest = Path(dest)
    target = dest / "corpus"
    n_files = 0
    with zipfile.ZipFile(zip_path) as z:
        names = [unicodedata.normalize("NFC", n) for n in z.namelist()]
        prefix = _strip_prefix(names)
        if prefix:
            print(f"공통 접두 경로 제거: {prefix!r}")
        for info in z.infolist():
            name = unicodedata.normalize("NFC", info.filename)
            rel = name[len(prefix):] if prefix and name.startswith(prefix) else name
            if not rel or rel.endswith("/"):
                continue
            out = target / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, out.open("wb") as dst:
                dst.write(src.read())
            n_files += 1
    return n_files


def verify(dest: str | Path) -> None:
    """디스크에 NFD 이름이 남아있지 않은지, 표준 레이아웃이 맞는지 확인한다."""
    root = Path(dest) / "corpus"
    bad = []
    for p in root.rglob("*"):
        if unicodedata.normalize("NFC", p.name) != p.name:
            bad.append(p)
    if bad:
        raise RuntimeError(f"NFD 잔존 {len(bad)}건: {bad[:3]}")

    missing = [m for m in MARKERS if not (root / m).exists()]
    if missing:
        raise RuntimeError(f"{root} 에 {missing} 이(가) 없습니다. zip 구조를 확인해 주세요.")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    zip_path, dest = sys.argv[1], sys.argv[2]
    n = extract_nfc(zip_path, dest)
    verify(dest)
    print(f"완료: {n}개 파일 추출, NFD 잔존 0건 -> {Path(dest) / 'corpus'}")
