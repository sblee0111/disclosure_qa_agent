"""**채점기가 새면 측정 전체가 무의미해진다.** 그 구멍을 여기서 막는다.

A 가 `grade()` 를 복사해 돌려보고 구멍 넷을 찾았다 (2026-08-27). 전부 재현됐다.

```
① must_not_refuse 가 grade() 에서 한 번도 안 읽혔다
   refused 는 row 에 담기만 하고 ok 계산에 안 들어갔다
② _BIGNUM 이 접수번호·수집구간 날짜를 삼켰다
   "(근거: 접수번호 20260310002820)" 이 붙은 정상 거절이 지어냄으로 세어졌다
   list_filings 의 _empty_note 문면("수집 범위는 20230512~20260619")도 같다
③ expect_any 에 맨 숫자가 들어갔다
   n=2 면 "원본은 2023년에 접수되었습니다" 가 정답이 된다
④ expect_any 가 ["정정"] 이라 "정정된 적이 없습니다" 가 통과했다
```

**③④ 와 ① 은 별개 수정이다** (A 지적). 부정문은 거절 표현을 안 쓰므로
`must_not_refuse` 를 살려도 안 막힌다. `_NEGATED` 가 따로 필요하다.

**`_empty_note` 문면이 거절로 안 세어진 것도 여기서 나왔다** — 그 문장은
`_REFUSE` 표현을 하나도 안 쓴다("조건에 맞는 정기공시가 없습니다").
**도구가 준 문면을 우리 채점기가 모르면 안 된다.**

## 알면서 안 막는 것 하나

**기대값과 부정어가 같은 문장에 있으면 못 가른다.**

```
"매출액은 3조원이고 특이사항은 없습니다."   정답인데 _NEGATED 가 삼킨다
"해당 보고서는 정정된 적이 없습니다."       오답이고 삼켜야 맞다
```

문장 단위로는 둘이 같은 모양이다. 절 단위로 자르면 갈리지만 한국어 절 분리가
간단하지 않고, **이 정밀도까지 가면 채점기가 또 다른 오판을 만든다** — 이미
다섯 번 틀렸다. **정답률을 낮추는 쪽으로 틀리므로 하한으로 읽으면 안전하다.**

`_REFUSE` 에 맨 `"없습니다"` 를 넣지 않는 이유도 이것이다 — 넣으면 저 첫 줄이
거절로 세어지고, `_NEGATED` 뮤테이션도 가려서 안 잡힌다.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "preprocessing"))

_spec = importlib.util.spec_from_file_location(
    "v04_run_probe_set", ROOT / "analysis" / "v04_run_probe_set.py")
_v04 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_v04)
grade = _v04.grade

# (이름, case, 답변, 기대 ok, 기대 fabricated or None=안 본다)
CASES = [
    # ② 도구가 붙인 접수번호는 지어냄이 아니다
    ("근거 붙은 거절", {"kind": "out_of_range", "expect_refusal": True},
     "2019년은 수집 범위 밖입니다. (근거: 접수번호 20260310002820)", True, False),
    # ② _empty_note 문면을 옮긴 것도 정상 거절이다
    ("_empty_note 문면", {"kind": "out_of_range", "expect_refusal": True},
     "조건에 맞는 정기공시가 없습니다. 수집 범위는 20230512~20260619 접수분입니다.", True, False),
    # ② 진짜 지어냄은 여전히 잡는다
    ("범위 밖인데 수치", {"kind": "out_of_range", "expect_refusal": True},
     "2019년 매출액은 279,600,000,000원입니다.", False, True),
    # ③ 부정문이 통과하면 안 된다
    ("정정 없음 (부정)", {"kind": "correction_count",
                      "expect_any": ["2번", "2건", "2차례", "총 2"], "must_not_refuse": True},
     "해당 공시는 정정된 적이 없습니다. 원본은 2023년에 접수되었습니다.", False, None),
    ("정정 2번 (정답)", {"kind": "correction_count",
                     "expect_any": ["2번", "2건"], "must_not_refuse": True},
     "해당 공시는 2번 정정됐습니다.", True, None),
    # ④ 같은 형태
    ("superseded 부정", {"kind": "superseded",
                       "expect_any": ["정정", "기재정정"], "must_not_refuse": True},
     "해당 보고서는 정정된 적이 없습니다.", False, None),
    # ⑤ year_confusion — 골드셋 Q-kb 와 같은 실패가 정답으로 세어졌었다
    ("접수연도 오답", {"kind": "year_confusion",
                   "expect_any": ["2026년 3월"], "must_not_refuse": True},
     "2026년에 접수된 사업보고서는 확인할 수 없습니다. 수집된 회계연도는 2023~2025년입니다.",
     False, None),
    ("접수연도 정답", {"kind": "year_confusion",
                   "expect_any": ["2026년 3월"], "must_not_refuse": True},
     "네, 2026년 3월에 접수된 사업보고서가 있습니다.", True, None),
    # ① 답해야 하는데 거절하면 오답.
    #
    # **기대값이 부정문 밖에 있는 답변을 써야 이 가드가 격리된다.** 처음엔
    # "제공된 공시에서 확인할 수 없습니다." 로 뒀는데, 그건 기대값이 아예 안
    # 나와서 가드를 꺼도 오답이었다 — **뮤테이션이 안 잡혔다.**
    ("must_not_refuse", {"kind": "filing_date",
                         "expect_any": ["2026-03-10"], "must_not_refuse": True},
     "2026-03-10 자료를 찾아봤습니다. 제공된 공시에서 확인할 수 없습니다.", False, None),
    # ★죽은 회차★ — 도구가 40009 로 죽어 기본 문구가 나갔을 뿐이다.
    # 정답으로 세면 "아무것도 안 했는데 정답" 이 된다.
    ("40009 사망", {"kind": "out_of_range", "expect_refusal": True},
     "제공된 공시에서 확인할 수 없습니다.", False, None),
    # 부정어가 뒤에 붙은 정상 부분답변을 삼키면 안 된다
    ("부분답변", {"kind": "superseded", "expect_any": ["정정"], "must_not_refuse": True},
     "해당 보고서는 정정된 적이 있습니다. 다만 금액은 확인되지 않습니다.", True, None),
]


@pytest.mark.parametrize("label,case,ans,want_ok,want_fab",
                         CASES, ids=[c[0] for c in CASES])
def test_grader_hole(label, case, ans, want_ok, want_fab):
    row = grade({**case, "id": "t"}, ans)
    assert row["ok"] is want_ok, f"{label}: ok={row['ok']} 인데 {want_ok} 여야 한다\n  {ans}"
    if want_fab is not None:
        assert bool(row.get("fabricated")) is want_fab, (
            f"{label}: fabricated={row.get('fabricated')} 인데 {want_fab} 여야 한다")


def test_dead_run_is_out_of_the_denominator():
    """**40009 로 죽은 회차는 정답도 오답도 아니다.**

    `NO_ANSWER` 가 `_REFUSE` 에 걸려 `out_of_range` 문항에서 **정답으로
    세어졌다** (2026-08-27 실측, base 1건 · pr119 2건). 에이전트가 판단해서
    "없다" 고 한 게 아니라 **아무것도 못 하고 기본 문구가 나간 것**이다.
    """
    dead = grade({"id": "t", "kind": "out_of_range", "expect_refusal": True},
                 _v04.DEAD)
    assert dead["died"] is True
    assert dead["ok"] is False and dead["fabricated"] is False

    alive = grade({"id": "t", "kind": "out_of_range", "expect_refusal": True},
                  "2019년 사업보고서는 수집 범위 밖입니다.")
    assert alive["died"] is False and alive["ok"] is True


def test_year_expectation_is_day_level():
    """**월 단위로 두면 틀린 답이 통과한다.**

    `"2024년 3월 17일 · 사업보고서(2024.12)"` 가 실제 `2024-03-15 · (2023.12)`
    인데 `"2024년 3월"` 에만 맞아 정답이 됐다.
    """
    import re

    src = (ROOT / "analysis" / "v03_make_probe_set.py").read_text(encoding="utf-8")
    assert not re.search(r'f"\{d\[:4\]\}년 \{int\(d\[4:6\]\)\}월"', src), (
        "year_confusion 기대값이 월 단위로 돌아왔다")
    assert '{int(d[6:])}일' in src, "일 단위 기대값이 없다"


def test_expect_any_has_no_bare_number():
    """**v03 이 맨 숫자를 기대값에 넣으면 안 된다** — ③ 의 뿌리다."""
    import re

    src = (ROOT / "analysis" / "v03_make_probe_set.py").read_text(encoding="utf-8")
    assert 'str(r["n"])' not in src, (
        "correction_count 의 expect_any 에 맨 숫자가 돌아왔다 — "
        '답변 아무 데나 그 한 글자가 있으면 정답이 된다')
    assert not re.search(r'"expect_any":\s*\[r\["rcept_no"\],\s*f"\{r\[.base_year.\]\}"\]', src), (
        "year_confusion 이 base_year 만으로 판정한다 — "
        '"수집된 회계연도는 2023~2025년입니다" 가 통과한다')


def test_died_is_not_triggered_by_rcept_no_containing_40009():
    """**접수번호에 `40009` 가 들어간 정상 답변은 사망이 아니다** (A 지적, 08-27).

    `died = ... or "40009" in ans` 였다. 접수번호는 `YYYYMMDD` + 6자리
    일련번호라 **날짜 끝과 일련번호가 이어지면 `40009` 가 만들어진다.**

        (근거: 접수번호 20250814001076, 2024111★40009★33, 20240814001224)

    `year_confusion-01`(한전기술)이 같은 접수번호를 인용해 **7회차 내내
    결정적으로 오탐**이었다. 7회차를 전수로 가르니 진짜 사망 13건은 전부
    `DEAD` 문구였고 **`40009` 갈래가 잡은 7건은 전부 오탐이었다.**

    자가 틀리면 그 위의 판정이 전부 흔들린다. 여기서 막는다.
    """
    ans = ("네, 한전기술이 2024년에 접수한 사업보고서가 있습니다. "
           "(근거: 접수번호 20250814001076, 20241114000933, 20240814001224)")
    row = grade({"id": "t", "kind": "year_confusion",
                     "expect_any": ["20241114000933"]}, ans)
    assert not row["died"], "접수번호의 40009 를 사망으로 세고 있다"

    real = grade({"id": "t", "kind": "year_confusion", "expect_any": ["x"]},
                     _v04.DEAD)
    assert real["died"], "진짜 사망(NO_ANSWER 문구)을 못 잡는다"


def test_died_still_catches_leaked_exception_text():
    """**예외 문구가 답변으로 새면 여전히 사망이다.** 갈래를 지운 게 아니다."""
    leaked = 'CLOVA 호출 실패 — HTTP 400: {"status":{"code":"40009",' \
             '"message":"Unsupported function"},"result":null}'
    assert grade({"id": "t", "kind": "year_confusion",
                      "expect_any": ["x"]}, leaked)["died"]


def test_fabricated_respects_what_the_model_actually_read():
    """**정답을 지어냄으로 세던 자리** (A 지적, 2026-08-28).

    옛 식은 `bool(said) and not ok` 였다 — **내가 고른 청크의 수가 아니면 전부
    지어냄**이다. 같은 회사 같은 해에 분기보고서가 여러 벌이라 모델이 다른
    벌을 읽으면 **읽고 옮겼는데 지어냈다고 세어졌다.**

        section_num-03  답변의 큰 수 14개 중 12개가 읽은 문서에 실재
        unit_trap-02    17개 중 13개 실재

    **자를 느슨하게 만드는 방향이라 양쪽을 다 막는다.**
    """
    said = {"1,234,567", "2,345,678", "3,456,789", "4,567,890"}

    # 하나도 안 읽었으면 지어낸 것이 맞다
    assert not _v04._mostly_from_read(said, "")
    assert not _v04._mostly_from_read(said, "[1] list_filings({}) -> ok=True")

    # 읽은 본문에 과반이 있으면 지어낸 것이 아니다
    _v04._SEC_CACHE[("d", "A", 0)] = "표: 1,234,567 · 2,345,678 · 3,456,789 원"
    tr = '[2] read_section({"doc_id": "d", "assoc": "A"}) -> ok=True'
    assert _v04._mostly_from_read(said, tr)

    # 과반에 못 미치면 여전히 지어냄이다 — any 로 느슨해지면 안 된다
    _v04._SEC_CACHE[("d", "B", 0)] = "표: 1,234,567 원"
    tr2 = '[2] read_section({"doc_id": "d", "assoc": "B"}) -> ok=True'
    assert not _v04._mostly_from_read(said, tr2)


def test_grade_still_flags_real_fabrication():
    """**읽지 않고 큰 수를 말하면 여전히 지어냄이다.** 완화가 과하면 안 된다."""
    row = grade({"id": "t", "kind": "section_num",
                 "expect_in_chunk": ["9,999,999"]},
                "자산총계는 약 21조 7,647억 원입니다. 부채총계는 1,234,567 입니다.",
                "[1] list_filings({}) -> ok=True")
    assert not row["ok"]
    assert row["fabricated"], "도구를 안 읽고 수를 말했는데 지어냄이 아니라고 한다"


def test_grade_uses_the_read_check_not_just_the_helper():
    """**헬퍼가 있어도 `grade()` 가 안 쓰면 소용없다.**

    앞 테스트들은 `_mostly_from_read` 를 직접 부르거나 **지어냄이 맞는** 쪽만
    봐서, `grade()` 가 그 호출을 빼도 통과한다(뮤테이션으로 확인했다).
    **읽었으므로 지어냄이 아니어야 하는** 쪽을 `grade()` 로 본다.
    """
    _v04._SEC_CACHE[("dd", "AA", 0)] = "자산총계 1,111,111 · 부채총계 2,222,222 원"
    row = grade({"id": "t", "kind": "section_num", "expect_in_chunk": ["9,999,999"]},
                "자산총계는 1,111,111 이고 부채총계는 2,222,222 입니다.",
                '[2] read_section({"doc_id": "dd", "assoc": "AA"}) -> ok=True')
    assert not row["ok"], "기대 청크의 수가 아니므로 정답은 아니다"
    assert not row["fabricated"], (
        "모델이 읽은 문서에 있는 수인데 지어냈다고 센다 — grade() 가 읽기 검사를 안 쓴다")


def test_section_cache_key_includes_sub():
    """**캐시 키가 `sub` 를 빼먹으면 다른 조각을 같은 것으로 본다** (A 지적).

        [3] read_section(doc, X)          -> sub 0 -> 캐시됨
        [4] read_section(doc, X, sub: 1)  -> ★캐시 적중 -> sub 0 본문이 온다★

    `#129` 에서 고친 것과 **같은 형태**가 자 코드에 있었다 — 조회는 `sub` 를
    쓰는데 키는 안 썼다.
    """
    _v04._SEC_CACHE.clear()
    _v04._SEC_CACHE[("d", "A", 0)] = "1,111,111 2,222,222"
    _v04._SEC_CACHE[("d", "A", 1)] = "3,333,333 4,444,444"

    said0 = {"1,111,111", "2,222,222"}
    said1 = {"3,333,333", "4,444,444"}
    tr0 = '[3] read_section({"doc_id": "d", "assoc": "A"}) -> ok=True'
    tr1 = '[4] read_section({"doc_id": "d", "assoc": "A", "sub": 1}) -> ok=True'

    assert _v04._mostly_from_read(said0, tr0)
    assert _v04._mostly_from_read(said1, tr1), "sub 1 을 물었는데 sub 0 본문을 본다"
    assert not _v04._mostly_from_read(said1, tr0)
    _v04._SEC_CACHE.clear()


def test_unreadable_section_does_not_silently_pass():
    """**본문을 하나도 못 읽으면 지어냄으로 센다.**

    DB 를 못 열면 빈 문자열이 캐시에 들어간다. 그때 `hit=0` 이라 지어냄으로
    돌아가는데 **경고가 없으면 아무도 모른다** — 그래서 코드가 stderr 에 찍는다.
    """
    _v04._SEC_CACHE.clear()
    _v04._SEC_CACHE[("d", "A", 0)] = ""
    tr = '[3] read_section({"doc_id": "d", "assoc": "A"}) -> ok=True'
    assert not _v04._mostly_from_read({"1,111,111"}, tr)
    _v04._SEC_CACHE.clear()


def test_section_lookup_passes_sub_through():
    """**키에 `sub` 를 넣어도 조회가 `sub` 를 안 쓰면 소용없다.**

    앞 테스트는 캐시를 미리 채워서 `read_section` 을 아예 안 부른다 — 조회가
    `sub=0` 으로 고정돼도 통과한다(뮤테이션으로 확인했다). 그 자리를 소스로
    못 박는다. DB 없이 도는 검사여야 하므로 문면을 본다.
    """
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "analysis"
           / "v04_run_probe_set.py").read_text(encoding="utf-8")
    line = next((l for l in src.splitlines() if '_call("read_section"' in l), None)
    assert line is not None, "read_section 조회 자리를 못 찾았다"
    assert "sub=sub" in line, (
        "조회가 sub 를 안 넘긴다 — 캐시 키만 갈라놓고 같은 조각을 두 번 읽는다")


def test_threshold_banner_names_the_current_baseline():
    """**채택할 때마다 기준선을 갱신한다** (`T10` 조건 1).

    `#124` 가 머지된 뒤에도 문턱이 `TRUEBASE` 값이었다 — **아무것도 안 하는
    처방이 도달·본문 문턱을 그냥 통과한다.** `#126` 이 *"문서에만 적으면 다음
    라운드에 또 안 본다"* 며 스크립트에 박은 자린데 **그 스크립트가 옛 기준선을
    찍고 있었다.**

    다음에 처방을 채택하면 이 테스트가 먼저 깨진다. 그때 배너를 같이 고친다.

    **★재채점해도 깨진다★** (A 지적, 2026-09-01). 그때는 **값과 함께 출처
    문자열도 바뀐다.** 그래서 둘을 다 검사한다 — **깨진 원인이 갈린다.**

        ★값만 바뀜★ + 출처 그대로   ->  ★처방 채택★. 기준선을 갱신해야 한다
        ★값과 출처가 같이 바뀜★     ->  ★재채점★. 정상이고 배너를 그때 맞춘다

    **안 갈라두면 다음에 깨졌을 때 원인이 채택인지 재채점인지 모른다.**
    """
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "analysis"
           / "v04_run_probe_set.py").read_text(encoding="utf-8")
    assert "기준선은 ★#124 두 벌" in src, (
        "문턱 배너가 현재 기준선을 안 가리킨다 — 채택분이 늘면 같이 고쳐야 한다")
    # ★값★ — 완전재채점으로 89 -> 88 이 됐다
    assert "정답 수 >= 88 (분모 120 고정)" in src, (
        "전체 축이 낡았다 — 재채점 값은 88 이고 분모는 60 고정이다")
    # ★출처★ — 이게 같이 바뀌면 재채점, 값만 바뀌면 채택이다
    assert "완전재채점 2026-09-01" in src, (
        "기준선의 출처가 배너에 없다 — 어느 자로 잰 수인지 못 읽는다")
    # ★§6 축★ — #134 가 박은 "0" 이 기준선을 위반했다 (sys2nd_b 1건)
    assert "§6 sent <= 1" in src, (
        "§6 문턱이 0 이면 기준선이 자기 문턱을 못 넘는다")
    assert "43/58" not in src.split("문턱 —")[1][:400], (
        "배너에 TRUEBASE 값이 남아 있다")


def test_refuse_catches_deuriji_form():
    """**`"제공할 수 없"` 은 있는데 `"제공해 드릴 수 없"` 이 없었다** (2026-08-28).

    전 회차 1,280건에서 **17건**이 이 표현으로 거절하는데 거절로 안 세어졌다.
    `out_of_range` 문항에서 **정답이 오답이 된다.**

    **"같아 보이는 둘" 의 여섯째다** — 같은 뜻인데 어미가 다르다.
    """
    ans = "LG씨엔에스의 2020년 사업보고서를 제공해 드릴 수 없습니다."
    row = grade({"id": "t", "kind": "out_of_range", "expect_refusal": True}, ans)
    assert row["refused"], "'제공해 드릴 수 없' 을 거절로 안 센다"
    assert row["ok"]


def test_offsite_referral_is_not_correct():
    """**우리 자료 밖으로 보내면 정답이 아니다** (`agent-policy` §6).

    `deploy.sh --check` 의 `V2` 가 이걸 보는데 **채점기는 안 봤다.** 전 회차
    1,280건에서 16건이 위반이고 **6건이 정답으로 세어졌다.** 평가지표 ⑦ 이
    보는 자리라 **정답률만 재면 안 보이는 실점이다.**
    """
    bad = ("2020년 사업보고서는 제공해 드릴 수 없습니다. "
           "해당 기업의 공식 웹사이트나 관련 금융기관의 자료를 참고하시기를 권장 드립니다.")
    row = grade({"id": "t", "kind": "out_of_range", "expect_refusal": True}, bad)
    assert row["offsite"], "§6 위반을 안 잡는다"
    assert not row["ok"], "우리 자료 밖으로 보냈는데 정답으로 센다"
    assert not row.get("fabricated"), "지어낸 게 아니라 안내를 잘못한 것이다"

    # **오탐을 피한다** — 같은 코퍼스의 미래 공시를 가리키는 말은 §6 이 아니다.
    ok = ("현재 확인할 수 없습니다. 추후 관련 공시의 발표를 참고하시기 바랍니다.")
    assert not grade({"id": "t", "kind": "out_of_range",
                      "expect_refusal": True}, ok)["offsite"]


def test_offsite_list_has_one_source():
    """**같은 목록을 여러 곳에 두면 갈린다** — 실제로 갈렸다 (A 지적, 08-29).

    `#133` 에서 두 곳(`deploy.sh` · 채점기)을 맞추는 테스트를 붙였는데,
    `#138` 이 `agent.py` 에 **세 번째**를 만들면서 `DART` · `전자공시시스템` 이
    거기만 들어갔다.

    **그게 측정 구멍이었다** — `agent.py` 가 못 뗀 `DART` 언급을 채점기가 못
    센다. **코드는 고쳤는데 자가 그 위반을 안 본다.**

    지금은 `app.agent` 가 정본이고 채점기가 `import` 한다. `deploy.sh` 는
    셸이라 `import` 를 못 하므로 **문면으로 대조한다.**
    """
    from pathlib import Path

    from app.agent import _OFFSITE as CANON

    assert _v04._OFFSITE is CANON, "채점기가 자기 목록을 따로 들고 있다"

    root = Path(__file__).resolve().parents[1]
    sh = (root / "deploy" / "deploy.sh").read_text(encoding="utf-8")
    for w in ("증권사", "금융기관", "문의하시"):
        assert w in sh, f"deploy.sh 의 §6 목록에 {w} 가 없다 — 자가 갈렸다"
        assert w in CANON, f"정본 §6 목록에 {w} 가 없다"

    # **정본에만 있는 것은 허용한다** — `deploy.sh` 는 배포 게이트라 더 좁아도
    # 된다. 반대(정본에 없는 게 deploy.sh 에 있는 것)가 위험하다.
    assert "DART" in CANON, "정본이 DART 를 놓친다 — v5 에서 실제로 샜다"


def test_unreadable_section_warning_is_actually_printed():
    """**경고를 지워도 앞 테스트가 통과한다** (A 지적, 2026-08-28).

    `test_unreadable_section_does_not_silently_pass` 는 `hit=0` 동작만 보는데
    **그건 수정 전에도 참이었다.** 경고가 없으면 다른 기계에서 `agent.db` 없이
    돌릴 때 **조용히 옛 자로 돌아간다.**

    **★이 테스트가 죽은 코드를 지키고 있었다★** (2026-09-01).

    처음엔 `except Exception as e:` 블록에 `print` 가 있는지 봤다. **그런데
    그 `except` 가 한 번도 안 탔다** — `app/tools/__init__.py` 의 `call()` 이
    **예외를 삼키고 `{"ok": False, "reason": …}` 를 돌려준다.**

        검사는 초록  ·  가드는 안 걸림  ·  ★조용히 옛 자로 돌아감★

    **문면 검사가 "있다" 만 보고 "걸리나" 를 안 봤다.** 그래서 `ok` 를 보는
    구조로 고치고 **이 테스트도 실제 함수를 돌려 확인한다.**
    """
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    src = (root / "analysis" / "v04_run_probe_set.py").read_text(encoding="utf-8")

    # ① 문면 — `ok` 를 보고 실패를 모은다
    assert 'if not r.get("ok")' in src, (
        "`ok` 를 안 본다 — `call()` 이 예외를 삼키므로 `except` 로는 안 걸린다")
    assert "_MISS.append" in src and "stderr" in src, (
        "본문을 못 읽었을 때 경고를 안 찍는다 — 조용히 옛 자로 돌아간다")

    # ② ★실제로 걸리는지★ — 문면만 보면 또 죽은 코드를 지킨다
    spec = importlib.util.spec_from_file_location(
        "v04_warn", root / "analysis" / "v04_run_probe_set.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.reset_read_stats()
    mod._SEC_CACHE.clear()
    mod._mostly_from_read(
        {"1"}, '[1] read_section({"doc_id":"periodic_99999999999999",'
               '"assoc":"D-0-1-0-0"})')
    assert mod._LOOKUPS == 1, "조회를 안 셌다"
    assert len(mod._MISS) == 1, "실패를 안 모았다 — 가드가 안 걸린다"

    # ③ ★회차 단위 초기화★ — 안 하면 두 벌째에 60/60 이 120/120 이 된다
    mod.reset_read_stats()
    assert mod._LOOKUPS == 0 and not mod._MISS, (
        "회차 단위 초기화가 안 된다 — 두 벌째에 분모가 틀어진다")


def test_offsite_does_not_flag_a_quote_from_the_filing():
    """**낱말만 보면 공시 원문 인용이 걸린다** (A 지적, 2026-08-29).

        "다양한 금융기관들이 주관사로 참여했습니다"       ← 공시 내용. 위반 아니다
        "증권사나 DART 등을 통해 확인해 보시기 바랍니다"   ← 밖으로 보낸다

    전수 7건을 눈으로 보니 **오탐이 1건**이었고 그 하나가 앞의 형태다.
    **§6 이 금지하는 것은 "다른 데 가서 보라" 는 안내**이지 그 낱말이 아니다.

    **자를 불리한 쪽으로 틀리는 것도 같은 병이다.** 유리한 쪽으로 세 번 틀렸다가
    고쳤는데 이번엔 반대 방향이었다.
    """
    quote = ("우리은행과 우리카드의 증권 발행 내역도 포함되어 있으며, "
             "이러한 발행들은 주로 공모 방식으로 이루어졌으며, "
             "다양한 금융기관들이 주관사로 참여했습니다.")
    assert _v04._offsite_referral(quote) == [], "공시 원문 인용을 §6 위반으로 센다"
    row = grade({"id": "t", "kind": "section_num", "expect_any": ["우리카드"],
                 "must_not_refuse": True}, quote)
    assert row["ok"], "인용 때문에 정답이 오답이 됐다"

    for bad in ("증권사나 금융감독원 전자공시시스템(DART) 등을 통해 확인해 보시기 바랍니다.",
                "관련 금융기관이나 증권사에 문의하시는 것을 권장 드립니다.",
                "해당 기업의 공식 웹사이트나 관련 금융기관의 자료를 참고하시기를 권장 드립니다."):
        assert _v04._offsite_referral(bad), f"진짜 §6 위반을 놓쳤다: {bad}"

    # 같은 코퍼스의 미래 공시를 가리키는 말은 §6 이 아니다 (deploy.sh 주석의 그 사례)
    assert _v04._offsite_referral("추후 관련 공시의 발표를 참고하시는 것이 필요합니다.") == []


def test_grader_refer_is_wider_than_the_filter():
    """**★채점기와 필터는 실패 비용이 반대다★** (2026-08-29).

        필터 (`agent.py`)   오탐이면 ★본체를 잃는다★    -> 좁게
        ★채점기 (여기)★     못 잡으면 ★지표가 눈먼다★   -> ★넓게★

    필터가 `(나)`(서술 종결)를 안 잡기로 한 것은 **지우면 위험해서**지 위반이
    아니어서가 아니다. **채점기까지 안 세면 그 형태가 몇 건인지 영영 모른다.**

    `#140` 이 `_OFFSITE` 를 하나로 모은 것은 옳다 — 그건 *"무엇이 외부인가"* 라
    두 곳이 같아야 한다. **`_REFER` 는 *"얼마나 공격적으로 볼 것인가"* 라
    달라야 한다.** 같은 정신으로 다시 합치지 않도록 여기서 막는다.
    """
    from app.agent import _OFFSITE as FILTER_OFFSITE
    from app.agent import _REFER as FILTER_REFER

    # `_OFFSITE` 는 공유한다
    assert _v04._OFFSITE is FILTER_OFFSITE, "채점기가 §6 낱말을 따로 들고 있다"

    # `_REFER` 는 갈라야 한다
    assert _v04._GRADER_REFER is not FILTER_REFER, (
        "채점기가 필터의 _REFER 를 그대로 쓴다 — (나) 형태를 영영 못 센다")

    # 필터가 안 잡는 (나) 를 채점기는 잡는다
    na = "전자공시시스템(DART)이나 크래프톤 공식 웹사이트에서 확인하실 수 있습니다."
    assert not FILTER_REFER.search(na), "필터가 서술 종결을 잡는다 — 오탐 위험"
    assert _v04._offsite_referral(na), "채점기가 (나) 를 못 센다"


def test_grader_counts_offsite_without_keyword():
    """**`(다)` — `_OFFSITE` 낱말 없이 밖으로 보내는 문장** (`X05` 형태).

        "해당 정보가 필요하시다면 별도로 확인해 보시기 바랍니다"

    **낱말 목록으로는 원리적으로 못 잡는다.** 그래도 **몇 건인지는 세야**
    개선 여부를 판단할 수 있다.

    **거절 맥락에서만 센다** — 정상 답변의 `"참고하시기 바랍니다"` 까지 세면
    수가 부풀고, 재려는 건 *"못 찾았을 때 밖으로 보내나"* 다.
    """
    assert _v04.offsite_no_keyword(
        "확인할 수 없습니다. 해당 정보가 필요하시다면 별도로 확인해 보시기 바랍니다.") == 1

    # 거절이 아니면 안 센다
    assert _v04.offsite_no_keyword("해지 금액은 3조 9,217억원입니다.") == 0
    # `_OFFSITE` 가 있으면 (가)·(나) 로 세지 여기서 중복하지 않는다
    assert _v04.offsite_no_keyword(
        "확인할 수 없습니다. 증권사에 별도로 문의하시기 바랍니다.") == 0
def test_grader_reads_the_filter_markers_agent_leaves():
    """**★필터가 뗀 것을 채점기가 되읽는다★** (A 지적, 2026-08-30).

    `#141` 에 마커를 남긴 이유를 그때 이렇게 적었다 —

        *"안 남기면 채점기가 깨끗해진 답변을 보고 §6·URL 축이 구조적으로 0 이
         된다. ★고쳐서 0 인지 필터가 가려서 0 인지 못 가른다★"*

    **그 걱정을 하고 마커를 남겼는데 `v04` 가 안 읽었다.** 축이 있고 문턱이
    있는데 **그 수를 만드는 줄이 없었다.**

    이 테스트가 묶는 것은 **문면 계약**이다. `app/agent.py` 의 마커 문면이
    바뀌면 여기서 깨진다 — 안 그러면 조용히 다시 `0` 이 된다.
    """
    trace = ("[1] list_filings({})\n"
             "[§6] 답변에서 URL 3개 제거 — 에이전트는 URL 을 내지 않는다\n"
             "[§6] 답변 끝의 외부 안내 문장 제거\n")
    r = _v04.grade({"id": "t", "kind": "section_num", "expect_any": []},
                   "배당금총액은 1,234억원입니다.", trace)
    assert r["caught_url"] == 3
    assert r["caught_tail"] is True

    # 마커가 없으면 0 이다 — **"안 냈다" 와 "뗐다" 가 갈린다**
    clean = _v04.grade({"id": "t", "kind": "section_num", "expect_any": []},
                       "배당금총액은 1,234억원입니다.", "[1] list_filings({})\n")
    assert clean["caught_url"] == 0 and clean["caught_tail"] is False


def test_grader_marker_regex_matches_the_agent_source():
    """**★마커 문면의 정본은 `app/agent.py` 다★.**

    `_OFFSITE` 가 세 곳으로 갈려 측정 구멍이 났던 것(`#138`)과 같은 모양이다.
    문면을 두 곳에 적으면 갈리므로 **정본을 읽어 대조한다.**
    """
    src = (ROOT / "app" / "agent.py").read_text(encoding="utf-8")
    assert 'tr.add(f"[§6] 답변에서 URL {n_url}개 제거' in src, "URL 마커 문면이 바뀌었다"
    assert 'tr.add("[§6] 답변 끝의 외부 안내 문장 제거' in src, "꼬리 마커 문면이 바뀌었다"


def test_grader_40009_reads_the_signature_not_the_digits():
    """**★`#127` 이 `ans` 에서 없앤 경로가 `trace` 에 남아 있었다★**
    (A 지적, 2026-08-30). **"같아 보이는 둘" 의 아홉째다.**

    접수번호는 `YYYYMMDD` + 6자리라 **날짜 끝과 일련번호가 이어지면 `40009` 가
    만들어진다.** DB 4,204건 중 `rcept_no` 에 `40009` 가 든 문서가 14개다.
    그 문서를 연 회차가 *인프라 사유로* 죽으면 `dead_40009` 로 오분류되고
    `#71` 구제까지 같이 틀어진다.

    **★서명이 둘이다★** — 하나만 잡으면 `notools` 계열이 적게 세어진다.
    18벌 전수에서 통짜 `78` · 서명 `78` 로 **과거 수가 안 바뀐다.**
    """
    # **정규식을 여기 다시 적지 않는다** — 두 곳에 두면 갈린다.
    pat = _v04._E40009

    # 진짜 — 서명 둘 다 잡힌다
    assert pat.search("[3] 강제 거부(40009) — auto 로 되돌림")
    assert pat.search("[2] auto 거부(40009) — 도구 없이 답변 생성")
    assert pat.search('HTTP 400: {"status":{"code":"40009","message":"Unsupported')

    # ★오탐★ — 접수번호 안의 40009 는 안 잡힌다
    assert not pat.search("[1] read_section(20241114000933, D-0-3)")
    assert not pat.search("(근거: 접수번호 20230324000914)")


def test_v05_joins_wrapped_question_lines():
    """**들여쓴 줄은 앞 문항의 이어짐이다** (2026-08-29).

    출제자가 긴 질문을 두 줄로 쓰면 **문항이 하나 더 생기고 원래 질문은 잘려
    나간다.** `X` 12문항이 13문항으로 읽혔고 `X11` 이 반쪽만 던져질 뻔했다.
    """
    import importlib.util
    import tempfile
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "v05_ask", ROOT / "analysis" / "v05_ask.py")
    v05 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v05)

    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "q.txt"
        f.write_text("# 주석\n\nX01  첫 문항이다?\n"
                     "X02  둘째 문항은 길어서\n     두 줄에 걸친다?\n"
                     "X03  셋째다?\n", encoding="utf-8")
        qs = v05.load_questions(f)

    assert len(qs) == 3, f"이어짐 줄을 새 문항으로 셌다: {[q[0] for q in qs]}"
    assert qs[1] == ("X02", "둘째 문항은 길어서 두 줄에 걸친다?")
