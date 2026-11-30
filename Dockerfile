# **Dockerfile 은 제출 필수가 아니다.** 주최 측이 2026-08-11 에 그렇게 답했고
# `docs/competition-brief.md:69` 에 기록돼 있다 — "재현 가능한 환경 구성 정보
# (requirements.txt 등)" 면 되고 우리는 `requirements.lock.txt` 로 그걸 이미 낸다.
#
# **그래도 두는 이유는 재현을 한 단계 더 쉽게 하기 때문이다.** lock 파일은
# 파이썬이 이미 깔린 환경을 전제하는데, 이 파일은 파이썬 버전까지 고정한다.
# 없어도 요건은 충족되므로 **이것 때문에 일정을 쓰지는 않는다.**
#
# **운영은 이 이미지로 하지 않는다.** 서버는 systemd + venv 로 돌고
# (`deploy/agent.service`), 그게 08-18부터 떠 있는 구성이다. 마감 직전에 운영
# 방식을 바꾸는 것이 이 대회에서 가장 비싼 실수라 손대지 않는다. 이 파일은
# **심사자가 우리 환경을 그대로 세울 수 있게** 하는 용도다.
#
#   docker build -t dis-130 .
#   docker run --rm -p 8000:8000 --env-file .env -v "$PWD/data:/app/data" dis-130
#
# `.env` 와 `data/` 를 **이미지에 굽지 않는다.** 키가 이미지 레이어에 남으면
# 이미지를 넘기는 순간 키를 넘기는 것이고, 코퍼스는 주최 측 자료라 재배포하면 안 된다.

# 서버와 같은 마이너에 맞춘다. `requirements.lock.txt` 가 3.12 에서 만들어졌고
# (`tests/test_deploy_config.py` 가 그 일치를 고정한다) 배포 대상이 Ubuntu 24.04
# 의 3.12.3 이다. slim 이 아니라 full 을 쓰는 이유는 lxml 이 C 확장이라
# 빌드 도구가 필요해서다 — slim + build-essential 보다 이쪽이 작고 빠르다.
FROM python:3.12-bookworm

# 파이썬이 .pyc 를 안 남기고 로그를 버퍼링하지 않게 한다. 두 번째가 중요하다 —
# 버퍼링되면 컨테이너 로그에서 기동 실패 원인이 안 보인다.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# **의존성을 소스보다 먼저 넣는다.** 코드만 고쳤을 때 pip 레이어를 다시 받지 않는다.
# `requirements.txt` 가 아니라 lock 을 쓴다 — 재현이 목적이므로 버전이 흔들리면 안 된다.
COPY requirements.lock.txt ./
RUN pip install --no-cache-dir -r requirements.lock.txt

# 실행에 필요한 것만 넣는다. `tests/`·`analysis/`·`docs/` 는 이미지에 안 넣는다 —
# 심사자가 저장소를 그대로 받으므로 이미지에까지 둘 이유가 없다.
COPY app/ ./app/
COPY preprocessing/ ./preprocessing/
COPY README.md ./

# `data/` 는 볼륨으로 받는다. 코퍼스와 `agent.db` 는 이미지에 안 굽는다.
VOLUME ["/app/data"]

EXPOSE 8000

# **`/health` 로 확인한다.** 이 엔드포인트는 DB 연결까지 본다(`{"ok":true,"db":true}`)
# 라 프로세스만 살아 있는 상태와 실제로 답할 수 있는 상태를 가른다.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import httpx,sys; sys.exit(0 if httpx.get('http://127.0.0.1:8000/health', timeout=4).json().get('db') else 1)"

# **워커는 1개다.** BM25 인덱스가 프로세스마다 통째로 올라가 서버 실측 상주가
# 3,517MB 다 — 2개만 돼도 16GB 서버에서 위험하다. 그리고 주최 측이 호출은
# sequential 이라고 확인했으므로(2026-08-11) 늘릴 이유가 없다.
# `tests/test_deploy_config.py` 가 `agent.service` 에 같은 규칙을 고정한다.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
