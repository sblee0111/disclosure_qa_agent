"""제출 산출물을 NCP Object Storage 에 올리고 공개 링크를 낸다.

`deploy/package_artifacts.py` 가 만든 것을 올린다. **그 스크립트를 먼저 돌린다.**

    python deploy/package_artifacts.py    묶고 sha256 을 낸다
    python deploy/upload_artifacts.py     올리고 링크를 낸다

## 자격증명은 `.env` 에서 읽는다. 인자로 받지 않는다

    NCP_ACCESS_KEY    콘솔 > 마이페이지 > 인증키 관리
    NCP_SECRET_KEY
    NCP_BUCKET        만들어 둔 버킷 이름
    NCP_ENDPOINT      선택. 기본 https://kr.object.ncloudstorage.com
    NCP_REGION        선택. 기본 kr-standard

**인자나 환경변수로 키를 넘기지 않는다.** 셸 히스토리와 프로세스 목록에 남는다.
`.env` 는 `.gitignore` 에 있고 배포에도 안 올라간다(`deploy.sh` 의 `PATHS` 밖).

## 왜 boto3 를 안 쓰나

**의존성을 안 늘린다.** `requirements.txt` 는 서버에 그대로 설치되는데, 마감
직전에 배포 환경에 패키지를 더하는 것이 이 일의 값어치보다 위험하다. NCP Object
Storage 는 S3 호환이고 필요한 것은 `PUT` 하나라, `httpx`(이미 있다) 위에
SigV4 서명을 얹으면 끝난다.

## 큰 파일

`agent.db.gz` 가 219MB 다. **한 번의 `PUT` 으로 올린다** — NCP 는 단일 PUT 이
5GB 까지다. 멀티파트는 필요 없다.

**본문 해시를 미리 계산해 둔다.** SigV4 는 payload 의 sha256 을 서명에 넣는데,
`package_artifacts.py` 가 이미 그 값을 낸다. 스트리밍으로 올리면서 서명을 맞추려면
그 값이 있어야 한다 — 두 번 읽지 않는다.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# **deploy/ 를 패키지로 만들지 않는다.** __init__.py 를 두면 deploy.sh 가 그것까지
# 서버로 올리고, 거기서 이름이 겹칠 수 있다. 이 디렉터리만 경로에 넣는다.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx  # noqa: E402

from app.clova import load_env  # noqa: E402
from package_artifacts import OUT, _mb, sha256  # noqa: E402

DEFAULT_ENDPOINT = "https://kr.object.ncloudstorage.com"
DEFAULT_REGION = "kr-standard"
PREFIX = "submit"          # 버킷 안 경로. 나중에 다른 것을 올려도 안 섞인다


def _sign_key(secret: str, stamp: str, region: str) -> bytes:
    """SigV4 서명 키. 날짜 -> 리전 -> 서비스 -> 종료자 순으로 네 번 HMAC 한다."""
    k = ("AWS4" + secret).encode()
    for part in (stamp, region, "s3", "aws4_request"):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    return k


def _headers(env: dict, key: str, body_sha: str, size: int) -> dict:
    """`PUT` 한 건에 필요한 서명 헤더."""
    endpoint = env.get("NCP_ENDPOINT") or DEFAULT_ENDPOINT
    region = env.get("NCP_REGION") or DEFAULT_REGION
    host = endpoint.split("://", 1)[1].rstrip("/")
    now = dt.datetime.now(dt.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    stamp = now.strftime("%Y%m%d")

    # **path-style 을 쓴다.** 버킷 이름이 호스트에 안 들어가서, 이름에 점이 있어도
    # TLS 인증서와 안 부딪힌다.
    path = "/" + quote(f"{env['NCP_BUCKET']}/{key}", safe="/")
    signed = "host;x-amz-content-sha256;x-amz-date"
    canonical = (f"PUT\n{path}\n\n"
                 f"host:{host}\nx-amz-content-sha256:{body_sha}\n"
                 f"x-amz-date:{amz_date}\n\n{signed}\n{body_sha}")
    scope = f"{stamp}/{region}/s3/aws4_request"
    to_sign = ("AWS4-HMAC-SHA256\n" + amz_date + "\n" + scope + "\n"
               + hashlib.sha256(canonical.encode()).hexdigest())
    sig = hmac.new(_sign_key(env["NCP_SECRET_KEY"], stamp, region),
                   to_sign.encode(), hashlib.sha256).hexdigest()
    return {
        "Host": host,
        "x-amz-date": amz_date,
        "x-amz-content-sha256": body_sha,
        "Content-Length": str(size),
        # **공개 읽기로 올린다.** 심사자가 링크만으로 받아야 한다.
        "x-amz-acl": "public-read",
        "Authorization": (f"AWS4-HMAC-SHA256 Credential={env['NCP_ACCESS_KEY']}/{scope}, "
                          f"SignedHeaders={signed}, Signature={sig}"),
    }


def upload(env: dict, path: Path) -> tuple[str, int, str]:
    """`(공개 URL, 바이트, sha256)`."""
    key = f"{PREFIX}/{path.name}"
    body_sha = sha256(path)
    size = path.stat().st_size
    endpoint = (env.get("NCP_ENDPOINT") or DEFAULT_ENDPOINT).rstrip("/")
    url = f"{endpoint}/{env['NCP_BUCKET']}/{key}"

    print(f"  올리는 중  {path.name}  {_mb(size):,.1f} MB …", flush=True)
    with path.open("rb") as f:
        r = httpx.put(url, content=f, headers=_headers(env, key, body_sha, size),
                      timeout=httpx.Timeout(60.0, read=1800.0, write=1800.0))
    if r.status_code not in (200, 201):
        raise SystemExit(f"  !! {r.status_code}\n{r.text[:600]}")
    return url, size, body_sha


def main() -> None:
    env = load_env()
    missing = [k for k in ("NCP_ACCESS_KEY", "NCP_SECRET_KEY", "NCP_BUCKET")
               if not env.get(k)]
    if missing:
        raise SystemExit(
            ".env 에 " + ", ".join(missing) + " 가 없다.\n"
            "  .env.example 의 NCP 절을 참고해 채운다. **키를 인자로 넘기지 마라.**")

    files = [OUT / "agent.db.gz", OUT / "interim.tar.gz"]
    absent = [f.name for f in files if not f.is_file()]
    if absent:
        raise SystemExit("올릴 것이 없다: " + ", ".join(absent) +
                         "\n  python deploy/package_artifacts.py 를 먼저 돌린다")

    rows = [upload(env, f) for f in files]

    print("\n**docs/submission.md §4 에 그대로 붙인다.**\n")
    print("| 파일 | 크기 | sha256 | 링크 |")
    print("| --- | --- | --- | --- |")
    for url, size, h in rows:
        print(f"| `{url.rsplit('/', 1)[1]}` | {_mb(size):,.1f} MB | `{h}` | {url} |")
    print("\n받는 쪽에서 확인·해제")
    print("  sha256sum agent.db.gz        # 위 값과 같아야 한다")
    print("  gzip -d agent.db.gz && tar xzf interim.tar.gz")
    print("\n**링크가 외부에서 열리는지 지금 확인할 것** — 브라우저 시크릿 창으로 연다.")


if __name__ == "__main__":
    main()
