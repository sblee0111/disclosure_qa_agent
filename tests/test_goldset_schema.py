"""골드셋 YAML 의 형식을 검증한다.

에이전트가 아직 없으므로 답변 검증은 못 하지만, 골드셋 자체가 깨지는 것은
지금부터 막는다. 케이스가 늘어날 때 오타로 조용히 빠지는 걸 방지한다.
"""

from pathlib import Path

import pytest
import yaml

GOLDSET = Path(__file__).parent / "goldset.yaml"
KINDS = {"closed", "limitation", "fallback"}
LIMITATION_KINDS = {"out_of_corpus", "no_comparison_table", "source_format"}


@pytest.fixture(scope="module")
def cases():
    data = yaml.safe_load(GOLDSET.read_text(encoding="utf-8"))
    assert isinstance(data, list) and data, "골드셋이 비어 있습니다"
    return data


def test_ids_unique(cases):
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), f"중복 id: {[i for i in ids if ids.count(i) > 1]}"


def test_required_fields(cases):
    for c in cases:
        for key in ("id", "kind", "question", "expect"):
            assert key in c, f"{c.get('id', '?')}: {key} 누락"
        assert c["kind"] in KINDS, f"{c['id']}: 알 수 없는 kind={c['kind']}"
        assert c["question"].strip(), f"{c['id']}: question 이 비어 있음"


def test_limitation_cases_declare_kind(cases):
    """한계 고지 케이스는 어떤 종류의 한계인지 밝혀야 한다."""
    for c in cases:
        if c["kind"] != "limitation":
            continue
        exp = c["expect"]
        assert exp.get("must_state_limitation") is True, f"{c['id']}: must_state_limitation 누락"
        lk = exp.get("limitation_kind")
        assert lk, f"{c['id']}: limitation_kind 누락"
        for k in (lk if isinstance(lk, list) else [lk]):
            assert k in LIMITATION_KINDS, f"{c['id']}: 알 수 없는 limitation_kind={k}"


def test_rcept_no_format(cases):
    """접수번호는 14자리 숫자다."""
    for c in cases:
        for key, val in c["expect"].items():
            if not key.endswith("rcept_no"):
                continue
            assert isinstance(val, str) and val.isdigit() and len(val) == 14, \
                f"{c['id']}: {key}={val!r} 형식 오류"


def test_traps_exist(cases):
    """함정 케이스가 최소 3개는 있어야 한다. 지표 4·7 을 때리는 핵심이다."""
    traps = [c for c in cases if c.get("trap")]
    assert len(traps) >= 3, f"함정 케이스가 {len(traps)}개뿐입니다"
