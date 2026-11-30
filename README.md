# nowork-yespay-agent — 공시 Agent (제10회 미래에셋증권 AI Festival, 2026)

공시 코퍼스(4,204건) 기반 질의응답 API 서버. LLM은 HyperCLOVA X(Clova Studio)만 사용.

## 먼저 볼 것

| | |
| --- | --- |
| **평가 엔드포인트** | `http://<SERVER_IP>/answer` — **HTTP** · 경로 `/answer` 고정. `HTTPS` 를 쓰려면 반드시 `https://<SERVER_HOST>/answer`(**IP 로는 TLS 가 거부된다**) |
| **기술 제안서** | [docs/proposal.md](docs/proposal.md) — 설계 · 실측 · **한계** |
| **실측 요약** | 혼합 축 정답 `12.5%` → **`42~58%`** · 파서 값 채택률 `14.3%` → **`92.9%`**(정답률 아님) · `40009` 사망 `20/30` → **`0/30`**(`p = 1.4e-08`) |
| **재현** | `analysis/check_display.py` · `v08_death_family_test.py` · `v09_proposal_pcheck.py` · `v10_ab_recount.py` — **모두 `data/agent.db` 가 필요하다**(각 파일 머리말 참조) |
| **회차 로그** | `analysis/_out/` (원시) · `analysis/evidence/` (판정 근거) |

**수를 인용할 때는 정의를 같이 본다** — `파서 값 채택률` 은 *"모델이 파서 값을
답변에 담았나"* 이고 **정답률이 아니다.** `혼합 축` 은 `r1` 사람 채점이며
`M04`·`M08` 은 **앞절 미검증**이다. 근거는 전부
[analysis/evidence/measure_abcd_20260905.md](analysis/evidence/measure_abcd_20260905.md).

## 구조

```
preprocessing/   # 코퍼스 전처리 (00_extract부터 번호 순서대로 실행)
app/             # FastAPI 서버 + 에이전트 + 툴
tests/           # 테스트 질의셋 및 회귀 테스트
docs/            # 기술 제안서 초안, 스키마 문서
data/            # (git 제외) 압축 해제된 코퍼스와 SQLite DB
```

## 환경 구성

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # CLOVA_API_KEY 입력
```

## 문서

| 문서 | 내용 |
| --- | --- |
| **[docs/proposal.md](docs/proposal.md)** | **★기술 제안서 (제출물)★** — 설계 · 실측 · 한계. `§7.3` 에 처방별 채택·기각 근거가 있다 |
| [docs/competition-brief.md](docs/competition-brief.md) | 과제 정의, 규칙, 평가지표 7개, 참고 질의 6개, 제출 요건, 일정 |
| [docs/data-notes.md](docs/data-notes.md) | 코퍼스 구조와 **함정 5가지** — 파서 쓰기 전에 읽을 것 |
| [docs/architecture.md](docs/architecture.md) | 코드/LLM 역할 분담, 레퍼런스 툴 7개, 정정공시, 검색 전략 |
| [docs/infra.md](docs/infra.md) | NCP 배포 서버 구성·접속 방법·운영 규칙 |
| [docs/budget.md](docs/budget.md) | 크레딧 30만원 배분 — 실측 단가와 예상 지출 |
| [docs/open-questions.md](docs/open-questions.md) | 자료가 충돌하거나 근거가 없는 미확인 항목 |
| **[docs/ownership.md](docs/ownership.md)** | **작업 분담 · 경계 항목 · 선행 조건** |
| **[docs/agent-policy.md](docs/agent-policy.md)** | **에이전트 정책 (공동 문서) — 폴백·한계고지·인용·안전성** |
| **[docs/analysis-method.md](docs/analysis-method.md)** | **분석 환경·실행법·밟은 함정 10가지 — 파서 짜기 전에 읽을 것** |
| [docs/analysis-corrections.md](docs/analysis-corrections.md) | 정정 1,004건 연결 구조 — 제출일로 연결, 31%는 원본이 코퍼스 밖 |
| [docs/analysis-exchange.md](docs/analysis-exchange.md) | 거래소 1,469건 — 4 subtype, 정규화 완료 |
| [docs/analysis-periodic.md](docs/analysis-periodic.md) | 정기 1,051건 목차 — `AASSOCNOTE` 앵커 + `TITLE` 상대경로 |
| [docs/analysis-tables.md](docs/analysis-tables.md) | 표 140만개 — 단위 394종, 값은 `<TE>`/`<TU>` |
| [docs/analysis-major-holding.md](docs/analysis-major-holding.md) | major 598 + holding 1,083 — 28종, 개인정보 마스킹 필요 |
| [docs/analysis-goldset.md](docs/analysis-goldset.md) | 참고 질의 6종 실제 풀이 — 툴 역산, 골드셋 초안 |
| [docs/audit-2026-08-07.md](docs/audit-2026-08-07.md) | 표본 수치 전수 재검증 — 9개 수정 |
| [analysis/](analysis/) | 실측 분석 스크립트 48개 — 세는 규칙은 `ls analysis/*.py` 에서 공용 헬퍼 `_paths.py` 를 뺀 수다 (2026-09-04 실측) |
| [tests/goldset.yaml](tests/goldset.yaml) | 회귀 테스트 골드셋 — 확정 정답 7건(함정 5건) |
| **[preprocessing/schema.sql](preprocessing/schema.sql)** | **DB 스키마 — A·B 경계 계약. 변경은 단독 PR** |
| [preprocessing/lib/text.py](preprocessing/lib/text.py) | 문자열 정규화 공용 함수 — 양쪽 파서가 같은 규칙을 쓴다 |
| docs/refs/ | 주최 측 원본 자료 (과제소개 PDF, 코퍼스 README, data_filter, universe.csv) — 공개 저장소에는 넣지 않음 |

## 전처리

```bash
# 1. 배포 zip을 NFC 파일명으로 압축 해제 (NFD 자모분리 문제 해결 지점)
#    zip 내부 구조와 무관하게 항상 data/corpus/ 로 표준화된다
python preprocessing/00_extract.py 3.공시.zip data/

# 2. manifest / universe 와 조인해 검증 (리눅스에서 반드시 한 번)
python preprocessing/01_verify.py data/
```

```bash
# 3. DB 생성 + companies / company_aliases / documents 적재
python preprocessing/10_build_db.py
python preprocessing/10_build_db.py --verify   # 적재 없이 검사만
```

`documents` 는 `list_filings` 의 입력이라 파서보다 먼저 돌린다.

**확정 경로 레이아웃** — 모든 스크립트가 이 위치를 가정한다.

```
data/corpus/
    manifest.jsonl   universe.csv   universe.xlsx
    raw/{periodic,major,exchange,holding}/...
```

코퍼스를 다른 곳에 두려면 `CORPUS_DIR` 환경변수로 지정한다 (`analysis/_paths.py`).

`01_verify.py` 통과 시 출력 (2026-08-07 실측):

```
manifest.jsonl: 4204 rows
  file_path 존재하지 않음: 0
  doc_group: {'periodic': 1054, 'major': 598, 'exchange': 1469, 'holding': 1083}
  정정공시(is_correction=true): 1004 (23.9%)
    periodic  rcept_dt 20230512 ~ 20260619
universe.csv: 70 companies
  raw/ 하위 폴더와 매칭 실패: 0
파일시스템에 남은 non-NFC 경로: 0
검증 통과: 조인 실패 0건
```

조인이 깨져도 예외가 나지 않고 **결과 0건**이 나온다. 그래서 명시적으로 센다.
NFD 문제는 Windows/macOS에서는 재현되지 않으므로 **배포 서버에서 반드시 한 번** 돌릴 것.

```bash
# 4. 파서 — 10 다음, 06 앞
python preprocessing/02_parse_exchange.py  # 거래소공시 1,469건
python preprocessing/03_parse_major.py     # 주요사항보고서 598건
python preprocessing/04_parse_holding.py   # 지분공시 1,083건
python preprocessing/05_parse_periodic.py  # 정기공시 청킹

# 5. BM25 인덱스 — chunks 를 읽는다
python preprocessing/11_build_index.py

# 6. 정정 체인 + is_latest — 반드시 마지막
python preprocessing/06_corrections.py
```

**`06` 이 마지막이어야 한다.** 파서만 다시 돌리면 체인과 `is_latest` 가 옛 값으로 남는다.

산출물 크기·업로드 링크·재현 조건(플랫폼별 `libxml2` 차이 포함)은
[docs/submission.md](docs/submission.md) §4 가 정본이다.

## 평가용 API End-point

```
http://<SERVER_IP>/answer
```

### 요청 스키마

| 파라미터 | 타입 | 필수 | 설명 |
| --- | --- | --- | --- |
| `question_id` | string | 아니오 | 문항 식별자. 응답에 그대로 되돌린다. 안 보내면 빈 문자열 |
| `question` | string | 예 | 질의 원문. 빈 문자열도 **200** 으로 답한다 |

메서드는 `GET`, 인증 헤더 없음, 표준 포트. 쿼리스트링은 UTF-8 퍼센트 인코딩이다.

### 응답 스키마

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| `question_id` | string | 요청의 `question_id` 를 그대로 |
| `question` | string | 요청의 `question` 을 그대로 |
| `retrieved_context` | string | 근거로 쓴 도구 결과 (JSON 직렬화). 합계 32,000자 유계 |
| `think_trace` | string | 도구 호출 순서와 결과 요약 |
| `answer` | string | 최종 답변. 근거 접수번호는 코드가 붙인다 |

**다섯 필드 전부 string 이고 어떤 경우에도 `null` 이 아니다** — 주최 측 요구이고
`tests/test_api_contract.py` 가 고정한다. **HTTP 상태는 항상 200 이다.**

> 주최 측 요건: **End-point 주소는 README.md 에 명시(필수)**. 경로는 `/answer` 고정,
> 인증 헤더 없음, 표준 포트. (2026-08-12 공지)

```bash
curl -G "http://<SERVER_IP>/answer" \
  --data-urlencode "question_id=Q-001" \
  --data-urlencode "question=LG에너지솔루션이 체결한 계약 중 해지된 것이 있는가?"
```

응답은 `application/json; charset=utf-8`, **5개 필드 전부 string** 이다.

```json
{
  "question_id": "Q-001",
  "question": "평가 질의 원문",
  "retrieved_context": "답변 생성에 참고한 검색 문서",
  "think_trace": "사고·추론·도구 사용 과정",
  "answer": "최종 생성 답변"
}
```

**HTTP 로 제출한다.** 공지가 HTTP 를 기본으로 하고 self-signed 도 무방하다고 해서
HTTPS 는 필수가 아니다. 443 도 살아 있지만(Let's Encrypt, 2026-11-09 만료) 제출은
위 HTTP 주소다 — 공지의 기본값이고 예시 코드도 같은 형태다.

**방화벽은 `0.0.0.0/0` 으로 둔다.** 발신 IP 대역 허용은 "희망하실 경우" 라 선택이고,
대역 공지가 배포 이후에 나오면 그때 ACG 를 건드려야 한다. 지금 구성이 요건
("Public 망에서 접근 가능") 을 이미 만족한다.

| 요건 | 상태 |
| --- | --- |
| 경로 `/answer` 고정 | `app/main.py` |
| 5필드 전부 string | `tests/test_api_contract.py` 가 고정 |
| `application/json` | `media_type="application/json; charset=utf-8"` |
| 타임아웃 300초 | 우리 상한 240초 + nginx `proxy_read_timeout 300s` |
| 5xx 시 재시도 2회 | 5xx 를 내지 않는 설계 — 실패도 200 + 한계 고지 |
| 재부팅 후 자동 기동 | systemd `Restart=always` |

**필드 길이.** 공지가 "극단적으로 길면 초과분은 반영되지 않을 수 있다" 고 했다.
`retrieved_context` 는 **합계 32,000자로 유계**다 (`app/agent.py` 의
`CONTEXT_BUDGET`). 툴 호출마다 4,000자로 자르던 것을 바꿨다 — 그러면
`read_section` 처럼 원문을 돌려주는 도구가 **항상** 잘려 심사자가 근거를 못 본다.
예산이 모자라면 **앞쪽을 버리고** 그 사실을 문면에 남긴다. 골드셋 실측은
364 ~ 8,719자다.

배포·운영 절차는 [deploy/README.md](deploy/README.md).

## 규칙 요약 (팀 내부 리마인드)

- LLM: HyperCLOVA X만 — 전처리 포함 다른 LLM 호출 금지 (소스코드 전체 제출됨)
- 데이터: 제공 코퍼스만 — 외부 API 실시간 호출 금지
- 마감 09.06 이후 push·배포 변경 시 실격
