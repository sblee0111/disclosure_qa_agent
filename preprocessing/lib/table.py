"""DART XML 표를 마크다운으로 바꾼다.

표는 세 덩어리가 한 세트로 온다.

    TABLE[1x1]   (단위 : 백만원)     <- 단위가 별도 표
    TABLE[data]  THEAD + TBODY       <- 본표
    TABLE[note]  ※ ...               <- 각주도 별도 표

**단위를 놓치면 수치가 100만 배 틀린다.** 본표만 변환하면 `195,936,557` 이
"1억 9천만원"으로 읽힌다. 실제로는 195조원이다.

COLSPAN·ROWSPAN 이 20% 남짓 쓰인다. 순서대로 나열하면 열이 밀려 수치가
엉뚱한 열에 붙으므로 격자로 펼친다.

근거: docs/analysis-tables.md (전수 1,051건 / 표 1,401,752개)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# 행 순회는 dart 쪽 구현 하나만 쓴다. 같은 함수가 둘로 갈라져 있었다.
from .dart import CELL_TAGS, own_rows

UNIT_RE = re.compile(r"\(\s*단위\s*[:：]\s*([^)]{1,30})\)")

# 원화 배율. 비교·연산은 항상 원 단위로 환산한 뒤 한다.
SCALE = {
    "원": 1,
    "천원": 1_000,
    "만원": 10_000,
    "백만원": 1_000_000,
    "억원": 100_000_000,
    "십억원": 1_000_000_000,
    "조원": 1_000_000_000_000,
}


def cell_text(el) -> str:
    return " ".join("".join(el.itertext()).split())


def parse_unit(s: str) -> tuple[str | None, int | None]:
    """'(단위 : 백만원, %)' -> ('백만원, %', 1000000)

    복합 단위는 첫 토큰을 통화 배율로 본다. 배율을 못 찾으면 None.
    """
    m = UNIT_RE.search(s or "")
    if not m:
        return None, None
    raw = m.group(1).strip()
    head = re.split(r"[,/]", raw)[0].strip()
    return raw, SCALE.get(head)


def single_cell(tbl):
    """1행 1셀 표의 그 셀. 아니면 None.

    **`TD`/`TH` 만 보면 안 된다.** 단위 표의 셀이 `TE` 로 오는 경우가 있어
    1x1 판정에 실패하고, 그러면 `(단위 : 백만원)` 이 다음 표에 안 붙는다.
    단위 유실은 100만 배 오차 자리다.

    실측(periodic 전수 1,051건, `analysis/d04_unit_rule_census.py`).
    **세 수치가 서로 다른 것을 센다. 섞으면 안 된다.**

        77,255   기존 검출     `TD`/`TH` 만 보던 때 단위 표로 잡던 수
         3,181   새 후보       `TE`/`TU` 라서 놓치던 1행 1셀 + 단위 표기
                               (`TE` 3,138 + `TU` 43. 각주 제외 전)
         2,787   실제 회수     그중 아래 문장 판정을 통과해 단위 표가 된 것
                               나머지 394개는 본문 문장이라 걸러낸다
        80,042   최종          77,255 - 0 + 2,787. 기존 검출 탈락은 0건이다

    각주 표는 8,728 → 8,743 (+15) 이다.

    **행은 `own_rows`, 셀은 `tbl.iter()` 로 센다. 이 비대칭이 의도다.**

    껍데기 표(본문을 감싼 표) 오판을 막는 것은 `own_rows` 가 아니라 **셀을 전체로
    세는 쪽**이다. 직계 1행 1셀이어도 그 셀 안에 표가 들어 있으면 전체 셀 수가
    1을 넘어 `None` 이 된다. 셀도 `own` 기준으로 바꾸면 **그 순간 껍데기 표가
    단위 표로 잡혀 문서 한 덩어리가 통째로 삼켜진다.**

    "행은 own 인데 셀은 전체라 일관성이 없다" 며 맞추지 말 것.

    행 판정을 `.//TR` 에서 `own_rows` 로 바꾼 것으로 늘어난 검출은 **전수 0건**이다
    (`.//TR` 이 2 이상인데 전체 셀이 정확히 1개인 표라야 하므로 사실상 없다).
    그래도 `.//TR` 은 중첩 표의 행까지 세어 1행 판정이 원리적으로 깨지므로 유지한다.
    """
    if len(own_rows(tbl)) != 1:
        return None
    cells = [x for x in tbl.iter() if isinstance(x.tag, str) and x.tag in CELL_TAGS]
    return cells[0] if len(cells) == 1 else None


# **본문 문장인가를 가르는 주 기준.** 단위 표기 **앞뒤**가 문장으로 끝나면 본문이다.
#
#   본문  '... 변동 내역은 다음과 같습니다.(단위: tCO2-eq, 백만원)'   57자
#   진짜  '[기준일 : 2023. 3. 31] (단위 : 백만원, 천위안, ...)'      54자
#
# **길이로는 안 갈린다.** 둘 다 54자대다. 처음엔 길이 상한만 뒀는데, 상한을 조이면
# 다통화 단위 표(단위 목록이 길다)를 잃고 늘리면 본문을 못 걸렀다.
#
# periodic 전수 1,051건 비교 — 재현: `analysis/d04_unit_rule_census.py`
#
#   규칙          기존탈락   새것유지   본문제거   최종인정
#   길이 60           0      2,959       222     80,214
#   길이 40          40      2,802       379     80,017   <- 진짜 단위 표 40개를 잃는다
#   여분 40           0      2,900       281     80,155
#   잔여 10         778      2,774       407     79,251   <- 라벨을 본문으로 몰아낸다
#   문장종결(앞)      0      2,793       388     80,048
#   문장종결(앞뒤)    0      2,787       394     80,042   <- 채택
#
# **잔여 텍스트 길이**(단위 표기를 지우고 남는 글자 수)로 가르자는 안이 있었는데,
# 그건 `자산항목 : 기계장치 및 공구비품 (단위 : 천USD)` 나
# `(2023년 3월 31일 현재) (단위 : 백만원)` 같은 **라벨을 전부 본문으로 몰아낸다.**
# 778건을 잃고 그 대가로 새로 거르는 본문은 0건이다(차집합 실측).
#
# **앞뒤를 다 보는 이유.** 종결어미가 단위 표기 뒤에 오는 형태가 6건 있다.
#
#   '(3) 당기말 현재 연결실체의 연간 온실가스 배출량 추정치는 1,657,664(단위: tCO2-eQ)입니다.'
#
# 앞만 보면 이게 단위 표가 되어 문장이 사라진다. 뒤까지 보면 기존 검출을 하나도
# 안 잃고 6건이 더 걸린다. 이걸 넣은 뒤 남는 본문 오인은 **전수 0건**이다.
#
# 뒤쪽은 **종결어미만** 본다. 마침표까지 보면 `(단위 : 백만원).` 처럼 마침표가
# 끝에 붙은 진짜 단위 표를 잃는다.
_SENTENCE_END = re.compile(r"(니다|습니다|입니다|됩니다)\s*[.。]?\s*$|[.。]\s*$")

# 단위 표기 **뒤**에 쓰는 것. 위와 달리 `[.。]\s*$` 대안이 없다.
_ENDS_AFTER = re.compile(r"(니다|습니다|입니다|됩니다)\s*[.。]?\s*$")

# 길이 상한은 **뒷그물**이다. 위 문장종결 규칙이 주 기준이고, 정규식이 놓치는
# 경우만 여기서 받는다. 80 에서 기존 검출 탈락은 0건이다.
#
# 오인되면 그 표는 블록이 되지 못하고 pending_unit 으로 삼켜져 **문장이 청크에서
# 사라진다.** 단위를 못 붙이는 것보다 나쁘다 — 단위는 못 붙어도 1x1 표로 텍스트가 남는다.
UNIT_CELL_MAXLEN = 80


def is_unit_table(tbl) -> bool:
    c = single_cell(tbl)
    if c is None:
        return False
    t = cell_text(c)
    m = UNIT_RE.search(t)
    if not m:
        return False
    # `※`·`주)` 로 시작하면 각주다. 단위가 섞여 있어도 각주로 보낸다 —
    # 각주는 notes 로 보존되지만 단위 표로 잡히면 본문이 사라진다.
    if t.startswith("※") or t.startswith("주)"):
        return False
    # **주 기준.** 매치 앞뒤가 문장으로 끝나면 본문이다.
    if _SENTENCE_END.search(t[:m.start()].strip()):
        return False
    if _ENDS_AFTER.search(t[m.end():].strip()):
        return False
    return len(t) <= UNIT_CELL_MAXLEN


def is_note_table(tbl) -> bool:
    c = single_cell(tbl)
    if c is None:
        return False
    t = cell_text(c)
    return t.startswith("※") or t.startswith("주)")


def to_grid(tbl) -> list[list[str]]:
    """COLSPAN·ROWSPAN 을 실제 셀로 펼친다."""
    grid: list[list[str]] = []
    occupied: dict[tuple[int, int], str] = {}
    r = 0
    for tr in own_rows(tbl):
        row: list[str] = []
        c_i = 0
        for c in tr:
            if not isinstance(c.tag, str) or c.tag not in CELL_TAGS:
                continue
            while (r, c_i) in occupied:
                row.append(occupied.pop((r, c_i)))
                c_i += 1
            txt = cell_text(c)
            cs = int(c.get("COLSPAN", 1) or 1)
            rs = int(c.get("ROWSPAN", 1) or 1)
            for dc in range(cs):
                row.append(txt if dc == 0 else "")
                for dr in range(1, rs):
                    occupied[(r + dr, c_i + dc)] = txt if dc == 0 else ""
            c_i += cs
        while (r, c_i) in occupied:
            row.append(occupied.pop((r, c_i)))
            c_i += 1
        grid.append(row)
        r += 1
    if not grid:
        return []
    w = max(len(x) for x in grid)
    return [x + [""] * (w - len(x)) for x in grid]


@dataclass
class TableBlock:
    """단위 표 + 본표 + 각주 표를 하나로 묶은 것."""
    unit_raw: str | None = None
    unit_scale: int | None = None
    grid: list[list[str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    caption: str | None = None

    def to_markdown(self, max_rows: int = 60) -> str:
        if not self.grid:
            return ""
        out = []
        if self.caption:
            out.append(f"**{self.caption}**")
        if self.unit_raw:
            out.append(f"(단위: {self.unit_raw})")
        head, body = self.grid[0], self.grid[1:]
        w = len(head)
        out.append("| " + " | ".join(head) + " |")
        out.append("|" + "---|" * w)
        shown = body[:max_rows]
        for x in shown:
            out.append("| " + " | ".join(x) + " |")
        if len(body) > max_rows:
            out.append(f"| ... ({len(body) - max_rows}행 생략) |")
        for n in self.notes:
            out.append(f"> {n}")
        return "\n".join(out)

    def find_row(self, label: str) -> list[str] | None:
        """첫 열이 label 을 포함하는 행을 돌려준다."""
        key = label.replace(" ", "")
        for row in self.grid:
            if row and key in row[0].replace(" ", ""):
                return row
        return None


def blocks_from_section(sec) -> list[TableBlock]:
    """섹션 안의 표들을 (캡션 + 단위 + 본표 + 각주) 블록으로 묶는다.

    단위 표는 바로 뒤 본표에 붙고, 각주 표는 바로 앞 본표에 붙는다.
    표 바로 앞의 `<P>` 텍스트를 캡션으로 잡는다 — `가. 요약연결재무정보` /
    `나. 요약별도재무정보` 처럼 연결·별도를 가르는 근거가 여기 있다.

    **문서 순서대로 훑어야 한다.** `findall(".//TABLE")` 로 표만 뽑으면
    앞뒤 문맥이 사라져서 어느 표가 연결인지 알 수 없고, "n번째 표가 연결"
    같은 위치 가정에 기대게 된다.
    """
    out: list[TableBlock] = []
    pending_unit: tuple[str | None, int | None] = (None, None)
    pending_notes: list[str] = []
    caption: str | None = None

    def walk(node) -> None:
        nonlocal pending_unit, caption
        for el in node:
            tag = el.tag if isinstance(el.tag, str) else ""
            if tag == "TABLE":
                if is_unit_table(el):
                    pending_unit = parse_unit(cell_text(single_cell(el)))
                elif is_note_table(el):
                    t = cell_text(single_cell(el))
                    if out:
                        out[-1].notes.append(t)
                    else:
                        # **섹션의 첫 표가 각주면 붙일 앞 블록이 없다.**
                        # 예전에는 여기서 그냥 버려서 그 문장이 청크에서 사라졌다.
                        # else 로도 안 가니 블록조차 안 만들어진다.
                        # 뒤에 오는 첫 블록에 붙인다.
                        pending_notes.append(t)
                    # **각주가 단위도 나르는 경우가 있다.**
                    #   '※ 전체 수출 중 반도체 비중 (단위: 백만 USD, %)'  (SK하이닉스)
                    # 각주로만 보내면 뒤 표가 단위를 잃고, 단위 표로만 보면
                    # 그 문장이 사라진다. 둘 다 한다 — 텍스트는 notes 로,
                    # 배율은 pending_unit 으로.
                    if UNIT_RE.search(t):
                        pending_unit = parse_unit(t)
                else:
                    grid = to_grid(el)
                    if grid:
                        out.append(TableBlock(unit_raw=pending_unit[0],
                                              unit_scale=pending_unit[1],
                                              grid=grid, caption=caption,
                                              notes=list(pending_notes)))
                        pending_notes.clear()
                        pending_unit = (None, None)
                        caption = None  # 캡션 없는 다음 표가 이걸 물려받으면 안 된다
                continue  # 표 안으로 내려가지 않는다 (셀 안의 P 가 캡션을 오염시킨다)
            if tag in ("P", "SPAN", "TITLE"):
                t = cell_text(el)
                if t and len(t) <= 120:
                    caption = t
            walk(el)

    walk(sec)
    return out


def pick_block(blocks: list[TableBlock], *keywords: str) -> TableBlock | None:
    """캡션에 키워드가 들어간 블록을 고른다.

    `pick_block(blocks, "연결")` 처럼 쓴다. 위치(blocks[0])로 고르면
    서식이 조금만 달라도 별도재무정보를 읽게 된다.
    """
    keys = [k.replace(" ", "") for k in keywords]
    for b in blocks:
        cap = (b.caption or "").replace(" ", "")
        if all(k in cap for k in keys):
            return b
    return None


def format_korean_won(n: int | None) -> str:
    """333605938000000 -> '333조 6,059억원'

    주최 측 예시 답변이 이 형식이다. 원 단위 정수를 그대로 주면 모델이
    '333,605,938백만 원' 처럼 표 표기를 골라 쓴다. 코드가 만들어 넘긴다.
    """
    if n is None:
        return "-"
    neg, n = n < 0, abs(int(n))
    jo, rem = divmod(n, 10**12)
    eok = rem // 10**8
    parts = []
    if jo:
        parts.append(f"{jo:,}조")
    if eok:
        parts.append(f"{eok:,}억")
    if not parts:
        man = n // 10**4
        parts.append(f"{man:,}만" if man else f"{n:,}")
    return ("-" if neg else "") + " ".join(parts) + "원"


def to_won(value: str, scale: int | None) -> int | None:
    """'333,605,938' + 백만원 배율 -> 333605938000000 (원)."""
    v = (value or "").replace(",", "").replace("△", "-").strip()
    if not re.fullmatch(r"-?\d+", v) or scale is None:
        return None
    return int(v) * scale
