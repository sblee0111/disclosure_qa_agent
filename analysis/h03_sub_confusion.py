"""모델이 소제목 번호를 `sub` 로 착각하는가 — **`ok` 가 아니라 `sub` 일치로 판정한다.**

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다


A 가 툴 계층 전수로 낸 값이 이렇다 (다페이지 assoc 7,277 · 번호 있는 행 21,625).

    우연히 맞음         5.8%
    조용히 틀림        47.7%   <- `ok:true` 로 엉뚱한 페이지가 나간다
    `ok:false` 로 걸림 46.5%

**내가 `answer()` 로 잰 1/10 은 과소였다.** `ok` 만 봐서 조용한 절반을 통째로
못 봤다 — 트레이스에 `ok=True` 로 찍히니 정상으로 셌다. 여기서는 **읽은 `sub` 가
그 소절의 `sub` 인지**를 본다.

**표적을 고른 기준이 이 스크립트의 요점이다.** 번호가 `sub` 범위 **안에** 있어야
조용히 틀린다. 범위 밖이면 툴이 거절해서 눈에 보인다.

    삼성생명 2025 사업보고서(is_latest=1) D-0-3-3-0   청크 76 · sub 0~75
      '16. 재보험계약자산 및 재보험계약부채 (연결)'
      ★정답 sub 는 57 과 58 둘이다★  한 소절이 두 청크로 갈려 있다
                                     (9,909자 + 7,551자 · 2026-08-25 실측)
      번호 16 도 유효한 sub 다 -> 조용히 틀린다

**정정 (2026-08-25)** — 위 세 줄이 다 갈려 있었다. 옛 값을 지우지 않고 남긴다.

  ① **문서를 접수번호로 박아 뒀다.** 옛 값 `DOC = "periodic_20260311004614"`.
     그 문서는 `is_latest=0` 이다. 에이전트는 `list_filings` 를 기본값
     `include_superseded=False` 로 부르고 그때 `is_latest = 1` 만 남는다
     (`app/tools/list_filings.py:160` · `:215-216`). **에이전트가 원리적으로 못 여는
     문서에서 정답을 계산하고 있었다.** 2026-08-20 실행의 착각 5건은 전수가
     `periodic_20260331004244`([기재정정], `is_latest=1`)를 읽었다
     (`analysis/_out/h03_confusions.json` 전수 확인). 지금 코퍼스는 두 문서의 sub
     배치가 같아 결과가 안 갈렸을 뿐이고, 정정본이 소절을 하나만 늘려도 조용히 갈린다.
     -> 이제 `_truth()` 가 **접수번호가 아니라 `is_latest=1` 로 고른다.**

  ② **정답 sub 를 하나로 적었다.** 옛 값 여기는 `58`, 아래 「사후 회복」 문단은 `57`.
     **둘 다 맞고 둘 다 모자랐다** — 정답 청크는 57 과 58 둘인데 옛 `_truth()` 가
     `ORDER BY` 없는 `fetchone()` 으로 하나만 집었다. `fetchone()` 이 어느 행을 주는지는
     SQLite 가 보장하지 않는다(우연히 57 이 나왔다). -> 이제 **전부 돌려준다.**

  ③ 그래서 `_classify` 의 `정답 도달` 은 **57·58 중 하나라도 닿으면** 성립한다. 둘 다
     같은 소절이라 어느 쪽을 읽어도 모델은 물어본 내용을 받는다.
     ★이 변경은 착각 집계 축을 안 바꾼다★ — 착각은 여전히 `sub == HEADING_NO`
     하나로만 센다(`_classify`).

`#67` 이 `heading_no` 를 갈라 준 뒤 이 착각이 얼마나 남는지, 그리고 남는 것이
**어느 갈래로 떨어지는지**(거절이면 회복 안내를 손보면 되고, 조용히 틀리는 쪽이
남으면 제목 문자열 `sub` 를 꺼내야 한다) 를 A 가 물었다.

**답: 번호를 `subs` 에서 본 게 아니다. 질의문에서 봤다** (2026-08-20, 착각 5건 전수).

    스텝     list_filings -> list_sections -> read_section(sub=16)
    직전 응답 list_sections — `sections` 뿐이고 `subs` 도 `heading_no` 도 없다
    search_chunks 호출 0건
    retrieved_context 안 위치   sections 553 · read_section 14,432  <- ★근거 못 찾음★
                                subs 14,455 · heading_no 14,504     <- 14,505 로 정정

**정정 (2026-08-25) — 위 두 줄의 수치 둘을 표시한다. 옛 값은 지우지 않는다.**

    heading_no  14,504 -> **14,505**
        착각 5건 전수 실측이고 5건이 전부 같은 값이다.
        ★"옛 14,504 는 근거가 없다" 고 적었는데 틀렸다 (재정정 2026-08-26).★
        14,504 는 **따옴표를 포함해 센 값**이고 5건 전수에서 정확히 그 값이다.
        근거가 없던 게 아니라 **관례가 달랐다.**

    read_section  14,432
        ★근거를 못 찾았다.★ `retrieved_context` 에서 `read_section` 이라는 문자열을
        찾으면 **5건 모두 없다**(`find` -> -1). 응답 블록의 시작 위치를 가리킨 것으로
        보이나 확정하지 못했다. **지우지 않고 남긴다** — 다시 재야 할 자리다.

**`heading_no` 는 그 잘못된 호출의 *응답* 에서 처음 나온다.** 모델이 `sub=16` 을
고를 때는 본 적이 없다. `#67` 이 그 자리에서 안 돈 게 아니라 **`#67` 이 닿을 수
없는 자리**다 — 착각이 `subs` 를 보기 **전에** 끝난다.

그래서 `subs` 표시를 어떻게 고쳐도 이건 안 잡힌다. 남는 수는 둘이다.

    SPEC 설명   "소제목 번호가 아니라 subs 목록의 sub 값" — 모델이 부르기 전에 읽는다
    (a) 계약    `sub` 에 제목 문자열도 받는다. 질의문의 번호를 그대로 넣어도 툴이 푼다

**싼 쪽을 먼저 재는 게 맞다** — SPEC 한 줄로 5/8 이 0/N 이 되면 계약을 안 건드린다.

**정정 (2026-08-25) — 위 `5/8` 의 ★분모 8 이 어디서 온 값인지 확인하지 못했다.★**
산출물이 담은 것은 **2026-08-20 회차**의 착각 5건이고 그 실행의 분모는 **10** 이다(5/10).
다른 회차의 분모일 수 있어 **값은 안 고치고 표시만 남긴다.**
그 원문은 `analysis/evidence/h03_confusions_20260820.json` 이다 — ★이 브랜치에는 없고
PR #84 가 추가한다.★ **그 뒤 회차가 `_out/` 의 같은 경로를 덮었다** — 디스크에 남은
`h03_confusions.json` 4건은 다른 회차다(정정 2026-08-26).

**정정 (2026-08-25) — ★위 「SPEC 설명」은 아직 안 해본 수가 아니다. 이미 반증됐다.★**

    cea51b9  2026-08-19 16:00  SPEC 에 "subs 행의 heading_no 는 sub 가 아니다" 경고를 넣었다
    16d5053  2026-08-20 15:08  그 경고가 있는 채로 착각 5/10 을 쟀다
    git merge-base --is-ancestor cea51b9 16d5053  ->  참

**경고 문장이 SPEC 에 들어간 뒤에 5/10 이 났다.** 위 목록이 그걸 미시도로 적고 있던
것이 갈린 자리다. 옛 문장은 지우지 않고 이 블록으로 덮는다.

**왜 안 들었나 — ★측정이 아니라 추론이다.★** 그 경고는 *"subs 행의 heading_no"* 를
가리키는데 모델은 그 시점에 `subs` 를 본 적이 없다(아래 오프셋). 없는 대상에 대한
주의라 **적용 불가한 문장으로 읽혔을 가능성**이 높다. 이건 코드(경고의 지시 대상)와
트레이스(그 대상이 컨텍스트 밖)에서 나온 해석이고 **따로 재서 확인한 것이 아니다.**

**그래서 남는 수는 셋으로 다시 갈린다.**

    (b)  현행 문구 유지·보강                       ★반증됨★ (위 이력)
    (b′) 겨냥을 `subs` 에서 **질의문의 번호**로 옮겨 재작성   미시도 · 가장 싸다
    (a)  계약 확장 — `sub` 에 제목 문자열도 받는다           미시도
         (`app/tools/read_section.py` 는 `int(sub)` 만 받아 제목 문자열을 거절한다)

**`(b′)` 를 먼저 잰다.** 파라미터 이름 변경은 그 뒤다 — 아래 ★이름 경고★ 를 볼 것.

**숫자를 아무 데나 복사하는 게 아니다** (착각 5건 전수).

    질의문의 숫자        2025 · 16
    base_year           2025   5/5 옳다
    sub                 16     5/5 소제목 번호다

**모델은 두 숫자를 의미대로 갈라 넣었다.** `2025` 를 `sub` 에 넣지 않았고
`16` 을 `base_year` 에 넣지 않았다. 무차별 복사면 그런 정확도가 안 나온다.
문제는 **`sub` 가 소절 번호처럼 생겼는데 실제로는 페이지 색인**이라는 것이고,
부르기 전에 그걸 알려주는 자리가 `SPEC` 뿐이다.

**사후 회복은 안 먹힌다** (착각 5건 전수). `sub=16` 이 범위 안이라 `#67` 이
`subs` 76행을 붙였고 **정답 `sub`(57·58)과 `재보험계약자산` 이 그 안에 다 있었다.**
모델은 그걸 받고도 엉뚱한 페이지로 답했다. 회복 안내를 더 손봐도 이건 안 잡힌다.

**오프셋 실측 (2026-08-20 회차 · 착각 5건 전수)**

**필드 이름은 `context` 다.** 이 문서가 `retrieved_context` 로 적어뒀는데 저장된
JSON 의 키는 `context` 이고, 그 이름으로 찾아야 재현된다. 툴 응답을 `\n---\n` 로
이은 것이고 **회차 안에서 전부 같은 값이다.**

★세는 관례 — 따옴표를 뺀 **키 이름의 첫 등장 위치**(0-기준).★

★"옛 판은 관례가 섞여 있었다" 고 적었는데 틀렸다 (재정정 2026-08-26).★
**옛 기록 셋은 전부 따옴표를 포함해 센 값이고 서로 일관됐다.** 실측이다.

```
             따옴표 포함   따옴표 제외   옛 기록
sections           553          554        553   <- 포함
subs            14,455       14,456     14,455   <- 포함
heading_no      14,504       14,505     14,504   <- 포함
```

**섞인 표기는 원본에 없었고 정정 과정에서 생겼다** — `heading_no` 만 새 관례로
올리고 `subs` 를 안 올려서 `(14,455 · 14,505)` 라는 없던 짝이 만들어졌다.
그 짝의 간격이 50 이라 "관례가 섞였다" 로 읽혔다. **옛 짝
`(14,455 · 14,504)` 의 간격은 49 로 리터럴과 맞는다.**

```
옛  14,504 - 14,455 = 49    맞는다
새  14,505 - 14,456 = 49    맞는다
```

**바뀐 것은 관례이지 정확성이 아니다.** 새 관례(따옴표 제외)를 쓰는 이유는
키 이름의 위치를 재는 게 자연스러워서지, 옛 값이 틀려서가 아니다.

    블록2(list_sections) 끝    0-기준 마지막 문자 **4,819**
        ★4,820 을 "길이" 로 적었는데 그건 블록2 의 길이가 아니다.★ 블록2 자체는
        4,385자이고, 4,820 은 context 처음부터 블록2 끝까지의 누적 위치(=4,819+1)다.
        블록1 430 + 구분자 5 + 블록2 4,385 = 4,820 으로 맞는다.
    `subs` 첫 등장            14,456   <- 블록3(read_section 응답) 안. 옛 값 14,455 는 따옴표 포함
    `heading_no` 첫 등장      14,505   <- 같은 블록

    ★검산: 14,505 − 14,456 = 49★ — 두 키 사이 리터럴
    `subs": [{"sub": 0, "n_chars": 4619}, {"sub": 1, "` 가 정확히 49자다.
    **이 간격은 두 값이 같은 관례로 세어졌는지를 잡는다.** 어느 관례든 49 여야 하고,
    50 이 나오면 한쪽만 옮긴 것이다 — 실제로 `(14,455 · 14,505)` 가 그 상태였다.
    **파일을 다시 열지 않아도 여기서 판정된다.**

    `sections` 도 되살릴 수 있다 — 옛 `553` 은 따옴표 포함 값이고 새 관례로는
    **554** 다. "확인된 기록을 못 찾았다" 고 적어둔 적이 있는데 그것도 틀렸다.
    **다만 `proposal.md` 6.2 에서 뺀 것은 그대로 둔다** — 뺀 이유가 둘이었고
    "근거를 못 찾았다" 만 거짓이 됐다. **"논지에 안 쓰인다" 는 살아 있다** —
    6.2 의 논지는 `heading_no` 가 잘못된 호출의 *응답* 에서 처음 나온다는 것이고
    `sections` 위치는 거기 안 쓰인다.

    ★`read_section` 14,432 만 진짜 철회다.★ 두 관례 어느 쪽도 아니고
    `context` 에서 그 문자열을 찾으면 5건 전부 `find -> -1` 이다.

    원문 파일은 `analysis/evidence/h03_confusions_20260820.json` 이다.
    **`#84` 가 머지되어 그 이름 그대로 있다** (2026-08-26 확인, 144,303 bytes).

    ★재검산 (B, 2026-08-26). 위 수치는 전부 맞다.★

        run 3·5·6·7·8   subs 14,456 · heading_no 14,505 · 간격 49 · len 20,027
        5건이 문자까지 동일하다
        사이 리터럴  'subs": [{"sub": 0, "n_chars": 4619}, {"sub": 1, "'  = 49자
        블록 경계    1: 0~429 (430) · 2: 435~4,819 (4,385) · 3: 4,825~20,026 (15,202)
        "read_section" 문자열  find -> -1        <- 못 찾음 기록이 맞다

**모델이 `sub:16` 을 내보낸 시점의 컨텍스트는 블록2 끝까지다.** 그 안에 `subs` 도
`heading_no` 도 없다. 위 §"`heading_no` 는 그 잘못된 호출의 *응답* 에서 처음 나온다" 를
오프셋으로 못 박은 것이고, **응답 쪽 처방이 원리적으로 안 닿는다**는 근거가 이것이다.

**한계 — n=5 다.** 한 질문·한 문서에서 나온 5건이다. 다른 질문에서도 같은 기전인지는
확인하지 않았다. **비율로 읽지 말 것.**

> ★★ 이름 경고 — 이 파일을 고치기 전에 반드시 읽을 것 ★★
>
> `read_section` 의 `sub` **파라미터 이름을 바꾸면 `_classify` 가 조용히 깨진다.**
> 트레이스에서 인자를 뽑는 자리가 `get("sub", 0)` 하나인데(`_classify` 안, 표시해 뒀다),
> `app/agent.py` 는 **모델이 보낸 인자 키를 그대로** 트레이스에 찍는다. 이름이 바뀌면
> 그 키가 없어 **모든 호출이 0 으로 읽힌다.**
>
> 예외가 안 난다 — `conf` 가 빈 목록이 되어 **착각 갈래가 영원히 0건**이 되고 집계만
> 오염된다. `subs` 섀도잉과 같은 형태의 사고다. **이름을 바꾸는 PR 은 같은 PR 에서
> 그 키도 바꿔야 한다.**
>
> ★그리고 이 경고는 절반만 적혀 있었다 (정정 2026-08-26).★ **이름을 안 바꿔도 같은 일이
> 이미 일어나고 있다** — `read_section` SPEC 의 `required` 가 `["doc_id", "assoc"]` 라
> `sub` 는 **선택 파라미터**이고 시그니처도 `sub: int = 0` 이다. 모델이 안 보내면
> `.get("sub", 0)` 이 0 을 주고 **"0 을 명시했다" 와 같은 값이 된다.**
> 그래서 갈래 `"sub=0 만 읽음"` 에는 **그 파라미터를 아예 안 쓴 실행이 섞여 있다** —
> 이름이 사실과 다르다.
>
> ★가르는 재료는 `trace` 에 있다★ — `read_section({...})` 인자 JSON 에 `"sub"` 키가
> 있는지 보면 된다. `app/agent.py` 가 모델이 보낸 dict 를 그대로 찍으므로 원문이 남는다.
> **대조는 사람이 한다** — 이 스크립트는 재료만 남긴다.
> ★갈래 이름과 판정 순서는 안 바꾼다★ — 바꾸면 (b′) 전후 대조가 깨진다.

전제 가드는 `tests/test_h03_sub_confusion.py` 가 지킨다 — 가드를 지우면 거기가 빨개진다.

    python analysis/h03_sub_confusion.py            10회
    python analysis/h03_sub_confusion.py --runs 20

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from lib.paths import DB_PATH, setup_stdout  # noqa: E402

setup_stdout()

from app.agent import answer  # noqa: E402

# ★표적 문서를 접수번호로 박지 않는다.★ 에이전트는 `list_filings` 를 기본값
# `include_superseded=False` 로 부르고 그때 `is_latest = 1` 만 남는다
# (`app/tools/list_filings.py:160` · `:215-216`). 접수번호를 상수로 두면 정정본이
# 들어올 때 **에이전트가 못 여는 문서에서 정답을 계산하게 된다** — 실제로 그렇게
# 돌고 있었다(위 정정 ①). 그래서 문서는 아래 선택자로 매번 다시 고른다.
CORP = "삼성생명"
SUBTYPE = "annual"
BASE_YEAR = 2025
ASSOC = "D-0-3-3-0"
HEADING_NO = 16                     # 소제목 번호. 유효한 sub 라 거절이 안 난다
QUESTION = ("삼성생명 2025년 사업보고서 연결재무제표 주석의 "
            "'16. 재보험계약자산 및 재보험계약부채' 항목 내용을 알려줘")

# `[3] read_section({...}) -> ok=True total=…`
CALL = re.compile(r"^\[\d+\] (\w+)\((\{.*?\})\) -> ok=(True|False)", re.M)

# 산출물 자리. **회차마다 새 파일을 만든다** — 옛 판은 같은 이름을 덮어서 어느 회차의
# 기록인지 파일만 보고는 못 갈랐다. 디스크에 남은 `h03_confusions.json` 이 그 예다.
OUT_DIR = ROOT / "analysis" / "_out"


def _chunks_sha256() -> str:
    """코퍼스 지문. **계산식을 복제하지 않고 `11_build_index` 정본을 빌린다.**

    **왜 담나** — 아래 `context` 는 스냅샷이고, `05_parse_periodic` 이 바뀌면 같은
    호출열로도 그 값이 재현되지 않는다. 스냅샷이 낡았다는 것을 알려주는 값이 이것뿐이다.

    **모듈 레벨이 아니라 여기서 올린다** — `tests/test_h03_sub_confusion.py` 가 이
    모듈을 `exec` 로 올리는데 거기까지 비용을 물릴 이유가 없다.

    `11_build_index` 는 숫자로 시작해 평범한 import 가 안 된다. 아래 네 줄이
    `h03_tokenizer_probe._load_builder` 와 겹치는데, **그쪽을 import 하면 BM25Okapi ·
    h02 · search_chunks 의존이 통째로 딸려 와서 일부러 중복한다.**

    실측 — importlib 로드 0.42초 + 해시 **콜드 22.77초 / 웜 3.2~3.4초**
    (chunks 92,701행, `mode=ro`, 2026-08-26).
    """
    spec = importlib.util.spec_from_file_location(
        "_bi_for_h03", ROOT / "preprocessing" / "11_build_index.py")
    bi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bi)
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        return bi.chunks_sha256(con)
    finally:
        con.close()


def _truth() -> tuple[str, tuple[int, ...], int, int]:
    """`(doc_id, 정답 sub 전부, 그 assoc 의 청크 수, 최대 sub)`.

    **정답은 청크 하나가 아니다.** 표적 소절은 `PAGE_LIMIT` 으로 두 청크에 걸쳐
    있다. 옛 판은 `ORDER BY` 없는 `fetchone()` 으로 하나만 집었고, 그래서 위
    docstring 이 58 · 아래 「사후 회복」 문단이 57 로 갈렸다. SQLite 는 `ORDER BY`
    없이 순서를 보장하지 않는다.

    **정렬은 `sub_index` 로 한다.** 그 값이 `read_section(sub=…)` 의 주소이고
    `_classify` 가 트레이스에서 뽑아 맞춰보는 값이다. `chunk_id` 로 정렬하면 안 된다
    — `{doc_id}#{assoc}#{sub_index}` 형식의 TEXT 라(`preprocessing/schema.sql:245`)
    문자열 정렬이 되고 두 자리부터 `'10' < '9'` 로 뒤집힌다.

    **문서는 `is_latest=1` 로 고르고 유일성을 확인한다.** 선택자가 2행 이상 맞으면
    의도와 다른 문서를 조용히 고르게 되므로 거기서 멈춘다.
    """
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        docs = [r[0] for r in con.execute(
            "SELECT doc_id FROM documents WHERE corp_name=? AND doc_group='periodic' "
            "AND doc_subtype=? AND base_year=? AND is_latest=1 ORDER BY doc_id",
            (CORP, SUBTYPE, BASE_YEAR))]
        if len(docs) != 1:
            raise SystemExit(
                f"표적 문서가 {len(docs)}건이다 (기대 1건) — "
                f"{CORP} {BASE_YEAR} {SUBTYPE} is_latest=1: {docs}")
        doc_id = docs[0]
        subs = tuple(r[0] for r in con.execute(
            "SELECT sub_index FROM chunks WHERE doc_id=? AND assoc=? AND path LIKE ? "
            "ORDER BY sub_index",
            (doc_id, ASSOC, f"%{HEADING_NO}. 재보험계약자산%")))
        n, max_sub = con.execute(
            "SELECT COUNT(*), MAX(sub_index) FROM chunks WHERE doc_id=? AND assoc=?",
            (doc_id, ASSOC)).fetchone()
    finally:
        con.close()

    if not subs:
        raise SystemExit("표적 소절을 못 찾았다 — 코퍼스가 바뀌었는지 본다")
    # ★전제 ① 번호가 sub 범위 안이어야 조용히 틀린다.★ 범위 밖이면 툴이 거절해서
    # 눈에 보이고, 그러면 `조용히 틀림`/`거절로 걸림` 의 뜻이 통째로 바뀐다.
    # `main()` 이 이 전제를 사실로 찍는데 검사하는 자리는 여기뿐이다.
    if not 0 <= HEADING_NO <= max_sub:
        raise SystemExit(
            f"전제가 깨졌다 — 번호 {HEADING_NO} 이 sub 범위 0~{max_sub} 밖이다. "
            f"툴이 거절해서 착각이 눈에 보이므로 이 실험이 재는 대상이 아니다")
    # ★전제 ② 번호와 정답 sub 가 겹치면 안 된다.★ 겹치면 `sub=HEADING_NO` 호출이
    # 착각인지 정답인지 구별이 안 돼 `_classify` 의 두 갈래가 무너진다.
    if HEADING_NO in subs:
        raise SystemExit(
            f"전제가 깨졌다 — 번호 {HEADING_NO} 이 정답 sub {subs} 안에 있다. "
            f"착각과 정답이 구별 불가라 이 표적으로는 못 잰다")
    return doc_id, subs, n, max_sub


def _classify(trace: str, targets: tuple[int, ...]) -> str:
    """한 실행을 한 갈래로 떨어뜨린다. **먼저 걸리는 것이 이긴다.**

    `정답 도달` 이 우선이다 — 틀린 sub 를 부른 뒤 고쳐 잡았으면 회복한 것이고,
    그건 실패가 아니다. A 가 묻는 것은 **끝내 못 닿은 실행이 어느 갈래냐** 다.

    **`targets` 는 여럿이다.** 정답 소절이 두 청크로 갈려 있어 어느 쪽을 읽어도
    모델은 물어본 내용을 받는다. 하나로 좁히면 58 을 읽어 회복한 실행이 아래 `conf`
    로 내려가 **착각으로 잘못 집계된다** — 재는 숫자가 틀린 방향으로 부푼다.
    ★이 값은 측정 축이 아니라 회복 필터다.★ 착각은 아래 `s == HEADING_NO` 하나로만 센다.

    **`못 부름(400)` 을 따로 세는 것이 이 함수의 핵심이다.** 처음엔 그걸
    `read_section 안 부름` 에 섞어 넣었고 **기준선을 3/8 만큼 틀리게 읽었다** —
    모델이 안 부른 게 아니라 HCX 가 `toolChoice` 강제를 `40009` 로 거부한 것이라,
    그 3건은 고치기 전에는 **문항 상실**이었다.

        안 부름   모델이 관련 있다고 보면서 안 불렀다   -> 강제가 듣는다
        못 부름   모델이 무관하다고 봤다               -> 강제가 원리적으로 안 듣는다

    둘을 섞으면 이름 변경의 효과가 없다고 잘못 읽힌다. 실제로 한 번 그렇게 읽었다.
    """
    # 강제가 거부된 실행. `agent.py` 가 되돌리면서 트레이스에 남긴다.
    rejected = "강제 거부(40009)" in trace
    calls = []
    for name, raw, ok in CALL.findall(trace):
        if name != "read_section":
            continue
        try:
            # ★여기가 파라미터 이름에 묶인 유일한 자리다★ (모듈 docstring §이름 경고).
            # `read_section` 의 `sub` 를 다른 이름으로 바꾸면 이 키가 사라져 **모든
            # 호출이 0** 이 되고, 예외 없이 착각 갈래가 영원히 0건이 된다.
            #
            # ★같은 일이 이름을 안 바꿔도 이미 일어난다.★ `read_section` SPEC 의
            # `required` 가 `["doc_id", "assoc"]` 라 `sub` 는 **선택 파라미터**이고
            # 시그니처도 `sub: int = 0` 이다. 모델이 안 보내면 `.get("sub", 0)` 이 0 을
            # 주고 **"0 을 명시했다" 와 구별이 안 된다.** 그래서 아래 갈래
            # `"sub=0 만 읽음"` 은 **이름이 거짓일 수 있다** — 그 파라미터를 아예 안 쓴
            # 실행이 섞인다.
            # ★가르는 재료는 `trace` 에 있다★ — `read_section({...})` 인자 JSON 에
            # `"sub"` 키가 있는지 보면 된다. `agent.py` 가 모델이 보낸 dict 를 그대로
            # 찍으므로 원문이 남아 있다. **대조는 사람이 한다.**
            # ★갈래 이름과 판정 순서는 안 바꾼다★ — 바꾸면 (b′) 전후 대조가 깨진다.
            sub = int(json.loads(raw).get("sub", 0))
        except Exception:
            continue
        calls.append((sub, ok == "True"))

    if any(sub in targets and ok for sub, ok in calls):
        return "정답 도달"
    # 번호를 그대로 sub 로 넣은 호출만 본다. 그게 A 가 물은 착각이다.
    conf = [(s, ok) for s, ok in calls if s == HEADING_NO]
    if conf:
        # 400 을 먼저 맞고도 착각으로 끝난 실행이 있다. 착각 쪽이 결과라 그쪽이 이긴다.
        return "착각 · 조용히 틀림" if any(ok for _, ok in conf) else "착각 · 거절로 걸림"
    if any(s > 0 for s, _ in calls):
        return "다른 sub 로 빗나감"
    # **여기서 400 을 가른다.** 아래 둘은 "안 불렀다" 로 보이지만 원인이 다르다.
    if rejected:
        return "못 부름(400)"
    if calls:
        return "sub=0 만 읽음"
    return "read_section 안 부름"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=10)
    args = ap.parse_args()

    doc_id, targets, n, max_sub = _truth()
    # ★코퍼스 지문을 여기서 먼저 잡는다 — CLOVA 를 태우기 전이다.★
    # 루프 뒤 `json.dumps` 안에서 부르면 거기서 죽을 때 10회분(약 230원)이 통째로
    # 사라진다. 옛 판의 `if caught:` 와 같은 형태의 사고다 — **끝에 가서 안 쓴다.**
    # `_truth()` 가 이미 DB 를 연 자리라, 실패하면 **0원에 죽는다.**
    sha = _chunks_sha256()
    print(f"{doc_id} {ASSOC}  청크 {n}개 · sub 0~{max_sub}")
    print(f"소제목 번호 {HEADING_NO} · 정답 sub {', '.join(map(str, targets))}"
          f"   ★한 소절이 {len(targets)}청크로 갈려 있다 — 어느 쪽을 읽어도 정답 도달★")
    print(f"**번호 {HEADING_NO} 도 유효한 sub 다** — 거절이 안 나므로 조용히 틀린다\n")
    print(f"질의: {QUESTION}\n")

    tally: Counter[str] = Counter()
    records: list[dict] = []
    for i in range(1, args.runs + 1):
        out_ = answer(QUESTION, f"H03-{i}")
        verdict = _classify(out_["think_trace"], targets)
        tally[verdict] += 1
        # **`subs` 라고 부르지 않는다.** `m[1]` 은 인자 JSON 문자열이지 sub 값이 아니고,
        # 그 이름이 위 `targets`(정답 sub 집합)를 덮어써 2회차부터 `_classify` 가
        # 직전 실행의 호출 목록을 받았다. 예외가 안 나고 결과만 오염된다.
        read_calls = [m[1] for m in CALL.findall(out_["think_trace"])
                      if m[0] == "read_section"]
        print(f"  {i:>2}  {verdict:<16}  read_section {len(read_calls)}회")
        # **모든 갈래를 통째로 남긴다.** 남기는 이유는 옛 판과 같다 — "어디서 16 을
        # 봤나" 는 직전 스텝 응답을 봐야 갈리는데 **실행이 비결정적이라 사후 재현이
        # 안 된다.**
        #
        # ★바뀐 것은 범위다.★ 옛 판은 `verdict.startswith("착각")` 일 때만 담아서,
        # 지배 갈래가 `sub=0 만 읽음` 으로 옮겨간 회차의 원문이 통째로 사라졌다.
        # (b′) 판정을 받치는 `못 부름(400)` 회차도 같은 이유로 한 건도 안 남았다.
        # ★갈래 문자열로 거르지 않는다★ — 이름이 바뀌면 또 조용히 샌다.
        records.append({
            "run": i,
            "verdict": verdict,
            "trace": out_["think_trace"],
            "context": out_["retrieved_context"],
            # 같은 호출열이면 `context` 가 바이트까지 같다. 지문을 붙여 두면
            # 20,000자를 눈으로 대조하지 않고도 어느 실행끼리 같은지 보인다.
            # **저장을 줄이는 게 아니라 읽는 비용을 줄인다.**
            "context_sha256": hashlib.sha256(
                out_["retrieved_context"].encode()).hexdigest()[:12],
            # ★새 축의 재료다 — 이 스크립트는 대조를 하지 않는다.★ 답변 수치가 읽은
            # 청크에서 온 것인지는 **사람이 본다**(`h02_failure_types.yaml` 과 같은 규약.
            # 재료가 사람 대신 판정하면 관문이 뜻을 잃는다).
            # `.get` 이 아니라 직접 꺼낸다 — `answer()` 의 반환 경로 넷이 전부 이 키를
            # 채운다(`agent.py:367` · `:484` · `:521` · `:525`). B 가 나중에 빼면
            # **1회차에서 시끄럽게 죽는 쪽**이 맞다. `.get(..., "")` 는 10회를 다 돌고
            # 빈 답변 열 개를 남긴다 — 값을 잃고 그 사실도 모른다.
            "answer": out_["answer"],
        })

    print(f"\n{'':4}{'갈래':<18}{'건수':>6}")
    for k, v in tally.most_common():
        print(f"    {k:<18}{v:>4}/{args.runs}")

    # **조건 없이 쓴다.** 옛 판의 `if caught:` 는 착각이 0건인 회차를 통째로 안 남겼고,
    # 그래서 **옛 파일이 새 회차의 것처럼 디스크에 남았다.** 집계도 콘솔에만 있어서
    # "보고된 8/10" 과 "디스크 4건" 이 안 맞는 것을 파일만 봐서는 못 갈랐다.
    now = datetime.now()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / f"h03_verdicts_{now:%Y%m%d_%H%M%S}.json"
    out_path.write_text(json.dumps({
        "measured_at": now.isoformat(timespec="seconds"),
        "runs": args.runs,
        "question": QUESTION,
        "target": {"doc_id": doc_id, "assoc": ASSOC, "heading_no": HEADING_NO,
                   "answer_subs": list(targets), "n_chunks": n, "max_sub": max_sub},
        "corpus": {"chunks_sha256": sha},          # 루프 전에 잡아 둔 값
        "tally": dict(tally),
        "records": records,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n  {args.runs}회 전 실행을 {out_path} 에 남겼다")


if __name__ == "__main__":
    main()
