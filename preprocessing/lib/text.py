"""문자열 정규화 공용 함수.

**양쪽 파서가 같은 정규화를 써야 한다.** 정형(events)과 문서(chunks)가 서로 다른
규칙으로 라벨을 저장하면 같은 항목이 두 이름으로 남는다.

공시 문서의 공백은 세 가지 표기가 섞여 나온다.

    '정 정 전'  258건   자간 띄어쓰기
    '정정전'    155건   붙여쓰기
    '정정 전'    70건   한 칸
    (정정공시 표본 400건 기준)

이걸 놓쳐서 대비표 검출이 8건 어긋난 적이 있다. → docs/analysis-method.md 함정 ⑨
"""

from __future__ import annotations

import re
import unicodedata

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
_NUM_PREFIX = re.compile(r"^\s*\d+\s*[-.)]\s*")
_LEGAL = re.compile(
    r"(주식회사|㈜|\(주\)|주\)|\b(?:Co\.,? ?Ltd\.?|CO\.,LTD|Inc\.?|Corp(?:oration)?\.?)\b)",
    re.I,
)


def nfc(s: str) -> str:
    """배포 zip 은 NFD, manifest 는 NFC 다. 비교 전에 맞춘다."""
    return unicodedata.normalize("NFC", s)


def collapse_ws(s: str) -> str:
    """연속 공백을 한 칸으로. 줄바꿈·탭 포함."""
    return _WS.sub(" ", s).strip()


def nospace(s: str) -> str:
    """공백을 전부 제거한다. 라벨 매칭·문자열 존재 검사에 쓴다.

    `'정 정 전'`, `'정정 전'`, `'정정전'` 을 같게 만든다.
    """
    return _WS.sub("", s)


def contains_all(haystack: str, *needles: str) -> bool:
    """공백을 무시하고 모든 문자열이 들어 있는지 본다.

    >>> contains_all("... 정 정 전 정 정 후 ...", "정정전", "정정후")
    True
    """
    flat = nospace(haystack)
    return all(nospace(n) in flat for n in needles)


def strip_tags(s: str) -> str:
    """태그를 지우고 공백을 정리한다.

    본문 텍스트를 찾을 때는 반드시 먼저 지운다. 안 지우면 태그 속성 안의 값까지
    함께 잡힌다(정정공시 접수번호 집계가 3.5% vs 0.1% 로 어긋난 원인).
    """
    return collapse_ws(_TAG.sub(" ", s))


def norm_label(s: str) -> str:
    """표 라벨을 정규화한다.

    '1. 취득예정금액(원)' -> '취득예정금액(원)'
    번호 접두사는 서식마다 달라 키로 못 쓴다. 공백은 한 칸으로 접는다.

    저장용 키가 필요하면 `label_key()` 를 쓴다.
    """
    return _NUM_PREFIX.sub("", collapse_ws(s)).lstrip("- ").strip()


def label_key(s: str) -> str:
    """라벨을 조회 키로 만든다. 공백까지 제거한 형태.

    events 와 chunks 가 같은 항목을 같은 키로 저장하도록 이걸 쓴다.
    표시용 원문은 따로 보관한다.
    """
    return nospace(norm_label(s))


def alias_key(s: str) -> str:
    """기업명 별칭을 조회 키로 만든다. `label_key` 에 소문자 정규화를 더한다.

    사용자가 'naver' 로 물어도 'NAVER' 를 찾아야 한다. 한글에는 영향이 없다.
    """
    return label_key(s).casefold()


def strip_legal(s: str) -> str:
    """법인격 표기를 뗀다. 기업명 별칭 생성용.

    단어 경계가 필요하다. 없으면 'KT CORPORATION' -> 'KTORATION' 이 된다.
    """
    return nospace(_LEGAL.sub("", s))


def despace_chars(s: str) -> str:
    """'에 이 치 디 현 대' 처럼 한 글자씩 띄어쓴 표기를 붙인다.

    공백으로 나눈 토큰이 4개 이상이고 전부 1글자면 자간 표기로 본다.
    """
    parts = s.split()
    if len(parts) >= 4 and all(len(p) == 1 for p in parts):
        return "".join(parts)
    return s


def decode_disclosure(raw: bytes) -> str:
    """공시 원문 바이트를 문자열로.

    거래소공시(exchange)는 전수 1,469건이 `<meta charset="euc-kr">` 로 선언돼 있으나
    실제 바이트는 UTF-8 이다. meta 를 신뢰하는 파서에 바이트를 그대로 넘기면 전량 깨진다.
    전수 확인 결과 4개 그룹 모두 UTF-8 이라 그룹별 분기는 필요 없다.
    """
    return raw.decode("utf-8", errors="replace")
