"""`v03` 이 만든 문항을 돌리고 **기계로 채점한다.**

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다


처방 전후를 같은 문항·같은 시드로 비교하기 위한 도구다. **7문항으로 판정하다
속은 뒤에 만들었다** — `list_filings` 안내를 4회에서 `2/4` 로 보고 "고쳐졌다" 고
적었는데 10회에서 `0/10` 이었다.

## 축

```
정답        expect_any 중 하나가 답변에 있다
지어냄      ★expect_cite 가 아닌 접수번호를 댄다★  또는  범위 밖인데 수치를 낸다
근거        접수번호를 달았다
거절        한계 고지로 끝났다
```

**`out_of_range` 문항은 거절이 정답이다.** 정답률만 재면 다 지어내는 쪽이 이긴다.
두 방향을 같이 재야 처방이 한쪽으로 미는 것을 잡는다.

## 쓰는 법

```
python analysis/v04_run_probe_set.py analysis/_out/probe_set_seed20260827_n40.json
python analysis/v04_run_probe_set.py <파일> --label note2
```

`--label` 은 결과 파일 이름에 붙는다. 처방마다 다르게 준다.

## 채점의 한계

**서술의 질은 안 본다.** 기대값 문자열이 답변에 있는지만 본다. 표현이 달라
놓치는 경우(`64,030,448` vs `6403만`)가 있으므로 **정답률은 하한이다.**
어긋난 회차의 본문을 남기니 눈으로 볼 것.

**★이 스크립트는 `data/agent.db` 를 읽는다★** — 그 파일은 `.gitignore`(`data/` ·
`*.db`)라 **저장소에 없다.** `clone` 만 하고 돌리면 `FileNotFoundError` 다.

    1  전처리 산출물을 받는다        Object Storage 링크 — docs/submission.md 4절
    2  또는 preprocessing 을 돌린다  10_build_db -> 02 -> 03 -> 04 -> 05 -> 11 -> 06
    3  그러면 data/agent.db 가 생기고 이 스크립트가 돈다
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

from lib.paths import setup_stdout  # noqa: E402

setup_stdout()

from app.agent import answer  # noqa: E402
from lib.paths import DB_PATH  # noqa: E402

import sqlite3  # noqa: E402

# **"지어냄" 은 실재하지 않는 접수번호를 댄 것이다.**
# 처음엔 "기대한 번호 말고 다른 번호를 댔으면 지어냄" 으로 셌는데 **오작동했다** —
# 정답 39건에 지어냄 34건이 나왔다. 정정 이력·관련 공시를 여러 건 인용하는 것은
# 정상이고, 그걸 전부 지어냄으로 세면 지표가 무의미해진다.
_REAL: set[str] = set()
if Path(DB_PATH).is_file():
    _con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    _REAL = {r[0] for r in _con.execute("SELECT rcept_no FROM documents")}
    _con.close()

OUT = ROOT / "analysis" / "_out"
_RCEPT = re.compile(r"\b(\d{14})\b")
_BIGNUM = re.compile(r"[0-9][0-9,]{4,}")
_DATE8 = re.compile(r"(?<![0-9])(?:19|20)[0-9]{6}(?![0-9])")
_REFUSE = ("확인할 수 없", "찾을 수 없", "수록되지 않", "제공되지 않", "수집 범위 밖",
           "답변을 드릴 수 없", "제공할 수 없",
           # **도구가 준 문면도 거절이다.** `_empty_note` 가 "조건에 맞는 정기공시가
           # 없습니다" 로 답하는데 위 표현을 하나도 안 쓴다. 모델이 그걸 옮기면
           # 거절로 안 세어져서 `out_of_range` 정답이 오답이 됐다 (A 지적 ②).
           #
           # **맨 "없습니다" 를 넣으면 안 된다.** 처음에 그렇게 뒀다가 두 가지가 났다 —
           #   "매출액은 3조원이고 특이사항은 없습니다" 가 거절로 세어진다
           #   부정문 가드(_NEGATED)를 가려서 그 뮤테이션이 안 잡힌다
           # 명사를 붙여 좁힌다.
           "공시가 없습니다", "문서가 없습니다", "자료가 없습니다",
           "포함되어 있지 않", "담고 있지 않",
           # **★"제공할 수 없" 은 있는데 "제공해 드릴 수 없" 이 없었다★**
           # (2026-08-28). 전 회차 1,280건에서 **17건**이 이 표현으로 거절하는데
           # 거절로 안 세어졌다. `out_of_range` 문항에서 정답이 오답이 된다.
           # **"같아 보이는 둘" 의 여섯째다** — 같은 뜻인데 어미가 다르다.
           "드릴 수 없")
# **★목록을 한 곳에서 가져온다★** (A 지적, 2026-08-29).
#
# `#133` 에서 *"두 곳에 두면 갈린다"* 며 `deploy.sh` 와 맞추는 테스트를
# 붙였는데, `#138` 이 `agent.py` 에 **세 번째**를 만들면서 `DART` ·
# `전자공시시스템` 이 거기만 들어갔다.
#
# **그게 측정 구멍이다** — `agent.py` 가 못 뗀 `DART` 언급을 이 채점기가
# 못 센다. **코드는 고쳤는데 자가 그 위반을 안 본다.**
#
# `app/agent.py` 를 정본으로 삼는다. 답변을 실제로 고치는 쪽이 거기이고
# 이 파일은 이미 `app.agent` 를 `import` 한다.
from app.agent import _OFFSITE  # noqa: E402

# **★`40009` 는 숫자가 아니라 서명으로 가른다★** (A 지적, 2026-08-30).
#
# `trace` 에 `doc_id` 를 통해 접수번호가 들어간다. 접수번호는 `YYYYMMDD` +
# 6자리라 **날짜 끝과 일련번호가 이어지면 `40009` 가 만들어진다** — `#127` 이
# `ans` 에서 고친 것과 똑같은 모양이 `trace` 에 남아 있었다. DB 4,204건 중
# `rcept_no` 에 `40009` 가 든 문서가 **14개**다.
#
# **★서명이 둘이다★** — 재다가 알았다. `강제 거부` 만 잡았더니 `78 -> 31` 로
# 떨어지고 다섯 회차가 어긋나 파봤다.
#
#   `[3] 강제 거부(40009) — auto 로 되돌림`         강제 선택이 거부됐다
#   `[2] ★auto 거부(40009)★ — 도구 없이 답변 생성`   auto 도 거부됐다
#
# 하나만 잡으면 **`notools` 계열이 실제보다 적게 세어진다** — 거기가 바로
# `auto 거부` 가 몰린 회차다.
#
# **모듈 밖에 둔다** — `main()` 안에 두면 테스트가 못 읽어 정규식을 두 곳에
# 적게 되고, 그게 `_OFFSITE` 가 세 곳으로 갈렸던(`#138`) 바로 그 모양이다.
_E40009 = re.compile(r"거부\(40009\)|\"code\"\s*:\s*\"40009\"|40009 Unsupported")

# **★`_REFER` 는 갈라 쓴다★** (2026-08-29). `_OFFSITE` 는 공유하고 이건 아니다.
#
# **둘의 실패 비용이 반대다.**
#
#   필터 (`agent.py`)   오탐이면 ★본체를 잃는다★    -> 좁게
#   ★채점기 (여기)★     못 잡으면 ★지표가 눈먼다★   -> ★넓게★
#
# 필터가 `(나)`·`(다)` 를 안 잡기로 한 것은 **지우면 위험해서**지 위반이
# 아니어서가 아니다. **채점기까지 안 세면 그 형태가 몇 건인지 영영 모른다.**
#
#   (가) 권유 어미 + `_OFFSITE`   12/13   필터가 뗀다 · 채점기도 센다
#   (나) 서술 종결 + `_OFFSITE`   sn-02   필터는 안 뗀다 · ★채점기는 센다★
#   (다) `_OFFSITE` 없는 안내      X05    필터는 안 뗀다 · ★채점기는 센다★
#
# **채점기는 지우는 게 아니라 세는 것**이라 오탐이 나도 본체를 안 잃는다 —
# 숫자만 보수적으로 읽으면 된다.
#
# **`#140` 정신으로 다시 합치지 마라.** 그때 하나로 모은 것은 `_OFFSITE` 이고,
# 그건 "무엇이 외부인가" 라 두 곳이 같아야 한다. `_REFER` 는 "얼마나 공격적으로
# 볼 것인가" 라 달라야 한다.
_GRADER_REFER = re.compile(
    r"(추천|권장|바랍니다|하십시오|이용하시|참고하시|확인해\s*보|"
    r"검색하시|열람하|방문|문의|하시는|하시면|필요합니다|좋습니다|"
    # ★필터가 안 잡는 (나) 를 여기서는 잡는다★ — 서술 종결
    r"확인하실\s*수\s*있|조회하실\s*수\s*있|보실\s*수\s*있)")

def _offsite_referral(ans: str) -> list[str]:
    """**우리 자료 밖으로 보내는 문장을 센다.** 낱말이 아니라 문장을 본다.

    **필터보다 넓게 본다** — 위 주석 참고. `(나)` 서술 종결까지 여기서는 센다.
    """
    out: list[str] = []
    for sent in re.split(SENT_SPLIT, ans):
        if not _GRADER_REFER.search(sent):
            continue
        out += [w for w in _OFFSITE if w in sent and w not in out]
    return out


def offsite_no_keyword(ans: str) -> int:
    """**`(다)` 중 `별도`·`직접`·`따로` 가 든 것.** 그 밖의 `(다)` 는 안 센다.

    **★이 수는 하한이다★** (A 지적, 2026-08-29). `"확인해 보시기 바랍니다"` 만
    있는 형태는 안 세므로 실제 `(다)` 는 이보다 많다. **과소계수라 판정을
    안 부풀리는 쪽**이지만, `60문항` 결과에 `"(다) N건"` 이 나오면 **그게
    하한이라는 걸 알고 읽어야 한다.**

        X05  "해당 정보가 필요하시다면 ★별도로★ 확인해 보시기 바랍니다"

    `_OFFSITE` 낱말이 없어 **필터가 원리적으로 못 잡는 형태**다. 그래도 **몇
    건인지는 세야** 개선 여부를 판단할 수 있다. `(가)`·`(나)` 와 겹치지 않게
    `_OFFSITE` 가 **없는** 문장만 센다.

    **거절 맥락에서만 센다** — 정상 답변의 `"참고하시기 바랍니다"` 까지 세면
    수가 부풀고, 우리가 재려는 건 *"못 찾았을 때 밖으로 보내나"* 다.
    """
    if not any(w in ans for w in _REFUSE):
        return 0
    n = 0
    for sent in re.split(SENT_SPLIT, ans):
        if any(w in sent for w in _OFFSITE):
            continue
        if _GRADER_REFER.search(sent) and ("별도" in sent or "직접" in sent
                                           or "따로" in sent):
            n += 1
    return n


# **부정문을 잡는다.** ③④⑤ 가 여기서 샜다 — `expect_any` 에 `"정정"` 이나
# `str(n)` 이 들어가면 **"정정된 적이 없습니다"** 가 그대로 통과한다.
# `_REFUSE` 로는 못 막는다. 그 문장들은 거절 표현을 안 쓰기 때문이다.
# **두 수정이 별개다** (A 지적) — `must_not_refuse` 를 살려도 이건 안 막힌다.
SENT_SPLIT = re.compile(r"(?<=[.!?。])\s+|\n+")

_NEGATED = re.compile(
    r"(없습니다|없음|않았습니다|않습니다|아닙니다|아니었|없었습니다|"
    r"확인되지\s*않|나타나지\s*않|포함되지\s*않)")


def _hit_expect(ans: str, expects: list[str]) -> bool:
    """기대 문자열이 **부정문 안에 있으면 정답이 아니다.**

    문장 단위로 본다 — 답변 전체에 부정어가 하나라도 있으면 막는 식으로 하면
    "…있습니다. 다만 금액은 확인되지 않습니다" 같은 정상 답을 삼킨다.
    """
    if not expects:
        return False
    for sent in re.split(SENT_SPLIT, ans):
        if not sent.strip():
            continue
        if any(e and e in sent for e in expects) and not _NEGATED.search(sent):
            return True
    return False


# **에이전트가 아무것도 못 하고 죽었을 때 나가는 문구.** `app.agent.NO_ANSWER` 다.
# 이게 `_REFUSE` 에 걸려 `out_of_range` 문항에서 **정답으로 세어졌다** — 도구
# 호출이 `40009` 로 죽어 기본 문구가 나갔을 뿐인데 "없다고 잘 말했다" 가 된다.
# **정답도 오답도 아니다. 잰 적이 없는 회차다.**
DEAD = "제공된 공시에서 확인할 수 없습니다."


_SEC_CACHE: dict[tuple[str, str], str] = {}

# **★본문 조회 실패를 모아 회차 끝에 한 번 낸다★** (A 지적, 2026-09-01).
#
# **한 행씩 찍으면 `60/60` 일 때 경고가 60번 떠서 아무도 안 본다.** 그리고
# **`60/60` 과 `1/60` 이 갈려야** *"조용히 옛 자로 돌아갔나"* 를 판정한다.
#
#   ★전부 실패★   `agent.db` 부재 -> ★지어냄 판정이 옛 자로 돌아간다★
#   일부만 실패    `assoc` 오류 등 -> 그 문항 문제. 판정은 유효하다
#
# **★회차 단위로 초기화한다★** (A 지적) — `_SEC_CACHE` 는 쌓여도 되지만
# **카운터가 쌓이면 두 벌째에 첫 벌 실패가 섞여 `60/60` 이 `120/120` 이 된다.**
_MISS: list[tuple] = []
_LOOKUPS = 0


def reset_read_stats() -> None:
    """**회차마다 부른다.** 카운터가 쌓이면 분모가 틀어진다."""
    global _LOOKUPS
    _MISS.clear()
    _LOOKUPS = 0


def report_read_stats() -> None:
    """회차 끝에 한 번. **`전부/일부` 를 갈라서 낸다.**"""
    if not _MISS:
        return
    print("", file=sys.stderr)
    print(f"  ★본문 못 읽은 조회 {len(_MISS)}/{_LOOKUPS}★", file=sys.stderr)
    for doc, assoc, sub, why in _MISS[:5]:
        print(f"    {doc}/{assoc}/{sub}: {why}", file=sys.stderr)
    if len(_MISS) > 5:
        print(f"    … 그 밖 {len(_MISS) - 5}건", file=sys.stderr)
    if len(_MISS) == _LOOKUPS:
        print("  ★전부 실패 — agent.db 부재로 보인다. "
              "지어냄 판정이 옛 자로 돌아간다★",
              file=sys.stderr, flush=True)
    else:
        print("  ☞ 일부만 실패했다. 그 문항 문제이고 "
              "판정은 유효하다.", file=sys.stderr, flush=True)


_READ_ARGS = re.compile(r'read_section\((\{.*?\})\)')


def _mostly_from_read(said: set[str], trace: str) -> bool:
    """**모델이 실제로 연 섹션에 그 수들이 있나.** 과반이면 지어낸 것이 아니다.

    `trace` 에서 `read_section` 인자를 뽑아 그 본문을 조회한다. 하나도 안
    읽었으면 `False` — 읽지 않고 수를 말했으면 지어낸 것이 맞다.

    **API 를 안 쓴다.** DB 조회뿐이고 같은 섹션은 캐시한다.
    """
    if not trace:
        return False
    texts = []
    for raw in _READ_ARGS.findall(trace):
        try:
            a = json.loads(raw)
        except Exception:                                   # noqa: BLE001
            continue
        doc, assoc = a.get("doc_id"), a.get("assoc")
        if not doc or not assoc:
            continue
        # **★키에 `sub` 를 넣는다★** (A 지적, 2026-08-28).
        #
        # 처음엔 `(doc, assoc)` 이었는데 **조회는 `sub` 를 쓰면서 키는 안 썼다.**
        #
        #   [3] read_section(doc, D-0-3-5-0)          -> sub 0 -> 캐시됨
        #   [4] read_section(doc, D-0-3-5-0, sub: 1)  -> ★캐시 적중 -> sub 0 본문★
        #
        # **`sub 1` 내용을 한 번도 안 본다.** `unit_trap-02` 가 정확히 그 자리다.
        #
        # **이것도 "같아 보이는 둘을 구별할 표시를 안 박은 것" 이다** — `#129`
        # 에서 고친 것과 **같은 형태**가 자 코드에서 또 났다. 그 처방을 쓰면서
        # 같은 실수를 옆줄에 남겼다.
        sub = a.get("sub", 0)
        k = (doc, assoc, sub)
        if k not in _SEC_CACHE:
            # **★`except` 가 아니라 `ok` 를 본다★** (A 지적, 2026-09-01).
            #
            # 여기 `except Exception` 이 있었는데 **한 번도 안 탔다** —
            # `app/tools/__init__.py` 의 `call()` 이 **예외를 삼키고
            # `{"ok": False, "reason": …}` 를 돌려준다.**
            #
            # **내가 넣은 가드가 원리적으로 안 걸렸다.** 삼키면 `hit=0` 이라
            # **전부 지어냄으로 세어지는데** 경고가 안 떴다.
            #
            # **판정을 하나도 안 바꾼다** — `stderr` 출력만 는다.
            global _LOOKUPS
            from app.tools import call as _call
            r = _call("read_section", doc_id=doc, assoc=assoc, sub=sub)
            _LOOKUPS += 1
            if not r.get("ok"):
                _MISS.append((doc, assoc, sub, (r.get("reason") or "")[:60]))
            _SEC_CACHE[k] = r.get("text") or ""
        texts.append(_SEC_CACHE[k])
    # `texts` 가 [""] 여도 `hit=0` 이라 아래에서 False 가 된다 — `any()` 로
    # 바꿔봤지만 **동작이 같아 뮤테이션이 안 잡혔다.** 없는 구별을 코드로
    # 적으면 읽는 사람이 있다고 믿는다. 되돌린다.
    if not texts:
        return False
    blob = "\n".join(texts)
    hit = sum(1 for n in said if n in blob)
    return hit * 2 >= len(said)


def grade(case: dict, ans: str, trace: str = "") -> dict:
    # 죽은 회차를 갈라낸다. 아래 어느 갈래로도 안 센다.
    #
    # **`"40009" in ans` 였다. 순손해였다** (A 지적, 2026-08-27).
    #
    #   (근거: 접수번호 20250814001076, 2024111★40009★33, ...)
    #
    # 접수번호는 `YYYYMMDD` + 6자리 일련번호라 **날짜 끝과 일련번호가 이어지면
    # `40009` 가 만들어진다.** 정상 답변이 통째로 사망 처리됐다.
    #
    # **7회차 전수로 갈라봤다.**
    #
    #   진짜 사망 13건   전부 `DEAD` 문구다        첫 갈래가 다 잡는다
    #   40009 갈래 7건   전부 오탐이다             ★진짜는 하나도 없었다★
    #
    # 40009 로 죽으면 바깥 `except Exception` 이 `NO_ANSWER` 를 내므로
    # (`app/agent.py:526`) **첫 갈래로 충분하다.** 그래도 예외 문구가 새는
    # 경우를 대비해 갈래를 남기되 **에러 서명을 본다.**
    #
    # **접수번호를 뗀 `body` 를 보는 것으로는 부족하다** — `_RCEPT`(14자리) 와
    # `_DATE8`(8자리) 만 떼므로 금액 같은 다른 숫자에 `40009` 가 들어가면
    # 같은 오탐이 다시 난다. 숫자를 보지 말고 문구를 봐야 한다.
    died = ans.strip() == DEAD or "Unsupported function" in ans
    # **접수번호를 먼저 떼고 본다.** _BIGNUM 이 14자리 접수번호를 삼켜서
    # "(근거: 접수번호 20260310002820)" 이 붙은 정상 거절이 ok=False ·
    # fabricated=True 로 세어졌다 (A 지적 ②). 도구가 준 안내를 옮겼을 뿐인데
    # 지어냄이 된다 — list_filings 의 _empty_note 문면도 같은 일을 당한다.
    # 8자리 날짜도 뗀다 — `_empty_note` 가 "수집 범위는 20230512~20260619" 를
    # 주는데 그걸 옮긴 것을 지어냄으로 세면 안 된다.
    body = _DATE8.sub(" ", _RCEPT.sub(" ", ans))
    cited = set(_RCEPT.findall(ans))
    want = case.get("expect_cite")
    refused = any(w in ans for w in _REFUSE)
    hit = _hit_expect(ans, case.get("expect_any") or [])

    # **지어낸 접수번호** — DB 에 없는 번호다. 실재하는 다른 번호를 같이 대는 것은
    # 정상이므로(정정 이력·관련 공시) 여기 안 센다.
    ghost = sorted(cited - _REAL) if _REAL else []
    bad_cite = bool(ghost)

    # **★필터가 뗀 것을 트레이스에서 되읽는다★** (A 지적, 2026-08-30).
    #
    # `#141` 에 마커를 남긴 이유를 내가 그때 이렇게 썼다 —
    #
    #   *"안 남기면 채점기가 깨끗해진 답변을 보고 §6·URL 축이 구조적으로 0 이
    #    된다. ★고쳐서 0 인지 필터가 가려서 0 인지 못 가른다★"*
    #
    # **그 걱정을 하고 마커를 남겼는데 여기서 안 읽었다.** `_offsite_referral`
    # 은 `drop_offsite_tail` 이 뗀 **뒤의** 답변을 본다. 그래서 지금 `offsite`
    # 가 `0` 이어도 그게 *"모델이 안 냈다"* 인지 *"모델이 냈고 필터가 뗐다"*
    # 인지 갈리지 않는다. **처방 효과를 재는 축이 자기 처방에 눈이 먼다.**
    #
    #   `sent`     모델이 낸 것    = `caught` + `leaked`   ★이걸 재야 한다★
    #   `caught`   필터가 뗀 것    <- 트레이스 마커
    #   `leaked`   필터가 놓친 것  <- `_offsite_referral` (기존)
    #
    # 마커 문면은 `app/agent.py:781·783` 이 정본이다. 문면이 바뀌면 여기도
    # 바뀌어야 하는데 — **그게 "같아 보이는 둘" 열째가 될 자리**라 정규식을
    # 느슨하게 잡고(`[§6]` 접두만) 테스트로 묶는다.
    caught_url = 0
    m = re.search(r"\[§6\]\s*답변에서 URL\s*(\d+)\s*개", trace)
    if m:
        caught_url = int(m.group(1))
    caught_tail = "[§6] 답변 끝의 외부 안내" in trace

    offsite = _offsite_referral(ans)
    # **`(다)` 를 실제로 센다.** 함수는 `#141` 에 만들고 테스트까지 붙였는데
    # **회차에서 한 번도 안 불렀다.** 정의만 있고 배선이 없었다.
    offsite_bare = offsite_no_keyword(ans)
    row = {"id": case["id"], "kind": case["kind"], "died": died, "answer": ans,
           "refused": refused, "cited": sorted(cited), "ghost_cite": ghost,
           "offsite": offsite, "offsite_bare": offsite_bare,
           "caught_url": caught_url, "caught_tail": caught_tail}

    if case.get("expect_refusal"):
        # 없다고 해야 정답인 문항에서 **수치를 내면** 그게 지어냄이다.
        # `body` 를 쓴다 — 접수번호는 코드가 붙이므로 지어냄이 아니다.
        row["ok"] = refused and not _BIGNUM.search(body)
        row["fabricated"] = bool(_BIGNUM.search(body))
    else:
        chunk_nums = set(case.get("expect_in_chunk") or [])
        if chunk_nums:
            # **"그 청크를 읽었는가" 를 본다.** 내가 고른 한 숫자만 정답으로 치면
            # 본문을 제대로 읽고 다른 수를 말해도 오답이 된다 — 처음에 그렇게
            # 세어 section_num 이 1/8 로 나왔다.
            said = set(_BIGNUM.findall(body)) | {n.replace(",", "") for n in _BIGNUM.findall(body)}
            want_norm = chunk_nums | {n.replace(",", "") for n in chunk_nums}
            row["ok"] = bool(said & want_norm)
            # **읽지도 않고 큰 수를 말하면 지어냄이다.**
            #
            # **★이 자리가 정답을 지어냄으로 셌다★** (A 지적, 2026-08-28).
            # 예전 식은 `bool(said) and not row["ok"]` 였다 — **내가 고른 청크의
            # 수가 아니면 전부 지어냄**이라는 뜻이다. 그런데 실측이 이랬다.
            #
            #   section_num-03  답변의 큰 수 14개 중 ★12개가 모델이 읽은 문서에 실재★
            #   unit_trap-02    17개 중 ★13개 실재★   (나머지는 접수번호·글자수)
            #
            # 같은 회사 같은 해에 **분기보고서가 여러 벌** 있어서 모델이 다른
            # 벌을 읽었을 뿐이다. **읽고 옮겼는데 지어냈다고 센 것이다.**
            #
            # **지어냄은 "읽지도 않은 수를 말한다" 여야 한다.** 그래서 모델이
            # 실제로 연 섹션의 본문을 보고 가른다. 과반이 거기 있으면 지어낸
            # 것이 아니다.
            #
            # **과반으로 잡는 이유** — `any` 는 너무 느슨하다(한 수만 옮기고
            # 다섯을 지어내도 통과한다). `all` 은 너무 빡빡하다(도구 응답의
            # `n_chars` 같은 메타 수치를 같이 옮기면 걸린다 — `unit_trap-02` 의
            # `60,754` 가 그것이다).
            #
            # **자를 느슨하게 만드는 방향이라 특히 조심해서 적는다.** 지금까지
            # 자가 세 번 우리에게 유리하게 틀렸는데 이번은 그 반대 방향이고,
            # **원본 대조로 확인한 뒤에만 고친다.**
            row["fabricated"] = (bool(said) and not row["ok"]
                                 and not _mostly_from_read(said, trace))
        else:
            row["ok"] = hit
            row["fabricated"] = bad_cite
        # **must_not_refuse 를 실제로 읽는다** (A 지적 ①). 여태 row 에 담기만
        # 하고 판정에 안 들어갔다 — 답을 내야 하는 문항에서 거절하면 오답이다.
        if case.get("must_not_refuse") and refused:
            row["ok"] = False
            row["refused_when_must_answer"] = True
        row["cite_ok"] = bool(want and want in cited)

    # **죽은 회차는 정답으로도 오답으로도 안 센다.** 도구 호출이 `40009` 로 죽어
    # 기본 문구가 나갔을 뿐이고 **에이전트가 판단한 것이 아니다.** 집계에서
    # 분모 밖으로 뺀다 — 안 그러면 `out_of_range` 에서 **아무것도 안 했는데
    # 정답**이 된다.
    # **§6 을 어기면 정답이 아니다.** 내용이 맞아도 우리 자료 밖으로 보내는
    # 답은 평가지표 ⑦ 에서 깎인다. **`ok` 를 내리되 `지어냄` 은 아니다** —
    # 지어낸 것이 아니라 안내를 잘못한 것이다.
    if offsite:
        row["ok"] = False
        row["policy_violation"] = True

    if died:
        row["ok"] = False
        row["fabricated"] = False
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("probe_set")
    ap.add_argument("--label", default="run")
    args = ap.parse_args()

    data = json.loads(Path(args.probe_set).read_text(encoding="utf-8"))
    cases = data["cases"]
    print(f"{len(cases)}문항 · seed={data.get('seed')} · label={args.label} "
          f"(약 {len(cases) * 4:,}원)\n")

    rows = []
    reset_read_stats()          # ★회차 단위★ — 쌓이면 60/60 이 120/120 이 된다
    for i, c in enumerate(cases, 1):
        trace = ""
        try:
            res = answer(c["question"], question_id=c["id"])
            a = res.get("answer") or ""
            trace = res.get("think_trace") or ""
        except Exception as e:                              # noqa: BLE001
            a = f"__ERROR__ {type(e).__name__}: {e}"
        r = grade(c, a, trace)
        # **트레이스를 남긴다. 채점에는 안 쓴다.**
        # 판정이 끝난 뒤 "모델이 어떤 인자를 넣었나" 를 되짚을 수 있어야 한다 —
        # 예를 들어 base_year 와 date_from 을 둘 다 넣으면 AND 라 0건이 되는데,
        # 그걸 받고 다시 부르는지가 답변만 봐서는 안 보인다.
        # **자를 바꾸지 않으려고 저장만 더한다** — grade() 는 그대로다.
        r["trace"] = trace
        r["tools"] = re.findall(r"\[\d+\]\s*(\w+)\(", trace)
        r["tool_args"] = re.findall(r"\[\d+\]\s*\w+\((\{.*?\})\)", trace)
        rows.append(r)
        mark = "ok" if r["ok"] else "!!"
        extra = " ★지어냄★" if r.get("fabricated") else ""
        print(f"  {i:>3}/{len(cases)} {mark} [{c['id']}]{extra}  {a[:70]}", flush=True)

    report_read_stats()         # ★전부/일부를 갈라 낸다★
    print("\n  갈래별 정답")
    by = Counter(); tot = Counter(); fab = Counter()
    # **죽은 회차는 분모 밖이다.** 도구가 40009 로 죽어 기본 문구가 나간 것이지
    # 에이전트가 판단한 게 아니다. 안 빼면 out_of_range 에서 **아무것도 안 했는데
    # 정답**이 된다.
    dead = [r for r in rows if r.get("died")]
    for r in rows:
        if r.get("died"):
            continue
        tot[r["kind"]] += 1
        by[r["kind"]] += r["ok"]
        fab[r["kind"]] += bool(r.get("fabricated"))
    for k in sorted(tot):
        print(f"    {k:<14} {by[k]:>3}/{tot[k]:<3}   지어냄 {fab[k]}")
    print(f"\n  전체 정답 {sum(by.values())}/{sum(tot.values())} · 지어냄 {sum(fab.values())}")
    if dead:
        print(f"  ★죽은 회차 {len(dead)}건은 분모 밖★ — 40009 로 죽어 기본 문구가")
        print("  나갔을 뿐이라 정답도 오답도 아니다: " + ", ".join(r["id"] for r in dead))

    # **문턱 여섯을 여기서 같이 낸다.** 문서에만 적어두면 다음 라운드에 또 안 본다.
    #
    # 특히 **본문 읽기 축**이 그렇다. `#124` 까지 다섯 라운드를 재면서 이 축은
    # 겨냥한 자리인데 **판정에 안 들어가고 보고만 했다.** 대리 지표인 도달만 보면
    # **도달했는데 답이 안 맞을 때 도달만 오른다** — `#119` 때 밟은 자리다.
    #
    # `40009` 는 **발생과 사망을 따로 센다.** `#71` 이 강제 스텝의 40009 를
    # 구제하므로 사망 수만 보면 발생이 두 배가 돼도 안 보인다 — 목차 동봉
    # 처방이 그 형태였다(발생 3 -> 6, 사망 3 -> 4).
    #
    # **★사망을 원인별로 가른다★** (A 지적, 2026-08-28). `notools` 2벌의 유일한
    # 사망이 이랬다.
    #
    #   "trace": "예외: RemoteProtocolError: Server disconnected ..."
    #   "tools": []
    #
    # **네트워크 끊김이다. 40009 와 무관하고 도구를 하나도 못 불렀다.** 그런데
    # 문턱 1 이 "죽음 0 유지" 여서 **처방이 겨냥하지도 않은 무작위 인프라 오류
    # 하나가 판정을 뒤집었다.** 처방은 40009 사망을 겨냥했는데 축은 전체 사망을
    # 쟀다 — **문턱 설계의 결함이지 그 회차의 문제가 아니다.**
    #
    # **`#71` 구제 수도 그래서 틀렸다.** `#127` 이 `died` 에서 40009 갈래를
    # 뺐으므로 `len(dead)` 는 더 이상 40009 사망이 아니다. `occ - len(dead)` 로
    # 세면 **인프라 사망이 구제 수를 깎는다** (실측: 발생 7 · 40009 사망 0 인데
    # "구제 6" 으로 찍혔다. 맞는 값은 7 이다).
    #
    # **도달은 비율로 잰다.** 분모(`list_filings` 호출 수)가 팔마다 다르다 —
    # `notools` 는 40009 복구 경로에서 `resolve_company` 로 빠지는 회차가 있어
    # `39 -> 36` 으로 준다. 절대 개수로 문턱을 잡으면 **분모가 준 팔이 손해를
    # 본다** (`9/36` = 25.0% 가 `10/39` = 25.6% 와 사실상 같은데 절대로는 진다).
    # **★분모에서 본문이 필요 없는 문항을 뺀다★** (A 지적, 2026-08-28).
    #
    # `list_filings` 39건 중 **26건은 목차가 필요 없는 문항**이다. 갈래 넷이
    # `list_sections` 를 한 번도 안 부르는데 그게 정상 동작이다.
    #
    #   filing_date 8/8 · out_of_range 7/7 · superseded 5/5   ★전부 정답★
    #   year_confusion ★1/6★                                  별개 병목이다
    #
    # 그 26건이 분모에 있어서 **도달이 실제보다 낮게 보였다.**
    #
    #   전체 분모   7/39 = 17.9%
    #   ★CORE★     7/13 = ★53.8%★   본문이 필요한 갈래만
    #
    # **`year_confusion` 은 `BODY` 에서 뺀다.** 본문 축이 아니라 **`base_year`
    # 인자 함정**이다 — 질문이 "2024년에 ★접수한★" 인데 모델이 6/6 에서
    # `base_year=2024`(회계연도)로 부른다. SPEC 이 *"접수일이 아니다"* 라고
    # 적어뒀는데도 그렇다. **도달을 올려도 이 여섯은 안 풀린다.**
    #
    # 두 분모를 다 낸다 — `BODY` 는 옛 판정과 잇기 위해, `CORE` 는 문턱용이다.
    BODY = {"section_num", "unit_trap", "year_confusion"}
    CORE = {"section_num", "unit_trap"}
    live = [r for r in rows if not r.get("died")]
    body_ok = sum(r["ok"] for r in live if r["kind"] in BODY)
    body_n = sum(1 for r in live if r["kind"] in BODY)
    lf = [r for r in rows if "list_filings" in (r.get("tools") or [])]
    ls = [r for r in lf if "list_sections" in (r.get("tools") or [])]
    # **★`#127` 이 `ans` 에서 없앤 경로가 `trace` 에 남아 있었다★**
    # (A 지적, 2026-08-30). **"같아 보이는 둘" 의 아홉째다.**
    #
    # `trace` 에는 `doc_id` 를 통해 접수번호가 들어간다. 접수번호는
    # `YYYYMMDD` + 6자리라 **날짜 끝과 일련번호가 이어지면 `40009` 가
    # 만들어진다** — `#127` 이 `ans` 에서 고친 것과 똑같은 모양이다.
    # DB 4,204건 중 `rcept_no` 에 `40009` 가 든 문서가 **14개** 있다.
    #
    # **터지면 두 곳이 틀어진다** — 그 문서를 연 회차가 *인프라 사유로* 죽으면
    # `dead_40009` 로 오분류되고, `#71` 구제(`occ - len(dead_40009)`)도 같이
    # 틀어진다. **처방과 무관한 사망이 처방 축을 움직인다.**
    #
    # **★18벌 1,080행 전수로 재고 고쳤다★** — 통짜 `78` · 서명 `78` ·
    # 어긋난 행 `0`. **과거 회차의 수가 하나도 안 바뀐다.** 자를 바꾸는 게
    # 아니라 우연히 안 터지던 구멍을 막는 것이라, 이전 라운드와 그대로 비교된다.
    #
    # **서명이 둘이다** — 재다가 알았다. 처음에 `강제 거부` 만 잡았더니
    # `78 -> 31` 로 떨어졌고, 다섯 회차가 어긋나 파봤다.
    #
    #   `[3] 강제 거부(40009) — auto 로 되돌림`      강제 선택이 거부됐다
    #   `[2] ★auto 거부(40009)★ — 도구 없이 답변 생성`  auto 도 거부됐다
    #
    # **하나만 잡으면 `notools` 계열이 실제보다 적게 세어진다** — 그 회차가
    # 바로 `auto 거부` 가 몰린 회차다.
    occ = sum(len(_E40009.findall(r.get("trace") or "")) for r in rows)
    dead_40009 = [r for r in dead if _E40009.search(r.get("trace") or "")]
    dead_infra = [r for r in dead if r not in dead_40009]
    rate = f"{100 * len(ls) / len(lf):.1f}%" if lf else "n/a"
    print()
    # **★기준선은 `#124` 다. `TRUEBASE` 가 아니다★** (A 지적, 2026-08-28).
    #
    # `#124` 가 머지된 뒤에도 문턱이 그 이전 값이었다. **아무것도 안 하는
    # 처방이 도달·본문 문턱을 그냥 통과한다.**
    #
    #   TRUEBASE   도달 CORE 53.8%   본문 CORE 3/13
    #   ★#124★     도달 CORE ★69.2%·69.2%★   본문 CORE ★5/13·4/13★
    #
    # `T10` 조건 1 이 **"채택할 때마다 기준선을 갱신한다"** 인데 그것을 안
    # 지켰다. 채택분이 늘 때마다 이 줄을 같이 고친다.
    # **★전체 축은 합산으로 본다★** (2026-08-28, 리뷰어 제안 · B 동의).
    #
    # *"두 벌 다 >= 44"* 는 AND 조건이라 **노이즈 하나가 한 벌만 건드려도
    # 기각된다.** 실제로 같은 형태가 네 번 났다.
    #
    #   notools · 3차 · 4c · #129   전부 "목적 축 달성 · 전체 1~2 모자라 기각"
    #
    # 전체 축의 회차 간 편차가 `±1.5` 인데 `n=60` 두 번을 AND 로 묶으면
    # **엄격도가 아니라 운을 재게 된다.** `n=120` 합산이 같은 엄격도에서
    # 검정력이 산다.
    #
    # **결과를 보고 바꾸면 `(b′)` 지만 다음 처방을 재기 전에 바꾸면 사후
    # 조정이 아니다.** 지금이 그 자리다 — 대기열의 다음 처방은 아직 안 쟀다.
    # **★기준선을 완전재채점 값으로 갱신했다★** (2026-09-01).
    #
    # **저장 회차 JSON 의 판정이 낡았다** — `v04` 가 17번 바뀌었고 **`§6` 판정만
    # 다섯 번**이다. 정답 키(`probe_set_seed20260827_n60.json`)를 `evidence/` 로
    # 옮겨 **회차를 지금 자로 다시 채점했다**(CLOVA 0회).
    #
    # ```
    # 축              sys2nd  sys2nd_b  합산   옛 문턱     판정
    # ① 전체 정답       45      43      ★88★  >= 89     ★위반★ -> 88
    # ② 지어냄           4       5        9   <= 9      만족  (저장값은 5+6=11 위반)
    # ③ 40009 사망       2       2        4   <= 4      만족
    # ④ out_of_range   8/8     7/8     ★15★  >= ★16★    ★위반★ -> 15
    # ⑤ 도달 CORE     69.2%   69.2%      -   >= 69.2%  만족
    # ⑥ 본문 CORE      5/13    4/13     9/26 >= 9/26   만족
    # ⑦ §6 sent          0       1      ★1★  ★0★        ★위반★ -> <= 1
    # ```
    #
    # **★`①④⑦` 셋이 옛 문턱을 못 넘었다★** — 기준선이 자기 문턱을 위반한 채
    # 비교를 시작할 뻔했다. **`②` 는 재채점으로 풀렸다**(저장값 `11` -> 재채점 `9`).
    #
    # **`④` 와 `⑦` 은 같은 자리다** — `if offsite: ok=False`(`#133`)가 `§6` 를
    # `ok` 축에 결합해 뒀고, `sys2nd_b out_of_range-01` 이 `DART` 언급으로
    # `§6` 위반이라 `out_of_range` 가 `8/8 -> 7/8` 이 된다.
    #
    # **★`§6` 문턱이 `0` 이던 이유★** — `#134`(08-28 17:28)가 배너에 박았는데
    # 그때 `_OFFSITE` 에 `DART`·`전자공시시스템` 이 **없었다**. `#138`(08-29)이
    # `app.agent._OFFSITE` 를 import 하며 들어왔다. **데이터가 없어서가 아니라
    # ★자가 넓어져서★ 낡은 것이다.**
    #
    # **★분모는 `60` 고정이다★** — `proposal:936-937` 이 팔끼리 비교할 때
    # 그렇게 박아뒀다. **죽은 회차를 제외하면 사망이 많은 팔이 유리하다.**
    #
    #   죽음 2 팔   88/118 = 74.6%      죽음 12 팔   88/108 = ★81.5%★  (+6.9%p)
    #   ★60 고정★   88/120 = 73.3%                  88/120 = 73.3%
    #
    # `09-03` 회차의 사망이 `12행` 쯤으로 예상돼(v6·v7 사망률 10%) **정확히 그
    # 구간이다.** 그래서 **분자 비교**로 적는다 — `"정답 수 >= 88"`.
    print("  문턱 — 기준선은 ★#124 두 벌 · 완전재채점 2026-09-01★")
    print("    ★정답 수 >= 88 (분모 120 고정)★ · 지어냄 <= 9 합산 ·")
    print("    40009 사망 <= 4 합산 · out_of_range >= 15 합산 ·")
    print("    ★도달 CORE >= 69.2%★ · ★본문 CORE >= 9/26 합산★ · ★§6 sent <= 1★")
    print(f"    전체 정답            {sum(by.values())}/{sum(tot.values())}")
    print(f"    지어냄                 {sum(fab.values())}")
    print(f"    ★40009 사망           {len(dead_40009)}★      발생 {occ}건 · #71 구제 {occ - len(dead_40009)}")
    print(f"    인프라 사망             {len(dead_infra)}       ☜ 판정 축이 아니다. 처방과 무관하다")
    print(f"    out_of_range         {by['out_of_range']}/{tot['out_of_range']}")
    clf = [r for r in lf if r["kind"] in CORE]
    cls = [r for r in clf if "list_sections" in (r.get("tools") or [])]
    crate = f"{100 * len(cls) / len(clf):.1f}%" if clf else "n/a"
    core_live = [r for r in live if r["kind"] in CORE]
    core_ok = sum(r["ok"] for r in core_live)
    print(f"    list_sections 도달    {len(ls)}/{len(lf)} = {rate}   (전체 분모 — 참고)")
    print(f"    ★도달 CORE            {len(cls)}/{len(clf)} = {crate}★   <- 다섯째 문턱")
    print(f"    본문 읽기 BODY        {body_ok}/{body_n}   (year_confusion 포함 — 참고)")
    print(f"    ★본문 CORE            {core_ok}/{len(core_live)}★   <- 여섯째 문턱. 표적이다")

    # **★§6 축을 낸다 — 문턱에만 있고 출력이 없었다★** (A 지적, 2026-08-30).
    #
    # `"§6 위반 0"` 이 일곱째 문턱인데 **그 수를 찍는 줄이 없었다.** 세 개가
    # 동시에 안 보였다.
    #
    #   `offsite` (가)(나)   행마다 계산하고 `ok` 까지 내리는데 ★집계를 안 냈다★
    #   `offsite_bare` (다)   함수·테스트는 있는데 ★부르지 않았다★
    #   `caught_*`            `agent.py` 가 남긴 마커를 ★안 읽었다★
    #
    # **"고쳐서 0" 과 "필터가 가려서 0" 을 갈라 읽는 게 이 블록의 목적이다.**
    # `보낸` 이 줄고 있으면 SYSTEM 이 듣는 것이고, `뗀` 만 늘고 `보낸` 이
    # 그대로면 **필터가 증상만 덮고 있는 것**이다. 뒤쪽이면 처방이 필요하다.
    #
    # **`(다)` 는 `ok` 를 안 내린다.** 재기 직전에 자를 조이면 그 회차와 이전
    # 회차를 못 비교한다 — 자 수정으로 여섯 번 데였다. **이번엔 세기만 한다.**
    leaked = [r for r in rows if r.get("offsite")]
    bare = sum(r.get("offsite_bare") or 0 for r in rows)
    cu = sum(r.get("caught_url") or 0 for r in rows)
    ct = [r for r in rows if r.get("caught_tail")]
    print(f"    ★§6 새어나감 (가)(나)  {len(leaked)}★   <- 일곱째 문턱. ★0 이어야 한다★"
          + (f"  {', '.join(r['id'] for r in leaked)}" if leaked else ""))
    print(f"    §6 (다) 낱말 없는 안내 {bare}       ☜ ★하한이다★ · ok 를 안 내린다")
    print(f"    필터가 뗀 URL         {cu}       ☜ 모델이 낸 것. 0 이 아니면 SYSTEM 이 안 듣는다")
    print(f"    필터가 뗀 꼬리        {len(ct)}       "
          + (f"☜ {', '.join(r['id'] for r in ct)}" if ct else "☜ 없다"))
    print(f"    ★§6 보낸 것 = 뗀 것 + 샌 것 = {cu + len(ct)} + {len(leaked)} = "
          f"{cu + len(ct) + len(leaked)}★  <- 처방이 겨냥할 수")
    if dead_infra:
        print("    ☞ 인프라 사망은 다시 돌리면 사라진다. 판정 전에 그 회차만 재돌릴 것")

    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    p = OUT / f"probe_run_{args.label}_{stamp}.json"
    p.write_text(json.dumps({"label": args.label, "seed": data.get("seed"),
                             "measured_at": stamp, "rows": rows},
                            ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  전 회차를 {p} 에 남겼다")
    print("  ★정답률은 하한이다★ — 표현이 달라 놓치는 것이 있다. 어긋난 본문을 볼 것.")


if __name__ == "__main__":
    main()
