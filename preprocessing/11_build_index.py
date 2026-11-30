"""BM25 인덱스를 만든다. `app/tools/search_chunks.py` 가 **로드만** 하는 산출물이다.

    python preprocessing/11_build_index.py            # data/bm25_index.pkl 생성
    python preprocessing/11_build_index.py --verify   # 만들지 않고 기존 산출물만 검사

`05` 뒤 · `06` 앞이다. `chunks` 를 읽고 `documents` 는 안 본다 — `06` 이 `is_latest`
를 고쳐도 인덱스가 무효화되지 않는다.

**기동마다 빌드하면 안 된다.** 재부팅 자동 기동 요건과 충돌한다(외삽 110초). 그래서
전처리 산출물로 만들어 두고 서버는 pickle 을 로드만 한다 (설계 §4).

토크나이저는 **공백 분리**다. Kiwi 를 실측 비교해 접었다 — 자기검색 MRR 0.953 ->
0.824, 최악 순위 7 -> 230 (설계 §4). 토큰화 전에 표 문법을 벗기고, 나눈 뒤 낱말
앞뒤의 마크다운 기호를 깎는다(`MD_STRIP`). 파이프·구분행·강조 마커는 검색 신호가
아니면서 어휘와 메모리를 키운다. **`chunks.text` 는 안 바꾼다.**

**이 DB 를 절대 쓰지 않는다.** `mode=ro` 로만 연다.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import pickle
import re
import sqlite3
import sys
import time
from pathlib import Path

from rank_bm25 import BM25Okapi

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.paths import BM25_INDEX_PATH, DB_PATH, setup_stdout  # noqa: E402

setup_stdout()

# 인덱스 대상 하한 (설계 §4). 100자 미만 13,900개(15.0%)는 목차 부스러기·표 조각이라
# 검색 결과로 나가도 쓸모가 없다. **저장은 05 가 한다** — 여기서만 뺀다.
MIN_CHARS = 100

# 설계 §4 의 실측 기준선. 어긋나면 코퍼스가 달라진 것이라 **주의만 찍고 죽지는 않는다** —
# 코퍼스 교체는 정당한 변경이고, 여기서 FAIL 을 내면 배포 파이프라인이 멈춘다.
BASELINE_DOCS = 78_801

# pickle 안 구조가 바뀌면 올린다. `search_chunks` 가 이 값을 본다.
# **토큰화 규칙이 바뀔 때도 올린다** — 구조가 같아도 어휘가 달라지면 옛 인덱스를 새
# 질의 규칙으로 읽게 되고, 그것은 적중률만 떨어뜨리며 조용히 돈다.
INDEX_VERSION = 2

# 토큰화 규칙 이름. pickle 에 같이 담아 `search_chunks` 가 대조한다. `version` 만으로는
# 규칙 교체를 못 가른다 — 구조를 안 바꾸고 토크나이저만 바꾼 인덱스가 통과해 버린다.
# 이름은 h03 실험의 안 이름을 그대로 쓴다 (`analysis/h03_tokenizer_probe.py`).
TOKENIZER = "Ap"

# 마크다운 표 문법. **셀 내용은 남기고 구분자만 지운다** (analysis/d05 와 같은 원리.
# 일회성 분석 스크립트를 import 하지 않으려고 여기 복사했다).
_TABLE_SEP = re.compile(r"^\s*\|[\s\-:|]*\|\s*$", re.M)     # 구분행 |---|---|
_PIPES = re.compile(r"[ \t]*\|[ \t]*")

# 낱말 앞뒤에서 깎을 마크다운 기호. **앞뒤만 깎고 안쪽은 안 건드린다.**
# h03 전수 실측(`data/interim/h03_tokenizer.json`)으로 기호마다 갈랐다 —
#   `*`  2,786,728  볼드 92.4%. 안쪽 211,254 는 주석 `(*)`·`(*11,13)`  -> 앞뒤만
#   `#`     35,294  `##` 헤딩 94.7%. 나머지는 `MAB#1` 호수             -> 앞뒤만
#   `>`     25,597  인용 9,542 + `보수현황>` 꺾쇠 닫힘                 -> 앞뒤만
#   `` ` ``  1,043  코드 마커                                          -> 앞뒤만
#   `~`    202,155  ★취소선이 아니라 범위 표기★ `2~4년`(안쪽 57.3%)   -> 안 깎는다
#   `_`     29,622  ★이탤릭이 아니라 식별자★ `지급보증_1`(안쪽 98.4%) -> 안 깎는다
# 일괄 제거였으면 `2~4년` 이 `24년`, `50~100%` 가 `50100%` 가 된다 — **없던 숫자를
# 만든다.** 질의 쪽은 `app/tools/search_chunks.py` 가 같은 규칙을 복제한다. 이 파일은
# 숫자로 시작하는 모듈명이라 import 이 안 돼서 상수가 두 곳에 있다 — 한쪽만 고치면
# 어휘가 어긋나므로 `TOKENIZER` 대조가 그 사고를 잡는다.
MD_STRIP = "*#>`"


def strip_table_syntax(text: str) -> str:
    """표 문법을 뺀다. 청크 정체성은 안 바꾼다 — 이 결과는 토큰화 입력으로만 쓴다."""
    return _PIPES.sub(" ", _TABLE_SEP.sub("", text))


def tokenize(text: str) -> list[str]:
    """**공백 분리.** 소문자화도 구두점 제거도 하지 않는다 (설계 §4 합의 그대로).

    공시 코퍼스는 '출재보험계약' 같은 긴 복합어가 문서 지문 역할을 해서, 형태소로
    흩뜨리면 상투 문구와의 변별력을 잃는다. 조사가 붙은 표기(`신재생에너지의`)가
    별개 토큰이 되는 것은 이 선택이 아는 채로 받아들인 한계다.

    낱말 앞뒤의 마크다운 기호는 깎고 빈 토큰은 버린다 (`MD_STRIP`). 강조가 붙은
    `충당부채**` 와 `충당부채` 가 같은 토큰이어야 한다 — 조사 결합과 달리 이쪽은
    받아들인 한계가 아니라 **문서 서식이 새어 든 것**이다.
    """
    return [s for s in (w.strip(MD_STRIP) for w in strip_table_syntax(text).split()) if s]


def connect_ro(path: Path) -> sqlite3.Connection:
    """**읽기 전용.** 이 스크립트는 DB 를 바꾸지 않는다."""
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def chunks_sha256(con: sqlite3.Connection) -> str:
    """`chunk_id+text` sha256. **계산식을 코드로 못 박는다.**

    PR #27 이 `6b98d640…` 을 문서에만 적고 계산식을 안 남겨서, 다른 기기에서 전량
    재실행한 뒤 대조가 **불가능했다**. 정렬·구분자 조합 24종이 전부 다른 값을 냈고
    "청킹이 달라졌는가" 를 판정할 방법이 없었다. 그 일이 다시 없게 여기에 둔다.

        ORDER BY chunk_id 로 **전체** 청크(n_chars 하한 없이)를 훑으며
        각 행의 chunk_id 와 text 를 UTF-8 로 이어 붙여 sha256 에 흘린다

    같은 코퍼스·같은 05 코드면 재실행해도 같은 값이 나온다.
    """
    h = hashlib.sha256()
    for chunk_id, text in con.execute("SELECT chunk_id, text FROM chunks ORDER BY chunk_id"):
        h.update(chunk_id.encode("utf-8"))
        h.update((text or "").encode("utf-8"))
    return h.hexdigest()


def rss_bytes() -> int | None:
    """상주 메모리. **psutil 을 안 쓴다** — 배포는 리눅스, 개발은 윈도우라 둘 다 stdlib 로."""
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    try:
        import ctypes
        from ctypes import wintypes

        class _PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

        # **restype 를 안 정하면 조용히 틀린다.** ctypes 기본이 32비트 int 라
        # 유사 핸들 -1 이 0x00000000FFFFFFFF 로 넘어가고, 호출은 0 을 돌려주는데
        # GetLastError 도 0 이다. 실패가 "측정 불가" 로만 보인다.
        cur = ctypes.windll.kernel32.GetCurrentProcess
        cur.restype = wintypes.HANDLE
        gpmi = ctypes.windll.psapi.GetProcessMemoryInfo
        gpmi.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
        m = _PMC()
        m.cb = ctypes.sizeof(_PMC)
        if gpmi(cur(), ctypes.byref(m), m.cb):
            return int(m.WorkingSetSize)
    except Exception:
        pass
    return None


def _mb(n: int | None) -> str:
    return "측정 불가" if n is None else f"{n / 1024 / 1024:,.0f}MB"


def build(con: sqlite3.Connection) -> tuple[BM25Okapi, list[str], dict]:
    """토큰화하며 그대로 BM25 에 흘린다.

    **토큰 리스트를 다 모아 두지 않는다.** `BM25Okapi._initialize` 가 코퍼스를 한 번만
    순회하므로 제너레이터로 넘길 수 있고, 그러면 78,801개 토큰 리스트가 동시에 살아
    있는 구간이 없어진다. 남는 것은 `doc_freqs` 뿐이다.
    """
    chunk_ids: list[str] = []
    st = {"tokens": 0, "empty": 0, "chars": 0}

    def corpus():
        for chunk_id, text in con.execute(
                "SELECT chunk_id, text FROM chunks WHERE n_chars >= ? ORDER BY chunk_id",
                (MIN_CHARS,)):
            toks = tokenize(text or "")
            chunk_ids.append(chunk_id)
            st["tokens"] += len(toks)
            st["chars"] += len(text or "")
            if not toks:
                st["empty"] += 1
            if len(chunk_ids) % 20_000 == 0:
                print(f"  ... {len(chunk_ids):,}개 토큰화", flush=True)
            yield toks

    bm25 = BM25Okapi(corpus())
    return bm25, chunk_ids, st


def run(con: sqlite3.Connection, sha: str, out: Path) -> int:
    total = con.execute("SELECT count(*) FROM chunks").fetchone()[0]
    target = con.execute("SELECT count(*) FROM chunks WHERE n_chars >= ?", (MIN_CHARS,)).fetchone()[0]
    print(f"chunks {total:,}건 / 인덱스 대상 {target:,}건  (n_chars >= {MIN_CHARS})")
    if not target:
        # **05 보다 먼저 돌면 여기다.** 막지 않으면 BM25Okapi 가 `num_doc/corpus_size`
        # 에서 ZeroDivisionError 로 죽는데, deploy.sh 는 파이프 끝이 tail 이라
        # 종료 코드를 못 보고 FAIL 문자열만 본다. 그래서 사유를 FAIL 로 찍는다.
        print("  FAIL 인덱스 대상이 0건이다. 05_parse_periodic.py 를 먼저 돌려야 한다.")
        return 1
    if target != BASELINE_DOCS:
        print(f"  주의: 설계 §4 기준선 {BASELINE_DOCS:,} 과 다르다. 코퍼스가 바뀌었는가?")

    t0 = time.time()
    bm25, chunk_ids, st = build(con)
    build_s = time.time() - t0
    rss_build = rss_bytes()

    payload = {
        "version": INDEX_VERSION,
        "tokenizer": TOKENIZER,
        "min_chars": MIN_CHARS,
        "chunk_ids": chunk_ids,
        "bm25": bm25,
        "chunks_sha256": sha,
        "n_chunks_total": total,
    }
    t1 = time.time()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("wb") as f:
        pickle.dump(payload, f, protocol=pickle.HIGHEST_PROTOCOL)
    save_s = time.time() - t1

    print(f"\nBM25 인덱스 {bm25.corpus_size:,}문서  -> {out}")
    print(f"  토큰 {st['tokens']:,}개 / 어휘 {len(bm25.idf):,}종 / 평균 문서길이 {bm25.avgdl:,.1f}토큰")
    print(f"  원문 {st['chars']:,}자 (표 문법 제거 전)")
    print(f"  빌드 {build_s:,.1f}초 / 저장 {save_s:,.1f}초 / pickle {out.stat().st_size / 1024 / 1024:,.0f}MB")
    print(f"  빌드 직후 상주 {_mb(rss_build)}")
    print(f"  빈 토큰 청크 {st['empty']:,}개")

    # **로드 검사 전에 놓는다.** 안 놓으면 빌드본과 로드본이 동시에 살아 상주 실측이
    # 두 배로 보인다. 서버는 로드만 하므로 그쪽이 실제 값이다.
    del bm25, payload
    gc.collect()
    return 0


def probe_tokens(text: str, idf: dict[str, float]) -> list[str]:
    """⑥ 자기검색 탐침. **2차 키가 없으면 실행마다 다른 질의가 된다.**

    `rank_bm25.BM25Okapi._calc_idf` 는 `idf = log(N - freq + 0.5) - log(freq + 0.5)`
    다(`N` = `bm25.corpus_size`). **freq 가 같으면 idf 가 정확히 같은 float** 이고,
    hapax(freq=1)는 `log(N - 0.5) - log(1.5)` 로 전부 한 덩어리다 — `log(N - 1.5)`
    가 아니다, 그건 freq=2 의 앞항이다. `sorted` 는 안정 정렬이라 동률의 상대 순서가
    `set` 순회 순서를 그대로 따르고, 문자열 해시는 `PYTHONHASHSEED` 로 실행마다
    바뀐다 — 이 저장소 어디에도 고정돼 있지 않다(`grep` 전수, 2026-08-26).
    그러면 ⑥ 이 매번 다른 질의로 통과하고 **무엇이 통과했는지 모른다.**

    실측 (2026-08-26, `data/bm25_index.pkl` 552,231,406B):
        corpus_size 78,801문서 · 어휘 2,189,703종
        탐침 청크 `periodic_20241114002657#D-0-3-4-0#0` (`chunk_ids[39,400]`)
        유니크 토큰 402종 / idf 값 179종 / 무리 크기 최소 1 · 중앙 1 · 최대 114
        **hapax 무리가 33종이라 순위 1~33 을 통째로 차지한다** — 순위 5 경계를
        가로지르므로 도달 가능한 탐침이 C(33,5) = 237,336종이다
        idf 10.869209512895342 (hapax) · 10.35837119877402 (freq=2)
        `PYTHONHASHSEED` 1~7 로 재현하니 **7종이 전부 달랐고**, 진짜
        `--verify` 를 시드 1·2 로 돌린 출력도 서로 달랐다

    **⑥ 의 판정 자체는 조합과 무관하다** — 5개가 전부 freq=1 이면 그 낱말을 가진
    문서가 하나뿐이라 다른 문서 점수가 0 이고, `argmax` 는 어느 5개를 골라도 같은
    문서를 가리킨다(표본 20종 실측 20/20 통과). 그러니 지금 갈리는 것은 판정이
    아니라 **"무엇을 확인했는가" 다.** 코퍼스가 바뀌어 hapax 가 5종 미만이 되면
    경계를 가로지르는 무리가 freq>=2 가 되고, 그때는 판정도 갈릴 수 있다.

    토큰 자체를 2차 키로 넣어 전순서를 만든다. **뽑는 규칙은 그대로다** — 여전히
    idf 상위 5개이고, 동률일 때 누가 이기는지만 해시 순서에서 코드포인트 순서로
    옮긴다. `set` 순회 순서에도 정렬 안정성에도 기대지 않는다.
    """
    return sorted(set(tokenize(text)), key=lambda w: (-idf.get(w, 0.0), w))[:5]


def verify(con: sqlite3.Connection, sha: str, out: Path) -> int:
    fail = 0
    print("\n=== 검산 ===")
    if not out.is_file():
        print(f"  FAIL 인덱스가 없다: {out}")
        return 1

    t0 = time.time()
    with out.open("rb") as f:
        idx = pickle.load(f)
    load_s = time.time() - t0
    rss = rss_bytes()
    bm25, chunk_ids = idx["bm25"], idx["chunk_ids"]
    print(f"  로드 {load_s:,.1f}초 / 로드 후 상주 {_mb(rss)} / "
          f"pickle {out.stat().st_size / 1024 / 1024:,.0f}MB / version {idx['version']}")

    # ① 매핑 길이. **BM25Okapi 는 chunk_id 를 안 갖고 있다.** 위치로만 대응하므로
    #    길이가 어긋나면 검색 결과가 통째로 엉뚱한 청크를 가리킨다.
    ok = len(chunk_ids) == bm25.corpus_size
    fail += not ok
    print(f"  {'OK  ' if ok else 'FAIL'} chunk_id 매핑 {len(chunk_ids):,} == BM25 문서 {bm25.corpus_size:,}")

    # ② 대상 누락. DB 의 조건과 인덱스가 같은 모집단인가.
    target = con.execute("SELECT count(*) FROM chunks WHERE n_chars >= ?",
                         (idx["min_chars"],)).fetchone()[0]
    ok = len(chunk_ids) == target
    fail += not ok
    print(f"  {'OK  ' if ok else 'FAIL'} 대상 {len(chunk_ids):,} == chunks(n_chars>={idx['min_chars']}) {target:,}")

    # ③ 정렬·중복. ORDER BY chunk_id 산물이라 오름차순이고 중복이 없어야 한다.
    ok = len(set(chunk_ids)) == len(chunk_ids) and all(
        chunk_ids[i] < chunk_ids[i + 1] for i in range(len(chunk_ids) - 1))
    fail += not ok
    print(f"  {'OK  ' if ok else 'FAIL'} chunk_id 오름차순·중복 없음")

    # ④ 빈 토큰 문서. 토큰이 0개면 그 청크는 무슨 질의로도 안 잡히고 avgdl 만 흔든다.
    empty = sum(1 for n in bm25.doc_len if n == 0)
    ok = empty == 0
    fail += not ok
    print(f"  {'OK  ' if ok else 'FAIL'} 빈 토큰 청크 {empty:,}개")

    # ⑤ 코퍼스 동일성. 인덱스를 만든 뒤 05 를 다시 돌렸으면 여기서 잡힌다.
    ok = idx.get("chunks_sha256") == sha
    fail += not ok
    print(f"  {'OK  ' if ok else 'FAIL'} chunks sha256 대조")
    print(f"       인덱스 {idx.get('chunks_sha256')}")
    print(f"       현재   {sha}")

    # ⑥ **실제 검색이 제 청크를 가리키는가.** ①~③ 은 길이·정렬만 본다. 위치가 한 칸
    #    밀려도 전부 통과한다. 가운데 청크에서 희귀 토큰을 뽑아 되찾아 본다.
    probe_id = chunk_ids[len(chunk_ids) // 2]
    text = con.execute("SELECT text FROM chunks WHERE chunk_id = ?", (probe_id,)).fetchone()[0]
    toks = probe_tokens(text, bm25.idf)
    t0 = time.time()
    scores = bm25.get_scores(toks)
    top = int(scores.argmax())
    search_s = time.time() - t0
    got = chunk_ids[top]
    hit_text = con.execute("SELECT text FROM chunks WHERE chunk_id = ?", (got,)).fetchone()[0]
    ok = got == probe_id and all(w in set(tokenize(hit_text)) for w in toks)
    fail += not ok
    # **5개를 다 찍는다.** `toks[:3]` 이면 배포 로그로 "같은 탐침이 나왔다" 를 대조할
    # 수 없다 — 결정성을 고쳐 놓고 확인할 수 있는 것이 3/5 면 반쪽이다. 이 줄이 실측
    # (2026-08-26) 123자·143바이트 -> **164자·184바이트**로 늘지만, `deploy.sh` 는
    # `tail -3` 으로 줄 수만 자르므로(229줄) 폭은 상관없다.
    print(f"  {'OK  ' if ok else 'FAIL'} 자기검색 — 희귀토큰 {toks} -> 1위 {got}")
    if not ok:
        print(f"       기대 {probe_id} (매핑이 밀렸다면 여기가 어긋난다)")
    print(f"       {len(toks)}토큰 질의 {search_s * 1000:,.1f}ms")

    # ⑦ **이 인덱스가 지금 소스의 규칙으로 만들어졌나.** ①~⑥ 은 낡은 인덱스에도 전부
    #    통과할 수 있다 — 코퍼스가 그대로면 ⑤ sha 가 맞고, 희귀 토큰은 대개 마크다운
    #    테두리가 없어 ⑥ 도 지나간다. 그러면 `--verify` 는 침묵하고 서비스만 런타임에
    #    거부한다. 교체·되돌림의 판정 도구가 이 검사다.
    ok = idx.get("version") == INDEX_VERSION and idx.get("tokenizer") == TOKENIZER
    fail += not ok
    print(f"  {'OK  ' if ok else 'FAIL'} version {idx.get('version')} == {INDEX_VERSION} · "
          f"tokenizer {idx.get('tokenizer')!r} == {TOKENIZER!r}")
    return fail


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true", help="만들지 않고 기존 산출물만 검사")
    ap.add_argument("--db", type=Path, default=DB_PATH)
    ap.add_argument("--out", type=Path, default=BM25_INDEX_PATH)
    a = ap.parse_args()

    if not a.db.is_file():
        # `mode=ro` 는 없는 파일을 만들지 않고 예외로 죽는다. 트레이스백은
        # deploy.sh 로그에서 원인이 안 보이므로 FAIL 한 줄로 바꾼다.
        print(f"  FAIL DB 가 없다: {a.db}  (preprocessing/10_build_db.py 를 먼저 돌린다)")
        return 1
    con = connect_ro(a.db)
    try:
        t0 = time.time()
        sha = chunks_sha256(con)
        print(f"chunks sha256  {sha}  ({time.time() - t0:,.1f}초)")
        fail = run(con, sha, a.out) if not a.verify else 0
        fail += verify(con, sha, a.out)
    finally:
        con.close()
    print("\n" + ("검증 통과 — 실패 0건" if fail == 0 else f"검증 실패 {fail}건"))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
