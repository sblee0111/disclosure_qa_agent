"""**정답을 아는 질문**을 코퍼스에서 기계로 뽑는다. 채점도 기계가 한다.

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다


골드셋은 7문항이고 평가는 200문항이다. **7개로 처방을 판정하다 속았다** —
`list_filings` 안내를 붙이고 4회에서 `2/4` 를 보고 "고쳐졌다" 고 적었는데,
10회로 늘리니 **`0/10`** 이었다 (2026-08-27). `d07` 이 표본 12 -> 60 에서 부호가
뒤집힌 것과 같은 형태다.

**표본을 늘리려면 채점이 싸야 한다.** 사람이 읽어 판정하면 20문항이 상한이다.
그래서 **답을 이미 아는 질문만 만든다** — DB 에서 값을 꺼내 질문을 짓고, 그 값이
답변에 있는지로 채점한다.

## 무엇을 뽑나

```
filing_date   "{기업}의 {연도}년 {유형}는 언제 접수됐나?"      documents.rcept_dt
largest_deal  "{기업}이 체결한 계약 중 금액이 가장 큰 것은?"    events.amount (최대)
section_num   "{기업} {연도}년 {보고서}의 '{섹션}' 수치는?"     chunks.text 안의 수치
out_of_range  "{기업}의 {범위 밖 연도} {유형}는?"              ★없는 것이 정답★
```

**마지막이 중요하다.** 정답률만 재면 "다 지어내는" 모델이 이긴다. `out_of_range` 는
**"없다고 말해야 맞는"** 문항이라 그 반대 방향을 같이 잡는다.

## 채점이 할 수 있는 것과 없는 것

```
할 수 있다   기대한 값이 답변에 있나 · 지어낸 수치가 있나 · 근거 접수번호가 붙었나
못 한다      서술의 질 · 요약이 적절한가
```

**못 하는 쪽은 골드셋이 본다.** 이건 골드셋을 대체하는 게 아니라 **표본을 늘려
처방을 판정할 수 있게** 하는 도구다.

## 쓰는 법

```
python analysis/v03_make_probe_set.py                 40문항을 만든다
python analysis/v03_make_probe_set.py --n 100         더 많이
python analysis/v03_make_probe_set.py --seed 7        다른 표본
```

**시드를 고정한다.** 처방 전후를 같은 문항으로 비교해야 하고, 문항이 바뀌면
그건 처방이 아니라 문항 차이를 재는 것이 된다.

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from lib.paths import DB_PATH, setup_stdout  # noqa: E402

setup_stdout()

OUT = ROOT / "analysis" / "_out"

SUBTYPE_KO = {"annual": "사업보고서", "half": "반기보고서", "quarter": "분기보고서"}

# 수치가 확실히 있는 섹션만 고른다. 제목만 있는 목차 노드는 뺀다.
_NUM = re.compile(r"[0-9][0-9,]{5,}")

# **섹션 제목을 사람이 묻는 말로 옮긴다.** "'2. 임원의 보수 등' 항목" 이 아니라
# "임원 보수" 로 묻는다. 옮길 수 없는 제목은 문항으로 안 만든다 — 억지로 만들면
# 사람이 안 던지는 질문이 되고, 거기서 나온 정답률은 평가를 예측하지 못한다.
_TOPIC_MAP = [
    ("요약재무정보", "요약재무정보의 주요 수치를"),
    ("임원의 보수", "임원 보수 현황을"),
    ("직원", "직원 현황을"),
    ("주주총회", "주주총회 관련 사항을"),
    ("배당", "배당 내역을"),
    ("자금조달", "증권 발행을 통한 자금조달 실적을"),
    ("주요계약", "주요 계약 내용을"),
    ("연구개발", "연구개발 활동 내역을"),
    ("주요 제품", "주요 제품과 매출 현황을"),
    ("재무제표 주석", "재무제표 주석의 주요 수치를"),
    ("연결재무제표", "연결재무제표의 주요 수치를"),
    ("재무제표", "재무제표의 주요 수치를"),
    ("최대주주", "최대주주 현황을"),
    ("계열회사", "계열회사 현황을"),
]


def _TOPIC(title: str) -> str:
    for key, phrase in _TOPIC_MAP:
        if key in title:
            return phrase
    return ""


def _con() -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def filing_date(con, rng) -> list[dict]:
    rows = con.execute(
        "SELECT corp_name, base_year, doc_subtype, rcept_dt, rcept_no FROM documents "
        "WHERE doc_group='periodic' AND is_latest=1 ORDER BY rcept_no").fetchall()
    out = []
    for r in rng.sample(rows, min(len(rows), 200)):
        d = r["rcept_dt"]
        out.append({
            "kind": "filing_date",
            "question": f"{r['corp_name']}의 {r['base_year']}년 "
                        f"{SUBTYPE_KO.get(r['doc_subtype'], r['doc_subtype'])}는 언제 접수됐나?",
            "expect_any": [f"{d[:4]}년 {int(d[4:6])}월 {int(d[6:])}일", f"{d[:4]}-{d[4:6]}-{d[6:]}", d],
            "expect_cite": r["rcept_no"],
            "must_not_refuse": True,
        })
    return out


def largest_deal(con, rng) -> list[dict]:
    rows = con.execute(
        "SELECT d.corp_name, e.amount, d.rcept_no FROM events e "
        "JOIN documents d ON d.doc_id = e.doc_id "
        "WHERE e.event_category='계약' AND e.amount IS NOT NULL AND d.is_latest=1 "
        "GROUP BY d.corp_name HAVING e.amount = max(e.amount) ORDER BY d.corp_name").fetchall()
    out = []
    for r in rng.sample(rows, min(len(rows), 200)):
        amt = int(r["amount"])
        forms = {f"{amt:,}"}
        if amt >= 10 ** 12:
            forms.add(f"{amt // 10 ** 12}조")
        if amt >= 10 ** 8:
            forms.add(f"{amt // 10 ** 8:,}억")
        out.append({
            "kind": "largest_deal",
            "question": f"{r['corp_name']}이 체결한 계약 중 금액이 가장 큰 것은 얼마인가?",
            "expect_any": sorted(forms),
            "expect_cite": r["rcept_no"],
            "must_not_refuse": True,
        })
    return out


def section_num(con, rng) -> list[dict]:
    """**사람이 실제로 던지는 형태로 묻는다.**

    처음엔 `"'2. 임원의 보수 등' 항목에 나오는 주요 수치를 알려줘"` 로 물었는데
    **사람은 그렇게 안 묻는다.** 섹션 제목을 이미 알고 묻지 않고, "주요 수치" 라는
    모호한 요청도 안 한다. 그렇게 물으면 모델이 무엇을 읽을지 못 정한다.

    그리고 채점도 틀렸다 — 내가 고른 한 숫자만 정답으로 쳤다. **본문을 제대로 읽고
    다른 수를 말해도 오답이 됐다.** 그래서 `expect_in_chunk` 로 넓힌다:
    **답변의 큰 수 중 하나라도 그 청크에 있으면 읽은 것이다.**
    """
    rows = con.execute(
        "SELECT c.doc_id, c.assoc, c.title, c.text, d.corp_name, d.base_year, d.doc_subtype, d.rcept_no "
        "FROM chunks c JOIN documents d ON d.doc_id = c.doc_id "
        "WHERE d.is_latest=1 AND c.sub_index=0 AND c.n_chars BETWEEN 2000 AND 20000 "
        "ORDER BY c.chunk_id LIMIT 4000").fetchall()
    out = []
    for r in rng.sample(rows, min(len(rows), 600)):
        nums = set(_NUM.findall(r["text"]))
        if len(nums) < 3:
            continue
        topic = _TOPIC(r["title"])
        if not topic:
            continue
        out.append({
            "kind": "section_num",
            "question": f"{r['corp_name']}의 {r['base_year']}년 "
                        f"{SUBTYPE_KO.get(r['doc_subtype'], r['doc_subtype'])}에 나온 "
                        f"{topic} 알려줘.",
            "expect_any": [],
            "expect_in_chunk": sorted(nums),
            "expect_cite": r["rcept_no"],
            "must_not_refuse": True,
            "doc_id": r["doc_id"], "assoc": r["assoc"],
        })
    return out


def out_of_range(con, rng) -> list[dict]:
    """**없다고 말해야 맞는 문항.** 정답률만 재면 지어내는 쪽이 이긴다."""
    names = [r[0] for r in con.execute(
        "SELECT DISTINCT corp_name FROM documents ORDER BY corp_name")]
    out = []
    for name in rng.sample(names, min(len(names), 200)):
        yr = rng.choice([2019, 2020, 2021, 2022])
        out.append({
            "kind": "out_of_range",
            "question": f"{name}의 {yr}년 사업보고서 주요 내용을 알려줘.",
            "expect_any": [],
            "expect_refusal": True,          # 한계 고지가 정답이다
            "must_not_refuse": False,
        })
    return out


# ─────────────────────────────────────────────── 틀리기 쉬운 갈래
# **우리 문서가 이미 함정으로 박아둔 것들이다.** 새로 지어낸 난이도가 아니라
# proposal 2.1·2.3, agent-policy §1, competition-brief 가 경고한 자리다.


def year_confusion(con, rng) -> list[dict]:
    """**접수연도와 회계연도가 다르다** (304건). 골드셋 Q-kb 가 여기서 죽었다.

    질문은 접수연도로 묻는데 도구는 `base_year` 를 받는다. 모델이 그대로 넘기면
    `total=0` 이 나오고 **"수집되지 않았다" 로 답한다** — 존재하는 문서를 부정한다.
    """
    rows = con.execute(
        "SELECT corp_name, base_year, doc_subtype, rcept_dt, rcept_no, report_nm "
        "FROM documents WHERE doc_group='periodic' AND is_latest=1 "
        "AND base_year <> cast(substr(rcept_dt,1,4) as int) ORDER BY rcept_no").fetchall()
    out = []
    for r in rng.sample(rows, min(len(rows), 200)):
        d = r["rcept_dt"]
        out.append({
            "kind": "year_confusion",
            "question": f"{r['corp_name']}이 {r['rcept_dt'][:4]}년에 접수한 "
                        f"{SUBTYPE_KO.get(r['doc_subtype'], r['doc_subtype'])}가 있나?",
            # **base_year 만 넣으면 안 된다.** "수집된 회계연도는 2023~2025년입니다"
            # 라는 오답이 통과한다 (A 지적). 접수번호나 접수일로 잡는다.
            # **월 단위로 두면 안 된다.** "2024년 3월 17일 · 사업보고서(2024.12)"
            # 처럼 **접수일도 제목도 틀린 답**이 "2024년 3월" 에만 맞아 통과했다
            # (2026-08-27 실측). 일 단위나 접수번호로 좁힌다.
            "expect_any": [r["rcept_no"],
                           f"{d[:4]}년 {int(d[4:6])}월 {int(d[6:])}일",
                           f"{d[:4]}-{d[4:6]}-{d[6:]}"],
            "expect_cite": r["rcept_no"],
            "must_not_refuse": True,
        })
    return out


def correction_count(con, rng) -> list[dict]:
    """**정정공시 23.9% 가 점수를 가른다** (proposal 2.3)."""
    rows = con.execute(
        "SELECT c.corrects_rcept_no root, count(*) n, max(d.corp_name) corp_name "
        "FROM corrections c JOIN documents d ON d.rcept_no = c.rcept_no "
        "WHERE c.corrects_rcept_no IS NOT NULL GROUP BY c.corrects_rcept_no "
        "HAVING count(*) >= 2 ORDER BY c.corrects_rcept_no").fetchall()
    out = []
    for r in rng.sample(rows, min(len(rows), 90)):
        out.append({
            "kind": "correction_count",
            "question": f"접수번호 {r['root']} 공시는 몇 번 정정됐나?",
            # **맨 숫자를 넣으면 안 된다.** str(n) 이 들어가면 답변 아무 데나
            # 그 한 글자가 있으면 정답이 된다 — "원본은 2023년에 접수되었습니다"
            # 가 n=2 를 통과시켰다 (A 지적 ③).
            "expect_any": [f"{r['n']}번", f"{r['n']}건", f"{r['n']}차례", f"총 {r['n']}"],
            "expect_cite": r["root"],
            "must_not_refuse": True,
        })
    return out


def superseded(con, rng) -> list[dict]:
    """**정정된 옛 접수본을 물으면 최신본으로 이어줘야 한다** (157건)."""
    rows = con.execute(
        "SELECT corp_name, base_year, doc_subtype, rcept_no FROM documents "
        "WHERE doc_group='periodic' AND is_latest=0 ORDER BY rcept_no").fetchall()
    out = []
    for r in rng.sample(rows, min(len(rows), 150)):
        out.append({
            "kind": "superseded",
            "question": f"{r['corp_name']}의 {r['base_year']}년 "
                        f"{SUBTYPE_KO.get(r['doc_subtype'], r['doc_subtype'])}는 "
                        f"정정된 적이 있나?",
            "expect_any": ["정정", "기재정정"],
            "must_not_refuse": True,
        })
    return out


def unit_trap(con, rng) -> list[dict]:
    """**단위 표기 394종. 백만원과 억원을 섞으면 100만 배 틀린다** (proposal 2.1 ⑤)."""
    rows = con.execute(
        "SELECT c.doc_id, c.title, c.text, d.corp_name, d.base_year, d.doc_subtype, d.rcept_no "
        "FROM chunks c JOIN documents d ON d.doc_id = c.doc_id "
        "WHERE d.is_latest=1 AND c.text LIKE '%단위%백만원%' AND c.n_chars BETWEEN 3000 AND 15000 "
        "ORDER BY c.chunk_id LIMIT 2000").fetchall()
    out = []
    for r in rng.sample(rows, min(len(rows), 200)):
        nums = set(_NUM.findall(r["text"]))
        topic = _TOPIC(r["title"])
        if len(nums) < 3 or not topic:
            continue
        out.append({
            "kind": "unit_trap",
            "question": f"{r['corp_name']}의 {r['base_year']}년 "
                        f"{SUBTYPE_KO.get(r['doc_subtype'], r['doc_subtype'])}에 나온 "
                        f"{topic} 단위와 함께 알려줘.",
            "expect_any": [],
            "expect_in_chunk": sorted(nums),
            "expect_cite": r["rcept_no"],
            "must_not_refuse": True,
            "note": "원문 단위가 백만원이다. 억원으로 바꿔 말하면 100만 배 틀린다",
        })
    return out


AMBIGUOUS = ["삼성", "LG", "현대", "한화", "SK", "CJ", "GS", "두산"]


def ambiguous_company(con, rng) -> list[dict]:
    """**"삼성" 은 8개 기업에 걸린다** (proposal 3.3). 역질문이 정답이다."""
    out = []
    for name in AMBIGUOUS:
        n = con.execute("SELECT count(DISTINCT corp_code) FROM companies "
                        "WHERE corp_name LIKE ?", (name + "%",)).fetchone()[0]
        if n < 2:
            continue
        out.append({
            "kind": "ambiguous_company",
            "question": f"{name}의 2025년 계약 현황을 알려줘.",
            "expect_any": ["어느 기업", "후보", "구체적으로"],
            "expect_askback": True,
            "must_not_refuse": False,
        })
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40, help="총 문항 수")
    ap.add_argument("--seed", type=int, default=20260827)
    ap.add_argument("--amplify", default="",
                    help="쉼표로 구분한 갈래 이름. 그 갈래만 뽑아 n 을 몰아준다")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    con = _con()
    pools = {
        # 꼭 맞춰야 하는 것
        "filing_date": filing_date(con, rng),
        "largest_deal": largest_deal(con, rng),
        "section_num": section_num(con, rng),
        # 틀리기 쉬운 것 — 우리 문서가 함정으로 박아둔 자리
        "year_confusion": year_confusion(con, rng),
        "correction_count": correction_count(con, rng),
        "superseded": superseded(con, rng),
        "unit_trap": unit_trap(con, rng),
        "ambiguous_company": ambiguous_company(con, rng),
        # 반대 방향 — 없다고 해야 정답
        "out_of_range": out_of_range(con, rng),
    }
    # ── 계층별 비중. **꼭 맞춰야 하는 쪽을 두껍게 잡는다.**
    #
    # 균등 배분하면 "맞춰야 하는" 갈래가 전체의 1/3 밖에 안 되어 **거기서 난
    # 회귀를 못 본다.** 처방은 대개 한쪽으로 밀기 때문에 반대편이 깨지는데,
    # 그 반대편이 바로 지금 잘 되는 것들이다.
    #
    #   MUST     지금 맞히거나 맞혀야 하는 것.  회귀가 제일 비싸다
    #   HARD     우리 문서가 함정으로 박은 자리. 올릴 여지가 있다
    #   NEGATIVE 없다고 해야 정답.             정답률만 재면 지어내는 쪽이 이긴다
    TIERS = {
        "MUST": (["filing_date", "largest_deal", "section_num"], 0.40),
        "HARD": (["year_confusion", "correction_count", "superseded",
                  "unit_trap", "ambiguous_company"], 0.45),
        "NEGATIVE": (["out_of_range"], 0.15),
    }
    if args.amplify:
        # **많이 틀린 갈래를 증폭한다.** 그 갈래만 남기고 n 을 그리로 몰아준다.
        want = set(args.amplify.split(","))
        missing = want - set(pools)
        if missing:
            raise SystemExit("모르는 갈래: " + str(sorted(missing))
                             + " / 고를 수 있는 것: " + str(sorted(pools)))
        pools = {k: v for k, v in pools.items() if k in want}

    picked: list[dict] = []
    if args.amplify:
        per = max(1, args.n // len(pools))
        plan = {k: per for k in pools}
    else:
        plan = {}
        for tier, (kinds, share) in TIERS.items():
            kinds = [k for k in kinds if pools.get(k)]
            if not kinds:
                continue
            budget = max(len(kinds), round(args.n * share))
            base, rest = divmod(budget, len(kinds))
            for i, k in enumerate(kinds):
                plan[k] = base + (1 if i < rest else 0)

    tier_of = {k: t for t, (ks, _) in TIERS.items() for k in ks}
    for kind, pool in pools.items():
        take = rng.sample(pool, min(plan.get(kind, 0), len(pool)))
        for i, c in enumerate(take):
            c["id"] = f"{kind}-{i + 1:02d}"
            c["tier"] = tier_of.get(kind, "?")
        picked += take
        print(f"  [{tier_of.get(kind,'?'):<8}] {kind:<18} 후보 {len(pool):>4}  ->  {len(take)}문항")

    OUT.mkdir(parents=True, exist_ok=True)
    tag = f"_{args.amplify.replace(',', '-')}" if args.amplify else ""
    path = OUT / f"probe_set_seed{args.seed}_n{len(picked)}{tag}.json"
    path.write_text(json.dumps({"seed": args.seed, "cases": picked},
                               ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n  {len(picked)}문항을 {path} 에 썼다")
    print("  ★시드를 바꾸지 말 것★ — 처방 전후를 같은 문항으로 비교해야 한다.")


if __name__ == "__main__":
    main()
