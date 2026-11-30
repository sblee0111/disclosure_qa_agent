# 거래소공시(exchange) 정형성 분석 — 실측

2026-08-07. 1,469건 전량. 스크립트는 `analysis/b01~b03`. 산출물은 `data/interim/exchange.jsonl`.


## 결론

**exchange는 완전히 정형화돼 있다. 규칙 기반 파싱으로 100% 처리된다.**

- 파싱 실패 **0건** / 1,469건
- subtype이 **4종뿐** (major의 33종과 혼동하지 말 것)
- 핵심 필드 채움률 **89~100%**
- 정정 대비표 추출 **631/631 (100%)**, 대상 제출일 추출 **631/631 (100%)**

가장 먼저 만들 파서로 맞았다. 여기서 나온 `data/interim/exchange.jsonl` 1,469건이면 `query_events` 툴을 바로 붙일 수 있다.

## subtype 분포

| subtype | 건수 | 정정 포함 |
| --- | --- | --- |
| 단일판매공급계약체결 | 1,106 | |
| 투자판단관련주요경영사항 | 300 | |
| 신규시설투자등 | 43 | |
| 단일판매공급계약해지 | 20 | |
| **합계** | **1,469** | 631건(43%)이 정정 |

## 함정 ② 전량 확인

| 항목 | 결과 |
| --- | --- |
| `<meta charset="euc-kr">` 선언 | **1,469건 (100%)** |
| 실제 UTF-8 디코딩 성공 | **1,469건 (100%)** |

예외 없이 전부 거짓 선언이다. 반드시 이렇게 넘긴다.

```python
soup = BeautifulSoup(path.read_bytes().decode("utf-8"), "lxml")
```

## 구현 함정 — 정정 대비표 헤더 위치

문서당 `<table>` 개수가 정정 여부로 갈린다.

```
표 1개  809건   원본 공시
표 4개  592건   정정공시 (정정일자 / 정정메타+대비표 / 구분선 / 정정 후 본문)
표 5개   39건
표 2개   22건 · 표 3개 7건
```

**정정 대비표의 헤더 행이 표의 첫 행이 아니다.** 실측 구조:

```
table[1]
  [0] ['1. 정정관련 공시서류',      '단일판매ㆍ공급계약 체결']
  [1] ['2. 정정관련 공시서류제출일', '2025-07-28']      ← 원본 연결 키
  [2] ['3. 정정사유',              '계약상대방이 ... 동의']
  [3] ['4. 정정사항']                                  ← 안내 행
  [4] ['정정항목', '정정전', '정정후']                   ← 헤더가 5번째
  [5] ['3. 계약상대', '글로벌 대형기업', '테슬라(Tesla, Inc.)']
```

`trs[0]`만 보고 헤더를 찾으면 **전건 실패한다** (실제로 첫 구현에서 0% 나왔다). 표의 모든 행을 훑어 헤더 위치를 찾고, 그 앞은 라벨/값, 뒤는 대비표로 나눠 처리해야 한다.

그리고 정정공시의 **마지막 표가 정정이 반영된 완성본**이다. `is_latest` 대상 필드는 여기서 뽑으면 된다.

## 필드 채움률

`data/interim/exchange.jsonl` 기준.

**단일판매공급계약체결 (1,106건)**

| 필드 | 채움률 |
| --- | --- |
| base_amount (최근매출액) | 98% |
| counterparty (계약상대) | 95% |
| event_date (계약일자) | 94% |
| region (판매·공급지역) | 93% |
| amount (계약금액) · ratio (매출액대비%) | 92% |
| title (체결계약명) | 91% |
| period_start | 89% |
| period_end | 82% |
| reserved_reason (유보사유) | 11% |

**신규시설투자등 (43건)** — amount·base_amount·ratio·event_date·reason 전부 100%
**투자판단관련주요경영사항 (300건)** — title·event_date 100%, reason 99%
**단일판매공급계약해지 (20건)** — base_amount·counterparty·event_date·reason·note 100%

## 값 형식

- 금액: `22,764,764,160,000` 콤마 구분 정수. 최대 22.76조(삼성전자↔테슬라), 중앙값 3,938억
- 비율: `7.6` 소수. 범위 **0.28 ~ 477.68%**. 매출액의 4.7배짜리 수주도 있으니 상한을 가정하지 말 것
- 날짜: `2025-07-24` ISO. 정정 메타는 `2025-07-28`. major형은 `2024년 11월 18일` 표기라 파서를 공용으로 쓰려면 세 표기를 다 받아야 한다
- 빈 값은 `-` 로 채워져 있다. `None` 처리 필요

## 유보 → 정정 공개 패턴 (정정 처리가 왜 점수인가)

실제 사례다.

```
원본 20250728800035   계약상대: 글로벌 대형기업       (유보사유: 경영상 비밀유지)
정정 20250731800028   계약상대: 테슬라(Tesla, Inc.)
```

**원본만 보고 답하면 "글로벌 대형기업"이라고 답한다.** 계약상대를 묻는 질의에서 그대로 오답이다. exchange의 43%가 정정이고, 유보 후 공개 패턴이 그 중 상당수다.

평가 예시 질의에 계약 관련이 두 개 있다 — "계약 이후 해지된 계약이 존재하는가", "설비투자 규모가 더 큰 기업". 둘 다 여기서 답이 나온다.

## 확정한 스키마

```json
{
  "doc_id": "...", "rcept_no": "...", "rcept_dt": "20250728",
  "corp_code": "...", "corp_name": "...", "sector": "...",
  "doc_subtype": "단일판매공급계약체결", "is_correction": false,

  "title": "반도체 위탁생산 공급계약",
  "contract_type": "기타 판매ㆍ공급계약",
  "amount": 22764764160000,
  "base_amount": 300870903000000,
  "ratio": 7.6, "ratio_base": "매출액",
  "counterparty": "테슬라(Tesla, Inc.)", "counterparty_relation": null,
  "region": null,
  "period_start": "2025-07-24", "period_end": "2033-12-31",
  "event_date": "2025-07-26",
  "reason": null, "note": null,
  "reserved_until": null, "reserved_reason": "경영상 비밀유지",
  "large_corp": "해당",

  "correction_date": null, "correction_reason": null,
  "corrects_report_nm": null, "corrects_rcept_dt": null,
  "corrections": []
}
```

`ratio_base`를 두는 이유는 subtype마다 분모가 다르기 때문이다 — 계약은 `매출액대비(%)`, 시설투자는 `자기자본대비(%)`. 같은 `ratio` 필드에 담되 분모를 명시해야 비교 질의에서 틀리지 않는다.

## 다음 단계

1. `analysis/b03` 을 `preprocessing/02_parse_exchange.py` 로 옮긴다 — 로직은 그대로 쓸 수 있다
2. `corrects_rcept_dt` + `(corp_code, doc_group)` 으로 체인 구성 → `is_latest` 판정 ([analysis-corrections.md](analysis-corrections.md))
3. `query_events` 툴 연결 — 기업·유형·기간·금액 조건 조회
