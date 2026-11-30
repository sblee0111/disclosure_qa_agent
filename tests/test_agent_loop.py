

def test_reader_facing_drops_internal_tokens():
    """**도구 지시문이 사용자 답변에 그대로 실렸다** (외부 채점, 2026-08-28).

        ※ 'D-0-3-2-0' 섹션 전체는 13,082자입니다. 지금 준 것은 sub 0~0 뿐이므로,
          이 응답만으로 섹션 전체를 봤다고 답하면 안 됩니다.

    필터가 `~세요.` 로 끝나는 문장만 뗐는데 **같은 고지의 앞 두 문장이 그렇게
    안 끝난다.** `A06`·`A09` 가 두 벌 다 이 문구를 달고 나갔다.

    **부분만 읽었다는 사실은 남긴다** — 답이 그 일부에 근거하니 독자에게 필요하다.
    """
    from app.agent import _reader_facing

    leak = ("'D-0-3-2-0' 섹션 전체는 18,684자입니다. 지금 준 것은 sub 0~0 뿐이므로, "
            "이 응답만으로 섹션 전체를 봤다고 답하면 안 됩니다. "
            "next_sub=1 로 이어 읽거나, subs 목록에서 필요한 sub 를 골라 그 자리를 바로 읽으세요.")
    out = _reader_facing(leak)
    for tok in ("D-0-3-2-0", "sub", "next_sub", "subs"):
        assert tok not in out, f"내부 토큰 {tok!r} 이 답변에 남는다"
    # **사실 문장은 살아남는다.** 섹션 크기는 독자에게 뜻이 있다 — 답이 그
    # 일부에 근거한다는 신호다. 내부 주소만 일반어로 바뀐다.
    assert "18,684자" in out, "사실 서술을 잃었다"
    assert "해당 섹션" in out, "주소가 일반어로 안 바뀌었다"
    # **모델에게 시키는 문장 자체가 남으면 안 된다.** 토큰만 보면 `sub` 이
    # 치환된 뒤 "…답하면 안 됩니다" 가 그대로 통과한다 — 뮤테이션으로 확인했다.
    for directive in ("답하면 안 됩니다", "읽으세요", "골라"):
        assert directive not in out, f"모델 지시문 {directive!r} 이 답변에 남는다"


def test_reader_facing_keeps_real_notices():
    """**정당한 고지를 먹으면 안 된다.** 필터가 반대 방향으로 새는 자리다."""
    from app.agent import _reader_facing

    for keep in ("본문이 수록되지 않았습니다.",
                 "조건에 맞는 정기공시가 없습니다. 수집 범위는 20230512~20260619 접수분입니다.",
                 "20260619000667: 본문이 PDF 로 제출돼 정정 내역을 표로 읽을 수 없음",
                 "이 계약은 subsidiary 를 통해 체결됐습니다."):
        assert _reader_facing(keep) == keep, f"정당한 고지를 먹었다: {keep!r}"


def test_drop_offsite_tail_removes_the_referral_only():
    """**"없다" 를 맞게 말한 뒤 밖을 가리키는 꼬리를 뗀다** (§6, 외부 채점 08-28).

    본체는 정답이고 마지막 한두 문장만 위반이다. 평가지표 ⑦ 이 그 자리를 본다.
    `SYSTEM` 에 §6 이 이미 있는데도 났다 — **코드가 뗀다.**
    """
    from app.agent import drop_offsite_tail

    bad = ("제공된 공시 범위 안에 하이브의 2021년 사업보고서가 포함되어 있지 않아 "
           "답변을 드릴 수 없습니다. 2021년도 공시에 대한 정보가 필요하시다면 "
           "증권사나 금융감독원 전자공시시스템(DART) 등을 통해 확인해 보시기 바랍니다.")
    out = drop_offsite_tail(bad)
    assert "증권사" not in out and "DART" not in out
    assert "포함되어 있지 않아" in out, "본체까지 잘렸다"


def test_drop_offsite_tail_keeps_quotes_and_structure():
    """**낱말이 아니라 문장을 본다. 그리고 앞은 한 글자도 안 건드린다.**

    처음엔 문장을 갈라 `" ".join` 으로 다시 붙였는데 **골드셋 8건이 깨졌다** —
    개행과 목록 구조가 뭉개졌다. `#135` 에서 *"개행도 글자다"* 를 배운 자리다.
    """
    from app.agent import drop_offsite_tail

    for keep in (
        # 공시 내용 서술 — 밖으로 보내는 게 아니다
        "우리은행과 우리카드의 증권 발행 내역도 포함되어 있으며, "
        "다양한 금융기관들이 주관사로 참여했습니다.",
        # 같은 코퍼스의 미래 공시를 가리키는 말은 §6 이 아니다
        "현재 확인할 수 없습니다. 추후 관련 공시의 발표를 참고하시기 바랍니다.",
        # 목록 구조가 뭉개지면 안 된다
        "해지된 계약은 2건입니다.\n\n1. 첫째\n2. 둘째",
        "해지 금액은 3조 9,217억원입니다.",
    ):
        assert drop_offsite_tail(keep) == keep, f"정상 답변을 건드렸다: {keep[:40]}"

    # **인용이 마지막 문장으로 따로 서 있어도 안 뗀다.** 앞 케이스는 한 문장이라
    # 애초에 자를 자리가 없었다 — 뮤테이션으로 확인하고 갈랐다.
    quote_tail = ("2023년 회사채 발행 내역은 다음과 같습니다. "
                  "다양한 금융기관들이 주관사로 참여했습니다.")
    assert drop_offsite_tail(quote_tail) == quote_tail, (
        "권유 어미가 없는데 뗐다 — 낱말만 보고 있다")


def test_drop_offsite_tail_stops_at_the_first_clean_sentence():
    """**뒤에서부터 자르되 정상 문장을 만나면 멈춘다.**

    안 멈추면 그 앞의 정상 문장까지 통째로 날아간다 — 답을 잃는 쪽이 더 나쁘다.
    """
    from app.agent import drop_offsite_tail

    # **네 문장이라야 갈린다.** 첫 문장은 앞에 구분자가 없어 어떤 경우에도
    # 안 잘리므로, 세 문장짜리로는 `break` 와 `pass` 가 같은 결과를 낸다 —
    # 뮤테이션으로 확인하고 늘렸다.
    msg = ("해지된 계약은 2건입니다. "
           "증권사 리포트를 참고하시기 바랍니다. "
           "해지 금액은 3조 9,217억원입니다. "
           "자세한 내용은 금융감독원 전자공시시스템(DART)에서 확인해 보시기 바랍니다.")
    out = drop_offsite_tail(msg)
    assert "DART" not in out, "꼬리를 안 뗐다"
    assert "3조 9,217억원" in out, "정상 문장까지 잘렸다"
    assert "증권사 리포트를 참고하시기" in out, (
        "정상 문장을 만나고도 계속 잘랐다 — ★그 사이의 정상 문장이 날아간다★")


def test_answer_actually_calls_drop_offsite_tail():
    """**함수가 있어도 안 부르면 소용없다.**

    앞 테스트들은 `drop_offsite_tail` 을 직접 불러서, `answer()` 가 그 호출을
    빼도 통과한다(뮤테이션으로 확인했다). 배선을 소스로 못 박는다.

    **근거보다 먼저 떼야 한다** — 뒤에 하면 `(근거: 접수번호 …)` 줄까지 같이
    잘린다.
    """
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "app" / "agent.py").read_text(encoding="utf-8")
    assert "final = drop_offsite_tail(before_tail)" in src, (
        "answer() 가 꼬리 제거를 안 부른다")
    assert "strip_urls(final)" in src, "answer() 가 URL 제거를 안 부른다"
    assert (src.index("final = drop_offsite_tail(before_tail)")
            < src.index("final = attach_citations(final, results)")), (
        "근거를 붙인 뒤에 꼬리를 뗀다 — 근거 줄이 같이 잘린다")


def test_drop_offsite_tail_catches_instrumental_phrasing():
    """**어미만 보면 끝이 없다** (`v5` 재측정 2026-08-29).

    `~바랍니다` 를 막으니 `~필요합니다` 가 나왔다 — `_REFUSE` 가
    `"제공할 수 없"` 을 막으니 `"제공해 드릴 수 없"` 이 나온 것과 같은
    형태다(**"같아 보이는 둘" 의 여덟째**).

    그래서 **수단 표현**을 같이 본다. 밖으로 보내는 문장은 그 기관을
    `"… 을 통해 확인"` 처럼 **수단으로** 쓰고, 공시 원문 인용은
    `"금융기관들이 주관사로"` 처럼 **주어로** 쓴다. 조사가 갈라준다.
    """
    from app.agent import drop_offsite_tail

    bad = ("제공된 공시 정보에서는 가나다전자를 찾을 수 없습니다. "
           "현재 코퍼스에는 70개의 기업이 포함되어 있습니다. "
           "따라서, 해당 기업에 대한 정보를 얻으려면 증권사나 금융감독원 "
           "전자공시시스템(DART) 등을 통해 별도로 확인하는 것이 필요합니다.")
    out = drop_offsite_tail(bad)
    assert "DART" not in out and "증권사" not in out
    assert "70개의 기업" in out, "본체까지 잘렸다"

    # 주어로 쓴 인용은 여전히 남는다
    quote = ("2023년 회사채 발행 내역은 다음과 같습니다. "
             "다양한 금융기관들이 주관사로 참여했습니다.")
    assert drop_offsite_tail(quote) == quote


def test_offsite_keeps_company_action_with_the_same_particle():
    """**★`"통해"` 만 보면 공시 원문을 먹는다★** (A·리뷰어 지적, 2026-08-29).

        ☠ "삼성전자는 금융기관을 ★통해★ 3조원을 조달했습니다"   ← 회사 행위. 인용
        ★ "증권사나 DART 등을 ★통해★ 확인해 보시기 바랍니다"     ← 독자 행위. 안내

    **`통해` 는 둘 다에 있다.** 가르는 것은 **뒤에 오는 동사가 누구의 행위냐** 다.

    **처음엔 이 keep 케이스가 없어서 논리가 검증이 안 됐다.** 앞 테스트는
    `"금융기관들이 주관사로"`(주어)만 막았고 **`"금융기관을 통해"`(수단)는 안
    봤다.** 넣고 돌리니 **실제로 잘렸다** — A 가 정확히 그 자리를 짚었다.
    """
    from app.agent import drop_offsite_tail

    # **여러 문장 중 마지막이라야 격리된다.** 한 문장이면 앞에 구분자가 없어
    # 어떤 경우에도 안 잘린다 — 그래서 단문 케이스는 이 논리를 검증 못 한다.
    quote = ("2023년 회사채 발행 내역입니다. "
             "삼성전자는 금융기관을 통해 3조원을 조달했습니다.")
    assert drop_offsite_tail(quote) == quote, (
        "회사 행위를 §6 안내로 보고 뗐다 — '통해' 만 보고 있다")

    guide = ("본문은 없습니다. 증권사나 DART 등을 통해 확인해 보시기 바랍니다.")
    assert "DART" not in drop_offsite_tail(guide), "진짜 안내를 못 뗐다"


def test_offsite_drops_a_url_even_without_a_keyword():
    """**URL 은 그 자체가 위반이다** (A 실측, 2026-08-29).

        "…배당 정보가 포함되어 있을 가능성이 높습니다."
        https://opendart.fss.or.kr/kr-xe/comp/SnlsLst.do?cn=periodic_20251114003011

    **`_OFFSITE` 낱말이 그 문장에 없어서 안 걸렸다.** 그리고 **그 URL 은 지어낸
    것**이다 — 회차마다 다른 가짜를 만든다(`corpCode.do` -> `SnlsLst.do`).
    **§6 위반이면서 동시에 환각**이라 낱말 목록으로는 못 잡는다.

    에이전트는 URL 을 낼 이유가 없다 — 근거는 접수번호로 붙는다.
    """
    from app.agent import drop_offsite_tail, strip_urls

    # **URL 은 꼬리 규칙이 아니라 `strip_urls` 가 전체에서 뗀다.** 실물(`C03`)은
    # URL 이 중간에 있고 마지막 문장이 근거 줄이라 꼬리 규칙이 첫 판정에서
    # 멈췄다 — 그래서 자리를 갈랐다.
    out = drop_offsite_tail(strip_urls(
        "KB금융의 2025년 사업보고서 본문은 제공되지 않습니다.\n"
        "https://opendart.fss.or.kr/kr-xe/comp/SnlsLst.do?cn=periodic_20251114003011"))
    assert "http" not in out, "지어낸 URL 이 답변에 남는다"
    assert "제공되지 않습니다" in out, "본체까지 잘렸다"


def test_strip_urls_handles_the_real_c03_answer():
    """**★`C03` 원문을 그대로 넣는다★** (A 조건, 2026-08-29).

    `#141` 첫 판이 이 케이스를 **못 잡았는데 PR 에는 "고쳤다" 고 적혀 있었다.**
    테스트가 URL 을 **맨 끝**에 뒀는데 실물은 **중간**에 있고 마지막 문장이
    근거 줄이라, 꼬리 규칙이 첫 판정에서 멈췄다.

    **문서에는 "못 잡는다" 고 적고 PR 에는 "고쳤다" 고 적은 셈**이다 —
    검사 이름이 붙으면 그 밖을 아무도 안 본다.

    그래서 **URL 은 꼬리 규칙에서 떼어 전체에서 지운다.** 마크다운 링크는
    텍스트를 남기므로 **지워도 문장이 산다.**
    """
    from app.agent import drop_offsite_tail, strip_urls

    c03 = ("KB금융의 2025년 사업보고서의 본문은 제공되지 않아 배당 관련 정보를 "
           "확인할 수 없습니다. 다만, 분기 및 반기보고서를 통해 일부 정보를 "
           "파악할 수는 있습니다.\n\n"
           "1. [2025년 9월 분기 보고서](https://opendart.fss.or.kr/kr-xe/comp/"
           "SnlsLst.do?cn=periodic_20251114003011): 배당에 대한 정보가 포함되어 "
           "있을 가능성이 높습니다.\n"
           "2. [2025년 6월 반기 보고서](https://opendart.fss.or.kr/kr-xe/comp/"
           "SnlsLst.do?cn=periodic_20260324000827): 역시 배당 관련 내용이 "
           "담겨있을 확률이 큽니다.\n\n"
           "각 문서의 '사업의 내용' 부분을 참고하시면 도움이 될 것입니다.\n\n"
           "(근거: 접수번호 20260619000667, 20251114003011)")
    out = drop_offsite_tail(strip_urls(c03))

    assert "http" not in out, "URL 이 남는다 — 꼬리 규칙만으로는 못 잡는다"
    assert "2025년 9월 분기 보고서" in out, "마크다운 텍스트까지 잃었다"
    assert "확인할 수 없습니다" in out, "본체가 잘렸다"


def test_removal_is_logged_for_measurement():
    """**제거 사실을 남긴다** (리뷰어 지적).

    안 남기면 채점기가 **깨끗해진 답변**을 보고 §6·URL 축이 구조적으로 `0` 이
    된다 — **"고쳐서 0" 인지 "필터가 가려서 0" 인지 못 가른다.**

    **답변 원문은 응답 필드에 안 넣는다** — 평가 서버 계약이 5필드고
    `think_trace` 는 심사자도 본다. **사실만** 적는다.
    """
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "app" / "agent.py").read_text(encoding="utf-8")
    assert 'tr.add(f"[§6] 답변에서 URL' in src, "URL 제거를 기록하지 않는다"
    assert 'tr.add("[§6] 답변 끝의 외부 안내 문장 제거")' in src, "꼬리 제거를 기록하지 않는다"
    # 원문을 통째로 trace 에 넣으면 URL 이 거기 남는다
    assert "tr.add(f\"[제거 전]" not in src, "답변 원문을 trace 에 넣고 있다"


# **★`keep` 테스트를 만들려다 못 만들었다★** (A 지적, 2026-08-29).
#
# `문의`·`참고하시`·`추천` 은 공시 원문에 흔하다(4~5%). 되살린 뒤 **원문 인용이
# 안 잘리는지**를 막고 싶었는데, **위반 문장과 글자로 구별이 안 된다.**
#
#   ☠ "본 건에 대해서는 IR 담당 부서로 문의 주시기 바랍니다"      ← 잘린다
#   ☠ "자세한 사항은 당사 홈페이지를 참고하시기 바랍니다"          ← 잘린다
#   ☠ "관련 문의는 증권사 담당 부서로 하시면 됩니다"               ← 잘린다
#
# 처음 넣은 검사는 `assert got.startswith(keep.split(".")[0])` 였는데
# **잘리든 안 잘리든 통과했다** — 잘리면 첫 문장이 남고, 안 잘리면 원문이
# 남는데 **둘 다 첫 문장으로 시작**한다. **이름만 있고 안이 빈 검사**였다.
#
# 다른 케이스는 `"증권신고서"` 를 썼는데 **`'증권사' in '증권신고서'` 가
# `False`** 라 애초에 필터를 안 탔다 — **안 잘리는 이유가 규칙이 아니라 우연**
# 이었다.
#
# **검사 이름이 붙으면 그 밖을 아무도 안 본다.** 이 저장소가 여러 번 물린
# 형태라 **없는 게 낫다.** 한계는 `drop_offsite_tail` 주석과
# `analysis/evidence/refusal_tail_20260828.md` 에 적었고, **`60문항` 에서
# 제거 표시가 찍힌 회차의 답변을 눈으로 본다.**



def test_offsite_restores_what_138_caught():
    """**★`방문` 을 빼서 `#138` 이 잡던 걸 놓쳤다 — 회귀였다★** (A 지적).

    A 의 13문장 전수 표.

        #138                10/13
        내 새판              10/13   ← 잃고 얻은 게 하나씩이었다
        A 안                 11/13
        ★A 안 + "좋습니다"★  ★12/13★
    """
    from app.agent import drop_offsite_tail

    for bad, why in (
        ("보고서입니다. dart.fss.or.kr 사이트 방문 혹은 POSCO홀딩스 "
         "공시 담당 부서를 통해 확인하실 수 있습니다.", "방문 — #138 회귀"),
        ("가나다전자를 찾을 수 없습니다. "
         "증권사나 DART 등을 통해 확인하는 것이 좋습니다.", "좋습니다 — A 안이 놓친 것"),
        ("본문이 없습니다. "
         "증권사나 DART 등을 통해 별도로 확인하는 것이 필요합니다.", "필요합니다"),
    ):
        out = drop_offsite_tail(bad)
        assert out != bad, f"못 뗐다 ({why}): {bad[:40]}"
