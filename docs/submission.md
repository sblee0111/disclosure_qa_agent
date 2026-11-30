# 제출물

마감 **2026-09-06 23:59 (KST)**. 채널은 주최 측 GitHub Organization 의 Private Repository.

## 제출 절차 — **한 자리에 모은다**

| | |
| --- | --- |
| **어디로** | `submit` = `miraeasset-aifestival-2026-dart/dis-130` · `main` |
| **무엇을** | `origin/main` 전체 — `docs/` · `analysis/evidence/` · **`analysis/_out/`** 포함. `data/` · `*.db` 는 `.gitignore`(전처리 산출물은 **Object Storage 링크**) |
| **어떻게** | `git push submit main` — **fast-forward · `--force` 불필요**. `--dry-run` 으로 먼저 확인 |
| **누가** | **A** |
| **언제** | `09-05` 1차 완료(`fa86cb7`) · **`09-06 18:00` 까지 최종** |
| **확인** | `fetch` 후 **`git diff --stat origin/main submit/main` 가 `0`** |
| **이력** | **전체 이력** · `squash`·`force` 아님 · 첫 커밋 `2026-08-07`. **★커밋 수는 안 적는다★** — 표를 고치면 커밋이 하나 더 생기고, 그걸 push 하면 수가 또 늘어 **표가 항상 하나 작다.** `squash` 가 아님은 **첫 커밋 날짜 + 조상 관계**로 보이고, 수가 필요하면 `git rev-list --count` 로 언제든 센다 |

> **★정정 (2026-09-06) — 폼이 실재했다★**
>
> 어제 여기 *"제출 = `push` 다. **별도 폼은 근거가 없다**"* 라고 적었다.
> **틀렸다.** 「Endpoint URL 주소 제출(공시 주제)」 구글 폼이 있었고 **`09-06`
> 에 제출했다.**
>
> **주최 공지 문면에 없다는 것과 존재하지 않는다는 것을 붙여 썼다.**
> 공지는 `push` 를 말했고, 폼은 별도 경로였다. **`push` 가 제출인 것은 맞지만
> 그것만이 제출인 것은 아니었다.**
>
> **★제출물은 넷이 아니라 다섯이다★** — 아래 표에 `5` 를 더했다.

> **참고 — 주최 공지 원문** (2026-09-05 확인).
>
> 주최 공지 문면은 ***"위 제출 기한 내 깃헙을 통해 과제 제출(push)을 완료해
> 주시기 바랍니다"*** 다. **저장소 어디에도 별도 제출 폼의 근거가 없다** —
> 우리 캘린더에 *"제출 폼"* 이라고 적혀 있던 것은 **출처가 없는 문면이었다.**
>
> ```
> ★09-06 23:59 까지 main 에 push★  ->  그것이 제출이다
> 그 뒤 커밋·푸시  ->  ★"제출 결과 수정" 으로 실격 소지★
> ```
>
> **★그 뒤 `09-06` 에 「Endpoint URL 주소 제출(공시 주제)」 폼이 열렸고
> 제출했다★** — 위 정정(`:17`)과 제출물 표 `5`행 참조. **위 문단은 `09-05`
> 시점의 판단이다.**

**마감 이후 커밋·push·서버 배포 변경은 실격이다.** 배포를 먼저 끝내고
**★`09-11 15:00` 까지 켜둔다★** — 수집 구간(`09.07 10:00 ~ 09.11 15:00`, 2026-09-04 공지).
단 장애 복구 목적의 재기동은 실격이 아니다(2026-08-11 확인).

## 4종

| # | 항목 | 위치 | 상태 |
| --- | --- | --- | --- |
| 1 | 소스코드 + 재현 가능한 환경 정보 | 저장소 전체 + `requirements.txt` + [../deploy/README.md](../deploy/README.md) | **✅ `09-06 23:59` push 가 제출** (아래) |
| 2 | 기술 제안서 | [docs/proposal.md](proposal.md) | **✅ `09-05` 실측까지 반영** — §7.3 갱신 완료 |
| 3 | 평가용 API 정보 (엔드포인트 + 스키마 명세) | 아래 | **✅ 확정** — 엔드포인트 `HTTP`(2026-08-12 공지) · 스키마 표 `README.md`(2026-08-25) |
| 4 | **전처리 산출물** | Object Storage 링크 (아래) | ✅ **업로드 완료** (2026-08-25) |
| 5 | **Endpoint URL 폼** — 「Endpoint URL 주소 제출(공시 주제)」 | `http://<SERVER_IP>/answer` | ✅ **제출 완료** (2026-09-06) |

**Dockerfile 은 필수가 아니다**(2026-08-11 확인). `requirements.txt` 와 배포 문서로
재현 정보를 대신한다.

## 3. 평가용 API

**HTTP 로 제출한다** (2026-08-12 공지로 확정. `open-questions` #2).

> **★`09-06` 제출 직전 실측★**
>
> ```
> http://<SERVER_IP>/answer              ★200 · 3.9초 · 5필드 전부 str★
> http://<SERVER_IP>/health              ★200 · 0.05초★
> https://<SERVER_HOST>/health    200
> ★https://<SERVER_IP>/health★           ★000 — TLS 거부★  (인증서 이름 불일치)
> ```
>
> **`HTTPS` 를 IP 로 내면 평가 호출이 전부 실패한다.** 폼에는
> **`http://<SERVER_IP>/answer`** 를 냈다.
>
> **★서버 재기동 뒤 재측정★** (`09-06 01:51` 부팅 · agent `01:51:17` 자동 기동 —
> **세 번째 실측**).
>
> ```
> /health 외부                    ★200 · 0.04초★
> /answer  curl · 5회             ★5/5 200★ · 2.3~3.4초
> /answer  Python UTF-8 · 3문항   ★3/3 200★ · 5.4 · 7.9 · 12.2초 · 5필드 전부 str
>                                 답변에 ★근거 접수번호까지★ 붙는다
> ```
>
> **★`000` 은 재현되지 않았다★** — 같은 형태로 `5`회를 쳐도 전부 `200` 이다.
> 어제 그 한 번을 **`"cp949 함정"` 이라고 단정한 것은 손에 있던 설명에 갖다
> 붙인 것**이었다. `cp949` 바이트는 실제로 서버에 가지만(`-v` 로 확인)
> **서버는 `200` 을 내고 모델이 `"한글이 포함되어 있는지 확인해주세요"` 로
> 답한다.** **원인 미상으로 남긴다.**
공지가 HTTP 를 기본으로 하고 self-signed 도 무방하다고 했다. HTTPS 도 살려 두지만
그건 예비이고 제출 주소가 아니다 — `README.md` 와 같은 문장이다.

```
GET http://<SERVER_IP>/answer?question_id={id}&question={질의}
GET https://<SERVER_HOST>/answer?question_id={id}&question={질의}
```

> **호스트명과 프로토콜은 짝이다. 섞어 쓰면 안 된다.**
> `https://<SERVER_IP>` 로 접근하면 인증서 이름이 안 맞아 **TLS 핸드셰이크에서 거부된다**
> (실측 확인). HTTPS 로 제출하기로 하면 반드시 `<SERVER_HOST>` 이름을 쓴다.

HTTPS 는 Let's Encrypt 정식 인증서다(만료 2026-11-09).

> **★확정됐다★ (2026-09-04 공지). 세 값은 층위가 다르고 대립이 아니다.**
>
>     ★09.07(월) 10:00 ~ 09.11(금) 15:00★   ★서버 가동 구간 — 확정★
>                     전에는 "09.07~09.20 중 주제별 최대 1주, 일자는 별도 공지"
>                     였다 (open-questions #1, 2026-08-12). ★그 공지가 나왔다★
>     ~ 09.30         **예선 평가 기간** (과제소개자료 3p). 서버 가동 구간이 아니다
>
> **★2주를 켜둘 필요가 없어졌다★** — `budget.md` 가 `360h` 로 잡아뒀는데
> 실제 구간은 **약 `125h`** 다. 09-30 까지 켜둘 필요는 없다 — 그건 평가
> 일정이지 가동 요구가 아니다.
>
> **★그 대신 5일이 무인 구간이 된다★.** `09-06 23:59` 이후 손을 못 대므로
> **재부팅이 나도 서비스가 자동으로 떠야 한다.** `deploy.sh --check` 가
> `systemctl is-enabled` 를 **종료 코드에 물린다**(2026-09-04) — 전에는
> 화면에만 찍혀 `disabled` 여도 초록불이 나갔다.
자체서명이 아니므로 평가 서버가 거부할 이유가 없다. 도메인은 사지 않았다 —
`sslip.io` 가 IP 를 호스트명으로 풀어준다.

공지가 09-06 이후에 나와도 대응된다. **그게 지금 미리 발급한 이유다** —
마감 이후 배포 변경은 실격이라 그때는 손을 못 댄다.

응답은 **모든 항목이 string** 이다(주최 측 요구). `tests/test_api_contract.py` 가 고정한다.

```json
{
  "question_id": "Q-001",
  "question": "삼성전자가 체결한 계약 중 금액이 가장 큰 것은?",
  "retrieved_context": "툴이 돌려준 근거 원문 (JSON 직렬화)",
  "think_trace": "[1] query_events({...}) -> ok=True total=1\n[2] 도구 호출 없음 — 답변 생성",
  "answer": "삼성전자가 체결한 계약 중 금액이 가장 큰 것은 ... (근거: 접수번호 20250731800028)"
}
```

| 항목 | 확인된 조건 (2026-08-11) |
| --- | --- |
| 호출 방식 | sequential. 동시 요청 없음 |
| 타임아웃 | 300초 (우리 상한은 240초) |
| 재시도 | 에러 시 2회 |
| 빈 문자열 | `retrieved_context`·`think_trace` 허용 |
| `think_trace` 형식 | 규정 없음 |

**5xx 를 내지 않는다.** 어떤 예외가 나도 200 + 한계 고지로 응답한다 — 평가 서버에
에러를 주면 그 문항은 통째로 0점이다.

## 4. 전처리 산출물 — 저장소에 넣을 수 없다

2026-08-11 에 새로 확인된 요건이다. **대용량은 클라우드 스토리지 링크로 대체 가능**하다.

**실측했다 (2026-08-16, `chunks` 92,701 적재 후).** "수백 MB" 로 적어뒀던 것이
**1GB 를 넘었다.**

| 산출물 | 크기 | 올리나 | 내용 |
| --- | --- | --- | --- |
| `data/agent.db` | **1,011 MB** | ✅ | documents·corrections·events·holdings·**chunks** |
| `data/interim/periodic_chunks.jsonl` | 956 MB | ❌ **중복** | 아래 참고 |
| `data/interim/periodic_toc.jsonl` | 21 MB | ✅ | 정기공시 목차 |
| `data/interim/holding.jsonl` | 4.5 MB | ✅ | 지분공시 정규화 |
| `data/interim/major.jsonl` | 3.2 MB | ✅ | 주요사항보고서 정규화 |
| `data/interim/exchange.jsonl` | 2.0 MB | ✅ | 거래소공시 정규화 |
| `data/interim/company_alias.json` | 0.03 MB | ✅ | 별칭 탐색 기록 |
| ~~`data/embeddings.db`~~ | ~~434 MB~~ | ❌ | **임베딩을 접었다** (2026-08-25, `#33` `#1` 2차 중단). 산출물이 안 생긴다 |

### `periodic_chunks.jsonl` 은 안 올린다 — `agent.db` 와 같은 내용이다

**실측으로 확인했다.**

```
jsonl 92,701행  ==  agent.db chunks 92,701행
필드 12개 동일 (chunk_id · doc_id · corp_code · base_* · assoc · sub_index
              · title · path · n_chars · n_tables · text)
표본 본문 3/3 동일
```

`05_parse_periodic.py` 가 jsonl 을 쓰고 **같은 것을 DB 에도 넣는다.** 둘 다 올리면
**956 MB 를 중복으로 올린다.** `agent.db` 가 정본이고 jsonl 은 중간 산출물이라
재생성 경로로 대신한다.

```
전부 올리면   1,998 MB
중복 빼면     1,042 MB   (-48%)
```

**한동안 `2,431` · `1,475` 로 적혀 있었는데 둘 다 `embeddings.db` 434MB 를 아직
포함한 값이었다.** 임베딩을 접었으므로 빠진다 — 위 표의 취소선과 같은 이유다.
위 표를 그대로 더하면 `1,011 + 956 + 21 + 4.5 + 3.2 + 2.0 + 0.03 = 1,997.73` 이고,
중복 `956` 을 빼면 `1,041.7` 로 `deploy/package_artifacts.py` 의 `1,041.5` 와 맞는다.
**같은 저장소 안에서 두 값이 정면으로 부딪히고 있었다** (A 지적).

GitHub 은 파일 **100MB 가 상한**이고 50MB 부터 경고하므로 저장소에는 못 넣는다.

### 방침

1. 저장소에는 **재생성 경로**만 둔다 — `preprocessing/` 5단계와 실행 순서
2. 실물은 **NCP Object Storage** 에 올리고 링크를 제출한다
3. 업로드는 `chunks` 가 확정된 뒤 **한 번만** 한다 (09월 초)

### 재생성

코퍼스만 있으면 산출물 전체가 다시 만들어진다.

```bash
python preprocessing/00_extract.py 3.공시.zip data/   # NFC 정규화하며 해제
python preprocessing/01_verify.py data/               # 조인 실패 0건 확인

python preprocessing/10_build_db.py        # 스키마 + companies·aliases·documents
python preprocessing/02_parse_exchange.py  # 거래소공시 1,469건
python preprocessing/03_parse_major.py     # 주요사항보고서 598건
python preprocessing/04_parse_holding.py   # 지분공시 1,083건
python preprocessing/05_parse_periodic.py  # 정기공시 청킹 (A)
python preprocessing/11_build_index.py     # BM25 인덱스 (A) ← chunks 를 읽는다
python preprocessing/06_corrections.py     # 정정 체인 + is_latest  ← 반드시 마지막
```

**`06` 이 마지막이어야 한다.** 파서만 다시 돌리면 체인과 `is_latest` 가 옛 값으로 남는다.

### 재현은 **같은 플랫폼 기준**이다

`chunks_sha256` 이 기계마다 다르다. 원인을 끝까지 갈랐다.

```
로컬 (Windows)   07d38500…
A 로컬           07d38500…      두 개발 기계는 일치한다
서버 (Ubuntu)    c2c53fb5…      서버만 다르다
```

**파이프라인이 비결정적이어서가 아니다** — 서로 다른 두 기계가 같은 값을 낸다.

```
lxml      6.1.1    양쪽 같다. requirements.lock.txt 가 고정한다
libxml2   2.11.9 (Windows)  vs  2.14.6 (Ubuntu)      <- 여기서 갈린다
```

**`lxml` 휠에 `libxml2` 가 번들되고 플랫폼별로 다른 버전이 들어간다.** 그 사이에
미정의 엔티티 처리가 바뀌었다 — `recover=True` · `resolve_entities=False` 에서
2.11.9 는 버리고 2.14.6 은 원문을 남긴다.

```
서버   …항체 발굴 플랫폼(SHINE MOUSE&reg; …
로컬   …항체 발굴 플랫폼(SHINE MOUSE …
```

**범위가 작고 정확히 특정된다.**

```
다른 문서 5건 · 다른 청크 6개 · 글자 차 210
전체 530,950,900자 대비 0.00004%
엔티티  &reg; 30 · &lsquo; 4 · &rsquo; 4   그 5개 문서에만 있다
표본 400개 periodic 파일에는 미정의 엔티티가 0건
```

**`requirements.lock.txt` 로는 못 막는다.** 핀할 수 있는 것은 `lxml` 이고
`libxml2` 는 휠 안에 있다. 그래서 재현 주장을 이렇게 적는다.

> **Ubuntu 24.04 · Python 3.12 · `requirements.lock.txt` 에서 재실행하면
> 아래 `agent.db` 가 그대로 나온다.** 다른 플랫폼에서는 위 6개 청크가 달라진다.

**올린 산출물은 그 환경(배포 서버)에서 만든 것**이라 이 조건과 일치한다.
재배포 후 서버 `chunks_sha256` 을 **대조**했고 `c2c53fb5…` 로 같았다 —
기록만 하면 바뀐 것을 못 본다.
근거는 [`analysis/evidence/chunks_sha_platform_gap.json`](../analysis/evidence/chunks_sha_platform_gap.json).
**고칠 수 있는데 왜 지금 안 고치는지**는 [`docs/open-questions.md`](open-questions.md) `T9` 에 있다 —
없으면 "몰랐다" 와 구별이 안 된다.

### 업로드 — **끝났다** (2026-08-25 재업로드)

| 파일 | 크기 | sha256 | 링크 |
| --- | --- | --- | --- |
| `agent.db.gz` | 208.7 MB | `2a79ad16aea4aab2e42d1e84c6177229abdda86849db3bf31e2d1497ecc91f17` | <OBJECT_STORAGE_URL>/submit/agent.db.gz |
| `interim.tar.gz` | 1.2 MB | `05e04c8b75bbd577252c158b10c693d70f9d2ce5ee7b567bc6e663a5066050ed` | <OBJECT_STORAGE_URL>/submit/interim.tar.gz |

**인증 없이 열리는 것을 확인했다** — 둘 다 `200`, **둘 다 전량 내려받아**
sha256 이 위 값과 같은 것까지 봤다. 심사자가 보는 조건과 같다.

```
agent.db.gz     208,732,674 bytes   2a79ad16…   위 표와 일치
gzip -d 후      1,011,187,712 bytes 2f14b0f1…   서버 DB 와 일치
```

**앞 8MB 만 보던 것을 전량으로 바꿨다.** gzip 은 앞부터 순서대로 쓰므로 **앞
8MB 가 같아도 뒤가 잘렸거나 다를 수 있다** — 업로드가 중간에 끊긴 경우가 정확히
그 모양이다. 크기가 맞아도 그것만으로는 내용이 같다는 근거가 안 된다.

> **한 번 갈아끼웠다.** 첫 업로드본은 `#79`(별칭 적재 비결정성 수정) **이전**
> DB 였다. `#79` 가 `company_aliases` 368행 중 5행의 표시 문자열을 바꾸므로
> 파일 sha256 이 달라진다 — `50730f85…` -> `2a79ad16…`. **비결정 버그가 있던
> 코드로 만든 산출물을 제출할 수는 없어** 재배포 후 다시 올렸다.
>
> `chunks_sha256` 은 `c2c53fb5…` 로 **그대로다.** `#79` 는 `chunks` 를 안
> 건드리므로 그래야 맞고, 바뀌었다면 `05` 에 다른 비결정성이 있다는 뜻이라
> 멈췄을 것이다. 골드셋 42건의 정답 `chunk_id` 와 `h02` 판정이 거기 걸려 있다.

```
gzip -d agent.db.gz          # -> agent.db  (1,011,187,712 bytes)
tar xzf interim.tar.gz       # -> interim/*.jsonl
```

### **올린 `agent.db` 는 서버에서 만든 것이다**

로컬 것을 쓰지 않았다. 두 DB 가 **실제로 다르다.**

```
서버   2f14b0f1…   1,011,187,712 bytes   08-25 20:34   deploy.sh --db (#79 포함)
로컬   e3e86411…   1,010,941,952 bytes   08-15
```

**이 둘이 다른 이유는 비결정성이 아니다.** 한동안 그렇게 적어뒀는데 틀렸다.
**로컬본은 08-15 산이라 열흘치 파이프라인 변경이 안 들어 있다** — `#74`·`74b`
인덱스 형식, `#79` 별칭 적재까지. **같은 코드로 만든 두 DB 가 아니다.**

`#79` 이후로는 **같은 코드·같은 기계에서 바이트가 같다** — 3회 연속 재빌드로
확인했다(`analysis/evidence/`). 그러니 재현 주장은 오히려 강해진다.

그래도 **제출본은 배포 서버에서 만든 것**을 쓴다. 요건이 "제출한 코드로
재현됨" 이고, 플랫폼이 다르면 `libxml2` 때문에 청크 6개가 갈리기 때문이다(위).
서버에서 gzip 한 뒤 받아왔고 전송 전후 sha256 이 같은 것을 확인했다.

### 재현 스크립트

```
python deploy/package_artifacts.py    묶고 sha256 을 낸다
python deploy/upload_artifacts.py     올리고 위 표를 낸다
```

자격증명은 `.env` 의 `NCP_ACCESS_KEY` · `NCP_SECRET_KEY` · `NCP_BUCKET` 에서만
읽는다. **인자나 셸 환경변수로 안 받는다** — 히스토리와 프로세스 목록에 남는다.

## 남은 것

- [x] 기술 제안서 **초안** — `docs/proposal.md` (분량·양식 제한 없음)
- [x] 제안서 갱신 — 4절 구성도 다시 그림 · 6.2 에 subs·heading_no · 7.1 에 강제 거부 (2026-08-25)
- [x] 산출물 Object Storage 업로드 + 링크 기입 (2026-08-25) — 공개 접근까지 확인
- [x] 엔드포인트 최종 확정 — **HTTP** (2026-08-12 공지, `open-questions` #2)
- [x] `README.md` 를 제출 기준으로 정리 (2026-08-25) — 요청/응답 스키마 표 추가, retrieved_context 상한 서술 정정
- [x] **요금 알림** (2026-08-26) — `Cost Explorer > Budgets`, 분기별 20만원 · 임계치 50·80·100%
- [x] **★크레딧 유효기간 확인★** (2026-09-05) — **`09-30` 까지 유효**.
      수집 구간(`09-07`~`09-11`)을 덮는다. 서버에서 **자동 종료·스케줄 정지 `0`건** 확인
- [x] **★주최측 헬스체크 통과★** (2026-09-04) — 서버 안에서
      `curl -s http://34.64.175.191/health` → `{"status":"ok"}`.
      시각도 **초 단위까지 일치**(NTP synchronized). `ACG` 는 안 건드렸다
- [ ] **★`09-07 10:00` 가동 · `09-11 15:00` 까지 유지★** (2026-09-04 공지로 확정)
- [x] **★`--check` 로 `is-enabled` 확인★** (2026-09-05) — `agent`·`nginx` 둘 다
      `enabled`. **재부팅 자동 기동을 두 번 실측**했다(`09-04` · `09-05`)
- [x] **★자동 종료·스케줄 정지 `0`건★** (2026-09-05, `systemctl list-timers`).
      **크레딧 잔액은 NCP 콘솔에서만 보인다** — 서버에서 못 잰다

## 전체 점검 — **7항목. 줄이지 않는다. ★두 번 한다★**

**동결이 `08-30` 에서 `09-03` 으로 밀렸다** (`open-questions` `T10` 재개). 그래서
`08-29` 에 한 번만 하면 **`09-03` 까지 새로 생긴 것이 전부 검사 밖**이다. 항목
수를 안 줄이기로 해놓고 실질적으로 줄이는 꼴이라 **두 번으로 나눈다.**

```
1  링크 4종을 시크릿 창으로 연다        인증 없이 열리는지. 캐시·로그인 상태에 안 속는다
2  API 스키마 대조                      README 표 vs 실제 응답 5필드
3  산출물 sha256                        업로드본을 전량 받아 대조 (Range 로는 부족하다)
4  ★제안서 수치 전수 대조★              문서에 박힌 수를 원본과 하나씩 맞춘다
5  ★서버 배포본 == main★               git log --oneline <배포본>..HEAD -- app preprocessing deploy
6  ★--check 종료코드 0★                #98·#101·#103 을 고친 뒤 실제로 돌려서
7  ★문서 간 상충 검사★                  같은 값을 담은 문서들을 나란히 놓는다
```

**어느 항목이 코드·문서에 매여 있나로 갈랐다.**

```
                          08-29   09-04    왜
1  링크 4종                 ★O★           코드와 무관하다. 한 번으로 끝
3  산출물 sha256            ★O★           05 를 안 건드리면 그대로다
2  API 스키마                       ★O★   ★코드가 바뀌면 응답이 바뀐다★
5  배포본 == main                   ★O★   ★09-04 배포 후에만 의미가 있다★
6  --check 종료코드 0                ★O★   ★09-04 배포 후★
4  제안서 수치 전수 대조     ★O★    ★O★   ★수치가 09-03 까지 계속 바뀐다★
7  문서 간 상충 검사        ★O★    ★O★   ★문서가 09-03 까지 계속 바뀐다★
```

```
08-29   1 · 3 · 4 · 7        지금 있는 상충을 지운다
09-04   ★2 · 4 · 5 · 6 · 7★  배포 직후. 이게 진짜 점검이다
```

> **★`09-04` 가 빡빡하다.★** 배포 후 마감까지 이틀뿐인데 그 안에 다섯을 다시
> 한다. **한 번 깨지면 재점검할 시간이 없다.** 그래서 `09-03` 을 사실상 코드
> 동결로 잡고 **`09-04` 는 배포와 점검만 하는 날로 쓴다** — 그날 새 처방을
> 넣지 않는다.

> **★이 문단이 두 번 낡았다★** (2026-09-02). `8343864` 는 그때 추정이었고
> 실측은 `a4a8be9`(`#125`)였다. **`08-30` 에 `61b3541` 로 배포했다**(`cc75d37`).
>
> **`09-04` 배포에 들어가는 것** — `61b3541` 이후 `app/ 222줄`.
>
> ```
> app/agent.py              182 +   strip_internals · _MISS 가드
> app/tools/_common.py        9     mode=ro
> app/tools/query_events.py  32 +   amount_sum
> ★preprocessing · deploy · lib   변경 0★  ->  ★--db 는 여전히 필요 없다★
> ```
>
> **★`.env` 는 확인이 끝났다★** (2026-09-02 실측) — 서버 한도가
> `x-ratelimit-limit-requests` **`300`** · `limit-tokens` **`180000`** 으로
> **서비스앱이다.** `deploy/README.md` 의 *"아직 테스트 키"* 는 낡은 문면이고
> `.env` 의 `CLOVA_APP_TYPE=test` 는 **코드가 안 쓰는 죽은 설정**이다.

**4~7 은 이번 라운드에 실제로 나온 결함에서 왔다.** 앞 셋으로는 하나도 안 걸린다.

```
1,475 MB                submission §4  vs  package_artifacts   정면 충돌
여유 45,400원           budget 예산표에 접은 임베딩이 살아 있었다
(서버 가동 필수) 09-30  competition-brief  vs  submission       정정 이전 문면
"설비투자는 확인 불가"   proposal 6.3·:190  vs  agent-policy §1  우리 정책이 오답이라 한 답
14,504 · 553           .py  vs  proposal  vs  evidence json     한 파일만 보고 일반화
```

**전부 "한 문서만 보면 맞는데 두 문서를 나란히 놓으면 틀린" 형태다.** 그래서 7번을
독립 항목으로 둔다 — 문서를 하나씩 읽어서는 안 나온다.

**대조할 짝** (같은 값이 두 곳 이상에 있는 자리):

```
수집 구간      app/tools/_common.py CORPUS_BOUNDS  ← 정본
               agent.py SYSTEM · agent-policy.md · design-periodic-tools.md
산출물 크기    deploy/package_artifacts.py  ←  submission.md §4
크레딧         docs/budget.md  ←  infra.md · submission.md · deploy/README.md
일정           competition-brief.md  ←  submission.md · infra.md
오프셋         analysis/h03_sub_confusion.py  ←  proposal 6.2 · evidence json
답변 정책      docs/agent-policy.md  ←  proposal 6.3 · 3.5 · agent.py SYSTEM
                                          ★코드 주석·docstring 도 본다★
줄 번호 인용   문서에 박힌 `파일:줄` 이 지금 그 줄을 가리키나
★머지 충돌 마커★  <<<<<<< · ======= · >>>>>>> 가 소스·문서에 남아 있나
               ★.py 는 pytest 가 잡지만 .md 는 아무도 안 잡는다★
               제출물에 들어가면 그게 제일 나쁜 형태다 (2026-08-30 실제로 났다 — #141)
```

**여섯째가 이 라운드에 두 번 났다** — `#109` 가 `T9` 의 `infra.md` 인용을,
`#113` 이 `T10` 의 evidence md 인용 넷을 밀었다. **줄 번호에 절 제목을 같이
달아두면** 밀려도 이름으로 찾고, 줄 번호는 그 안에서 확인하는 값이 된다.

**여섯째 짝의 "코드 주석·docstring 도 본다" 도 실제로 걸렸다** — `agent-policy`
가 오답이라 못 박은 예시가 `proposal` 두 자리 말고 **`app/agent.py` 의 docstring
에도** 있었다. 문서만 훑어서는 안 나온다.

**정본을 먼저 정하고 나머지를 맞춘다.** 값을 두 곳에 두면 또 갈린다.
