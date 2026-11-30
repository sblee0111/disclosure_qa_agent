"""배포 설정 두 벌이 어긋나지 않는지 본다.

`deploy/` 에 nginx conf 가 두 벌 있다.

    nginx-agent.conf        인증서 없는 서버용 부트스트랩
    nginx-agent-https.conf  발급 뒤. 지금 서비스 중인 것

**이 구조의 유일한 약점이 둘 사이 drift 다.** `location /` 의 proxy 설정 30줄이
양쪽에 중복이라, 타임아웃 하나를 한쪽에서만 고치면 조용히 어긋난다.
부트스트랩으로 새 서버를 세우는 날에야 드러난다.

서버가 필요 없다. 파일만 읽는다.

## 무엇을 잡고 무엇을 안 잡는가

> **`nginx -t` 가 잡는 것은 여기서 안 잡아도 된다.
> 이 파일은 `nginx -t` 를 통과하면서 틀린 것만 잡는다.**

새 지시어를 추가할 때 이 한 줄로 판단한다. "이것도 테스트해야 하나" 는
**틀린 설정이 nginx 를 기동시키는가**로 갈린다.

    기동한다 -> 조용히 죽는다 -> 여기서 잡는다
    기동 못 한다 -> deploy.sh 의 set -e 아래 nginx -t 가 배포를 세운다 -> 안 잡는다

실제로 안 잡는 것들이 전부 후자다 — 부트스트랩의 `ssl_certificate`,
라이브에서 인증서 지시어 삭제, 부트에 `listen 443 ssl` 추가. 셋 다 nginx 가
emerg 를 내고 배포가 선다.

**가드는 뮤테이션으로 검증한다.** 처음에 타임아웃 하나만 바꿔보고 "잡힌다" 고
넘어갔다가, 안 건드린 쪽에 구멍 둘이 있었다.

    listen 80  이 접두사 비교라 `listen 8080` 이 통과했다  (헛통과)
    server_name 을 아무도 안 봤다

**하나만 넣으면 그 하나가 도는 것만 안다.** 9종을 넣어 6종만 잡히는 것을 확인하고
고쳤고, 다시 4종을 더 넣어 `listen 443` 에서 `ssl` 토큰이 빠지는 경로를 찾았다.
지금은 13종 중 11종이 잡히고 2종은 설계상 안 잡는다.

안 잡는 둘은 이유가 있다.

    client_max_body_size 한쪽만    범위 밖. proxy_* 만 본다고 명시했다
    라이브에서 ssl_certificate 삭제  nginx 가 emerg 를 낸다. deploy.sh 의
                                   nginx -t 가 set -e 아래에서 배포를 세운다

이 파일이 놓쳐도 서버에 못 올라가는 것은 여기서 안 막는다.

**상대 비교만으로는 '양쪽을 똑같이 틀리게' 를 못 잡는다.** drift 검사 위에
절대값 검사(타임아웃 300s · sslip.io 이름)를 겹쳐 그 경로를 막았다.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"
BOOTSTRAP = DEPLOY / "nginx-agent.conf"
LIVE = DEPLOY / "nginx-agent-https.conf"

# 응답 상한이 240초다. nginx 기본 60초로 두면 긴 질의가 504 로 잘린다.
REQUIRED_TIMEOUT = "300s"


def _directives(path: Path) -> list[str]:
    """`location /` 블록 안의 proxy_* 지시어만 뽑는다. 주석·빈 줄·들여쓰기 무시."""
    text = path.read_text(encoding="utf-8")
    m = re.search(r"location\s+/\s*\{(.*?)\n\s*\}", text, re.S)
    assert m, f"{path.name}: location / 블록을 못 찾았다"
    out = []
    for line in m.group(1).splitlines():
        line = line.split("#", 1)[0].strip()
        if line.startswith("proxy_"):
            out.append(re.sub(r"\s+", " ", line))
    return out


@pytest.mark.parametrize("path", [BOOTSTRAP, LIVE])
def test_conf_exists(path):
    assert path.is_file(), f"{path.name} 이 없다"


def test_proxy_blocks_do_not_drift():
    """두 conf 의 proxy 설정이 같아야 한다. 한쪽만 고치는 것을 막는다."""
    a, b = _directives(BOOTSTRAP), _directives(LIVE)
    assert a == b, (
        "두 nginx conf 의 proxy 설정이 어긋났다.\n"
        f"  {BOOTSTRAP.name}: {a}\n"
        f"  {LIVE.name}: {b}\n"
        "한쪽만 고쳤다면 다른 쪽도 맞출 것."
    )


@pytest.mark.parametrize("path", [BOOTSTRAP, LIVE])
def test_read_timeout_is_300s(path):
    """제일 중요한 값. 빠지면 긴 질의가 통째로 실패한다."""
    d = _directives(path)
    assert f"proxy_read_timeout {REQUIRED_TIMEOUT};" in d, f"{path.name}: read 타임아웃"
    assert f"proxy_send_timeout {REQUIRED_TIMEOUT};" in d, f"{path.name}: send 타임아웃"


def test_bootstrap_has_no_certificate():
    """부트스트랩에 ssl_certificate 가 있으면 인증서 없는 서버에서 nginx 가 안 뜬다."""
    text = BOOTSTRAP.read_text(encoding="utf-8")
    live = [ln for ln in text.splitlines() if not ln.strip().startswith("#")]
    assert not any("ssl_certificate" in ln for ln in live), \
        "부트스트랩 conf 에 ssl_certificate 가 들어갔다"


def _listens(path: Path) -> list[str]:
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.strip().startswith("listen ")]


def test_live_serves_both_ports():
    """80 과 443 을 둘 다 살려둔다. 한쪽만 두면 제출한 엔드포인트가 죽는다.

    **`\\b` 가 있어야 한다.** `"listen 8080;".startswith("listen 80")` 은 True 라
    접두사 비교로는 포트를 잘못 써도 초록불이 뜬다. 증상은 평가 서버만 못 붙는
    형태로 나오고, 앱 헬스체크로는 절대 안 보인다.
    """
    ls = _listens(LIVE)
    assert any(re.match(r"listen\s+80\b", l) for l in ls), f"80 이 없다 — HTTP 가 죽는다: {ls}"
    # **`ssl` 토큰까지 본다.** `listen 443;` 은 nginx 문법상 유효하고 `nginx -t` 도
    # 통과하지만, 443 에서 **평문 HTTP 를 서빙**한다. TLS 핸드셰이크만 실패하고
    # 앱 헬스체크와 80 은 멀쩡하다. 포트만 보고 뒤 토큰을 안 보면 놓친다.
    assert any(re.match(r"listen\s+443\s+ssl\b", l) for l in ls), \
        f"443 에 ssl 이 빠졌다 — 평문을 서빙한다: {ls}"


def _server_names(path: Path) -> list[str]:
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.strip().startswith("server_name")]


def test_server_name_matches():
    """`certbot --nginx` 는 `-d` 도메인에 매칭되는 블록을 찾는다. `_` 만 남으면 못 찾는다.

    지금은 인증서가 이미 있어 아무 일도 안 일어난다. **갱신(10월)이나 새 서버를
    세울 때** 터진다 — 그때는 이 판단의 맥락을 아무도 기억하지 못한다.
    """
    a, b = _server_names(BOOTSTRAP), _server_names(LIVE)
    assert a == b, f"두 conf 의 server_name 이 어긋났다\n  부트: {a}\n  라이브: {b}"
    assert a, "server_name 이 없다"
    assert "<SERVER_HOST>" in a[0], f"sslip.io 이름이 빠졌다: {a[0]}"


def test_no_ipv6_listen():
    """이 서버는 IPv6 가 꺼져 있다. listen [::] 가 있으면 nginx 가 아예 안 뜬다."""
    for path in (BOOTSTRAP, LIVE):
        live = [ln for ln in path.read_text(encoding="utf-8").splitlines()
                if not ln.strip().startswith("#")]
        assert not any("[::]" in ln for ln in live), f"{path.name}: IPv6 listen"


def test_no_certbot_redirect_block():
    """certbot 기본 구성은 80 을 떼어 `return 404` 를 넣는다. 그러면 IP 접근이 죽는다."""
    live = [ln.strip() for ln in LIVE.read_text(encoding="utf-8").splitlines()
            if not ln.strip().startswith("#")]
    assert not any(ln.startswith("return 404") for ln in live), \
        "certbot 의 404 블록이 남아 있다 — http://<IP>/answer 가 죽는다"


# ------------------------------------------------- 파이프라인 단계가 빠지지 않는가
# **11 은 05 뒤 · 06 앞이다.** chunks 를 읽어 BM25 인덱스를 만들고, 06 은
# documents 만 건드려 인덱스를 무효화하지 않는다. 06 이 마지막인 계약은 유지된다.
PIPELINE = ["10_build_db", "02_parse_exchange", "03_parse_major",
            "04_parse_holding", "05_parse_periodic", "11_build_index",
            "06_corrections"]


def _pipeline_in_deploy_sh() -> list[str]:
    """`deploy.sh --db` 가 실제로 도는 단계 목록."""
    txt = (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
    m = re.search(r"for s in ([^;]+); do", txt)
    assert m, "deploy.sh 에서 파이프라인 목록을 못 찾았다"
    return m.group(1).split()


def test_deploy_runs_every_pipeline_step():
    """**단계를 빠뜨리면 조용히 망가진다.**

    `05` 가 빠지면 `chunks` 가 빈 채로 DB 가 만들어지는데 `nginx -t` 도
    헬스체크도 `--check` 도 전부 통과한다. 정기공시 툴이 붙은 뒤에야
    "검색이 아무것도 안 나온다" 로 드러난다 — 이 파일의 존재 이유인
    "기동하면서 틀린 것" 이 정확히 이 형태다.

    실제로 `05` 가 빠져 있었다. 목록을 손으로 관리하는데 가드가 없었다.
    """
    got = _pipeline_in_deploy_sh()
    missing = [s for s in PIPELINE if s not in got]
    assert not missing, f"deploy.sh 에 빠진 단계: {missing}"


def test_corrections_runs_last():
    """`06` 이 마지막이 아니면 체인과 `is_latest` 가 옛 값으로 남는다.

    파서가 `documents` 를 다시 쓰므로 정정 반영이 덮인다. 실제로 `corrections`
    REPLACE 가 `chain_root` 를 1,004 -> 373 으로 지운 적이 있다.
    """
    got = _pipeline_in_deploy_sh()
    assert got[-1] == "06_corrections", f"마지막 단계가 {got[-1]} 이다"


def test_docs_agree_with_deploy_script():
    """문서와 스크립트가 갈리면 사람은 문서를 믿고 서버는 스크립트를 돈다.

    **이번 드리프트가 정확히 `deploy.sh` 와 `submission.md` 사이였다.**
    05 가 있던 쪽이 `submission.md` 고 없던 쪽이 `deploy.sh` 다. 처음에는
    `README.md` 만 봐서, 정작 어긋난 짝을 안 보고 있었다.

    `submission.md` 는 **제출물 문서**다. 심사자가 그걸 보고 재현한다. 여기가
    갈리면 심사자가 만드는 DB 와 우리가 배포한 DB 가 달라진다.
    """
    for doc in (DEPLOY / "README.md", DEPLOY.parent / "docs" / "submission.md"):
        text = doc.read_text(encoding="utf-8")
        for step in _pipeline_in_deploy_sh():
            assert step in text, f"{doc.name} 에 {step} 이 없다"


# ------------------------------------------------- 배포 검증 절차가 빠지지 않는가
def test_check_mode_verifies_version_first():
    """**`/health` 는 낡은 코드도 통과한다.**

    서버가 08-11 코드를 돌고 있었는데 헬스체크가 초록불이었고 응답도 정상이라
    겉으로 멀쩡했다. 증상을 보고 역추적해서 알아냈는데, 버전을 찍었으면 한 줄로
    끝났을 일이다. 그래서 `--check` 의 **맨 앞**이 버전이어야 한다.
    """
    sh = (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
    body = sh[sh.index('if [ "$MODE" = "--check" ]'):]
    assert "DEPLOYED" in body, "--check 가 배포 버전 마커를 안 본다"
    assert body.index("배포 버전") < body.index("헬스체크"), \
        "버전 확인이 헬스체크보다 뒤에 있다 — 원인보다 증상을 먼저 보게 된다"


def test_deploy_writes_a_version_marker():
    """서버에 `.git` 이 없다(tar 로 파일만 올린다). 마커가 없으면 서버 버전을
    파일 수정시각으로 추측해야 한다."""
    sh = (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
    sync = sh[sh.index("코드 동기화"):sh.index('say "의존성"')]
    assert "DEPLOYED" in sync, "배포할 때 버전 마커를 안 남긴다"
    assert "rev-parse" in sync, "커밋 SHA 를 안 적는다"


def _embedded_python() -> str:
    """`--check` 안에 힙독으로 박힌 파이썬을 꺼낸다."""
    sh = (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
    start = sh.index("python - <<'PYEOF'")
    body = sh[sh.index("\n", start) + 1:]
    return body[:body.index("\nPYEOF")]


def test_embedded_verifier_actually_compiles():
    """**문자열 grep 만으로는 구문 오류를 못 잡는다.**

    실제로 밟았다. `print(f"\n ...")` 를 힙독으로 쓰다가 `\n` 이 진짜 줄바꿈이
    되어 파이썬이 SyntaxError 로 죽었는데, 아래 `test_check_mode_probes_real_behavior`
    는 그대로 통과했다 — 문구가 다 들어 있었기 때문이다.

    `deploy.sh` 는 그 실패를 `|| echo` 로 삼켜서 **"(python 이 없거나 서버가
    응답하지 않는다)"** 로만 보인다. 검증기가 죽었는데 배포는 초록불이다.
    """
    compile(_embedded_python(), "<deploy.sh --check>", "exec")


def test_check_mode_probes_real_behavior():
    """헬스체크만으로는 회귀를 못 잡는다. 세 질의가 각각 다른 것을 본다."""
    body = _embedded_python()
    for marker, why in [
        ("어느 기업을 말씀하시는지", "역질문이 결정론적인지 안 본다"),
        ("기업 후보", "루프가 걸었는지 think_trace 로 확인하지 않는다"),
        ("(근거: 접수번호", "정형 조회에 근거가 붙는지 안 본다"),
        ('encoding="utf-8"', "한글 질의를 UTF-8 로 안 보낸다 — cp949 로 깨진다"),
        ('d["question"] != q', "질의가 깨져서 도착한 것을 확인하지 않는다"),
    ]:
        assert marker in body, f"--check: {why}"


def test_readme_warns_about_curl_encoding():
    """`curl` 로 한글 질의를 보내면 Git Bash 에서 깨진다. 실제로 서버 버그로
    오해할 뻔했다."""
    readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
    assert "cp949" in readme, "README 가 curl 인코딩 함정을 경고하지 않는다"


def test_db_mode_surfaces_and_gates_on_fail():
    """**`| tail -3` 이 검산을 통째로 버렸다.**

    `05` 의 `report()` 가 20줄 넘게 찍는데 마지막 3줄만 남아, 새로 넣은 크기 상한
    판정 3종이 배포 경로에서는 보이지도 않았다. 그리고 **파이프 끝이 `tail` 이라
    종료 코드가 항상 0** 이라, `report()` 가 `SystemExit(1)` 을 내도 성공으로 읽힌다.

        $ false | tail -3; echo $?
        0

    이 세션에서 세 번째 같은 형태다 — `|| echo` 가 검증기 죽음을 삼킨 것,
    가드가 죽은 검증기를 통과시킨 것, 그리고 이것.
    """
    sh = (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
    db = sh[sh.index('if [ "$MODE" = "--db" ]'):sh.index('say "서비스 설치·재시작"')]
    assert "tee" in db, "파이프라인 출력 전문을 남기지 않는다 — tail 이 검산을 버린다"
    assert "grep -q FAIL" in db, "검산 FAIL 을 건져 올리지 않는다"
    assert "exit 1" in db, "FAIL 이어도 배포가 계속된다 — 게이트가 아니다"


def test_db_mode_initialises_the_fail_accumulator():
    """원격 셸이 `set -u` 면 미초기화 변수에서 죽는다. 그러면 게이트가 아니라
    파이프라인 자체가 안 돈다."""
    sh = (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
    assert "FAILED=" in sh[:sh.index("for s in 10_build_db")], \
        "FAILED 를 초기화하지 않는다"


# ------------------------------------------------- 재현 환경 (제출물 1번)
REPO_ROOT = Path(__file__).resolve().parents[1]


def _pkg_names(path):
    """requirements 계열 파일에서 배포명만 뽑는다."""
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            out.add(line.split("[")[0].split("==")[0].split(">")[0].split("<")[0].lower())
    return out


def test_lockfile_covers_every_declared_package():
    """**설치는 lock 으로 한다.** `requirements.txt` 에만 있고 lock 에 없으면
    그 패키지는 서버에 안 깔린다.

    제출 요건이 "재현 가능한 환경 정보" 이고, 우리가 내는 건 이 두 파일이다.
    누가 `requirements.txt` 에 한 줄 추가하고 lock 을 안 만들면 여기서 걸린다.
    """
    req = REPO_ROOT / "requirements.txt"
    lock = REPO_ROOT / "requirements.lock.txt"
    assert lock.is_file(), "requirements.lock.txt 가 없다 — pip freeze 로 만든다"

    missing = _pkg_names(req) - _pkg_names(lock)
    assert not missing, f"lock 에 빠진 패키지: {sorted(missing)}"


def test_lockfile_is_fully_pinned():
    """lock 인데 안 고정돼 있으면 lock 이 아니다."""
    lines = [l.split("#")[0].strip()
             for l in (REPO_ROOT / "requirements.lock.txt").read_text(encoding="utf-8").splitlines()]
    pkgs = [l for l in lines if l]
    assert pkgs, "lock 이 비었다"
    loose = [l for l in pkgs if "==" not in l]
    assert not loose, f"버전이 안 박힌 줄: {loose}"


def test_lockfile_python_matches_deploy_target():
    """**락은 파이썬 마이너에 묶인다.** 3.12 에서 만든 것을 3.13 서버에 쓰면
    `lxml` 처럼 휠이 갈리는 것에서 깨진다.

    배포 대상은 Ubuntu 24.04 의 3.12 다 (`deploy/README.md`). lock 헤더가
    그걸 적고 있는지 본다 — 다음에 다른 환경에서 만들면 이 줄이 먼저 틀어진다.
    """
    head = (REPO_ROOT / "requirements.lock.txt").read_text(encoding="utf-8")[:800]
    assert "3.12" in head, "lock 헤더에 생성 파이썬 버전이 없다"


def test_agent_runs_a_single_worker():
    """**BM25 인덱스가 프로세스마다 통째로 올라간다.**

    **서버 실측 상주 3,517MB** 다(설계 §8-5 의 1,113MB 는 정정됐다. A 로컬은 3,356MB).
    `--workers N` 이면 N × 3.52GB 라 16GB 서버에서 **2개만 돼도 위험하고
    4개면 14.1GB 로 OOM** 이다.

    그런데 `nginx -t` 도 헬스체크도 `--check` 도 전부 통과한다 — 평가 중
    첫 질의에서 죽는다. `05` 누락과 같은 조용한 형태다.

    **워커를 늘릴 이유도 없다.** 주최 측이 호출은 sequential 이라고 확인했다
    (2026-08-11). 동시 요청이 없으므로 워커 1개로 충분하다.
    """
    unit = (DEPLOY / "agent.service").read_text(encoding="utf-8")
    assert "--workers 1" in unit, (
        "agent.service 가 --workers 1 이 아니다 — BM25 인덱스가 워커마다 "
        "3.36GB 씩 올라가 16GB 서버에서 죽는다")
    assert "--workers 2" not in unit and "--workers 4" not in unit


def test_deploy_never_runs_the_test_suite_on_the_server():
    """**서버에서 전체 스위트를 돌리면 BM25 인덱스가 또 한 벌 올라간다.**

    `tests/test_reranker.py` 의 `con` 픽스처는 `bm25_index.pkl` 이 **있으면**
    skip 하지 않고, 그 아래 테스트들이 `call("search_chunks", ...)` 를 실제로
    돌린다. 로컬에서 안 보이는 이유는 인덱스 파일이 없어서고 — 서버에는 있다.

        pickle 555MB 를 읽어 **상주 3,517MB** (위 `--workers 1` 과 같은 실측)

    `agent.service` 가 이미 3.52GB 를 쓰고 있으므로, 같은 장비에서 스위트를
    돌리면 **7GB 가 동시에 뜬다.** 16GB 라 당장 OOM 은 아니지만 평가 중이면
    질의 하나를 잃을 수 있고, 이유가 로그에 안 남는다.

    **그래서 `deploy.sh` 는 서버에서 테스트를 돌리지 않는다.** 검증은 로컬에서
    끝내고 서버에서는 `--check`(버전·서비스·헬스·질의)만 본다. 이 테스트는 그
    규약이 조용히 뒤집히는 것을 막는다.

    A 가 `#67` 리뷰에서 짚어준 것이고, 지금은 위반이 없다 — **위반이 없을 때
    박아두는 것이 이런 가드의 값이다.**
    """
    sh = (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
    lines = [ln.strip() for ln in sh.splitlines()]
    # 주석은 뺀다. 위 설명을 deploy.sh 에 남겨도 걸리면 안 된다.
    code = [ln for ln in lines if not ln.startswith("#")]
    for token in ("pytest", "python -m pytest", "unittest"):
        assert not any(token in ln for ln in code), (
            f"deploy.sh 가 서버에서 {token} 을 돌린다 — BM25 인덱스가 "
            f"3.52GB 더 올라가 agent.service 와 겹친다")


# ---------------------------------------------------- Dockerfile (제출 요건)
def test_dockerfile_exists_and_pins_the_same_python_as_deploy():
    """**Dockerfile 은 제출 필수가 아니다** (2026-08-11 주최 측 답변,
    `docs/competition-brief.md:69`). `requirements.lock.txt` 가 요건을 이미 채운다.

    한동안 "제출 요건에 명시돼 있다" 로 적었는데 **틀렸다.** 우리 저장소가 세 곳에
    (`competition-brief` · `open-questions` · `submission`) 정확히 기록해두고 있었는데
    보지 않고 옮겨 적었다. **가진 문서를 먼저 볼 것.**

    그래도 파일을 두는 이유는 파이썬 버전까지 고정해 재현이 한 단계 쉬워져서다.
    운영은 systemd + venv 로 하고 이 이미지로는 안 한다 — 마감 직전에 운영 방식을
    바꾸는 게 이 대회에서 제일 비싼 실수다.

    **로컬에 docker 가 없어 빌드로는 검증하지 못했다.** 그래서 빌드가 반드시
    깨지는 조건만 여기서 고정한다 — 참조하는 파일이 실제로 있는지, 파이썬
    마이너가 배포 대상과 같은지.
    """
    df = REPO_ROOT / "Dockerfile"
    assert df.is_file(), "Dockerfile 이 없다 — 제출 요건에 명시돼 있다"
    text = df.read_text(encoding="utf-8")

    assert "python:3.12" in text, (
        "배포 대상이 Ubuntu 24.04 의 3.12 이고 lock 도 3.12 에서 만들었다")
    # lock 을 써야 재현이 된다. requirements.txt 는 사람이 읽는 목록이다.
    assert "requirements.lock.txt" in text, "재현이 목적인데 고정 버전을 안 쓴다"

    for path in ("app/", "preprocessing/", "requirements.lock.txt"):
        assert path in text, f"{path} 를 COPY 하지 않는다"
        assert (REPO_ROOT / path.rstrip("/")).exists(), f"{path} 가 저장소에 없다"


def test_dockerfile_keeps_the_single_worker_rule():
    """**BM25 인덱스가 워커마다 3.52GB 씩 올라간다.** `agent.service` 와 같은 규칙이
    이미지에도 걸려야 한다 — 한쪽만 고치면 심사자가 띄운 컨테이너가 죽는다.
    """
    text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "--workers" in text and '"1"' in text, "워커 수를 안 박았다"
    for bad in ('"2"', '"4"'):
        assert f'"--workers", {bad}' not in text


def test_dockerignore_keeps_secrets_and_corpus_out_of_the_image():
    """**키와 코퍼스를 이미지 레이어에 굽지 않는다.**

    지운 파일도 레이어에 남는다. 이미지를 넘기는 순간 키를 넘기는 것이고,
    코퍼스는 주최 측 자료라 재배포하면 안 된다.
    """
    di = REPO_ROOT / ".dockerignore"
    assert di.is_file(), ".dockerignore 가 없다 — 키가 이미지에 들어간다"
    text = di.read_text(encoding="utf-8")
    for must in (".env", "data/"):
        assert must in text, f"{must} 가 .dockerignore 에 없다"
