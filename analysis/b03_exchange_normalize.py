"""거래소공시 1,469건을 typed field JSON 으로 정규화하고 채움률을 측정한다.

b02 결과: subtype 4종, 핵심 필드 커버리지 92~100%, 파싱 실패 0건.
여기서는 실제 스키마로 뽑아 숫자·날짜가 몇 %나 파싱되는지 본다.
그대로 preprocessing/02_parse_exchange.py 로 옮길 수 있는 형태로 짠다.
"""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from bs4 import BeautifulSoup

from _paths import INTERIM as INTERIM_DIR, corpus_root, setup_stdout

setup_stdout()

ROOT = corpus_root()
OUT = INTERIM_DIR / "exchange.jsonl"

NUM_PREFIX = re.compile(r"^\s*\d+\s*[.)]\s*")
DATE = re.compile(r"(20\d{2})\s*[-.년]\s*(\d{1,2})\s*[-.월]\s*(\d{1,2})")
AMOUNT = re.compile(r"^-?[\d,]+$")

# 라벨 -> 필드명. 번호 접두사를 뗀 정규화 라벨 기준.
FIELD_MAP = {
    "체결계약명": "title", "해지계약명": "title", "제목": "title",
    "판매ㆍ공급계약 구분": "contract_type", "판매ㆍ공급계약 해지 구분": "contract_type",
    "투자구분": "contract_type",
    "계약금액(원)": "amount", "해지금액(원)": "amount", "투자금액(원)": "amount",
    "최근매출액(원)": "base_amount", "자기자본(원)": "base_amount",
    "매출액대비(%)": "ratio", "자기자본대비(%)": "ratio",
    "계약상대": "counterparty", "회사와의 관계": "counterparty_relation",
    "판매ㆍ공급지역": "region", "투자대상": "region",
    "시작일": "period_start", "종료일": "period_end",
    "계약(수주)일자": "event_date", "해지일자": "event_date",
    "이사회결의일(결정일)": "event_date",
    "이사회결의일(결정일) 또는 사실확인일": "event_date",
    "사실발생(확인)일": "event_date", "결정일": "event_date",
    "해지 주요사유": "reason", "투자목적": "reason", "주요내용": "reason",
    "유보기한": "reserved_until", "유보사유": "reserved_reason",
    "대규모법인여부": "large_corp",
    "기타 투자판단과 관련한 중요사항": "note",
    "정정일자": "correction_date",
    "정정사유": "correction_reason",
    "정정관련 공시서류": "corrects_report_nm",
    "정정관련 공시서류제출일": "corrects_rcept_dt",
}
RATIO_BASE = {"매출액대비(%)": "매출액", "자기자본대비(%)": "자기자본"}


def norm_label(s: str) -> str:
    return NUM_PREFIX.sub("", " ".join(s.split())).lstrip("- ").strip()


def to_date(v):
    m = DATE.search(v or "")
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None


def to_int(v):
    v = (v or "").strip()
    return int(v.replace(",", "")) if AMOUNT.match(v) else None


def to_float(v):
    try:
        return float((v or "").replace(",", "").strip())
    except ValueError:
        return None


def parse(path: Path, meta: dict) -> dict:
    # exchange 는 meta charset 이 euc-kr 로 거짓 선언돼 있다. 바이트를 UTF-8 로 먼저 디코딩한다.
    soup = BeautifulSoup(path.read_bytes().decode("utf-8"), "lxml")

    rec = {
        "doc_id": meta["doc_id"], "rcept_no": meta["rcept_no"], "rcept_dt": meta["rcept_dt"],
        "corp_code": meta["corp_code"], "corp_name": meta["corp_name"], "sector": meta["sector"],
        "doc_subtype": meta["doc_subtype"], "is_correction": meta.get("is_correction", False),
        "corrections": [],
    }
    for f in ("title", "contract_type", "amount", "base_amount", "ratio", "ratio_base",
              "counterparty", "counterparty_relation", "region", "period_start", "period_end",
              "event_date", "reason", "reserved_until", "reserved_reason", "large_corp", "note",
              "correction_date", "correction_reason", "corrects_report_nm", "corrects_rcept_dt"):
        rec.setdefault(f, None)

    for t in soup.find_all("table"):
        trs = [[" ".join(c.get_text(" ", strip=True).split()) for c in tr.find_all(["td", "th"])]
               for tr in t.find_all("tr")]

        # 정정 대비표는 (정정항목 | 정정전 | 정정후) 3열이고, 헤더가 표의 첫 행이 아니다.
        # 실측: '4. 정정사항' 안내 행 뒤 5번째 행에 헤더가 온다. 그래서 전 행을 훑는다.
        head_i = next(
            (i for i, cells in enumerate(trs)
             if any("정정전" in c for c in cells) and any("정정후" in c for c in cells)),
            None,
        )
        if head_i is not None:
            for cells in trs[head_i + 1:]:
                if len(cells) >= 3:
                    rec["corrections"].append(
                        {"item": norm_label(cells[0]), "before": cells[-2], "after": cells[-1]}
                    )
            trs = trs[:head_i]  # 헤더 앞쪽은 정정 메타(대상 서류·제출일·사유)라 계속 처리한다

        for cells in trs:
            cells = [c for c in cells if c]
            if len(cells) < 2:
                continue
            raw_label, value = cells[-2], cells[-1]
            label = norm_label(raw_label)
            field = FIELD_MAP.get(label)
            if not field or value in ("-", ""):
                continue
            if field == "amount" or field == "base_amount":
                rec[field] = to_int(value)
            elif field == "ratio":
                rec[field] = to_float(value)
                rec["ratio_base"] = RATIO_BASE.get(label)
            elif field in ("period_start", "period_end", "event_date", "correction_date", "corrects_rcept_dt"):
                rec[field] = to_date(value)
            elif rec.get(field) is None:
                rec[field] = value
    return rec


rows = [json.loads(l) for l in (ROOT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
ex = [r for r in rows if r["doc_group"] == "exchange"]

records, errors = [], []
for r in ex:
    files = sorted((ROOT / r["file_path"]).glob("*"))
    if not files:
        errors.append((r["doc_id"], "파일 없음"))
        continue
    try:
        records.append(parse(files[0], r))
    except Exception as e:
        errors.append((r["doc_id"], f"{type(e).__name__}: {e}"))

OUT.parent.mkdir(parents=True, exist_ok=True)
with OUT.open("w", encoding="utf-8") as fh:
    for rec in records:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

print(f"정규화 {len(records)}건 / 실패 {len(errors)}건 -> {OUT}")
for e in errors[:5]:
    print(f"  {e}")

print("\n=== subtype 별 필드 채움률 ===")
by_sub = defaultdict(list)
for rec in records:
    by_sub[rec["doc_subtype"]].append(rec)

FIELDS = ["title", "amount", "base_amount", "ratio", "counterparty", "region",
          "period_start", "period_end", "event_date", "reason", "reserved_reason", "note"]
for sub, recs in sorted(by_sub.items(), key=lambda kv: -len(kv[1])):
    print(f"\n--- {sub}  ({len(recs)}건) ---")
    for f in FIELDS:
        n = sum(1 for r in recs if r.get(f) not in (None, ""))
        if n:
            print(f"   {n/len(recs):>5.0%}  {f}")

print("\n=== 정정 대비표 추출 ===")
c = [r for r in records if r["is_correction"]]
withdiff = [r for r in c if r["corrections"]]
print(f"  정정공시 {len(c)}건 중 대비표 추출 성공 {len(withdiff)}건 ({len(withdiff)/len(c):.0%})")
print(f"  대상 제출일(corrects_rcept_dt) 추출: {sum(1 for r in c if r['corrects_rcept_dt'])}건")
for r in withdiff[:2]:
    print(f"    {r['corp_name']} {r['rcept_no']} <- {r['corrects_rcept_dt']}")
    for d in r["corrections"][:2]:
        print(f"       {d['item'][:24]} : {d['before'][:28]} -> {d['after'][:28]}")

print("\n=== 금액 파싱 검증 ===")
amts = [r["amount"] for r in records if r["amount"] is not None]
print(f"  amount 파싱 성공 {len(amts)}건, 최대 {max(amts):,}원, 중앙값 {sorted(amts)[len(amts)//2]:,}원")
ratios = [r["ratio"] for r in records if r["ratio"] is not None]
print(f"  ratio 파싱 성공 {len(ratios)}건, 범위 {min(ratios)} ~ {max(ratios)}")
