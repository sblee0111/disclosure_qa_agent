"""임베딩 배치의 **중단·재개**를 지킨다.

`docs/budget.md:373` 이 "어차피 캐시를 두므로 중단·재개가 자유롭다" 를 전제로
예산을 짰다. 전량 92,701건 · 약 63,000원 · 몇 시간짜리라 **중간에 죽었을 때
그때까지가 남는가**가 이 스크립트의 존재 이유다.

여기서 잡는 것 넷.

    1. 이미 넣은 것은 다시 안 부른다        (재개)
    2. 원문이 바뀌면 다시 부른다            (재청킹 후 옛 벡터를 쓰면 안 된다)
    3. 도중에 죽어도 커밋된 것은 남는다      (마지막에 한 번 쓰면 통째로 날아간다)
    4. 상한에서 자른 것을 기록한다          (조용한 손실 금지)

API 도 키도 안 쓴다. `ClovaClient` 를 통째로 스텁으로 바꾼다.
"""

from __future__ import annotations

import argparse
import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "preprocessing"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


@pytest.fixture(scope="module")
def mod():
    """모듈명이 숫자로 시작해서 일반 import 가 안 된다."""
    spec = importlib.util.spec_from_file_location(
        "embed_batch", ROOT / "preprocessing" / "12_embed.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def src(tmp_path):
    """chunks 만 든 가짜 원본 DB."""
    p = tmp_path / "agent.db"
    c = sqlite3.connect(str(p))
    c.execute("CREATE TABLE chunks (chunk_id TEXT PRIMARY KEY, text TEXT)")
    c.executemany("INSERT INTO chunks VALUES (?,?)",
                  [(f"periodic_2023#D-0-{i}#0", f"본문 {i} " * 50) for i in range(6)])
    c.commit()
    return p


class _StubClient:
    """`cli.embed` 만 흉내낸다. `fail_at` 번째 호출에서 죽는다."""

    def __init__(self, fail_at: int | None = None):
        from app.clova import Usage
        self.usage = Usage()
        self.calls: list[str] = []
        self._fail_at = fail_at

    def embed(self, text, *, engine="v2", retries=4):
        self.calls.append(text)
        if self._fail_at is not None and len(self.calls) == self._fail_at:
            raise RuntimeError("네트워크가 끊겼다")
        self.usage.embedding += max(1, len(text) // 2)
        return [0.5, -0.25, 1.0, 0.0]


def _args(mod, src_db, store, **kw):
    ns = argparse.Namespace(store=store, engine="v2", limit=0,
                            dry_run=False, verify=False)
    for k, v in kw.items():
        setattr(ns, k, v)
    mod.DB_PATH = str(src_db)          # run() 이 이걸 연다
    return ns


def _run(mod, monkeypatch, src_db, store, client):
    import app.clova
    monkeypatch.setattr(app.clova, "load_env", lambda *a, **k: {"CLOVA_API_KEY": "x"})
    monkeypatch.setattr(app.clova, "ClovaClient", lambda *a, **k: client)
    monkeypatch.setattr(mod, "DB_PATH", str(src_db))
    monkeypatch.setattr(mod, "BATCH", 2)     # 중단 시험을 하려면 작아야 한다
    return mod.run(_args(mod, src_db, store))


def test_resume_skips_what_is_already_there(mod, monkeypatch, src, tmp_path):
    """두 번째 실행이 API 를 다시 부르면 그만큼 다시 결제된다."""
    store = tmp_path / "embeddings.db"

    first = _StubClient()
    _run(mod, monkeypatch, src, store, first)
    assert len(first.calls) == 6

    second = _StubClient()
    _run(mod, monkeypatch, src, store, second)
    assert second.calls == [], "이미 있는 것을 다시 불렀다"


def test_changed_text_is_re_embedded(mod, monkeypatch, src, tmp_path):
    """**재청킹 후 옛 벡터를 그대로 쓰면 안 된다.**

    키가 `chunk_id` 만이면 이걸 못 잡는다. `text_hash` 를 같이 보는 이유다.
    05 청킹 잔존 364건을 A 가 다시 자르면 실제로 이 상황이 된다.
    """
    store = tmp_path / "embeddings.db"
    _run(mod, monkeypatch, src, store, _StubClient())

    c = sqlite3.connect(str(src))
    c.execute("UPDATE chunks SET text = ? WHERE chunk_id = ?",
              ("완전히 다른 본문", "periodic_2023#D-0-3#0"))
    c.commit()

    again = _StubClient()
    _run(mod, monkeypatch, src, store, again)
    assert len(again.calls) == 1, "바뀐 청크 하나만 다시 불러야 한다"
    assert again.calls[0] == "완전히 다른 본문"


def test_crash_keeps_committed_progress(mod, monkeypatch, src, tmp_path):
    """**도중에 죽어도 커밋된 것은 남는다.**

    끝까지 메모리에 들고 있다가 마지막에 쓰면, 몇 시간짜리 배치가 통째로
    날아가고 다시 결제해야 한다. 배치마다 커밋하는 이유가 이것이다.
    """
    store = tmp_path / "embeddings.db"
    with pytest.raises(RuntimeError):
        _run(mod, monkeypatch, src, store, _StubClient(fail_at=5))

    kept = sqlite3.connect(str(store)).execute(
        "SELECT count(*) FROM embeddings").fetchone()[0]
    assert kept == 4, f"커밋된 것이 안 남았다 ({kept}건)"

    # 재개하면 남은 것만 한다
    rest = _StubClient()
    _run(mod, monkeypatch, src, store, rest)
    assert len(rest.calls) == 2


def test_truncation_is_recorded_not_silent(mod, monkeypatch, src, tmp_path):
    """상한에서 자른 것을 남긴다. **조용히 자르면 나중에 왜 못 찾는지 모른다.**

    실측으로 13,000자 초과가 364건(0.39%)이고 최대 115,812자다.
    """
    store = tmp_path / "embeddings.db"
    monkeypatch.setattr(mod, "MAX_CHARS", 100)
    c = sqlite3.connect(str(src))
    c.execute("INSERT INTO chunks VALUES (?,?)", ("long#0", "가" * 250))
    c.commit()

    cli = _StubClient()
    _run(mod, monkeypatch, src, store, cli)

    row = sqlite3.connect(str(store)).execute(
        "SELECT truncated FROM embeddings WHERE chunk_id='long#0'").fetchone()
    assert row[0] == 150, f"버린 글자 수가 안 적혔다 ({row[0]})"
    assert max(len(t) for t in cli.calls) <= 100, "상한을 넘겨 보냈다"


def test_instant_batch_does_not_divide_by_zero(mod, monkeypatch, src, tmp_path):
    """**진행률 계산이 경과 0초에서 터지면 안 된다.**

    Windows 의 `time.time()` 해상도가 약 15.6ms 라, 배치가 그보다 빨리 끝나면
    경과가 정확히 `0.0` 이 되고 `done / el` 이 `ZeroDivisionError` 를 낸다.
    **일을 다 해놓고 죽는다** — 재개 후 남은 게 몇 건뿐일 때 실제로 밟는다.

    실측으로 6회 중 1회 났다. 시계를 고정해 확정적으로 재현한다.
    """
    store = tmp_path / "embeddings.db"
    monkeypatch.setattr(mod.time, "time", lambda: 1000.0)   # 경과가 항상 0
    _run(mod, monkeypatch, src, store, _StubClient())

    n = sqlite3.connect(str(store)).execute(
        "SELECT count(*) FROM embeddings").fetchone()[0]
    assert n == 6, "진행률 계산에서 죽어 적재가 안 끝났다"


def test_vector_round_trips_as_float32(mod, monkeypatch, src, tmp_path):
    """BLOB 을 다시 읽어 같은 값이 나와야 검색에 쓸 수 있다."""
    import array
    store = tmp_path / "embeddings.db"
    _run(mod, monkeypatch, src, store, _StubClient())

    dim, blob = sqlite3.connect(str(store)).execute(
        "SELECT dim, vec FROM embeddings LIMIT 1").fetchone()
    got = array.array("f")
    got.frombytes(blob)
    assert dim == 4 and len(got) == 4
    assert list(got) == pytest.approx([0.5, -0.25, 1.0, 0.0])


def test_seed_ratio_is_replaced_by_measurement(mod, monkeypatch, src, tmp_path):
    """자당 토큰은 **실측으로 갈아탄다.** 어림값 1.5 로 전량을 10.8% 과대 추정했다."""
    store = tmp_path / "embeddings.db"
    _run(mod, monkeypatch, src, store, _StubClient())

    s = mod.open_store(store)
    monkeypatch.setattr(mod, "DB_PATH", str(src))
    ratio, label = mod.chars_per_token(sqlite3.connect(str(src)), s, "v2", min_rows=1)
    assert "실측" in label, f"저장소에 자료가 있는데 초기값을 썼다 ({label})"
    assert ratio == pytest.approx(2.0, rel=0.01), "스텁이 2자당 1토큰이다"

    empty = mod.open_store(tmp_path / "empty.db")
    _r, label2 = mod.chars_per_token(sqlite3.connect(str(src)), empty, "v2")
    assert label2 == "초기값"
