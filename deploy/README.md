# 배포

NCP 서버에 `GET /answer` 를 올린다. 서버 사양·접속·ACG 는 [../docs/infra.md](../docs/infra.md).

```
평가 서버 ──HTTP:80──▶ nginx ──▶ uvicorn 127.0.0.1:8000 ──▶ app.main:app
                        │
                        └ proxy_read_timeout 300s   ← 없으면 긴 질의가 잘린다
```

**uvicorn 을 80 에 직접 붙이지 않는다.** HTTPS 가 필수로 공지되면 nginx 설정만 바꾸면
되고, 앱과 systemd 유닛은 손대지 않는다. 마감(09-06 23:59 KST) 이후 배포 변경은
실격이라 최종 모양을 일찍 굳히는 편이 안전하다.

## 최초 구축

서버에 한 번만 한다.

```bash
ssh ai-festival
apt update && apt install -y nginx rsync
python3 -m venv /opt/agent/.venv        # Ubuntu 24.04 는 시스템 파이썬이 3.12.3
```

`.env` 를 서버에만 만든다. **저장소에 커밋하지 않는다.**

```bash
cat > /opt/agent/.env <<'EOF'
CLOVA_API_KEY=nv-...
CLOVA_MODEL=HCX-005
EOF
chmod 600 /opt/agent/.env
```

> **서비스 앱 키를 넣는다.** 2026-08-12에 테스트 앱에서 서비스 앱으로 바꿨다.
> 서비스 키는 앱마다가 아니라 **계정 단위**로 발급되고 등록된 서비스 앱 전체에
> 쓰이므로, 코드는 그대로고 이 값만 바꾸면 된다.
>
> ~~**이 서버의 `.env` 는 아직 테스트 키다.** 서버가 꺼져 있어 미뤘다 —
> **09-06 이전에 반드시 교체할 것.**~~
>
> **★교체가 필요 없었다 — 처음부터 서비스앱이다★** (2026-09-02 실측 · 09-04 재확인).
>
> **★교체를 한 적이 없다★** — 위 문면이 ★그때부터 틀렸다.★ "끝났다" 로 적으면
> 우리가 무언가 했다는 뜻이 되는데 **아무것도 안 했고, 할 필요도 없었다.**
>
> ```
> x-ratelimit-limit-requests   ★300★      (테스트앱이면 60)
> x-ratelimit-limit-tokens     ★180000★   (테스트앱이면 60000)
> ```
>
> **★`.env` 의 `CLOVA_APP_TYPE=test` 는 죽은 설정이다★** — 코드 어디에도
> 안 쓰이고(`grep` `0`건) **로컬도 `test` 인데 서비스앱이다.** 그 값으로
> 키 종류를 판단하지 마라. **한도 헤더가 유일한 근거다**(`budget.md:487`).
>
> 서비스 키는 최초 발급 시에만 확인 가능하다. 잃으면 재발급이고 그러면 로컬과
> 서버 두 곳을 다시 바꿔야 한다. 테스트 키는 폴백으로 지우지 않는다.

코퍼스는 이미 서버에 있다(`/root/corpus.zip` → `/opt/agent/data/corpus`).
없으면 [../docs/infra.md](../docs/infra.md) 의 재추출 절차를 따른다.

## 배포

```bash
bash deploy/deploy.sh          # 코드 동기화 + 서비스 재시작
bash deploy/deploy.sh --db     # 파이프라인까지 서버에서 다시 실행
bash deploy/deploy.sh --check  # 상태·로그만 확인 (앱·80·443 3층)
```

### nginx conf 는 두 벌이다

| 파일 | 언제 |
| --- | --- |
| `deploy/nginx-agent.conf` | **인증서가 없는 서버** 부트스트랩. `ssl_certificate` 가 있으면 nginx 가 안 뜬다 |
| `deploy/nginx-agent-https.conf` | **인증서를 받은 뒤.** 지금 서비스 중인 것과 같다. 80·443 한 블록 |

`deploy.sh` 가 `/etc/letsencrypt/live` 유무로 고른다. 주석 마커에 기대지 않는다.

> **서버에서 conf 를 손으로 고쳤다면 저장소로 먼저 가져온다.** 안 그러면 다음 배포가
> 라이브를 옛 내용으로 덮는다.
>
> ```bash
> ssh ai-festival 'cat /etc/nginx/sites-available/agent' > deploy/nginx-agent-https.conf
> ```

`--db` 는 서버에서 파이프라인을 직접 돌려 `agent.db` 를 만든다. **로컬 DB 를 scp 하지
않는다** — 제출한 코드로 재현된다는 것을 보이는 게 요건이다.

```
10_build_db → 02_parse_exchange → 03_parse_major → 04_parse_holding
            → 05_parse_periodic → 11_build_index → 06_corrections
```

**`11` 은 `05` 뒤 · `06` 앞이다.** `chunks` 를 읽어 BM25 인덱스를 만든다.
`06` 은 `documents` 만 건드려서 인덱스를 무효화하지 않으므로 마지막 자리는 그대로다.
**빠지면 인덱스 없이 배포되고 `search_chunks` 가 전부 빈손이 된다** — `05` 가
빠졌을 때와 같은 조용한 누락이라 없으면 경고를 찍는다.

**`06` 이 반드시 마지막이다.** 파서만 다시 돌리면 체인과 `is_latest` 가 옛 값으로 남는다.
파서들이 끝에 그 경고를 찍는다. **`10` 만 다시 돌린 뒤에도 `06` 을 돌려야 한다** —
`10` 은 `documents.is_latest` 를 기본값 1 로 되돌리고 그걸 확정하는 게 `06` 이다.

`10` 은 별칭을 모으려고 major 598건 · holding 1,083건의 표지를 읽는다(로컬 실측 약 30초).
manifest 만 읽던 때보다 느려진 것이 정상이다.

**`05` 를 빠뜨리면 조용히 망가진다.** `chunks` 가 빈 채로 DB 가 만들어지는데
`nginx -t` 도 헬스체크도 `--check` 도 전부 통과한다. 정기공시 툴이 붙은 뒤에야
"검색이 아무것도 안 나온다" 로 드러난다. 그래서 `--db` 끝에 **테이블별 행 수를
찍는다** — 0 이면 `<- 비어 있다` 가 붙는다. 05 파일이 없으면 경고를 찍고 넘어간다.

`05` 는 정기공시 1,051건 본문을 청킹한다. 앞 네 단계보다 훨씬 무겁고
`agent.db` 도 60MB 에서 **수백 MB** 로 커진다. 시간을 넉넉히 잡을 것.

## 배포 전 체크리스트

```bash
python -m pytest tests/ -q -rs 2>&1 | tee /tmp/last.log
```

**실패하면 재실행하기 전에 기록부터 본다.**

```bash
cat .pytest_cache/v/cache/lastfailed    # 어느 테스트였나
python -m pytest --lf -q                # 그것만 다시
```

통과하는 재실행이 **증거를 지운다.** pytest 가 `lastfailed` 를 비우기 때문에
`--lf` 로도 못 찾는다. 실제로 한 번 놓쳤다 — `1 failed` 를 보고 바로 다시
돌렸더니 통과했고, 어느 테스트였는지 영영 모르게 됐다.

골드셋 8건은 모델 출력에 걸려 있어 드물게 흔들린다. 그때는 **문구를 직접 보고
코드 문제인지 매처 문제인지 가른다** — 매처를 좁히다 오탐을 낸 적이 있다.

**개수를 외우지 마라.** 테스트는 계속 늘어서 숫자를 적어두면 곧 낡는다
(실제로 `91 = 83 + 8` 이 한동안 남아 있었다). 볼 것은 개수가 아니라 **무엇이
왜 skip 됐는가**다. `-rs` 가 그걸 한 줄씩 찍는다.

배포 서버에서 정상이면 skip 이 **0건**이어야 한다. 뜨는 경우는 셋뿐이다.

| skip 사유 | 뜻 |
| --- | --- |
| `.env 의 CLOVA_API_KEY 가 없습니다` | 키 미설정. **이러면 한계 고지 회귀를 하나도 안 본 것이다** |
| `data/agent.db 가 없습니다` | 파이프라인 미실행 |
| `events 가 비어 있습니다` | 02~04 파서 미실행 |

> **배포 전에는 키가 있는 환경에서 한 번 돌린다.** CLOVA 의존 테스트가
> "없는 걸 없다고 단정" 하는 회귀를 잡는데, 그건 평가지표 ④·⑦ 을 동시에 깎는다.
> 그 테스트들은 **키가 없으면 skip 되고, API 가 죽어 있으면 실패한다** —
> `answer()` 가 예외를 삼켜 "확인할 수 없습니다" 를 돌려주므로 한때는 조용히
> 통과했는데, 토큰 소비를 확인하는 가드를 넣어 막았다.

## 확인

```bash
bash deploy/deploy.sh --check
```

**버전 → 서비스 → 헬스체크 → 동작 검증 → 로그** 순으로 찍는다.

### ① 버전을 가장 먼저 본다

```
  서버 배포본: a3d4ff6  (2026-08-12T12:57Z)
  로컬 HEAD: a3d4ff6
```

**이번에 서버가 08-11 코드를 돌고 있었다.** `/health` 는 초록불이었고 응답도
정상이라 겉으로 멀쩡했다. 증상(역질문이 모델 재량, 한계 고지에 다른 곳 안내)을
보고 역추적해서 알아냈는데, **버전을 찍었으면 한 줄로 끝났을 일**이다.

서버에 `.git` 이 없다(tar 로 파일만 올린다). 그래서 배포할 때마다 `DEPLOYED`
마커를 남긴다. 마커가 없으면 `app/agent.py` 수정시각이라도 찍는다 — 이번에
실제로 그 방법으로 잡았다.

### ② `/health` 로는 부족하다

헬스체크는 **프로세스가 떠 있다**는 것만 말한다. 낡은 코드도 통과한다.
`--check` 가 세 질의를 실제로 던져 각각 다른 회귀를 본다.

| 질의 | 보는 것 | 깨지면 |
| --- | --- | --- |
| `삼성의 2025년 계약 현황은?` | 역질문이 **코드가 만든 문장**인가 | `ambiguous_candidates` 가 없다 |
| `LG에너지솔루션의 2025년 배터리 설비투자 규모는?` | 다른 곳에 문의하라고 권하지 않는가 | §6 위반 |
| `LG에너지솔루션이 체결한 계약 중 해지된 것이 있는가?` | 근거 접수번호가 붙는가 | `attach_citations` 가 없다 |

`think_trace` 까지 본다 — 답변만 보면 **루프가 역질문을 건 것인지 모델이 자기
말로 되물은 것인지 구분되지 않는다.**

### ③ `curl` 로 한글 질의를 보내지 마라

**Git Bash 터미널이 cp949 라 질의가 깨져서 도착한다.**

```
보낸 것    LG에너지솔루션이 체결한 계약 중 해지된 것이 있는가?
도착한 것  LG���������ַ�����...
답변       "해당 기업명을 찾을 수 없습니다"      <- 서버 버그로 오해할 뻔했다
```

평가 서버는 `requests` 로 호출하므로, 검증도 **UTF-8 을 명시하는 경로**로 해야
실제와 같다. `--check` 가 그렇게 한다. 손으로 확인할 때는:

```bash
python -c "
import json, urllib.parse, urllib.request
q = '삼성전자가 체결한 계약 중 금액이 가장 큰 것은?'
u = 'http://<SERVER_IP>/answer?' + urllib.parse.urlencode(
    {'question_id': 'T1', 'question': q}, encoding='utf-8')
d = json.loads(urllib.request.urlopen(u, timeout=280).read().decode('utf-8'))
assert d['question'] == q, '질의가 깨져서 도착했다'
print(d['answer'])"
```

`curl` 은 한글이 없는 `/health` 에만 쓴다.

```bash
curl -s http://<SERVER_IP>/health
# {"ok":true,"db":true}
```

**합격 기준은 재부팅 후 자동 기동이다.**

```bash
ssh ai-festival 'sudo reboot'
sleep 60 && curl -s http://<SERVER_IP>/health
```

그 전에는 `nohup` 이라 서버가 한 번 재시작되면 평가 중에 응답이 끊겼다. 주최 측이
"장애로 인한 재기동은 실격이 아니다"라고 확인했지만, 사람이 알아채고 손으로 띄우는
것과 자동으로 살아나는 것은 다르다.

## HTTPS 가 필요해지면

주최 측 공지 대기 중이다(2026-08-11 기준 "금주 중 공지 예정"). 필요해지면:

> **2026-08-11 발급 완료.** 아래는 재현·재발급용 기록이다.

```bash
apt install -y certbot python3-certbot-nginx

# 1) 스테이징으로 먼저 — 프로덕션 쿼터를 쓰지 않는다
#    certbot 2.9 는 --dry-run 을 설치 모드에서 못 쓴다. certonly 로 돌린다.
certbot certonly --nginx -d <SERVER_HOST> --agree-tos     --register-unsafely-without-email --dry-run

# 2) 통과하면 실제 발급
certbot --nginx -d <SERVER_HOST> --agree-tos     --register-unsafely-without-email --no-redirect
```

**`--no-redirect` 가 필수다.** `--redirect` 를 안 준다고 되는 게 아니다 — 실제로
그렇게 돌렸더니 certbot 이 80 을 별도 블록으로 떼어 `return 404` 를 넣었고,
**`http://<SERVER_IP>/health` 가 404 로 죽었다.** 제출 예정 엔드포인트가 그것이다.

최종 형태는 **한 블록에서 80 과 443 을 함께 듣는 것**이다. 그래야 공지가 어느 쪽으로
나오든 대응된다.

이메일은 넣지 않았다. Let's Encrypt 가 **2025-06-04 로 만료 알림 메일 서비스를
종료**해 실효가 없다. 필요하면 `certbot update_account -m <메일>`.

**도메인을 사지 않아도 된다.** `sslip.io` 가 IP 를 호스트명으로 풀어준다
(`<SERVER_HOST>` → `<SERVER_IP>`). 자체서명은 평가 서버가 거부할 수 있으므로
Let's Encrypt 정식 인증서를 받는다.

> ### ⚠ 공지가 나오면 **그날 바로** 발급을 시도한다
>
> Let's Encrypt 는 **PSL 기준 등록 도메인 단위**로 발급 한도를 건다. `sslip.io` 는
> 전체가 하나로 묶여 **주당 5만 장 쿼터를 전 세계 사용자와 공유**하고, 실제로
> 소진된 이력이 있다. 마감 직전에 처음 시도하면 그때 막혀도 손쓸 방법이 없다.
>
> 미루면 안 되는 이유가 이것이다. 실패하면 대안(도메인 구매·NCP 인증서)을 찾을
> 시간이 필요하고, **ACG·엔드포인트 변경은 08-30 이전에 끝나야 한다.**
>
> **발급 전제는 이미 확인했다 (2026-08-11).**
>
> ```
> getent hosts <SERVER_HOST>   ->  <SERVER_IP>
> http://<SERVER_HOST>/health  ->  200   (ACME HTTP-01 이 이 경로를 쓴다)
> ```
>
> DNS 와 검증 경로는 문제없다. 남은 변수는 쿼터뿐이다.

발급 뒤 확인할 것 둘.

1. **443 블록에도 `proxy_read_timeout 300s` 가 들어갔는지.** certbot 이 자동 생성하는
   블록에는 우리 타임아웃이 빠질 수 있다. 빠지면 60초에서 잘린다
2. **`docs/submission.md` 의 엔드포인트를 고쳤는지.** 호스트명이 IP → sslip.io 로
   바뀐다. 앱·systemd 는 안 바뀌지만 **제출물은 바뀐다**

그리고 `deploy.sh` 는 certbot 흔적을 보면 nginx conf 를 덮지 않는다. 저장소 쪽 conf 를
반영해야 하면 서버 파일을 손으로 병합하거나 `--nginx` 로 덮고 certbot 을 다시 돌린다.

## 밟은 것 (2026-08-11 최초 배포)

**IPv6 가 꺼져 있다.** `listen [::]:80` 이 있으면 nginx 가 아예 안 뜬다.

```
nginx: [emerg] socket() [::]:80 failed (97: Address family not supported by protocol)
```

기본 사이트가 그 줄을 갖고 있어 `apt install nginx` 단계에서 dpkg 가 실패했다.
`sites-enabled/default` 를 지우고 우리 conf 에서도 IPv6 줄을 뺐다. 평가 서버는
공인 IPv4 로 들어오므로 필요 없다.

**Git Bash 에 rsync 가 없다.** Windows 에서 배포하므로 `deploy.sh` 가 tar-over-ssh 로
폴백한다. 결과는 같다.

## 운영

- 안 쓸 때는 서버를 정지한다. 시간 요금제라 켜둔 만큼 나간다 → [../docs/budget.md](../docs/budget.md)
- 평가 기간에는 켜둔다. **가동 시간대가 별도 공지될 예정**이다
- 로그: `journalctl -u agent -f`, `/var/log/nginx/agent.*.log`
- **요금 알림 설정 완료** (2026-08-26) — `Cost Explorer > Budgets`, 분기별 20만원 ·
  임계치 50·80·100%. **익일 발송이라 조기 경보지 방어선이 아니다** → [budget.md](../docs/budget.md)

## 제출 요건과의 관계

Dockerfile 은 **필수가 아니다**(2026-08-11 주최 측 확인). 재현 가능한 환경 정보면 되고,
`requirements.txt` + 이 문서가 그 역할을 한다. 제출물 전체 목록은
[../docs/submission.md](../docs/submission.md).
