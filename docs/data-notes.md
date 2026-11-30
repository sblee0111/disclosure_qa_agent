# 코퍼스 구조와 함정

수치는 전부 실측했다 (2026-08-07, 로컬 Windows에서 4,204건 전량 조인 검증 통과).

## 구조

조인 키는 `corp_name`(DART 공식 법인명) = `raw/{doc_group}/` 하위 폴더명.

| 층 | 파일 | 내용 |
| --- | --- | --- |
| 기업 마스터 | `universe.csv` / `.xlsx` | 70개사 × 17컬럼. KOSPI 61 / KOSDAQ 9. 업종 8 > 섹터 20 |
| 문서 메타 | `manifest.jsonl` | 4,204건, 1문서 1행, 19필드 |
| 공시 원문 | `raw/` | 4,902 파일 (XML 4,616 / list JSON 280 / PDF 3 / HTML 3), 5.18 GiB |

통용명 ≠ 법인명: 현대차→현대자동차, KT→케이티, 엔씨소프트→NC, LIG넥스원→LIG디펜스앤에어로스페이스. `resolve_company` 툴이 필요한 이유다.

`manifest.jsonl` 19필드:
`doc_id`, `corp_code`, `corp_name`, `listed_name`, `stock_code`, `industry`, `sector`, `doc_group`, `doc_subtype`, `report_nm`, `is_correction`, `rcept_no`, `rcept_dt`, `flr_nm`, `base_year`, `base_month`, `file_path`, `file_format`, `n_files`

## 문서 4종

| 그룹 | 건수 | 용량 | 실제 형식 | 내용 |
| --- | --- | --- | --- | --- |
| `periodic` | 1,054 | 5,304 MB | DART XML | 사업 291 / 반기 234 / 분기 529 |
| `major` | 598 | 22.9 MB | DART XML | 주요사항보고서 **28종**(실측) |
| `exchange` | 1,469 | 19.2 MB | **HTML** | 거래소공시 |
| `holding` | 1,083 | 220 MB | DART XML | 5% 대량보유보고 |

- **periodic**: 본문 XML의 `<TITLE>` 계층이 목차다. 문서당 `<SECTION>` 평균 53개 / `<TITLE>` 평균 109개. **절대 경로는 문서마다 흔들리므로 `AASSOCNOTE`(표준 서식 ID 58종)를 앵커로 쓸 것** → [analysis-periodic.md](analysis-periodic.md). **값은 `<TD>`가 아니라 `<TE>`/`<TU>`에 있고, `AUNIT`은 단위가 아니라 193종의 필드 코드다** → [analysis-tables.md](analysis-tables.md). 사업보고서 291건 중 205건이 본문+감사보고서+연결감사보고서 3파일 세트, 80건 1파일, 6건 2파일.
- **major**: 자기주식처분 157 / 자기주식취득 91 / 상각형조건부자본증권발행 71 / 신탁계약 체결·해지 90 / 유상증자 54 / 합병 23 / 전환사채 22 등.
- **exchange**: 공급계약체결 1,106 / 해지 20 / 신규시설투자 43 / 투자판단관련 300. 계약금액·최근매출액·매출액대비%·계약상대·계약기간이 정형 표라 typed field 추출이 쉽다.
- **holding**: 제출인 상위 국민연금공단 290, 삼성물산 80, 에코프로 79.

각 기업 폴더에 유형별 `list_A/B001/I/D.json`(DART list API 원본)이 포함돼 있다.

정정공시 **1,004건 (23.9%)** — 원본과 병행 수집, `is_correction`으로 구분.
기업별 문서 수: 셀트리온 200건(최다) ~ 세아베스틸지주 18건(최소). 0은 결측이 아니라 해당 이벤트가 없다는 뜻이다.

## 텍스트 실측 — 임베딩 물량 산정용

표본 40개씩 뽑아 태그를 제거하고 글자 수를 셌다.

| 그룹 | 원본 | 텍스트 비율 | 텍스트 |
| --- | --- | --- | --- |
| periodic | 5.29GB | 6.4% | 338M자 |
| holding | 0.22GB | 7.3% | 16M자 |
| major | 0.02GB | 12.9% | 3M자 |
| exchange | 0.02GB | 17.4% | 3M자 |
| **합계** | **5.55GB** | | **약 3.60억 자**(전수) |

**정기공시 XML은 내용이 6.7%뿐**이고 나머지 93%가 태그·속성·서식이다. 그리고 텍스트의 **94%가 periodic 하나**에 몰려 있다.

한국어 1토큰 ≈ 1.5자로 잡으면 **약 2.4억 토큰**. 임베딩 비용 산정은 [budget.md](budget.md) 참고.

---

# 함정 5가지

## ① 한글 경로가 NFD — **`preprocessing/00_extract.py`가 이미 처리함**

배포된 `3.공시.zip`은 **엔트리 9,398개가 전부 NFD**다 (자모 분해형). 최상위 폴더명 `3.공시` 자체에 한글이 들어 있어 모든 경로가 해당된다. 반면 `manifest.jsonl`의 `corp_name`·`file_path` 4,204건과 `universe.csv` 70건은 **전부 NFC**다.

정규화 없이 매칭하면 **예외 없이 조용히 빈 결과**가 나온다.

배포 서버(Ubuntu 24.04)에서 직접 재현한 결과 — 정규화를 생략하고 추출한 뒤 manifest의 NFC 경로로 조회하면:

```
삼성전자  exists=False   raw/periodic/삼성전자/20230515002335_quarter_2023_03
삼성전자  exists=False   raw/periodic/삼성전자/20230814002534_half_2023_06
삼성전자  exists=False   raw/periodic/삼성전자/20231114002109_quarter_2023_09

디스크에 만들어진 이름:  '3.공시' NFD=True / 'corpus' NFD=False / '삼성전자' NFD=True
```

`00_extract.py`의 NFC 정규화를 거치면 조인 실패 0건이 된다 (`01_verify.py`로 확인).

`00_extract.py`가 압축 해제 시점에 경로를 NFC로 통일하므로 이후 코드는 정규화를 신경 쓰지 않아도 된다. 코드 곳곳에 `normalize()`를 뿌리는 방식은 하나만 빠뜨려도 또 조용히 실패하므로 쓰지 않는다.

> **로컬에서는 재현되지 않는다.** 맥은 파일시스템이 NFC/NFD 차이를 흡수하고 Windows도 넘어가는 경우가 있어 **리눅스 서버에서만 검색 결과가 빈다.** 최종 검증은 반드시 배포 서버에서 한다.
>
> 실제로 프로젝트 셋업 중 Windows 셸에서 `ls Downloads/*공시*`가 매칭에 실패했다 — 셸은 NFC 바이트를 보내는데 디렉터리 엔트리는 NFD였다.

## ② exchange의 charset 오선언

거래소공시 1,469건 **전부** `<meta charset="euc-kr">`로 선언돼 있으나 **실제 바이트는 UTF-8**이다 (1,469건 전부 UTF-8 디코딩 성공). meta를 신뢰하는 파서(BeautifulSoup 기본 동작 등)에 그대로 넣으면 전량 깨진다.

```python
# 안 됨 — meta 의 euc-kr 선언을 따라가서 깨진다
soup = BeautifulSoup(path.read_bytes(), "lxml")

# 됨 — 바이트를 UTF-8 로 먼저 디코딩해서 문자열로 넘긴다
soup = BeautifulSoup(path.read_bytes().decode("utf-8"), "lxml")
```

## ③ 확장자와 실제 형식 불일치

전부 `.xml` 확장자지만 exchange 1,469건만 내용이 HTML, 나머지 3,147건이 DART XML이다. 파서를 `doc_group`으로 분기해야 한다. 확장자를 믿으면 안 된다.

## ④ 접수일 범위가 그룹마다 다름

| 그룹 | rcept_dt 범위 (실측) |
| --- | --- |
| periodic | 2023-05-12 ~ **2026-06-19** |
| major | 2023-01-02 ~ 2026-03-30 |
| exchange | 2023-01-02 ~ 2026-03-31 |
| holding | 2023-01-02 ~ 2026-03-31 |

periodic만 6월까지 가는 이유는 2026년 1분기 보고서가 5월에 접수되기 때문이다(78건 해당).

**접수일로 일괄 필터링하면 2026년 1분기 정기공시가 통째로 날아간다.** 회계연도 질의는 `rcept_dt`가 아니라 `base_year`/`base_month`로 필터할 것.

## ⑤ 컨텍스트 한계

최대 단일 XML이 삼성생명 사업보고서 **32.2MB**다. 원문을 통째로 LLM에 넣을 수 없다. 코드로 파싱해 필요한 섹션만 뽑는 구조가 필수다.
