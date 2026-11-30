"""토크나이저 안을 바꿔 **상위 5 적중이 어떻게 이동하는지** 잰다 (#33 #1 관문).

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다


    python analysis/h03_tokenizer_probe.py --scheme A            # 기존 인덱스로 h02 대조
    python analysis/h03_tokenizer_probe.py --scheme Ap --build   # 빌드 후 판정
    python analysis/h03_tokenizer_probe.py --scheme D  --build

**★기존 `data/bm25_index.pkl` 을 절대 안 덮는다.★** 실험본은 `data/interim/idx_*.pkl`
로 만든다. `A` 안만 기존 인덱스를 **읽는다**.

**★판정은 적중률 하나가 아니라 2×2 이동표다.★** 같은 케이스가 적중→실패로 뒤집히는
것(퇴행 R)을 놓치면 안 된다. 검정은 **McNemar 정확검정**이다 — 짝지은 40건이라
독립 두 비율의 Wilson 구간 비교가 아니다.

**채택 문턱은 결과를 보기 전에 박았다** (설계 v2):

    McNemar 양측 p < 0.10 · 퇴행 R <= 2 · 상주 <= 6GB · pickle <= 1.5GB

**정정 (2026-08-23) — "빌드 <= 300초" 를 뺐다.** 그 값에 근거가 없었다(상수 자리 주석
참조). 이 문턱 하나로 Kiwi 를 재보지도 않고 접었던 2026-08-21 판정은 무효다.

`p<0.10` 은 비용 비대칭을 반영해 관례 0.05 를 완화한 값이다 — 거짓 음성은 임베딩
62,000원 + 배치 7.5시간이고 거짓 양성은 PR 하나 + 재빌드다. 이 문턱은 R 에 따라
교환비를 자동으로 조인다: R=0→G>=5, R=1→G>=7, R=2→G>=9.

**★`search_chunks` 의 상위 5 결정 경로를 복제한다.★** `BM25_INDEX_PATH` 가 환경변수를
안 보고 질의 토큰화가 함수가 아니라 인라인이라 몽키패치가 안 된다. 복제가 맞다는 것은
**`--scheme A` 로 h02 와 케이스 단위 전수 대조**해 증명한다 — 어긋나면 거기서 멈춘다.
`_allowed_docs` 는 복제하지 않고 **import 해서 쓴다**.

**DB 는 `mode=ro`.** CLOVA 를 안 탄다(리랭커 없음 = BM25 상위 5가 최종).

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import pickle
import re
import sys
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

import yaml
from rank_bm25 import BM25Okapi

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(Path(__file__).resolve().parent), str(ROOT), str(ROOT / "preprocessing")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import importlib.util  # noqa: E402

from _paths import INTERIM, setup_stdout  # noqa: E402
from lib.paths import BM25_INDEX_PATH, DB_PATH  # noqa: E402

# **h02 를 import 해 판정 기준을 공유한다.** `wilson`·`branch_of`·`BRANCHES` 를 다시
# 쓰면 갈래 경계가 두 곳으로 갈린다. h02 는 최상위에서 pickle 을 안 연다.
import h02_retrieval_probe as h02  # noqa: E402

from app.tools.search_chunks import _allowed_docs  # noqa: E402

setup_stdout()


def _load_builder():
    """`11_build_index` 는 숫자로 시작해 평범한 import 가 안 된다."""
    spec = importlib.util.spec_from_file_location(
        "_bi", ROOT / "preprocessing" / "11_build_index.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


BI = _load_builder()
PROBES = ROOT / "tests" / "retrieval_probes.yaml"
OUT_JSON = INTERIM / "h03_tokenizer.json"
TOP_K = 5

# 채택 문턱 (설계 v2. **결과를 보기 전에 박았다**)
P_MAX = 0.10
R_MAX = 2
RSS_MAX_GB = 6.0
PICKLE_MAX_GB = 1.5

# ★빌드 시간 문턱은 판정에서 뺐다 (2026-08-23).★ 300초는 근거 없이 박은 값이다 —
# 팀원 B 가 회신으로 지적했고 저장소에서 재확인했다:
#
#   deploy/deploy.sh:81       urlopen(timeout=280)   --check 의 HTTP 호출. 빌드와 무관
#   deploy/agent.service:30   TimeoutStopSec=310     systemd 정지 대기. 빌드와 무관
#   deploy/deploy.sh:173      파이프라인이 11_build_index 를 ssh 로 부른다 — timeout 래퍼가 없다
#   deploy/deploy.sh:254      systemctl restart 는 파이프라인 뒤다 — 빌드 중에는 옛 코드가 서비스한다
#
# 빌드 시간에 걸린 상한이 저장소 어디에도 없다(`grep -rn timeout deploy/` 전수).
# **값은 계속 재서 meta 에 남긴다** — 배포가 얼마나 길어지는지는 B 가 알아야 한다.
# 판정에서만 뺀다. 이 문턱으로 Kiwi 를 사전 탈락시킨 2026-08-21 판정은 무효다.
BUILD_MAX_S = None

# ── 마크다운 기호. **앞뒤만 깎고 `~`·`_` 는 뺀다.** 전수 실측 결과 —
#   `~` 는 취소선이 아니라 범위 표기(`2~4년`·`(AAA~D)`), 안쪽이 57.3%
#   `_` 는 이탤릭이 아니라 식별자(`지급보증_1`), 안쪽이 98.4%
# 앞뒤만 깎으면 주석 표기 `(*)`·`(*11,13)` 도 보존된다(안쪽 211,254).
MD_STRIP = "*#>`"

# D 안 — 괄호·구두점 분리와 조사 제거
_PUNCT = re.compile(r"[()\[\]{}【】<>,;:'\"/]+")
_JOSA = ("으로써", "으로서", "에서의", "에게서", "이라는", "에서는", "으로", "에서", "에게",
         "까지", "부터", "라는", "이란", "와의", "과의", "에는", "에의", "만이",
         "은", "는", "이", "가", "을", "를", "의", "에", "와", "과", "로", "도", "만", "나")


def _strip_md(words):
    return [s for s in (w.strip(MD_STRIP) for w in words) if s]


def _strip_josa(w: str) -> str:
    for j in _JOSA:
        if len(w) > len(j) + 1 and w.endswith(j):
            return w[:-len(j)]
    return w


def _bigrams(s: str) -> list[str]:
    """음절 bigram. 공백을 사이에 낀 조합은 안 만든다 — 낱말 경계를 넘으면
    원문에 없는 낱말이 매치된다."""
    return [s[i:i + 2] for i in range(len(s) - 1)
            if not s[i].isspace() and not s[i + 1].isspace()]


# ── Kiwi 안 (재판정 2026-08-23). **h03 에 원래 없었다** — "빌드 상한 300초로 탈락"
#   이라는 기록이 코드에도 결과 JSON 에도 없어서 여기서 처음 만든다.
#
#   Kiwi 는 복합명사를 **최대로 쪼갠다**. `split_complex` 를 켜도 꺼도 같다 (2026-08-23 실측):
#       타법인출자   -> 타(MM)/법인/출자          비유동충당부채 -> 비(XPN)/유동/충당/부채
#       출재보험계약 -> 출재/보험/계약            LG에너지솔루션과 -> LG(SL)/에너지/솔루션/과(JC)
#   설계 §4 가 Kiwi 를 접은 근거가 바로 이 기전이라("긴 복합어가 문서 지문인데 흩뜨리면
#   상투 문구와의 변별력을 잃는다") 안을 셋으로 가른다.
#
#     Km  형태소 전부 — 구두점 태그만 뺀다. SL·SH·SN(외국어·한자·숫자)은 검색 신호라 남긴다
#     Kc  명사류만    — NN*·NR·SL·SH·SN
#     Kj  명사류를 **원문에서 붙어 있던 대로 다시 잇는다** — 조사만 떨어지고
#         '출재보험계약' 은 한 토큰으로 남는다. 위 근거를 정면으로 겨눈 안이다
_KIWI = None


def _kiwi():
    """**한 번만 만든다.** 안마다 만들면 엔진만으로 1GB 다.

    엔진 상주 **483~495MB** (kiwipiepy 0.23.2 · 유휴 상태 실측 2026-08-23 ·
    `num_workers` 0/1/2/4 전부 이 범위. 워커 수로 안 갈린다).
    **정정 (2026-08-23)** — 2026-08-21 기록 295MB · 설계 문서 주장 308MB 와 어긋난다.
    재보면 이 값이다. 채택하면 서버가 이만큼을 더 상주로 지고, 엔진은 pickle 이
    안 돼(TypeError) 기동마다 0.81초를 들여 다시 든다."""
    global _KIWI
    if _KIWI is None:
        from kiwipiepy import Kiwi
        _KIWI = Kiwi()          # num_workers 기본 = 코어 수
    return _KIWI


_NOUNY = ("NR", "SL", "SH", "SN")


def _is_noun(t) -> bool:
    return t.tag.startswith("NN") or t.tag in _NOUNY


def _km(toks) -> list[str]:
    return [t.form for t in toks if not (t.tag[0] == "S" and t.tag not in _NOUNY)]


def _kc(toks) -> list[str]:
    return [t.form for t in toks if _is_noun(t)]


def _kj(toks) -> list[str]:
    """명사류가 원문에서 공백 없이 이어졌으면 다시 붙인다. 조사·어미가 끼면 끊는다."""
    out: list[str] = []
    buf: list[str] = []
    end = -1
    for t in toks:
        if _is_noun(t) and (not buf or t.start == end):
            buf.append(t.form)
            end = t.end
            continue
        if buf:
            out.append("".join(buf))
            buf, end = [], -1
        if _is_noun(t):
            buf, end = [t.form], t.end
    if buf:
        out.append("".join(buf))
    return out


KIWI_POST = {"Km": _km, "Kc": _kc, "Kj": _kj}


def _kiwi_one(post, text: str) -> list[str]:
    """낱건 경로. **질의에만 쓴다** — 문서는 `_doc_tokens` 의 배치가 6.4배 빠르다."""
    return post(_kiwi().tokenize(BI.strip_table_syntax(text)))


# ── 안. 각 항목은 (문서 토큰화, 질의 토큰화) 다.
#
# **질의 쪽을 따로 두는 이유**: `search_chunks` 는 문서와 다른 코드로 질의를 쪼갠다
# (`q.replace("|", " ").split()` — 구분행 제거가 없다). A 안은 h02 와 대조해야 하므로
# **그 코드를 그대로** 쓴다. 나머지 안은 문서와 같은 규칙을 질의에도 적용한다.
def _q_A(q: str) -> list[str]:
    return q.replace("|", " ").split()


SCHEMES = {
    "A":  (lambda t: BI.tokenize(t), _q_A),
    "Ap": (lambda t: _strip_md(BI.tokenize(t)),
           lambda q: _strip_md(_q_A(q))),
    "D":  (lambda t: [_strip_josa(w) for w in
                      _strip_md(_PUNCT.sub(" ", BI.strip_table_syntax(t)).split())],
           lambda q: [_strip_josa(w) for w in
                      _strip_md(_PUNCT.sub(" ", q.replace("|", " ")).split())]),
    "B2": (lambda t: _bigrams(" ".join(_strip_md(BI.strip_table_syntax(t).split()))),
           lambda q: _bigrams(" ".join(_strip_md(_q_A(q))))),
    "Km": (lambda t: _kiwi_one(_km, t), lambda q: _kiwi_one(_km, q.replace("|", " "))),
    "Kc": (lambda t: _kiwi_one(_kc, t), lambda q: _kiwi_one(_kc, q.replace("|", " "))),
    "Kj": (lambda t: _kiwi_one(_kj, t), lambda q: _kiwi_one(_kj, q.replace("|", " "))),
}
IDX_PATH = {k: (BM25_INDEX_PATH if k == "A" else INTERIM / f"idx_{k}.pkl") for k in SCHEMES}


def _texts(con, ids: list[str] | None = None):
    """색인 대상 청크 본문. **순서는 chunk_id 오름차순으로 못 박는다** — 안끼리
    같은 자리를 비교하려면 여기가 흔들리면 안 된다."""
    for cid, text in con.execute(
            "SELECT chunk_id, text FROM chunks WHERE n_chars >= ? ORDER BY chunk_id",
            (BI.MIN_CHARS,)):
        if ids is not None:
            ids.append(cid)
        yield text or ""


def _doc_tokens(scheme: str, texts):
    """문서 토큰화 스트림.

    **Kiwi 안만 배치 API 를 탄다.** 낱건 호출은 코어를 하나만 쓴다 — 표본 120청크
    실측으로 0.30M자/초 대 1.93M자/초, 전수 외삽 1,770초 대 275초다(2026-08-23).
    입력 순서대로 나오므로 `_texts` 가 담는 `ids` 와 어긋나지 않는다.
    """
    post = KIWI_POST.get(scheme)
    if post:
        return (post(t) for t in _kiwi().tokenize(BI.strip_table_syntax(x) for x in texts))
    fn = SCHEMES[scheme][0]
    return (fn(x) for x in texts)


class _Vocab:
    """어휘 누적기. 안마다 하나씩 두고 **Kiwi 안들은 한 스트림을 나눠 먹는다**."""

    __slots__ = ("vocab", "docs", "tokens", "uniq", "empty", "t0")

    def __init__(self):
        self.vocab: set[str] = set()
        self.docs = self.tokens = self.uniq = self.empty = 0
        self.t0 = time.time()

    def add(self, toks: list[str]) -> None:
        self.docs += 1
        self.tokens += len(toks)
        u = set(toks)
        self.uniq += len(u)
        self.vocab |= u
        if not toks:
            self.empty += 1

    def done(self) -> dict:
        d = self.docs
        return {"docs": d, "tokens": self.tokens, "vocab": len(self.vocab),
                "uniq_per_doc": round(self.uniq / d, 1) if d else 0,
                "empty_chunks": self.empty, "scan_s": round(time.time() - self.t0, 1),
                "peak_gb": round(rss()[1] / 1024 ** 3, 2)}


def _vprint(sc: str, r: dict) -> None:
    print(f"  {sc:<3} 어휘 {r['vocab']:>10,} · 토큰 {r['tokens']:>12,} · "
          f"문서당 고유 {r['uniq_per_doc']:>7,.1f} · 빈청크 {r['empty_chunks']:,} · "
          f"{r['scan_s']:,.0f}초 · 피크 {r['peak_gb']}GB")


def vocab_scan(schemes: list[str], con) -> dict:
    """★인덱스를 만들지 않고 어휘 종수·토큰 수만 센다.★

    안이 갈리는 지점이 어휘 종수라 빌드 전에 본다 — B2 는 어휘가 20.7배 줄고
    자기검색에서 탈락했다. **표본이 아니라 전수 78,801청크**라 기존 안의 값과 같은
    모집단이다. 문서당 고유 토큰 수는 빌드 피크 메모리 외삽에 쓴다.

    **Kiwi 안들은 형태소 스트림을 한 번만 돌려 나눠 쓴다** — 안마다 돌리면 전수
    275초가 안 수만큼 곱해진다. 셋의 `scan_s` 가 같은 값인 이유다.
    """
    out: dict[str, dict] = {}
    for sc in [x for x in schemes if x not in KIWI_POST]:
        v = _Vocab()
        for toks in _doc_tokens(sc, _texts(con)):
            v.add(toks)
        out[sc] = v.done()
        _vprint(sc, out[sc])
        del v
    kiwi = [x for x in schemes if x in KIWI_POST]
    if kiwi:
        vs = {x: _Vocab() for x in kiwi}
        for toks in _kiwi().tokenize(BI.strip_table_syntax(x) for x in _texts(con)):
            for x in kiwi:
                vs[x].add(KIWI_POST[x](toks))
        for x in kiwi:
            out[x] = vs[x].done()
            _vprint(x, out[x])
    for sc, r in out.items():
        assert r["docs"] == BI.BASELINE_DOCS, f"{sc}: 청크 {r['docs']} != {BI.BASELINE_DOCS}"
    return out


# ── 메모리
class _PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


class _MEM(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def rss() -> tuple[int, int]:
    cur = ctypes.windll.kernel32.GetCurrentProcess
    cur.restype = wintypes.HANDLE
    g = ctypes.windll.psapi.GetProcessMemoryInfo
    g.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
    m = _PMC()
    m.cb = ctypes.sizeof(_PMC)
    return (m.WorkingSetSize, m.PeakWorkingSetSize) if g(cur(), ctypes.byref(m), m.cb) else (0, 0)


def pfaults() -> int:
    """프로세스 누적 페이지 폴트. **소프트 폴트가 섞인다** — 스왑 단독 지표가 아니라
    같은 빌드끼리 대조하는 값이다 (하드 폴트는 성능 카운터 Memory/Pages Input/sec 로 따로 잰다)."""
    cur = ctypes.windll.kernel32.GetCurrentProcess
    cur.restype = wintypes.HANDLE
    g = ctypes.windll.psapi.GetProcessMemoryInfo
    g.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
    m = _PMC()
    m.cb = ctypes.sizeof(_PMC)
    return int(m.PageFaultCount) if g(cur(), ctypes.byref(m), m.cb) else 0


def avail_gb() -> float:
    m = _MEM()
    m.dwLength = ctypes.sizeof(_MEM)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.ullAvailPhys / 1024 ** 3


# 안별 예상 피크 (A 실측 3.31GB × 문서당 고유 토큰 수 비례). **빌드 전에 막으려고 둔다** —
# 2분 돌다가 죽으면 시간만 버린다.
#
# Kiwi 안 셋은 `--vocab` 전수 실측(2026-08-23)에서 문서당 고유가 A'(420.3)보다 **적었다** —
# Km 383.6 · Kc 327.3 · Kj 328.5. 비례 외삽이 3.0GB 안쪽이라 A' 와 같은 3.4 로 둔다.
# 여기에 Kiwi 엔진 상주(0.5GB)가 더 붙는다.
PEAK_GB = {"A": 3.4, "Ap": 3.4, "D": 3.4, "B2": 5.3, "Km": 3.9, "Kc": 3.9, "Kj": 3.9}


def mcnemar_p(g: int, r: int) -> float:
    """정확검정(이항, n=G+R, p=0.5) 양측. 짝지은 설계라 이것이 맞는 검정이다."""
    n = g + r
    if n == 0:
        return 1.0
    k = min(g, r)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def build(scheme: str, con, save: bool = True) -> dict:
    """인덱스를 만들어 `data/interim/idx_<scheme>.pkl` 로 쓴다.

    **`payload["tokenizer"]` 를 넣는다.** 현재 pickle 에는 토크나이저 기록이 없어서
    다른 토크나이저로 만든 인덱스를 옛 질의 토큰화로 읽어도 **조용히 돈다** — 어휘가
    어긋나 적중률만 떨어지고 아무도 모른다. 실험본부터 그 구멍을 막는다.
    """
    out = IDX_PATH[scheme]
    assert out != BM25_INDEX_PATH, "★기존 인덱스를 덮으려 한다★"
    need = PEAK_GB.get(scheme, 4.0)
    have = avail_gb()
    if have < need:
        raise SystemExit(
            f"\n[중단] 메모리가 모자란다 — {scheme} 안은 약 {need:.1f}GB 가 필요한데 "
            f"여유가 {have:.1f}GB 다.\n"
            f"        다른 프로그램을 닫아 {need:.1f}GB 이상을 만든 뒤 다시 돌려라. "
            f"빌드를 시작하면 2분 뒤에 죽는다.")

    ids: list[str] = []
    st = {"tokens": 0, "empty": 0}

    def corpus():
        for toks in _doc_tokens(scheme, _texts(con, ids)):
            st["tokens"] += len(toks)
            if not toks:
                st["empty"] += 1
            yield toks

    pf0 = pfaults()
    t0 = time.time()
    bm = BM25Okapi(corpus())
    build_s = time.time() - t0
    _, peak = rss()
    pf = pfaults() - pf0

    payload = {"version": BI.INDEX_VERSION, "min_chars": BI.MIN_CHARS, "chunk_ids": ids,
               "bm25": bm, "chunks_sha256": BI.chunks_sha256(con),
               "n_chunks_total": con.execute("SELECT count(*) FROM chunks").fetchone()[0],
               "tokenizer": scheme}
    save_s = 0.0
    if save:
        t1 = time.time()
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("wb") as f:
            pickle.dump(payload, f, protocol=pickle.HIGHEST_PROTOCOL)
        save_s = time.time() - t1

    meta = {"scheme": scheme, "build_s": round(build_s, 1), "save_s": round(save_s, 1),
            "tokens": st["tokens"], "vocab": len(bm.idf), "empty_chunks": st["empty"],
            "avgdl": round(bm.avgdl, 1), "peak_gb": round(peak / 1024 ** 3, 2),
            "page_faults": pf, "avail_gb_at_start": round(have, 2),
            "pickle_gb": round(out.stat().st_size / 1024 ** 3, 3) if save else None,
            "path": str(out) if save else None}
    print(f"  빌드 {build_s:,.1f}초 + 저장 {save_s:,.1f}초 · 토큰 {st['tokens']:,} · "
          f"어휘 {len(bm.idf):,} · 빈청크 {st['empty']:,}")
    print(f"  피크 {meta['peak_gb']}GB · pickle {meta['pickle_gb']}GB · "
          f"페이지폴트 {pf:,} · 시작 여유 {have:.1f}GB")
    if st["empty"]:
        print(f"  ⚠ 빈 토큰 청크 {st['empty']:,}개 — 11_build_index.verify() ④가 잡는 자리다")
    return meta


def load_index(scheme: str) -> dict:
    import numpy as np
    p = IDX_PATH[scheme]
    assert p.is_file(), f"인덱스가 없다: {p}  (--build 로 먼저 만들어라)"
    t0 = time.time()
    with p.open("rb") as f:
        idx = pickle.load(f)
    load_s = time.time() - t0
    got = idx.get("tokenizer", "A")
    assert got == scheme, f"★인덱스의 토크나이저가 {got!r} 인데 {scheme!r} 로 읽으려 한다★"
    doc_index: dict[str, int] = {}
    doc_at = np.empty(len(idx["chunk_ids"]), dtype=np.int32)
    for i, cid in enumerate(idx["chunk_ids"]):
        d = cid.split("#", 1)[0]
        k = doc_index.get(d)
        if k is None:
            k = doc_index[d] = len(doc_index)
        doc_at[i] = k
    idx["doc_index"], idx["doc_at"] = doc_index, doc_at
    idx["_load_s"] = round(load_s, 1)
    return idx


def judge(scheme: str, idx, cases, con) -> list[dict]:
    """★`search_chunks.py:405-457` 의 순서를 그대로 복제한다.★

    get_scores -> 문서 단위 마스킹 -> total=(scores>0).sum() -> k=min(top_k,total)
    -> argpartition + argsort -> 상위 5. 리랭커는 안 탄다(client 없음과 같은 상태).
    """
    import numpy as np
    _, q_fn = SCHEMES[scheme]
    pos = {cid: i for i, cid in enumerate(idx["chunk_ids"])}
    floor = int(idx["min_chars"])
    recs = []
    for c in cases:
        s = c["search"]
        tokens = q_fn(s["query"])
        scores = idx["bm25"].get_scores(tokens)
        docs = _allowed_docs(con, s.get("corp_code"), s.get("doc_subtype"),
                             s.get("base_year"), bool(s.get("include_superseded")))
        ok = np.zeros(len(idx["doc_index"]), dtype=bool)
        for d in docs:
            k = idx["doc_index"].get(d)
            if k is not None:
                ok[k] = True
        masked = np.where(ok[idx["doc_at"]], scores, 0.0)
        total = int((masked > 0).sum())
        k = min(TOP_K, total)
        if k:
            part = np.argpartition(-masked, k - 1)[:k]
            order = [int(i) for i in part[np.argsort(-masked[part])]]
        else:
            order = []
        hit_ids = [idx["chunk_ids"][i] for i in order]

        answers = c["answer_chunks"]
        sizes = [a["n_chars"] for a in answers]
        out_of_index = all(n < floor for n in sizes)
        ranks = [hit_ids.index(a["chunk_id"]) + 1 for a in answers if a["chunk_id"] in hit_ids]
        indexed = [pos[a["chunk_id"]] for a in answers if a["chunk_id"] in pos]
        top1 = float(masked.max()) if total else 0.0
        rf = asc = None
        if indexed:
            ranked = sorted((int((masked > masked[i]).sum()) + 1, i) for i in indexed)
            rf, ai = ranked[0]
            asc = float(masked[ai])
        recs.append({
            "id": c["id"], "hit": bool(ranks), "best_rank": min(ranks) if ranks else None,
            "out_of_index": out_of_index, "answer_rank_full": rf,
            "answer_score": round(asc, 4) if asc is not None else None,
            "top1_score": round(top1, 4),
            "score_ratio": round(asc / top1, 4) if asc is not None and top1 else None,
            "query_tokens": len(tokens), "total_scored": total,
            "top5": [{"chunk_id": cid, "score": round(float(masked[i]), 2)}
                     for i, cid in zip(order, hit_ids)],
        })
    return recs


def compare(base: list[dict], new: list[dict], base_name: str, new_name: str) -> dict:
    """2×2 이동표 + McNemar. ★적중→실패 뒤집힘을 놓치지 않는 것이 이 함수의 존재 이유다.★"""
    b = {r["id"]: r for r in base}
    keep_hit = keep_miss = 0
    G, R = [], []
    slipped = []
    for r in new:
        if r["out_of_index"]:
            continue
        o = b[r["id"]]
        if o["hit"] and r["hit"]:
            keep_hit += 1
            if o["best_rank"] is not None and r["best_rank"] is not None \
                    and r["best_rank"] > o["best_rank"]:
                slipped.append({"id": r["id"], "from": o["best_rank"], "to": r["best_rank"]})
        elif o["hit"] and not r["hit"]:
            R.append(r["id"])
        elif not o["hit"] and r["hit"]:
            G.append(r["id"])
        else:
            keep_miss += 1
    g, rr = len(G), len(R)
    p = mcnemar_p(g, rr)
    return {"base": base_name, "new": new_name,
            "table": {"적중->적중": keep_hit, "적중->실패(R)": rr,
                      "실패->적중(G)": g, "실패->실패": keep_miss},
            "G": g, "R": rr, "G_ids": G, "R_ids": R, "G_minus_R": g - rr,
            "mcnemar_p": round(p, 4), "slipped": slipped,
            "pass_p": p < P_MAX, "pass_R": rr <= R_MAX}


SELF_Q = INTERIM / "h03_self_queries.json"


def make_self_queries(con, n: int, seed: int, qlen: int) -> list[dict]:
    """★자기검색 질의를 한 번 만들어 두 안이 같은 것을 쓴다.★

    `analysis/d07_embed_quality.make_queries` 를 그대로 쓴다 — 청크에서 조각을 떼어
    질의로 삼고 **뗀 조각은 원문에 남겨둔다**. d07 이 남긴 교훈("풀을 고정해야 비교
    가능하다")대로 풀은 78,801 전량이고, 질의만 표본이다.

    docs 가 Kiwi 를 접은 근거가 바로 이 축이라 안 재고 넘어갈 수 없다.
    """
    import random
    spec = importlib.util.spec_from_file_location(
        "_d07", Path(__file__).resolve().parent / "d07_embed_quality.py")
    d07 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(d07)

    rows = con.execute(
        "SELECT chunk_id, text FROM chunks WHERE n_chars >= ? ORDER BY chunk_id",
        (BI.MIN_CHARS,)).fetchall()
    rnd = random.Random(seed)
    step = max(1, len(rows) // n)
    out = []
    for r in rows[::step][:n]:
        for kind, q in d07.make_queries(r["text"] or "", rnd).items():
            out.append({"chunk_id": r["chunk_id"], "kind": kind, "query": q[:qlen]})
    return out


def score_self(scheme: str, idx, queries: list[dict]) -> list[dict]:
    """출처 청크가 1등으로 돌아오는가. **풀은 전량이고 필터를 안 건다.**"""
    import numpy as np
    _, q_fn = SCHEMES[scheme]
    pos = {cid: i for i, cid in enumerate(idx["chunk_ids"])}
    out = []
    for q in queries:
        toks = q_fn(q["query"])
        if not toks:
            out.append({**q, "rank": None, "top1": False})
            continue
        s = idx["bm25"].get_scores(toks)
        i = pos[q["chunk_id"]]
        rank = int((s > s[i]).sum()) + 1
        out.append({**q, "rank": rank, "top1": rank == 1})
    return out


def self_compare(store: dict, base: str, new: str) -> dict | None:
    """자기검색 회귀 게이트. **새 안이 유의하게 나쁘면 탈락**(p<0.05 이고 방향이 나쁨).

    주제 검색 게이트(p<0.10)보다 느슨한 이유는 이쪽이 부수 지표이고, `table` 질의는
    어휘 일치가 정의상 보장돼 어휘를 잘게 쪼개는 안에 구조적으로 불리해서다.
    """
    A = store["schemes"].get(base, {}).get("self_retrieval")
    B = store["schemes"].get(new, {}).get("self_retrieval")
    if not A or not B:
        return None
    a = {(r["chunk_id"], r["kind"]): r for r in A}
    b = {(r["chunk_id"], r["kind"]): r for r in B}
    out = {}
    for kind in ("prose", "table", "all"):
        keys = [k for k in a if kind == "all" or k[1] == kind]
        imp = sum(1 for k in keys if not a[k]["top1"] and b[k]["top1"])
        reg = sum(1 for k in keys if a[k]["top1"] and not b[k]["top1"])
        p = mcnemar_p(imp, reg)
        out[kind] = {
            "n": len(keys),
            "base_top1": sum(1 for k in keys if a[k]["top1"]),
            "new_top1": sum(1 for k in keys if b[k]["top1"]),
            "improved": imp, "regressed": reg, "mcnemar_p": p,
            "pass": not (reg > imp and p < 0.05),
        }
    out["pass"] = all(v["pass"] for v in out.values() if isinstance(v, dict))
    return out


def selftest() -> int:
    """★Kiwi 안 셋이 뜻대로 쪼개는지 본다.★ 어휘 종수만 보면 `_kj` 가 이어붙이기를
    한 칸씩 밀려도 안 드러난다 — 값이 그럴듯하게 나오기 때문이다."""
    t = "출재보험계약 잔액은 1,234원이다"
    assert _kiwi_one(_kc, t) == ["출재", "보험", "계약", "잔액", "1,234", "원"], _kiwi_one(_kc, t)
    assert _kiwi_one(_kj, t) == ["출재보험계약", "잔액", "1,234원"], _kiwi_one(_kj, t)
    assert _kiwi_one(_km, t) == ["출재", "보험", "계약", "잔액", "은", "1,234", "원", "이", "다"], \
        _kiwi_one(_km, t)
    # 조사가 끼면 끊는다 — 안 끊으면 원문에 없는 낱말이 만들어진다
    assert _kiwi_one(_kj, "회사의 부채") == ["회사", "부채"], _kiwi_one(_kj, "회사의 부채")
    # 구두점은 Km 도 안 담는다. SL·SH·SN 은 담는다
    assert _kiwi_one(_km, "(주)LG") == ["주", "LG"], _kiwi_one(_km, "(주)LG")
    # 배치 경로가 낱건 경로와 같은 것을 낸다 — build 는 배치만 탄다
    for sc, fn in (("Km", _km), ("Kc", _kc), ("Kj", _kj)):
        got = list(_doc_tokens(sc, iter([t, "회사의 부채"])))
        assert got == [_kiwi_one(fn, t), _kiwi_one(fn, "회사의 부채")], (sc, got)
    print("selftest OK — Km/Kc/Kj 낱건·배치 일치")
    return 0


def summarize(out_path: Path) -> int:
    """★인덱스를 안 열고 결과 파일만 읽어 최종 판정을 낸다.★ 재현 가능하게 두려고
    손으로 계산하지 않는다."""
    store = json.loads(out_path.read_text(encoding="utf-8"))
    base = "Ap" if "Ap" in store["schemes"] else "A"
    verdict = {}
    for s in store["schemes"]:
        if s == base:
            continue
        cmp = store.get("comparisons", {}).get(f"{base}->{s}")
        sc = self_compare(store, base, s)
        if sc:
            store.setdefault("self_comparisons", {})[f"{base}->{s}"] = sc
        gates = dict(cmp.get("gates", {})) if cmp else {}
        if sc:
            gates["자기검색 회귀 없음"] = sc["pass"]
        verdict[s] = {"gates": gates, "adopt": bool(gates) and all(gates.values())}
    # A -> A' 는 성능 관문이 아니라 회귀 확인용으로 따로 본다
    sc0 = self_compare(store, "A", "Ap")
    if sc0:
        store.setdefault("self_comparisons", {})["A->Ap"] = sc0
    store["verdict"] = verdict
    store["adopted"] = [s for s, v in verdict.items() if v["adopt"]]
    out_path.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== 최종 판정 (기준선 " + base + ")")
    for s, v in verdict.items():
        print(f"  {s:<4} " + " · ".join(f"{k} {'○' if x else '✗'}" for k, x in v["gates"].items())
              + f"  -> {'★채택★' if v['adopt'] else '탈락'}")
    print(f"\n  채택된 안: {store['adopted'] or '없음'}")
    if sc0:
        print(f"  A -> A′ 자기검색 회귀: {'없음' if sc0['pass'] else '있음'} "
              f"(전체 개선 {sc0['all']['improved']} · 퇴행 {sc0['all']['regressed']} · "
              f"p={sc0['all']['mcnemar_p']:.3f})")
    print(f"\n-> {out_path}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="토크나이저 안별 상위 5 적중 이동 판정")
    ap.add_argument("--summary", action="store_true",
                    help="인덱스를 안 열고 결과 파일만 읽어 최종 판정을 낸다")
    ap.add_argument("--scheme", choices=list(SCHEMES))
    ap.add_argument("--build", action="store_true", help="인덱스를 만든다 (A 는 불가)")
    ap.add_argument("--baseline", default=None,
                    help="비교 기준 안. 기본은 Ap (없으면 A)")
    ap.add_argument("--out", type=Path, default=OUT_JSON)
    ap.add_argument("--self", dest="do_self", action="store_true",
                    help="자기검색 회귀 게이트도 잰다")
    ap.add_argument("--self-n", type=int, default=200, help="자기검색 표본 청크 수")
    ap.add_argument("--self-qlen", type=int, default=120, help="질의 조각 길이(자)")
    ap.add_argument("--vocab", default=None,
                    help="쉼표로 나눈 안들의 어휘 종수만 센다. 인덱스를 안 만든다")
    ap.add_argument("--selftest", action="store_true",
                    help="Kiwi 안 셋의 토큰화를 확인한다 (인덱스·DB 를 안 연다)")
    ap.add_argument("--no-save", action="store_true",
                    help="빌드 시간만 재고 pickle 을 안 쓴다 — 기존 실험본을 안 덮는다")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if args.summary:
        return summarize(args.out)
    if args.vocab:
        names = [x.strip() for x in args.vocab.split(",") if x.strip()]
        bad = [x for x in names if x not in SCHEMES]
        assert not bad, f"모르는 안: {bad}"
        con = h02.connect_ro()
        try:
            print(f"=== 어휘 종수 스캔 · 안 {names} · 여유 메모리 {avail_gb():.1f}GB")
            got = vocab_scan(names, con)
        finally:
            con.close()
        store = json.loads(args.out.read_text(encoding="utf-8")) if args.out.is_file() else {}
        store.setdefault("vocab_scan", {}).update(
            {k: {**v, "measured_at": datetime.now().isoformat(timespec="seconds")}
             for k, v in got.items()})
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
        print()
        print(f"-> {args.out}")
        return 0
    assert args.scheme, "--scheme 이 필요하다 (또는 --summary/--vocab)"

    cases = yaml.safe_load(PROBES.read_text(encoding="utf-8"))
    con = h02.connect_ro()
    selfr = None
    try:
        print(f"=== {args.scheme} 안 · 케이스 {len(cases)}건 · 여유 메모리 {avail_gb():.1f}GB")
        meta = None
        if args.build:
            assert args.scheme != "A", "A 안은 기존 인덱스를 읽기만 한다"
            meta = build(args.scheme, con, save=not args.no_save)
            if args.no_save:
                print("  (--no-save: pickle 을 안 썼다. 판정은 건너뛴다)")
                return 0
        elif args.out.is_file():
            # **빌드 실측을 결과 파일에서 되살린다.** 없으면 `if meta:` 가 거짓이 되어
            # 상주·pickle 관문이 조용히 빠지고, 관문 둘만 통과한 안이 채택으로 보인다.
            prev = json.loads(args.out.read_text(encoding="utf-8"))
            meta = (prev.get("schemes", {}).get(args.scheme) or {}).get("build")

        idx = load_index(args.scheme)
        print(f"  인덱스 로드 {idx['_load_s']}초 · {idx['bm25'].corpus_size:,}청크 · "
              f"어휘 {len(idx['bm25'].idf):,} · tokenizer={idx.get('tokenizer', 'A')}")
        t0 = time.time()
        recs = judge(args.scheme, idx, cases, con)
        print(f"  판정 {time.time() - t0:.1f}초")

        if args.do_self:
            if SELF_Q.is_file():
                queries = json.loads(SELF_Q.read_text(encoding="utf-8"))
                print(f"  자기검색 질의 {len(queries)}개 재사용 ({SELF_Q.name})")
            else:
                queries = make_self_queries(con, args.self_n, 20260821, args.self_qlen)
                SELF_Q.parent.mkdir(parents=True, exist_ok=True)
                SELF_Q.write_text(json.dumps(queries, ensure_ascii=False), encoding="utf-8")
                print(f"  자기검색 질의 {len(queries)}개 생성 -> {SELF_Q.name}")
            t1 = time.time()
            selfr = score_self(args.scheme, idx, queries)
            byk = {}
            for r in selfr:
                d = byk.setdefault(r["kind"], [0, 0])
                d[0] += bool(r["top1"])
                d[1] += 1
            print(f"  자기검색 {time.time() - t1:.1f}초 · " + " · ".join(
                f"{k} recall@1 {a}/{b} ({a / b * 100:.1f}%)" for k, (a, b) in sorted(byk.items())))
    finally:
        con.close()

    judged = [r for r in recs if not r["out_of_index"]]
    f = sum(1 for r in judged if not r["hit"])
    n = len(judged)
    lo, hi = h02.wilson(f, n)
    name, action, detail = h02.branch_of(f)
    print(f"\n  분모 {n} · 적중 {n - f} · F = {f} · 실패율 {f / n * 100:.1f}% "
          f"(Wilson 95% [{lo * 100:.1f}, {hi * 100:.1f}]%p)")
    print(f"  갈래 {name} — {action}")

    # 이전 실행 결과를 모아 둔다 — 안끼리 비교하려면 한 파일에 있어야 한다
    store = json.loads(args.out.read_text(encoding="utf-8")) if args.out.is_file() else {}
    store.setdefault("schemes", {})[args.scheme] = {
        "measured_at": datetime.now().isoformat(timespec="seconds"),
        "chunks_sha256": idx["chunks_sha256"], "index_version": idx["version"],
        "min_chars": idx["min_chars"], "corpus_size": idx["bm25"].corpus_size,
        "vocab": len(idx["bm25"].idf), "load_s": idx["_load_s"], "build": meta,
        "denominator": n, "failures": f, "hits": n - f,
        "fail_rate": round(f / n, 4), "wilson95": {"low": round(lo, 4), "high": round(hi, 4)},
        "branch": {"name": name, "action": action},
        "cases": recs,
        "self_retrieval": selfr,
    }
    store["thresholds"] = {"mcnemar_p_max": P_MAX, "R_max": R_MAX,
                           "rss_max_gb": RSS_MAX_GB, "pickle_max_gb": PICKLE_MAX_GB,
                           "build_max_s": BUILD_MAX_S,
                           "build_max_s_note": "2026-08-23 판정에서 뺐다 — 근거 없는 문턱"}

    base = args.baseline or ("Ap" if "Ap" in store["schemes"] and args.scheme != "Ap" else "A")
    if args.scheme != base and base in store["schemes"]:
        cmp = compare(store["schemes"][base]["cases"], recs, base, args.scheme)
        store.setdefault("comparisons", {})[f"{base}->{args.scheme}"] = cmp
        print(f"\n  === {base} -> {args.scheme} 이동표")
        for k, v in cmp["table"].items():
            print(f"     {k:<14} {v}")
        print(f"     G={cmp['G']} R={cmp['R']} G-R={cmp['G_minus_R']} "
              f"McNemar 양측 p={cmp['mcnemar_p']}")
        if cmp["slipped"]:
            print(f"     순위가 밀린 적중: {cmp['slipped']}")
        ok_mem = (meta or {}).get("peak_gb", 0) <= RSS_MAX_GB
        ok_pk = (meta or {}).get("pickle_gb", 0) <= PICKLE_MAX_GB
        gates = {"McNemar p<0.10": cmp["pass_p"], "R<=2": cmp["pass_R"]}
        if meta:
            gates |= {"상주<=6GB": ok_mem, "pickle<=1.5GB": ok_pk}
            print(f"     빌드 {meta['build_s']:,.1f}초 — ★관문이 아니다★ (근거 없는 문턱이었다)")
        print("     관문: " + " · ".join(f"{k} {'○' if v else '✗'}" for k, v in gates.items()))
        print(f"     -> {'★채택 후보★' if all(gates.values()) else '탈락'}")
        cmp["gates"] = gates
        cmp["adopt"] = all(gates.values())

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n-> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
