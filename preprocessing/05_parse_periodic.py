"""정기공시(periodic) XML 을 청크로 변환한다. -> chunks 테이블 + periodic_chunks.jsonl

    python preprocessing/05_parse_periodic.py --doc periodic_20260310002820   # 1건
    python preprocessing/05_parse_periodic.py                                 # xml 전량

**청크 단위는 `AASSOCNOTE` 앵커 섹션이다** (58종, 문서 간 안정).
목차 경로로 `1. 요약재무정보` 를 찾으면 문서의 54%만 걸리고 앵커로는 100% 걸린다.
앵커 없는 하위 SECTION 의 본문은 가장 가까운 앵커 조상 청크에 흡수시킨다.
앵커 조상이 아예 없는 잔여 콘텐츠는 `assoc='_root'` 로 묶는다.

**`chunks` 테이블은 이 스크립트가 쓴다** (schema.sql 주석의 경계 그대로. 팀 합의 T8).
`10_build_db.py` 는 companies·documents 까지만 채우므로 그걸 먼저 돌려야 한다.
jsonl 은 중간 산출물로 계속 남긴다 — 검산·재적재용.
재실행 멱등성은 doc_id 단위 DELETE 후 INSERT 로 잡는다 (청크 수가 줄어도 이전 행이 안 남는다).
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

from lxml import etree

from lib.paths import DB_PATH, INTERIM, corpus_root, setup_stdout
from lib.table import (CELL_TAGS, TableBlock, cell_text, is_note_table, is_unit_table,
                       parse_unit, to_grid)
from lib.text import collapse_ws, despace_chars

try:
    from lib.table import single_cell as _lib_single_cell
except ImportError:          # lib 수정(fix/tommy/review-followups)이 아직 머지 전
    _lib_single_cell = None

setup_stdout()

# 32MB 문서가 있다. recover=True 는 잘린 문서 구제용, resolve_entities=False 는 외부 엔티티 차단.
PARSER = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)

SECTIONS = {"SECTION-1", "SECTION-2", "SECTION-3", "SECTION-4"}
MAX_CHUNK_CHARS = 10_000  # 넘으면 파트(표 하나 / 문단 하나) 경계로 sub_index 분할
ROOT_ASSOC = "_root"

# **큰 표는 잘라내지 않고 나눈다.** `TableBlock.to_markdown` 은 기본 60행에서 잘라내고
# `| ... (N행 생략) |` 만 남긴다 — 전량 609,916행이 그렇게 사라졌고, 그 절반이
# 재무제표 주석(D-0-3-3-0)과 첨부(TTL_APPENDIX)다. docs/agent-policy.md §1 이
# 설비투자 질의의 폴백으로 D-0-3-3-0 을 지정하므로 잘린 행은 근거로 못 쓴다.
#
# lib/table.py 는 공용이라 못 고친다. 대신 05 가 **먼저** 표를 조각내 넘기고
# `max_rows` 인자로 lib 쪽 절단을 끈다 (app/spike_q1.py 도 인자를 넘겨 쓴다).
#
# 8,000자 = MAX_CHUNK_CHARS 의 80%. 조각 하나가 pack 의 한 청크에 통째로
# 들어가야 하고, 조각마다 캡션·단위·헤더가 다시 붙는 몫을 남긴다.
# 실측 근거: 표 1,315,769개 중 행수 중앙 2 / 99% 46 이고 본문 60행 초과는
# 6,523개(0.50%)뿐이라, 분할은 이 0.5%에만 걸린다.
MAX_TABLE_CHARS = 8_000

# schema.sql 의 chunks 와 1:1. 행 dict 의 키가 이것과 다르면 KeyError 로 바로 터진다.
CHUNK_COLS = ("chunk_id", "doc_id", "corp_code", "base_year", "base_month",
              "assoc", "sub_index", "title", "path", "n_chars", "n_tables", "text")
INSERT_CHUNK = (f"INSERT INTO chunks ({', '.join(CHUNK_COLS)}) "
                f"VALUES ({', '.join('?' * len(CHUNK_COLS))})")

# 검산용. 분할이 크기 때문인지(pack) 같은 assoc 재등장 때문인지는 emit 안에서만 구분된다.
STATS = Counter()

# **함정 ⑤: recover=True 가 안 닫힌 표 뒤의 본문을 통째로 그 TABLE 안에 집어넣는다.**
# 표를 잎으로 보고 안 내려가면 거기 갇힌 것이 전부 사라진다. `to_grid` 는 `own_rows`
# (= TR) 만 읽고 셀 텍스트를 뽑으므로, 셀을 거치지 않고 TABLE 밑에 바로 달린
# SECTION·TABLE-GROUP·TABLE 은 격자에 담기지 않는다.
#
# 실측:
#   갇힌 SECTION      1,051건 중 436건(코퍼스 글자수의 44.8%).
#                     메리츠금융지주는 51개 섹션 전부가 갇혀 493,480자가 369자로 나왔다.
#   갇힌 TABLE-GROUP  카카오 분기보고서 `3. 연결재무제표 주석` 한 섹션에서만
#                     중첩 표 895개가 TABLE-GROUP 밑에 달려 582,491자가 누락됐다.
#
# 표·표그룹은 **셀(TD/TH/TE/TU) 안에 있으면 갇힌 게 아니다** — `cell_text` 가 흡수한다.
# 삼성전자의 중첩 표 72개는 전부 TD 안이라 손실이 없다. 셀을 거치지 않는 것만 고른다.
TRAPPED_TBLS = etree.XPath(".//TABLE//TABLE-GROUP|.//TABLE//TABLE")

# **SECTION 은 흡수돼도 갇힌 것으로 본다.** 셀에 흡수되면 글자는 남지만 그 섹션이
# `assoc` 주소를 잃는다 — 청크 단위가 AASSOCNOTE 섹션이라(docs/analysis-periodic.md
# 청킹 방침 1) 주소를 잃으면 `read_section` 이 못 찾고, 문서 전체가 표 하나로 뭉쳐
# 검색 단위가 사라진다. 실측: 흡수로 처리했더니 셀트리온 사업보고서가 460,940자를
# 청크 4개에 담았다 (10,000자 상한 방침 위반).
TRAPPED_SECS = etree.XPath("|".join(f".//TABLE//{s}" for s in sorted(SECTIONS)))


def _tag(el) -> str:
    return el.tag.upper() if isinstance(el.tag, str) else ""


def sec_title_el(sec):
    """SECTION 의 제목 TITLE. **직계 자식만** 본다.

    `id()` 로 노드 신원을 판별하면 안 된다 (함정 ①). lxml 프록시는 참조가 끊기면
    해제되고 `id()` 가 재사용돼 오탐이 난다. 부모-자식 관계를 직접 확인한다.
    """
    for ch in sec:
        if _tag(ch) == "TITLE":
            return ch
    return None


def assoc_of(sec) -> str | None:
    t = sec_title_el(sec)
    return t.get("AASSOCNOTE") if t is not None else None


def el_text(el) -> str:
    """태그를 걷어낸 텍스트. `itertext()` 는 속성을 보지 않는다 (함정 ④)."""
    return collapse_ws("".join(el.itertext()))


def _needs_recurse(el) -> bool:
    """서브트리에 표나 섹션이 있으면 통째로 텍스트화하지 말고 내려가야 한다."""
    for d in el.iter():
        if d is el:
            continue
        t = _tag(d)
        if t == "TABLE" or t == "TABLE-GROUP" or t in SECTIONS:
            return True
    return False


def absorbed(node) -> bool:
    """`to_grid` 가 실제로 읽는 셀 안에 있는가. 그렇다면 `cell_text` 가 흡수한다.

    **`lib.dart.own_rows` 의 규칙과 같아야 한다.** 그 함수는 표 밑을 훑다가
    `TABLE` 은 건너뛰고 `TR` 은 담은 뒤 안으로 안 내려간다. 그래서 **중첩 TR 안의
    셀은 격자에 아예 안 들어간다** — 셀 안에 있다는 것만 보고 흡수됐다고 판정하면
    안 된다. 실측: CJ제일제당 사업보고서의 바깥 표가
    `TABLE > TBODY > TR > TR > ... > TD > TR > SECTION-1` 이라
    `to_grid` 는 213자만 뽑는데 `cell_text` 로는 642,944자다.
    """
    cell = None
    p = node.getparent()
    while p is not None and _tag(p) != "TABLE":
        if _tag(p) in CELL_TAGS:
            cell = p                    # 가장 바깥쪽 셀까지 계속 갱신한다
        p = p.getparent()
    if p is None or cell is None:
        return False
    tr = cell.getparent()
    if _tag(tr) != "TR":
        return False                    # to_grid 는 TR 의 직계 셀만 읽는다
    q = tr.getparent()
    while q is not None and q is not p:
        if _tag(q) in ("TR", "TABLE"):
            return False                # own_rows 가 이 TR 을 안 담는다
        q = q.getparent()
    return True


def trapped_tables(root) -> set:
    """`to_grid` 가 담지 못하는 것을 품은 TABLE 들. 문서당 한 번만 계산한다.

    표마다 xpath 로 확인하면 중첩 표에서 서브트리를 반복 훑어 문서 하나가 17초 걸린다.
    집합이 프록시 참조를 살려 두므로 신원이 안정적이다 — `id()` 로 저장하면
    프록시가 해제되고 id 가 재사용돼 오탐이 난다 (함정 ①).
    """
    out = set()
    nodes = list(TRAPPED_SECS(root)) + [n for n in TRAPPED_TBLS(root) if not absorbed(n)]
    for node in nodes:
        p = node.getparent()
        while p is not None:                # 바깥쪽 TABLE 도 전부 컨테이너다
            if _tag(p) == "TABLE":
                out.add(p)
            p = p.getparent()
    return out


def unit_cell(tbl):
    """단위 표·각주 표의 그 셀. 없으면 None.

    **`lib` 이 `single_cell` 을 주면 그것만 쓴다.** 판정(`is_unit_table`)과 셀 접근이
    같은 함수를 봐야 한다 — 어긋나면 판정은 True 인데 셀이 없는 상태가 된다.

    `single_cell` 은 B 의 lib 수정(fix/tommy/review-followups, 74b36d2 + b6ee6ec)에서
    들어오고 아직 main 에 없다. 그게 머지되면 `is_unit_table` 이 `TE`/`TU` 셀 단위 표
    2,959개를 새로 True 로 판정하는데 **그 2,959개는 전부 `TD`/`TH` 가 0개다**
    (전수 실측 2,959/2,959). 예전 접근 `findall(".//TD")[0]` 은 빈 리스트를 집어
    IndexError 로 첫 문서에서 죽는다. 머지 순서가 05 먼저라 양쪽에서 다 돌아야 한다.

    **lib 머지 전 폴백은 지금 판정이 쓰는 접근 그대로다.** `is_unit_table` 이
    `.//TD` + `.//TH` 가 1개인 것만 True 로 내므로, 같은 걸 집어야 산출물이 안 변한다
    (청크 75,090개 불변이 이번 수정의 합격 조건이다). 여기서 `CELL_TAGS` 로 미리
    넓히면 lib 판정과 어긋나 단위 표가 조용히 데이터 표로 떨어진다.
    """
    if _lib_single_cell is not None:
        return _lib_single_cell(tbl)
    cells = tbl.findall(".//TD") + tbl.findall(".//TH")
    return cells[0] if len(cells) == 1 else None


def _row_chars(row) -> int:
    """`to_markdown` 이 그 행을 찍었을 때의 글자수. `| a | b |` = 셀 + 파이프·공백."""
    return sum(len(c) for c in row) + 3 * len(row) + 1


def md(block) -> str:
    """`lib` 쪽 60행 절단을 끈다. 분할은 `split_block()` 이 이미 했다.

    `to_markdown()` 을 그냥 부르면 표가 60행에서 잘린다. 여기를 우회하지 말 것.
    """
    return block.to_markdown(max_rows=len(block.grid))


def split_block(block) -> list[TableBlock]:
    """큰 표를 MAX_TABLE_CHARS 이하 조각으로 나눈다. **행을 버리지 않는다.**

    헤더는 조각마다 반복한다. 반복하지 않으면 뒤 조각이 숫자만 남아 무슨 항목의
    값인지 알 수 없다 — 검색 결과 하나가 그대로 근거가 돼야 한다. 비용은
    헤더 1행 x 조각 수뿐이고, 분할 대상이 표의 0.5%라 총량 영향이 작다.

    캡션·단위는 `TableBlock` 필드라 조각마다 `to_markdown` 이 다시 찍는다.
    단위를 잃으면 195조원이 1억 9천만원으로 읽힌다 (Phase 1 검증 항목).
    각주(`notes`)는 비워 둔다 — 호출부가 각주를 **별도 파트**로 넣으므로 여기 안 온다.
    """
    body = block.grid[1:]
    if len(body) <= 1 or sum(_row_chars(r) for r in body) <= MAX_TABLE_CHARS:
        return [block]

    head = block.grid[0]
    # 조각마다 다시 붙는 몫. **줄바꿈까지 센다.** `to_markdown` 은 줄을 `\n` 으로 잇는데
    # 예전 계산이 그 1자를 빼먹어 80행짜리 조각이 상한을 80자 넘겼다 (전량 실측 4,645건).
    #
    #   `**{caption} (3/12)**`  `(단위: X)`  `| head |`  `|---|---|`  행...
    #
    # 조각 번호는 조각 수만큼 자릿수를 먹는다. 조각 하나에 행이 최소 하나는 들어가므로
    # **조각 수는 행 수를 못 넘고**, 그 자릿수를 상한으로 잡으면 과소평가가 없다.
    num = 2 * len(str(len(body))) + 4          # ' (12/34)' 의 길이
    fixed = ((_row_chars(head) + 1)                                  # 헤더 행
             + (4 * len(head) + 2)                                   # 구분선
             + (len(block.caption or "표") + 4 + num + 1)             # **캡션 (i/N)**
             + (len(block.unit_raw) + 8 + 1 if block.unit_raw else 0))  # (단위: X)
    budget = max(MAX_TABLE_CHARS - fixed, _row_chars(head) + 1)

    parts, cur, size = [], [], 0
    for r in body:
        n = _row_chars(r) + 1                  # 행 + 줄바꿈
        if cur and size + n > budget:
            parts.append(cur)
            cur, size = [], 0
        cur.append(r)
        size += n
    if cur:
        parts.append(cur)

    total = len(parts)
    base = block.caption or "표"
    return [TableBlock(unit_raw=block.unit_raw, unit_scale=block.unit_scale,
                       grid=[head] + p, caption=f"{base} ({i+1}/{total})")
            for i, p in enumerate(parts)]


def render(node, skip_el=None, dig_tables=frozenset()) -> tuple[list[dict], list]:
    """`node` 서브트리에서 **앵커 섹션 서브트리를 뺀** 부분을 세그먼트 목록으로 만든다.

    함정 ②: `el.iter()` 중 SECTION 을 만나 `continue` 하면 그 노드만 건너뛸 뿐
    자손은 계속 세어진다. 깊이 24까지 중첩되는 문서라 텍스트가 4배로 부풀었다.
    재귀로 내려가면서 앵커 섹션을 만나면 **서브트리째** 넘긴다.

    반환: (세그먼트 목록, 넘긴 앵커 섹션 목록)
    세그먼트 경계는 TABLE-GROUP 의 TITLE(표 캡션) 또는 앵커 없는 하위 SECTION 의 제목이다.
    """
    segments = [{"title": None, "parts": [], "tbl": [], "n_tables": 0}]
    anchored = []
    pending_unit = [(None, None)]
    pending_tbl = [0]        # 아직 파트에 못 얹은 표 몫. 단위 표는 파트를 안 만든다
    caption = [None]

    def new_segment(title):
        cur = segments[-1]
        if cur["parts"] or cur["title"]:
            segments.append({"title": title, "parts": [], "tbl": [], "n_tables": 0})
        else:
            cur["title"] = title

    def add(text):
        """파트 하나를 넣고 **그 파트가 품은 표 수**(`tbl`)를 같이 적는다.

        `pack()` 이 파트 경계에서 자르므로 표 수도 파트 단위로 알아야 한다. 세그먼트
        단위로만 들고 있으면 갈린 뒤쪽 청크가 전부 `n_tables=0` 이 된다 (실측 22,315개).
        합계는 불변이다 — 파트를 안 만드는 표(단위 표)의 몫은 `pending_tbl` 로 이월돼
        다음 파트가 가져가고, 끝내 못 가져가면 세그먼트의 `n_tables` 로 남는다.
        """
        if text:
            seg = segments[-1]
            seg["parts"].append(text)
            seg["tbl"].append(pending_tbl[0])
            pending_tbl[0] = 0

    def add_table(tbl):
        """단위 표 + 본표 + 각주 표를 `lib.table.TableBlock` 한 덩어리로 묶는다.

        `blocks_from_section()` 을 그대로 못 쓴다 — 그 함수는 섹션 서브트리를 끝까지
        내려가서 **하위 앵커 섹션의 표까지 가져온다.** 그러면 같은 표가 상위 청크와
        하위 청크에 두 번 들어간다(함정 ② 의 표 버전). 여기서는 자기 몫만 훑으면서
        같은 규칙(단위는 뒤 본표에, 캡션은 앞 P)을 적용한다. 각주만 다르다 —
        `lib` 은 앞 본표의 `notes` 에 접어 넣지만 여기서는 별도 파트로 둔다(아래 근거).
        """
        cur = segments[-1]
        pending_tbl[0] += 1          # 이 표의 몫. 파트를 만들면 그 파트가 가져간다
        # 셀은 판정이 True 일 때만 집는다. **못 집으면 삼키지 않고 데이터 표로 흘린다** —
        # 판정과 접근이 어긋나는 건 lib 이 바뀌었을 때뿐이고, 그때 표를 삼키면 본문이
        # 통째로 사라진다 (b6ee6ec 이 같은 이유로 길이 가드를 넣었다). 서식만 잃는 쪽이 낫다.
        if is_unit_table(tbl):
            c = unit_cell(tbl)
            if c is not None:
                pending_unit[0] = parse_unit(cell_text(c))
                return
            STATS["unit_cell_missing"] += 1
        elif is_note_table(tbl):
            c = unit_cell(tbl)
            if c is not None:
                # **각주는 앞 표에 접어 넣지 않고 별도 파트로 둔다.** 접어 넣으면
                # `split_block()` 이 이미 반환한 뒤에 글자가 붙어 조각 예산 밖에서
                # 자란다 (실측 9건). 미리 예약하려면 아직 오지도 않은 각주 크기를
                # 추측해야 하고, 최대 1,157자를 늘 예약하면 모든 표가 손해다.
                # 파트로 두면 pack() 의 파트 분할이 그대로 처리한다 — 규칙이 하나다.
                add(f"> {cell_text(c)}")
                return
            STATS["note_cell_missing"] += 1
        grid = to_grid(tbl)
        if not grid:
            add(cell_text(tbl))  # 레이아웃용 1x1 등. 텍스트만 남긴다
            return
        block = TableBlock(unit_raw=pending_unit[0][0], unit_scale=pending_unit[0][1],
                           grid=grid, caption=caption[0])
        pending_unit[0] = (None, None)
        # 캡션은 to_markdown() 이 굵게 다시 찍는다. 바로 앞 문단이 그 캡션이면 중복이다
        if caption[0] and cur["parts"] and cur["parts"][-1] == caption[0]:
            cur["parts"].pop()
            pending_tbl[0] += cur["tbl"].pop()   # 그 파트가 들고 있던 몫을 되돌린다
        # 조각마다 세그먼트를 연다. 분할 판단은 pack() 한 곳에만 두고 여기서는
        # '한 청크에 들어가는 조각'만 만든다 — 같은 로직을 두 번 쓰지 않는다
        slices = split_block(block)
        for i, b in enumerate(slices):
            if i:
                new_segment(b.caption)
                pending_tbl[0] += 1              # 조각도 표 하나로 센다
            add(md(b))
        if len(slices) > 1:
            STATS["split_tables"] += 1
            STATS["split_table_slices"] += len(slices)

    def rec(parent):
        for ch in parent:
            if ch is skip_el:
                continue
            t = _tag(ch)
            if t in SECTIONS:
                if assoc_of(ch):
                    anchored.append(ch)  # 그쪽 몫이다. 서브트리째 넘긴다
                else:
                    ct = sec_title_el(ch)
                    if ct is not None and ct.get("ATOC") != "N":
                        new_segment(despace_chars(el_text(ct)))
                    rec(ch)
                continue
            if t == "TABLE":
                # 갇힌 SECTION 이 있으면 표가 아니라 컨테이너다. 표 서식을 잃더라도 본문을 살린다
                if ch in dig_tables:
                    rec(ch)
                else:
                    add_table(ch)
                continue
            if t == "TABLE-GROUP":
                gt = next((c for c in ch if _tag(c) == "TITLE"), None)
                if gt is not None and gt.get("ATOC") != "N":
                    new_segment(despace_chars(el_text(gt)))
                rec(ch)
                continue
            if _needs_recurse(ch):
                rec(ch)
            else:
                txt = el_text(ch)
                # 표 바로 앞의 짧은 텍스트가 캡션이다. `가. 요약연결재무정보` /
                # `나. 요약별도재무정보` 처럼 연결·별도를 가르는 근거가 여기 있다.
                if t in ("P", "SPAN", "TITLE") and txt and len(txt) <= 120:
                    caption[0] = txt
                add(txt)

    rec(node)
    segments[-1]["n_tables"] += pending_tbl[0]   # 끝내 파트를 못 만난 몫(단위 표 등)
    return segments, anchored


def pack(segments, head_chars: int = 0) -> list[dict]:
    """세그먼트의 **파트**를 MAX_CHUNK_CHARS 이하로 묶는다. 첫 묶음이 도입부(sub_index=0).

    예전에는 세그먼트를 통째로 담아서 `cur` 이 비면 크기와 무관하게 실었다. 그래서
    세그먼트 하나가 상한을 넘으면 그대로 한 청크가 됐다 — 10,000자 초과 청크
    10,658개(14.2%)와 최장 385,670자가 전부 이 경로였다. 이제 파트 경계에서 자른다.

    **파트보다 잘게는 못 자른다.** 파트 하나가 상한을 넘으면 그건 혼자 한 청크가
    되고 (잔존 364건), 앞에 쌓인 것은 먼저 끊는다 — 이미 넘은 파트에 다른 표·문단을
    더 얹어 봐야 초과폭만 키우고, 그 파트들까지 거대 청크에 묻힌다.

    `head_chars` 는 `emit()` 이 첫 묶음에만 붙이는 `## {heading}\\n\\n` 의 길이다.
    상한에서 미리 빼는 대신 첫 묶음의 `size` 초기값으로 넣는다 — 회계가 한 벌로 끝나고
    상한 변수가 둘로 갈리지 않는다.

    **`size >= len(text)` 다. 등호가 아니다.** `emit()` 의 `.rstrip()` 이 `i == 0`
    분기에만 있어서, 본문이 빈 묶음은 `'## 제목\\n\\n'` 이 `'## 제목'` 으로 잘려 `size` 가
    2자 크다 (전량 5,339개, 5.76%). 늘 과대계상이라 이 어긋남으로 상한을 넘길 수는 없다.
    → `test_pack_size_never_undercounts`

    **세그먼트 경계를 파트 경계보다 우선하지 않는다.** 세그먼트가 상한 안에 들어가면
    통째로 유지하려면 세그먼트 합계라는 두 번째 크기 계산이 필요한데, 그건 상한 준수에
    기여하지 않으면서 회계를 두 벌로 만든다. 세그먼트가 갈려도 이어지는 묶음이 그
    세그먼트의 `title` 을 물려받으므로 `path` 주소는 유지된다.
    """
    packs = []
    cur = {"title": None, "parts": [], "n_tables": 0, "size": head_chars}
    for seg in segments:
        if cur["title"] is None:
            cur["title"] = seg["title"]
        # 표 수는 파트마다 따라온다 (`render.add`). 파트에 못 얹은 잔여만 세그먼트에
        # 남아 있고, 그건 그 세그먼트의 첫 파트를 받은 묶음에 얹는다.
        #
        # **`strict=True` 를 빼지 말 것.** `parts` 와 `tbl` 의 길이가 같다는 보장이
        # `render.add()` 가 둘을 같이 넣고 캡션 중복 제거가 둘을 같이 뺀다는 관례뿐이다.
        # 어긋나면 `zip` 은 말없이 짧은 쪽에 맞추는데, `tbl` 이 짧으면 **파트가 루프에서
        # 빠져 텍스트가 사라진다.** 몇 개 빠지는 정도로는 본문/원문 95% 판정에 안 걸려서
        # 조용히 샌다. 나중에 `parts.append` 만 하는 경로가 생기면 여기서 바로 터뜨린다.
        pending = seg["n_tables"]
        for p, n_tbl in zip(seg["parts"], seg["tbl"], strict=True):
            need = len(p) + (2 if cur["parts"] else 0)   # '\n\n' 로 잇는 몫
            if cur["parts"] and cur["size"] + need > MAX_CHUNK_CHARS:
                packs.append(cur)
                cur = {"title": seg["title"], "parts": [], "n_tables": 0, "size": 0}
                need = len(p)
            cur["parts"].append(p)
            cur["size"] += need
            cur["n_tables"] += n_tbl + pending
            pending = 0
        cur["n_tables"] += pending
    if cur["parts"] or not packs:
        packs.append(cur)
    return packs


def emit(assoc, heading, segments, meta, used) -> list[dict]:
    """세그먼트를 chunks 행으로. 같은 assoc 이 문서에 두 번 나오면 sub_index 를 이어 준다.

    (`【 대표이사 등의 확인 】` 이 문서당 1.09~1.29회 나온다 — 정정본이 함께 든 경우)
    """
    rows = []
    base = used.get(assoc, 0)
    # `## {heading}\n\n` = 3 + len(heading) + 2. 첫 묶음에만 붙으므로 그 묶음의 몫이다
    packs = pack(segments, len(heading) + 5 if heading else 0)
    if len(packs) > 1:
        STATS["split_groups"] += 1
        STATS["split_chunks"] += len(packs)
    for i, p in enumerate(packs):
        body = "\n\n".join(p["parts"])
        text = f"## {heading}\n\n{body}".rstrip() if (i == 0 and heading) else body
        sub = base + i
        title = heading if i == 0 else (p["title"] or heading)
        path = heading if i == 0 or not p["title"] else f"{heading} > {p['title']}"
        rows.append({
            "chunk_id": f"{meta['doc_id']}#{assoc}#{sub}",
            "doc_id": meta["doc_id"],
            "corp_code": meta["corp_code"],
            "base_year": meta["base_year"],
            "base_month": meta["base_month"],
            "assoc": assoc,
            "sub_index": sub,
            "title": despace_chars(title or ""),
            "path": path or "",
            "n_chars": len(text),
            "n_tables": p["n_tables"],
            "text": text,
        })
    used[assoc] = base + len(packs)
    return rows


def chunk_document(root, meta) -> list[dict]:
    rows = []
    used = {}
    dig = trapped_tables(root)  # 문서당 1회
    if dig:
        STATS["trapped_docs"] += 1

    def walk(sec, assoc, heading):
        t = sec_title_el(sec) if sec is not root else None
        segments, anchored = render(sec, skip_el=t, dig_tables=dig)
        rows.extend(emit(assoc, heading, segments, meta, used))
        for ch in anchored:
            ct = sec_title_el(ch)
            walk(ch, assoc_of(ch), despace_chars(el_text(ct)) if ct is not None else "")

    # 앵커 조상이 없는 잔여 콘텐츠(문서 표지, 앵커 없는 최상위 섹션의 자기 몫)
    walk(root, ROOT_ASSOC, "")
    return rows


_MD_SEP = re.compile(r"^\|(-{3}\|)+$")
_MD_OMIT = re.compile(r"^\| \.\.\. \(\d+행 생략\) \|$")


def body_chars(text: str) -> int:
    """마크다운 표 문법을 뺀 본문 글자수. `| a | b |` 에서 `a`,`b` 만 센다.

    c02 는 평문을, 청크는 마크다운 렌더 글자수를 센다. 세는 대상을 맞춰야
    유실을 볼 수 있다 — 전량의 26%가 표 문법이라 raw 로는 묻힌다.
    """
    n = 0
    for ln in text.split("\n"):
        if _MD_SEP.match(ln) or _MD_OMIT.match(ln):
            continue
        if ln.startswith("| ") and ln.endswith(" |"):
            n += sum(len(x) for x in ln[2:-2].split(" | "))
        elif ln.startswith("**") and ln.endswith("**"):
            n += len(ln) - 4                # 캡션 굵게 표기
        else:
            n += len(ln)
    return n


def table_rows(text: str) -> tuple[int, int]:
    """(표 데이터행 수, 절단표기 수). 헤더는 구분선 수만큼 뺀다.

    헤더 반복에도 ROWSPAN 격자 전개에도 흔들리지 않는다 — 헤더는 빼고,
    ROWSPAN 은 셀 텍스트를 복제할 뿐 행을 늘리지 않는다.
    """
    data = sep = omit = 0
    for ln in text.split("\n"):
        if _MD_SEP.match(ln):
            sep += 1
        elif _MD_OMIT.match(ln):
            omit += 1
        elif ln.startswith("| ") and ln.endswith(" |"):
            data += 1
    return data - sep, omit


def content_parts(text: str) -> list[str]:
    """청크 텍스트를 `render.add()` 가 넣은 파트로 되돌린다.

    **복원이 무손실이다.** 파트 안에는 `\\n\\n` 이 생길 수 없다 — 텍스트 파트는
    `collapse_ws` 가 개행을 지우고, 표 파트는 `to_markdown` 이 `\\n` 으로만 잇는다.
    `## {heading}` 접두는 `emit()` 이 묶음 하나에만 붙이는 것이라 뺀다.

    `pack()` 이 파트보다 잘게 자르지 않으므로, **상한을 넘는 청크의 파트가 1개**라는
    것이 그 계약이다. 2개 이상이면 더 자를 수 있었다는 뜻이다 (report 가 판정한다).
    """
    ps = text.split("\n\n")
    return ps[1:] if ps and ps[0].startswith("## ") else ps


def source_chars(root) -> int:
    """유실 탐지의 분모 — 문서가 실제로 담고 있는 글자수.

    05 의 순회 판단과 무관한 유일한 기준이다. 표 행 커버리지는 분모가 05 가 고른
    렌더 대상이라 통째로 흘려도 100% 가 나온다 (실측: 섹션을 못 살리던 시절의
    메리츠금융지주가 본문 275자인데 행 커버리지 100.00%).

    **텍스트 노드마다 따로 정규화한다.** `collapse_ws("".join(itertext()))` 로 재면
    인접 노드 사이의 개행·들여쓰기가 한 칸씩 살아남아 분모가 부푼다. 05 는 요소별·
    셀별로 텍스트를 뽑으므로 그 경계 공백을 애초에 갖지 않는다. 실측: 삼성화재해상보험
    이어붙임 359,196자 vs 노드별 합 324,252자 — 경계 공백만 34,944자(9.7%)이고,
    그 탓에 멀쩡한 문서가 93.09% 로 찍혔다 (금융권 문서 48건이 그랬다).
    """
    return sum(len(collapse_ws(t)) for t in root.itertext())


LAST_SOURCE_CHARS = 0   # `parse_doc` 이 방금 읽은 문서의 원문 글자수. 검산이 읽는다


def parse_doc(rec, corpus) -> tuple[list[dict], str | None]:
    global LAST_SOURCE_CHARS
    LAST_SOURCE_CHARS = 0
    files = sorted((corpus / rec["file_path"]).glob("*.xml"))
    if not files:
        return [], "xml 파일 없음"
    try:
        root = etree.parse(str(files[0]), PARSER).getroot()  # 본문은 첫 번째 파일
    except Exception as e:
        return [], f"{type(e).__name__}: {e}"
    if root is None:
        return [], "루트 없음"
    LAST_SOURCE_CHARS = source_chars(root)
    return chunk_document(root, rec), None


def open_db(db: Path) -> sqlite3.Connection:
    """chunks 가 이미 있는 DB 만 연다. 스키마 생성은 `10_build_db.py` 몫이다.

    schema.sql 은 A·B 계약 파일이라 여기서 executescript 하지 않는다.
    foreign_keys 를 켜 두면 documents 에 없는 doc_id 를 넣을 때 바로 터진다.
    """
    if not db.is_file():
        raise SystemExit(f"DB 가 없습니다: {db}\n  해결: python preprocessing/10_build_db.py")
    con = sqlite3.connect(db)
    con.execute("PRAGMA foreign_keys = ON")
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunks'").fetchone():
        raise SystemExit(f"{db} 에 chunks 테이블이 없습니다.\n  해결: python preprocessing/10_build_db.py")
    return con


def store(con: sqlite3.Connection, doc_id: str, chunks: list[dict]) -> None:
    """재실행 멱등. DELETE 를 빼면 청크 수가 줄었을 때 이전 행이 남는다."""
    con.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
    con.executemany(INSERT_CHUNK, [tuple(c[k] for k in CHUNK_COLS) for c in chunks])


# ------------------------------------------------------------------- 검산 기준선
# **임베딩 요청 상한은 토큰 8,192다. 문자 수가 아니다.** 표가 빽빽할수록 자당 토큰이
# 많아 문자 환산이 1.5배까지 벌어진다. 실제 청크로 이분탐색한 최악값이 13,281자라
# (`periodic_20240319000815#_root#0`, 표 1,072개) 안전값으로 13,000 을 쓴다.
# → docs/budget.md '요청당 상한은 토큰 8,192다'
EMBED_MAX_CHARS = 13_000

# **실측값을 그대로 기준선으로 못 박는다.** 비율 상한(예: 1%)은 몇 %가 맞는지 근거가
# 없어 임의의 숫자가 되고, 0 으로 잡으면 아래 잔존 때문에 늘 빨간불이라 신호가 죽는다.
# 같은 코퍼스·같은 코드면 재실행해도 정확히 같은 수가 나온다(sha256 동일 확인).
# 늘면 빨간불이 뜨고, 줄이면 이 값을 내리는 쪽이 사람이 변화를 보게 만든다.
#
# 잔존은 전부 **파트 하나가 상한을 넘는 것**이고 파트 경계로는 못 자른다.
#   509 = 거대 셀 표(1행 1열 껍데기) 477 + 갇힌 TABLE 복구 텍스트 파트 32
#   364 = 거대 셀 표 337 + 텍스트 파트 27
# 둘 다 셀·문단 내부를 쪼개야 줄어든다 — 이슈 #27 '하지 않는 것' 이라 후속 과제다.
MAX_OVER_CHUNK = 509        # MAX_CHUNK_CHARS 초과 청크 수의 상한
MAX_OVER_EMBED = 364        # EMBED_MAX_CHARS 초과 청크 수의 상한


def size_audit(con) -> tuple[int, int, int]:
    """(상한 초과, 임베딩 상한 초과, 그중 파트가 2개 이상인 것) 을 센다.

    **jsonl 이 아니라 chunks 테이블을 읽는다** — 실제로 임베딩에 들어가는 것이 이쪽이다.
    `--doc` 로 한 건만 돌리면 나머지 문서의 이전 산출물까지 세어지는데, 그건 바로 위
    `chunks 테이블` 대조가 FAIL 로 알려 준다 (그 항목도 전량 기준이다).

    필터를 `n_chars` 로 건다. `length(text)` 로 걸면 531MB 를 전부 읽는다 —
    `text` 가 마지막 열이라 앞 열만 볼 때는 오버플로 페이지를 안 읽는다.
    `n_chars = len(text)` 는 `emit()` 이 직접 넣는 값이다.
    """
    n_over = n_embed = n_splittable = 0
    for (txt,) in con.execute("SELECT text FROM chunks WHERE n_chars > ?", (MAX_CHUNK_CHARS,)):
        n_over += 1
        if len(txt) > EMBED_MAX_CHARS:
            n_embed += 1
        if len(content_parts(txt)) > 1:
            n_splittable += 1
    return n_over, n_embed, n_splittable


def report(con, targets, n_docs, n_chunks, n_root, n_short, total_chars, per_doc, errors, out,
           total_body=0, total_source=0, n_rows=0, n_omit=0):
    """브리프 3장 검산 항목. 하나라도 빼면 미완이다."""
    print(f"\n문서 {n_docs}/{len(targets)}건 / 청크 {n_chunks:,}개 / 실패 {len(errors)}건 -> {out}")
    for rcept, doc_id, err in errors:
        print(f"  실패 rcept_no={rcept} {doc_id}: {err}")

    print("\n=== 검산 ===")
    toc = INTERIM / "periodic_toc.jsonl"
    if toc.is_file():
        base = sum(json.loads(l)["n_chars"]
                   for l in toc.read_text(encoding="utf-8").splitlines() if l.strip())
        print(f"  n_chars 합계   {total_chars:,} vs c02 {base:,} "
              f"({(total_chars - base) / base:+.2%}, 기준 ±3%)")
    else:
        print(f"  n_chars 합계   {total_chars:,} (c02 대조 불가 — {toc} 없음)")

    print(f"  assoc='{ROOT_ASSOC}'  {n_root:,}개 ({n_root / max(n_chunks, 1):.1%})")

    counts = sorted(d["n_chunks"] for d in per_doc)
    # `statistics.quantiles` 는 데이터가 1개면 배포 대상(Ubuntu 24.04, Python 3.12)에서
    # `StatisticsError: must have at least two data points` 를 던진다. Python 3.14 는
    # 표준 라이브러리가 바뀌어 1개일 때도 그 값을 그대로 돌려주므로 로컬 개발환경에서는
    # 이 가드 없이도 안 죽는다 — 그래서 `--doc` 단일 문서 실행(`len(per_doc)==1`)이
    # 배포 환경에서만 죽는 채로 안 걸렸다. 1개일 때는 분위수 대신 그 값만 찍는다.
    if len(counts) >= 2:
        q1, med, q3 = statistics.quantiles(counts, n=4, method="inclusive")
        print(f"  문서당 청크 수  최소 {counts[0]} / 25% {q1:.0f} / 중앙 {med:.0f} / "
              f"75% {q3:.0f} / 최대 {counts[-1]}   (c02 섹션 중앙값 53)")
    elif counts:
        print(f"  문서당 청크 수  {counts[0]}개 (문서 1건이라 분포 없음)   (c02 섹션 중앙값 53)")

    print(f"  {MAX_CHUNK_CHARS:,}자 초과 분할  {STATS['split_groups']:,}개 그룹 -> "
          f"{STATS['split_chunks']:,}청크 (분할로 늘어난 청크 {STATS['split_chunks'] - STATS['split_groups']:,}개)")
    over = [d for d in per_doc if d["max_chunk"] > MAX_CHUNK_CHARS]
    print(f"  {MAX_CHUNK_CHARS:,}자 초과 청크 {STATS['over_max']:,}개 "
          f"({STATS['over_max'] / max(n_chunks, 1):.1%}), 최대 {max((d['max_chunk'] for d in per_doc), default=0):,}자"
          f"  <- 파트 하나가 상한을 넘는 것만 남는다 (문서 {len(over)}건). 파트보다 잘게는 안 자른다")

    # **크기 상한 판정.** 이 세 줄이 없어서 청크 14.2% 가 상한을 넘는 것을 임베딩
    # 단계에서야 알았다. 위 항목에 자백 문구가 있어도 검산은 초록불이었다.
    n_over_db, n_embed_db, n_splittable = size_audit(con)
    print(f"  {MAX_CHUNK_CHARS:,}자 초과 판정  {n_over_db:,} <= 기준선 {MAX_OVER_CHUNK:,}  "
          f"{'OK' if n_over_db <= MAX_OVER_CHUNK else 'FAIL'}"
          f"  (잔존 = 거대 셀 껍데기 표 + 갇힌 TABLE 복구 텍스트 파트. 파트 경계로는 못 자른다)")
    print(f"  {EMBED_MAX_CHARS:,}자 초과 청크 {n_embed_db:,}개 <= 기준선 {MAX_OVER_EMBED:,}  "
          f"{'OK' if n_embed_db <= MAX_OVER_EMBED else 'FAIL'}"
          f"  <- 임베딩 요청 상한(토큰 8,192)의 문자 환산. 넘으면 그 청크는 임베딩이 거부된다")
    # pack() 의 계약 그 자체다. 코퍼스가 바뀌어도 0 이어야 한다 — 기준선이 없다.
    print(f"  상한 초과인데 파트 2개 이상  {n_splittable:,}개  "
          f"{'OK' if n_splittable == 0 else 'FAIL'}"
          f"  <- pack() 이 파트 경계로 더 자를 수 있었다는 뜻. 0 이 아니면 크기 회계가 샌다")

    print(f"  100자 미만 청크  {n_short:,}개 ({n_short / max(n_chunks, 1):.1%}) — 저장하되 인덱스 제외 대상")
    print(f"  TABLE 컨테이너 복구  {STATS['trapped_docs']:,}건 (recover 파서 산물)")

    print("\n=== 유실 검산 ===")
    print(f"  표 절단표기 잔존  {n_omit:,}개  {'OK' if n_omit == 0 else 'FAIL'}  (표 데이터행 {n_rows:,})")
    print(f"  큰 표 분할  {STATS['split_tables']:,}개 -> {STATS['split_table_slices']:,}조각")
    # 판정은 True 인데 `unit_cell` 이 셀을 못 준 건수. lib 과 05 가 어긋났다는 신호다.
    # 죽지는 않지만(데이터 표로 흘린다) 단위가 안 붙으므로 0 이 아니면 원인을 봐야 한다.
    miss_cell = STATS["unit_cell_missing"] + STATS["note_cell_missing"]
    print(f"  판정-셀 불일치  {miss_cell:,}개  {'OK' if miss_cell == 0 else 'WARN'}"
          f"  (단위 {STATS['unit_cell_missing']:,} / 각주 {STATS['note_cell_missing']:,}) — 데이터 표로 흘림")
    if total_source:
        print(f"  본문(표문법 제외) {total_body:,} / 원문 itertext {total_source:,} = "
              f"{total_body / total_source:.2%}  (하한 95%)")
        low = sorted((d for d in per_doc if d["source"] and d["body"] / d["source"] < 0.95),
                     key=lambda d: d["body"] / d["source"])
        print(f"  원문 대비 95% 미만 문서  {len(low)}건  {'OK' if not low else 'FAIL'}")
        for d in low:
            print(f"    {d['body']/d['source']:>7.2%}  {d['doc_id']} {d['corp_name']}  "
                  f"본문 {d['body']:,} / 원문 {d['source']:,}")

    db_rows, db_docs = con.execute("SELECT count(*), count(DISTINCT doc_id) FROM chunks").fetchone()
    ok = "OK" if (db_rows == n_chunks and db_docs == n_docs) else "FAIL"
    print(f"  chunks 테이블   {db_rows:,}행 / {db_docs}문서 vs jsonl {n_chunks:,}행 / {n_docs}문서  {ok}")

    print("\n=== 대용량 문서 (xml 크기 상위 5건) ===")
    for d in sorted(per_doc, key=lambda x: -x["size"])[:5]:
        print(f"  {d['size']/1048576:6.1f}MiB {d['secs']:6.1f}s  청크 {d['n_chunks']:>4}개  "
              f"{d['doc_id']} {d['corp_name']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--doc", help="doc_id 하나만 처리한다")
    ap.add_argument("--out", type=Path, default=INTERIM / "periodic_chunks.jsonl")
    ap.add_argument("--db", type=Path, default=DB_PATH)
    args = ap.parse_args()

    corpus = corpus_root()
    rows = [json.loads(l) for l in (corpus / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    per = [r for r in rows if r["doc_group"] == "periodic"]
    if args.doc:
        per = [r for r in per if r["doc_id"] == args.doc]
        if not per:
            raise SystemExit(f"doc_id 를 manifest 에서 못 찾았습니다: {args.doc}")

    # manifest.file_format != 'xml' 3건 = documents.body_source 의 html 1 + pdf 2 (실측 일치).
    # xml glob 에 안 걸려 조용히 빠지므로 명시 분기해서 건수를 남긴다. Phase 3 대상.
    skipped = [r for r in per if r["file_format"] != "xml"]
    targets = [r for r in per if r["file_format"] == "xml"]

    con = open_db(args.db)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    n_docs = n_chunks = n_root = n_short = total_chars = 0
    total_body = total_source = n_rows = n_omit = 0
    per_doc, errors = [], []
    t_start = time.perf_counter()
    try:
        with args.out.open("w", encoding="utf-8") as fh:
            for i, r in enumerate(targets):
                t0 = time.perf_counter()
                chunks, err = parse_doc(r, corpus)
                if err:
                    errors.append((r["rcept_no"], r["doc_id"], err))
                    continue
                for c in chunks:
                    fh.write(json.dumps(c, ensure_ascii=False) + "\n")
                store(con, r["doc_id"], chunks)

                n_docs += 1
                n_chunks += len(chunks)
                n_root += sum(1 for c in chunks if c["assoc"] == ROOT_ASSOC)
                n_short += sum(1 for c in chunks if c["n_chars"] < 100)
                total_chars += sum(c["n_chars"] for c in chunks)
                d_body = sum(body_chars(c["text"]) for c in chunks)
                d_rows = d_omit = 0
                for c in chunks:
                    a, b = table_rows(c["text"])
                    d_rows += a
                    d_omit += b
                total_body += d_body
                total_source += LAST_SOURCE_CHARS
                n_rows += d_rows
                n_omit += d_omit
                xml = sorted((corpus / r["file_path"]).glob("*.xml"))
                per_doc.append({"doc_id": r["doc_id"], "corp_name": r["corp_name"],
                                "n_chunks": len(chunks), "secs": time.perf_counter() - t0,
                                "size": xml[0].stat().st_size if xml else 0,
                                "body": d_body, "source": LAST_SOURCE_CHARS,
                                "max_chunk": max((c["n_chars"] for c in chunks), default=0)})
                STATS["over_max"] += sum(1 for c in chunks if c["n_chars"] > MAX_CHUNK_CHARS)
                if (i + 1) % 200 == 0:
                    con.commit()
                    print(f"  ... {i+1}/{len(targets)}  청크 {n_chunks:,}  "
                          f"{time.perf_counter() - t_start:.0f}s", flush=True)
        con.commit()

        for r in skipped:
            print(f"  스킵(Phase 3, file_format={r['file_format']}): {r['doc_id']} {r['corp_name']} "
                  f"rcept_no={r['rcept_no']}")
        print(f"  스킵 합계 {len(skipped)}건 (body_source html 1 + pdf 2)")
        report(con, targets, n_docs, n_chunks, n_root, n_short, total_chars, per_doc, errors,
               args.out, total_body, total_source, n_rows, n_omit)
        print(f"\n총 소요 {time.perf_counter() - t_start:.0f}s")
    finally:
        con.close()


if __name__ == "__main__":
    main()
