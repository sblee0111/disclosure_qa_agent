"""DART XML 공통 파서 (major · holding · periodic).

**값은 `<TD>` 가 아니라 `<TE>` / `<TU>` 에 있다.**

    TD[1. 취득예정주식(주)]  TD[보통주식]  TE[50,144,628]
    TD[3. 취득예상기간]     TD[시작일]    TU[2024년 11월 18일]@ACQ_BGN=20241118

    라벨 = <TD>   값 = <TE>(텍스트·수치) 또는 <TU>(날짜·코드)

`<TD>` 만 읽으면 라벨만 나오고 수치가 통째로 빈다. 거래소공시(HTML)는 값이
`<td>` 에 있어 정반대다. 그룹별로 파서를 분기해야 하는 이유가 여기 있다.

`<TU>` 의 `AUNITVALUE` 는 기계 판독용 정규화 값이다 — `2024년 11월 18일` 옆에
`20241118` 이 붙어 있어 날짜 파싱이 필요 없다. `AUNIT` 은 **단위가 아니라
193종의 필드 코드**다 (docs/analysis-tables.md).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from lxml import etree

from .text import contains_all, norm_label

# 셀 태그. **`TE`/`TU` 는 `TD` 의 자식이 아니라 `<TR>` 의 셀이다.**
# 삼성전자 사업보고서 1건에서 `TE` 16,845개가 전부 부모가 `TR` 이고,
# `TD`/`TH` 만 보면 재무제표 주석 표가 통째로 빈 행이 된다 (셀 글자수의 27.3%).
#
# **여기 한 곳에서만 정의한다.** lib.table 이 이걸 가져다 쓴다 — 반대 방향은
# 순환이 된다 (table -> dart 로 own_rows 를 이미 가져오고 있다).
CELL_TAGS = ("TD", "TH", "TE", "TU")

PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
AMOUNT = re.compile(r"^-?[\d,]+$")


def parse(path) -> etree._Element | None:
    return etree.parse(str(path), PARSER).getroot()


def text_of(el) -> str:
    return " ".join("".join(el.itertext()).split())


@dataclass
class Pair:
    """표 한 줄에서 뽑은 라벨 -> 값."""
    label: str                 # 'A > B' 형태의 라벨 경로 (번호 접두사 제거)
    value: str
    aunit: str | None = None   # <TU> 인 경우 필드 코드
    aunitvalue: str | None = None

    @property
    def num(self) -> int | None:
        v = self.value.replace(",", "").replace("△", "-").strip()
        return int(v) if AMOUNT.match(self.value.strip()) and v not in ("-", "") else None


def own_rows(tbl) -> list:
    """표의 '자기' 행만 돌려준다. 중첩 표의 행은 제외한다.

    `findall(".//TR")` 은 자손을 전부 훑어서 `TD` 안에 든 표의 행까지 바깥 표의
    행으로 끌어온다. 두 군데서 각각 물렸다.

        정정 대비표   정정 헤더를 담은 표가 문서 본문을 감싸고 있어 `사업연도`·
                     `제출대상법인 유형` 같은 본문 필드가 대비표 행으로 잡혔다
                     (메리츠금융지주 정정).
        표 격자       삼성전자 사업보고서 1건에 `TD` 안의 `TABLE` 이 112개라
                     그만큼 격자가 어긋났다 (`lib.table.to_grid`).

    **정정 파싱과 표 격자가 같은 함수를 쓴다.** 처음엔 `dart.own_rows` 와
    `table.direct_rows` 로 따로 있었다 — 같은 버그를 한 시간 차이로 각자 고쳤다.
    """
    out = []

    def walk(node):
        for el in node:
            tag = el.tag if isinstance(el.tag, str) else ""
            if tag == "TABLE":
                continue          # 중첩 표는 그 표의 몫이다
            if tag == "TR":
                out.append(el)
                continue          # TR 안으로는 더 내려가지 않는다
            walk(el)

    walk(tbl)
    return out


def own_text(el) -> str:
    """셀 자신의 텍스트. **다른 셀의 텍스트만** 뺀다.

    셀이 품은 중첩 표의 텍스트는 그 셀의 내용이므로 포함한다 — 정정 대비표의
    '정정 전' 칸이 표 하나를 통째로 담는 경우가 있다. 여기서 빼면 그 행은
    셀 수가 모자라 통째로 버려진다 (실측: major 711 -> 658).

    빼는 것은 복구 파서가 셀 안에 밀어 넣은 형제 셀뿐이다.
    """
    parts: list[str] = []

    def rec(node, in_table: bool):
        if node.text:
            parts.append(node.text)
        for ch in node:
            tag = ch.tag if isinstance(ch.tag, str) else ""
            # 중첩 표 안으로 들어가면 그 안의 셀은 이 셀의 내용이다
            if in_table or tag not in CELL_TAGS:
                rec(ch, in_table or tag == "TABLE")
            if ch.tail:
                parts.append(ch.tail)

    rec(el, False)
    return " ".join("".join(parts).split())


def row_cell_elements(tr) -> list:
    """한 행의 셀 **요소**. 중첩 표는 건너뛰고, **셀 안에 든 셀도 찾는다.**

    복구 파서가 셀을 셀 안에 넣는 경우가 있다. 정정 대비표에서 처음 발견했지만
    **대비표만의 현상이 아니다.** major·holding 이벤트 표 전수에서 76행이
    같은 모양이다 (금융지주 상각형조건부자본증권 서식). 직계 자식이 2개인데
    실제 셀은 40개다 — `6. 이자지급방법` 같은 필드가 통째로 안 읽힌다.
    """
    out: list = []

    def walk(node):
        for el in node:
            tag = el.tag if isinstance(el.tag, str) else ""
            if tag == "TABLE":
                continue                      # 중첩 표는 그 표의 몫이다
            if tag in CELL_TAGS:
                out.append(el)
            walk(el)                          # 셀 안에 셀이 또 있을 수 있다

    walk(tr)
    return out


def row_cells(tr) -> list[str]:
    """한 행의 셀 텍스트. 중첩 표는 건너뛰고, **셀 안에 든 셀도 찾는다.**

    복구 파서가 셀을 셀 안에 넣는 경우가 있다. 메리츠금융지주 정정 18건은
    `<P>` 가 닫히지 않아 lxml `recover` 가 뒤따르는 `<TD>` 4개를 첫 `<TD>` 의
    자식으로 붙인다. 직계 자식만 보면 5열 대비표가 1열로 보이고, 대비표가
    통째로 사라진다.

        <TD>...<P>[주요종속회사]<손해보험업/>   <- 닫히지 않음
        <TD>아니오</TD><TD>확정산출내용 반영</TD>  <- 형제여야 할 셀이
        </TD>                                      첫 셀의 자식이 된다
    """
    return [t for t in (own_text(c) for c in row_cell_elements(tr)) if t]


def _diff_header_index(trs) -> int | None:
    """표 안에서 `정정항목 | 정정전 | 정정후` 헤더 행의 위치."""
    for i, tr in enumerate(trs):
        if contains_all("".join(row_cells(tr)), "정정전", "정정후"):
            return i
    return None


def extract_pairs(root, skip_diff_rows: bool = True) -> list[Pair]:
    """모든 `<TR>` 에서 (라벨경로, 값) 을 뽑는다.

    한 행에 값이 여러 개면 라벨 하나에 값이 여러 개 붙는다
    (예: 직전/이번 보고서의 주식수·비율).

    `skip_diff_rows` 는 정정전/정정후 대비표의 **데이터 행만** 건너뛴다.
    헤더 앞쪽(정정관련 공시서류제출일·정정사유)은 그대로 읽는다.
    대비표를 안 걸러내면 `first()` 가 본문 대신 '정정전' 값을 집을 수 있다 —
    정정된 옛 수치가 events 에 들어간다는 뜻이다.

    표 단위로 훑는다. `root.iter("TR")` + 건너뛸 원소 집합 방식은 쓰지 않는다.
    lxml 은 프록시가 해제되면 `id()` 를 재사용하므로 원소 신원 판별이 깨진다
    (docs/analysis-method.md 함정 ①).
    """
    out: list[Pair] = []
    for tbl in root.iter("TABLE"):
        trs = own_rows(tbl)
        limit = len(trs)
        if skip_diff_rows:
            h = _diff_header_index(trs)
            if h is not None:
                limit = h
        for tr in trs[:limit]:
            labels: list[str] = []
            values: list[tuple[str, str | None, str | None]] = []
            for c in row_cell_elements(tr):
                tag = c.tag if isinstance(c.tag, str) else ""
                if tag in ("TD", "TH"):
                    t = norm_label(own_text(c))
                    if t:
                        labels.append(t)
                elif tag == "TE":
                    values.append((own_text(c), None, None))
                elif tag == "TU":
                    values.append((own_text(c), c.get("AUNIT"), c.get("AUNITVALUE")))
            if not labels or not values:
                continue
            key = " > ".join(labels)
            for v, a, av in values:
                out.append(Pair(key, v, a, av))
    return out


def first(pairs: list[Pair], *label_keys: str) -> Pair | None:
    """라벨 경로에 키워드가 모두 들어간 첫 쌍을 돌려준다 (공백 무시)."""
    keys = [k.replace(" ", "") for k in label_keys]
    for p in pairs:
        flat = p.label.replace(" ", "")
        if all(k in flat for k in keys) and p.value not in ("", "-"):
            return p
    return None


def by_aunit(pairs: list[Pair], *codes: str) -> Pair | None:
    """AUNIT 코드로 찾는다. AUNITVALUE 가 정규화 값이라 파싱이 필요 없다."""
    want = set(codes)
    for p in pairs:
        if p.aunit in want and (p.aunitvalue or "") not in ("", "-"):
            return p
    return None


def aunit_date(pairs: list[Pair], *codes: str) -> str | None:
    """AUNIT 코드에서 YYYY-MM-DD 를 뽑는다."""
    p = by_aunit(pairs, *codes)
    if not p or not p.aunitvalue or len(p.aunitvalue) != 8 or not p.aunitvalue.isdigit():
        return None
    v = p.aunitvalue
    return f"{v[:4]}-{v[4:6]}-{v[6:]}"


# ------------------------------------------------------------------ 정정
CORRECTION_TARGET_LABELS = (
    "정정관련공시서류제출일",
    "정정대상공시서류의최초제출일",
    "최초제출일",
    "공시서류제출일",
)
_DATE = re.compile(r"(20\d{2})\s*[-.년]\s*(\d{1,2})\s*[-.월]\s*(\d{1,2})")


def correction_target_date(flat_text: str) -> str | None:
    """정정 대상 문서의 제출일. 체인 연결의 유일한 키다.

    본문 텍스트에 원 접수번호가 있는 건 전수 1,004건 중 1건뿐이라 날짜로 붙인다.
    표기가 `2025-07-28` / `2024년 11월 18일` / `2025.07.28` 세 가지로 섞인다.
    """
    nospace = flat_text.replace(" ", "")
    for lab in CORRECTION_TARGET_LABELS:
        i = nospace.find(lab)
        if i < 0:
            continue
        # 공백 제거본의 위치를 원문으로 되돌리기 어려우니 원문에서 다시 찾는다
        loose = lab[0] + r"\s*" + r"\s*".join(lab[1:])
        m = re.search(loose, flat_text)
        start = m.end() if m else 0
        d = _DATE.search(flat_text, start, start + 200)
        if d:
            return f"{d.group(1)}{int(d.group(2)):02d}{int(d.group(3)):02d}"
    return None


def correction_items(root) -> list[dict]:
    """정정전/정정후 대비표.

    헤더가 표의 첫 행이 아니고, `정 정 전` / `정정 전` / `정정전` 세 표기가
    섞여 나온다. 공백을 무시하고 찾아야 한다 (docs/analysis-method.md 함정 ⑨).

    **`<CORRECTION>` 요소가 있으면 그 안만 본다.** 정기공시 정정은 본문에
    `주1) 정정 전` / `주1) 정정 후` 라벨이 붙은 재무제표 표를 함께 싣는데,
    이걸 대비표로 오인하면 문서 전체를 항목으로 긁는다.
    실측: periodic 159건에서 120,416 항목이 나왔다 (실제는 문서당 몇 개다).

    열 구성이 그룹마다 다르다.
        정기공시  항목 | 정정요구·명령관련 여부 | 정정사유 | 정 정 전 | 정 정 후
        주요사항  항목 | 정정사유 | 정 정 전 | 정 정 후
        거래소    정정항목 | 정정전 | 정정후
    앞에서 item, 뒤 둘에서 before/after 를 잡고, 5열이면 가운데를 사유로 쓴다.
    """
    out: list[dict] = []
    scopes = list(root.iter("CORRECTION")) or [root]
    for scope in scopes:
        for tbl in scope.iter("TABLE"):
            rows = [row_cells(tr) for tr in own_rows(tbl)]
            head_i = None
            for i, cells in enumerate(rows):
                if contains_all("".join(cells), "정정전", "정정후"):
                    head_i = i
                    break
            if head_i is None:
                continue
            for cells in rows[head_i + 1:]:
                if len(cells) < 3:
                    continue
                reason = cells[2] if len(cells) >= 5 else (cells[1] if len(cells) == 4 else None)
                out.append({"item": norm_label(cells[0]), "before": cells[-2],
                            "after": cells[-1], "reason": reason})
    return out
