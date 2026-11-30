#!/usr/bin/env bash
# 로컬 -> NCP 서버 배포.
#
#   bash deploy/deploy.sh              코드만 동기화하고 재시작
#   bash deploy/deploy.sh --db         파이프라인까지 서버에서 다시 돌린다
#   bash deploy/deploy.sh --check      배포 안 하고 상태만 본다
#
# nginx 설정은 매번 덮어쓴다. 다만 **인증서 유무로 소스를 고른다** —
# 있으면 nginx-agent-https.conf, 없으면 nginx-agent.conf(부트스트랩).
# 서버에서 conf 를 손으로 고쳤다면 저장소로 먼저 가져올 것:
#   ssh ai-festival 'cat /etc/nginx/sites-available/agent' > deploy/nginx-agent-https.conf
#
# **.env 는 올리지 않는다.** 키는 서버에만 둔다 (deploy/README.md 참고).
# **data/ 도 올리지 않는다.** agent.db 는 서버에서 파이프라인으로 만든다 —
# 제출한 코드로 재현된다는 것을 증명하는 게 요건이다.
set -euo pipefail

HOST="${AGENT_HOST:-ai-festival}"
REMOTE=/opt/agent
MODE="${1:-}"

say() { printf '\n\033[1m== %s\033[0m\n' "$1"; }

if [ "$MODE" = "--check" ]; then
  # **버전부터 본다.** 이번에 서버가 08-11 코드를 돌고 있었는데 /health 는
  # 초록불이었고 응답도 정상이었다. 겉으로 멀쩡해서 키만 바꾸고 넘어갈 뻔했다.
  #
  # 증상(역질문이 모델 재량, 한계 고지에 다른 곳 안내)을 보고 역추적했는데,
  # **버전을 찍었으면 한 줄로 끝났을 일**이다. 그래서 맨 앞에 둔다.
  say "배포 버전"
  LOCAL_REV=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)
  ssh "$HOST" "cat $REMOTE/DEPLOYED 2>/dev/null || stat -c '  (마커 없음) app/agent.py %y' $REMOTE/app/agent.py"
  echo "  로컬 HEAD: $LOCAL_REV"
  echo "  **두 값이 다르면 재배포한다.** 코드가 낡아도 /health 는 통과한다."

  say "서비스 상태"
  # **★`is-enabled` 를 종료 코드에 물린다★** (2026-09-04). 전에는 `|| true` 라
  # 결과가 **화면에만** 나오고 `--check EXIT=0` 은 그대로였다 — `disabled` 여도
  # 초록불이 나간다. 위 `CHECK_FAIL` 주석과 같은 함정인데 이 줄만 안 물려 있었다.
  #
  # **★`09-07 10:00 ~ 09-11 15:00` 은 5일 무인 구간이다★** (2026-09-04 공지).
  # 그 사이 재부팅이 나면 `enabled` 가 아닌 서비스는 **안 뜨고, 그때부터 답변이
  # 하나도 안 걷힌다.** `09-06 23:59` 이후라 손도 못 댄다.
  # **이 한 줄이 그 구간의 유일한 방어선이다.**
  CHECK_FAIL=0
  ssh "$HOST" '
    for u in agent nginx; do
      printf "  %-6s is-active %-10s is-enabled %s\n" \
        "$u" "$(systemctl is-active "$u" 2>&1)" "$(systemctl is-enabled "$u" 2>&1)"
    done
    rc=0
    for u in agent nginx; do
      systemctl is-active --quiet "$u" || { echo "  *** $u 가 안 돌고 있다"; rc=1; }
      systemctl is-enabled --quiet "$u" || {
        echo "  *** $u 가 enabled 가 아니다 — ★재부팅하면 안 뜬다★"; rc=1; }
    done
    exit $rc' || CHECK_FAIL=1
  say "헬스체크"
  # **내부만 보면 안 된다.** 앱은 멀쩡한데 nginx 쪽이 죽어 평가 서버만
  # connection refused 를 보는 경우가 실제 실패 모드다 (certbot 덮어쓰기 건).
  ssh "$HOST" '
    curl -s -m 10 -o /dev/null -w "  앱   127.0.0.1:8000  %{http_code}\n" http://127.0.0.1:8000/health || echo "  앱 응답 없음"
    curl -s -m 10 -o /dev/null -w "  80   외부경로        %{http_code}\n" http://127.0.0.1/health || echo "  80 응답 없음"
    if [ -d /etc/letsencrypt/live ]; then
      curl -s -m 10 -o /dev/null -w "  443  TLS             %{http_code}\n" https://<SERVER_HOST>/health || echo "  *** 443 응답 없음 (인증서는 있는데 안 뜬다)"
    else
      echo "  443  아직 인증서 없음 (HTTPS 미구성)"
    fi'
  say "동작 검증 — /health 로는 부족하다"
  # 헬스체크는 프로세스가 떠 있다는 것만 말한다. **낡은 코드도 통과한다.**
  # 아래 셋은 각각 다른 회귀를 잡는다.
  #
  #   역질문     루프가 거는가, 모델이 자기 말로 하는가 (ambiguous_candidates)
  #   한계 고지  다른 곳에 문의하라고 권하지 않는가 (§6)
  #   정형 조회  근거 접수번호가 붙는가 (attach_citations)
  #
  # **인덱스는 아래 별도 절에서 본다.** 에이전트 경로로는 결정적이지 않다 —
  # 실측(2026-08-25)에서 "탄소중립 관련 내용을 찾아줘" 에 모델이 목차 경로
  # (list_sections -> read_section)를 골라 `search_chunks` 를 안 불렀다. 답은
  # 제대로 나왔다. **모델이 안 부른 것과 인덱스가 죽은 것을 못 가르므로**
  # 그 검사는 오탐이 난다.
  #
  # **셋만 있을 때 인덱스 사고가 이 게이트를 그냥 지나간다.** 위 셋이 전부
  # query_events 계열이라 search_chunks 를 한 번도 안 탄다. 그런데 인덱스는
  # 형식 버전이 있고(`INDEX_VERSION`), 안 맞으면 로드가 거부돼 **검색만 죽는다.**
  #
  #   11_build_index.py 가 v2 를 쓰는데 search_chunks 가 v1 을 기대한다
  #   -> 파이프라인이 v2 pickle 을 만든다 -> 검색 전면 실패
  #   -> **/health 200 · 위 셋 전부 OK · nginx -t 통과**
  #
  # 프로세스도 멀쩡하고 정형 조회도 멀쩡하니 배포는 성공으로 보인다. 평가에서
  # 정기공시 본문 질의가 통째로 죽고 나서야 안다.
  #
  # **curl 로 한글 질의를 보내지 마라.** Git Bash 터미널이 cp949 라 질의가
  # 깨져서 도착한다. 실제로 'LG에너지솔루션' 이 깨져 "그런 기업 없다" 는 답이
  # 나왔고 서버 버그로 오해할 뻔했다. 평가 서버는 requests 를 쓰므로
  # 아래처럼 UTF-8 을 명시하는 경로가 실제와 같다.
  # **검사가 실패하면 종료 코드로 낸다.** `|| echo` 만 붙여 두면 실패 문구는
  # 찍히는데 마지막 `exit 0` 이 돌아 **초록불이 나간다** — 배포 게이트가 실패를
  # 삼키면 게이트가 아니다. 아래 두 검사(질의·인덱스)가 `CHECK_FAIL` 을 올리고
  # 블록 끝에서 그 값으로 끝낸다. 08-11 사고와 같은 모양이라 A 가 잡아줬다.
  #
  # **★`CHECK_FAIL=0` 은 위 「서비스 상태」 앞에 있다★** — 여기서 다시 `0` 으로
  # 두면 **그 검사 결과를 덮는다.** 초기화는 첫 검사보다 앞에 한 번만 한다.

  # **실패 사유를 뭉개지 않는다.** `|| echo` 로 한 문장을 붙이면 검사가 실제로
  # 실패한 것과 python 이 없는 것이 같은 말로 보인다. 실제로 그 상태로 한 번
  # 속았다 — 검증기가 SyntaxError 로 죽었는데 "python 이 없거나" 로만 보였다.
  if ! command -v python >/dev/null 2>&1; then
    echo "  python 이 없어 동작 검증을 건너뛴다 — **검증한 것이 아니다**"
  else
  python - <<'PYEOF' || { echo "  ^ 위 실패는 검사 결과다. 배포 버전부터 확인할 것"; CHECK_FAIL=1; }
import json, sys, urllib.parse, urllib.request

# **stdout 을 UTF-8 로 못박는다.** 빨간불일 때 답변 본문을 같이 찍는데, Windows
# 콘솔 기본이 cp949 라 거기서 UnicodeEncodeError 로 **검사가 죽는다.**
# 실제로 그랬다 — '—' 하나 때문에 실패를 보고하다 스택트레이스가 났다.
# **실패를 보고하다 죽으면 실패 사유가 사라진다.** errors="replace" 까지 걸어
# 어떤 글자가 와도 검사가 끝까지 간다.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

BASE = "http://<SERVER_IP>/answer"
CASES = [
    ("V1", "삼성의 2025년 계약 현황은?", "역질문"),
    ("V2", "LG에너지솔루션의 2025년 배터리 설비투자 규모는?", "한계 고지"),
    ("V3", "LG에너지솔루션이 체결한 계약 중 해지된 것이 있는가?", "정형 조회"),
]
bad = 0            # 게이트. 계약 위반만 센다
soft: list = []    # 참고 표시. 배포를 막지 않는다
for qid, q, label in CASES:
    url = BASE + "?" + urllib.parse.urlencode({"question_id": qid, "question": q},
                                              encoding="utf-8")
    try:
        with urllib.request.urlopen(url, timeout=280) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print(f"  {label:8} !! {type(e).__name__}: {e}"); bad += 1; continue

    if not all(isinstance(d.get(k), str) for k in
               ("question_id", "question", "retrieved_context", "think_trace", "answer")):
        print(f"  {label:8} !! 5필드가 전부 문자열이 아니다"); bad += 1; continue
    if d["question"] != q:
        print(f"  {label:8} !! 질의가 깨져서 도착했다 — 인코딩 문제"); bad += 1; continue

    a = d["answer"]
    if not a.strip():
        print(f"  {label:8} !! 답변이 비어 있다"); bad += 1; continue

    # ===== 여기까지가 게이트다. 아래는 참고 표시이고 배포를 막지 않는다 =====
    #
    # **비결정 대상을 n=1 로 판정하지 않는다.** 아래 셋은 전부 모델 출력이라
    # 같은 배포에서 답이 갈린다 — V2 가 실제로 그랬다(1회 빨간불, 2회 초록불,
    # 2026-08-26). 그걸 게이트에 두면 **무작위로 배포가 막히거나 무작위로
    # 안심한다.** 한 번의 초록불은 상태가 아니다.
    #
    # 게이트가 지켜야 하는 것은 "배포된 코드가 옛 코드가 아니다" 이고 그건 위의
    # 버전·HTTP·5필드·인덱스로 잰다. **답변이 정책을 지키는 비율은 배포 검증이
    # 아니라 측정 대상**이라 analysis/v01_answer_policy.py 로 옮겼다.
    #
    #     python analysis/v01_answer_policy.py --runs 20
    if qid == "V1":
        ok = a.startswith("어느 기업을 말씀하시는지") and "기업 후보" in d["think_trace"]
        why = "루프가 아니라 모델이 되물었다 (ambiguous_candidates 없음?)"
    elif qid == "V2":
        # **"다른 곳" 이 무엇인지 좁게 잡는다.** §6 이 금지하는 것은 증권사·뉴스·
        # 기업 홈페이지·담당 부서처럼 **우리 자료 밖**으로 보내는 것이다.
        #
        # 처음엔 "권장"·"참고하시" 까지 넣었다가 오탐이 났다 —
        # "추후 관련 공시의 발표를 참고하시는 것이 필요합니다" 는 **같은 코퍼스의
        # 미래 공시**를 가리키는 말이라 §6 위반이 아니다. 실제로 배포된 코드가
        # 정상인데 검사만 빨개졌다.
        ok = not any(w in a for w in (
            "뉴스", "홈페이지", "증권사", "금융기관", "공식 발표",
            "담당 부서", "문의해", "문의하시", "IR"))
        why = "다른 곳에 문의하라고 권했다 (§6 위반)"
    else:
        ok = "(근거: 접수번호" in a
        why = "근거 접수번호가 안 붙었다 (attach_citations 없음?)"
    soft.append((label, ok, why))
    print(f"  {label:8} {'계약 OK · 정책 OK' if ok else '계약 OK · 정책 ?? ' + why}")
    # **빨간불에는 답변을 같이 찍는다.** 안 찍으면 그 실행의 답변이 사라지고,
    # 나중에 손으로 같은 질의를 다시 던져도 **다른 답변**이 온다(모델이 비결정적이다).
    # 실제로 그 상태로 "단어 목록에 안 걸리니 오탐" 이라고 판단할 뻔했는데,
    # 대조한 텍스트가 검사가 본 그 텍스트가 아니었다.
    # pytest 의 lastfailed 를 통과하는 재실행이 지우던 것과 같은 문제다.
    if not ok:
        print(f"    답변: {a[:300]}")

print()
if bad:
    print(f"  {bad}건 계약 위반 — 코드 버전을 먼저 확인할 것")
else:
    print("  계약 검사 통과 (HTTP 200 · 5필드 · 질의 왕복 · 답변 비어있지 않음)")

# **참고 표시를 따로 요약한다.** 게이트가 아니라는 것을 문면으로 못 박는다 —
# 안 그러면 "전부 통과" 로 읽히고, 그게 방금 이 팀이 한 실수다.
off = [f"{lbl}({why})" for lbl, ok, why in soft if not ok]
if off:
    print(f"  ★정책 표시 {len(off)}/{len(soft)} 어긋남 — 배포는 안 막는다★")
    for line in off:
        print(f"    {line}")
    print("  비결정이라 1회로는 판정이 안 선다. 비율은 아래로 잰다.")
    print("    python analysis/v01_answer_policy.py --runs 20")
elif soft:
    print(f"  정책 표시 {len(soft)}/{len(soft)} — 다만 ★이번 실행에서만★ 그렇다")
else:
    print("  정책 표시는 못 봤다 — 계약 검사에서 걸려 답변까지 못 갔다")
sys.exit(1 if bad else 0)
PYEOF
  fi

  say "BM25 인덱스 — /health 도 질의 검사도 못 보는 자리"
  # **에이전트를 거치지 않고 툴을 직접 부른다.** 위 질의 검사는 모델이 어느 경로를
  # 고르냐에 달려서 결정적이지 않다 — 실측(2026-08-25)에서 "탄소중립 관련 내용을
  # 찾아줘" 에 모델이 목차 경로를 골라 `search_chunks` 를 아예 안 불렀다. 답은
  # 제대로 나왔다. **"모델이 안 불렀다" 와 "인덱스가 죽었다" 를 못 가른다.**
  #
  # 인덱스에는 형식 버전이 있고(`INDEX_VERSION`) 안 맞으면 로드가 거부된다.
  #
  #   11_build_index 가 v2 를 쓰는데 search_chunks 가 v1 을 기대한다
  #   -> 파이프라인이 v2 pickle 을 만든다 -> **검색만** 전면 실패
  #   -> /health 200 · 질의 검사 셋 전부 OK · nginx -t 통과
  #
  # 배포는 성공으로 보이고 평가에서 정기공시 본문 질의가 죽고 나서야 안다.
  # **이 한 줄이 그걸 배포 시점에 잡는다.**
  ssh "$HOST" 'cd /opt/agent && .venv/bin/python -c "
import sys
sys.path.insert(0, \".\"); sys.path.insert(0, \"preprocessing\")
from app.tools import call
r = call(\"search_chunks\", query=\"탄소중립\")
ok, n = r.get(\"ok\"), r.get(\"total\") or 0
print(f\"  검색  {\"OK\" if ok and n else \"!! \" + (r.get(\"reason\") or \"결과 0건\")[:90]}  (total={n})\")
sys.exit(0 if ok and n else 1)
"' || { echo "  ^ 인덱스가 죽었다. INDEX_VERSION 과 data/bm25_index.pkl 을 확인할 것"; CHECK_FAIL=1; }

  say "최근 로그"
  # **★로그의 `V1`·`V2`·`V3` 는 이 스크립트가 부른 것이다.★** 위 CASES 다.
  # `curl` 이 이 컴퓨터에서 나가므로 **서버 로그에는 우리 집 공인 IP** 로 찍힌다
  # (`<SERVER_IP>` 가 아니다).
  #
  # 이걸 한 번 "외부 IP 가 골드셋 질문을 호출한다" 로 읽고 보안 사고로 의심해
  # 한 라운드를 썼다 (2026-08-28). **`--check` 를 돌린 사람이 자기 로그를 보고
  # 침입으로 오해한 것이다.** 시각을 `--check` 실행 시각과 맞춰보면 갈린다.
  echo "  ☞ 아래 V1·V2·V3 는 이 스크립트의 동작 검증 질의다 — 우리 집 IP 로 찍힌다"
  ssh "$HOST" 'journalctl -u agent -n 20 --no-pager || true'

  # **여기서 초록불인지 빨간불인지가 갈린다.** 위 검사가 하나라도 실패하면 1 로
  # 끝낸다 — CI 나 사람이 종료 코드만 보고도 판정할 수 있어야 한다.
  if [ "$CHECK_FAIL" -ne 0 ]; then
    echo
    echo "  ★검사 실패★ — 위 '^' 줄을 볼 것. 배포하면 안 된다."
    exit 1
  fi
  exit 0
fi

say "코드 동기화 -> $HOST:$REMOTE"
# 지우지 않고 덮어쓰기만 한다. 서버의 data/ 와 .env 를 건드리면 안 된다.
#
# **rsync 는 Git Bash 에 없다.** Windows 에서 배포하므로 tar-over-ssh 로 폴백한다.
# 둘 다 결과가 같다 — 파일을 덮고 없는 건 만든다.
PATHS=(preprocessing app requirements.txt deploy)
if command -v rsync >/dev/null 2>&1; then
  rsync -az --info=stats1 \
    --exclude='__pycache__' --exclude='*.pyc' \
    "${PATHS[@]}" "$HOST:$REMOTE/"
else
  echo "  rsync 없음 -> tar over ssh"
  tar czf - --exclude='__pycache__' --exclude='*.pyc' "${PATHS[@]}" \
    | ssh "$HOST" "mkdir -p $REMOTE && tar xzf - -C $REMOTE"
  echo "  전송 완료"
fi

# **버전 마커를 남긴다.** 서버에 .git 이 없다(tar 로 파일만 올린다).
# 이게 없으면 "서버가 어느 커밋인가" 를 파일 수정시각으로 추측해야 한다.
REV=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)
if [ -n "$(git status --porcelain 2>/dev/null | head -1)" ]; then REV="$REV+dirty"; fi
STAMP="  서버 배포본: $REV  ($(date -u +%Y-%m-%dT%H:%MZ))"
ssh "$HOST" "cat > $REMOTE/DEPLOYED" <<EOF
$STAMP
EOF

say "의존성"
ssh "$HOST" "cd $REMOTE && .venv/bin/pip install -q -r requirements.txt"

if [ "$MODE" = "--db" ]; then
  say "파이프라인 (서버에서 직접 생성)"
  # **05 를 빠뜨리면 chunks 가 빈 채로 DB 가 만들어진다.**
  # 그런데 nginx -t 도, 헬스체크도, --check 도 전부 통과한다. A 의 툴 4개가
  # 붙은 뒤에야 "검색이 아무것도 안 나온다" 로 드러난다. 조용한 누락이다.
  #
  # 06 은 반드시 마지막이다 (정정 체인이 앞 단계 결과를 덮어쓴다).
  # 11 은 chunks 를 읽어 BM25 인덱스를 만드니 05 뒤 · 06 앞이다 —
  # 06 은 documents 만 건드려서 인덱스를 무효화하지 않는다.
  #
  # 05·11 이 아직 main 에 없다. **없다고 그냥 넘어가지 않는다** — 이 스크립트가
  # 조용히 건너뛰면 지금 고치는 버그가 그대로 되살아난다.
  ssh "$HOST" "cd $REMOTE && FAILED= && for s in 10_build_db 02_parse_exchange 03_parse_major 04_parse_holding 05_parse_periodic 11_build_index 06_corrections; do
      if [ ! -f preprocessing/\$s.py ]; then
        echo \"!! \$s.py 없음 — 건너뛴다\"
        [ \"\$s\" = 05_parse_periodic ] && echo \"!! chunks 가 빈 채로 DB 가 만들어진다. 정기공시 검색이 전부 빈손이 된다.\"
        [ \"\$s\" = 11_build_index ] && echo \"!! BM25 인덱스 없이 배포된다. search_chunks 가 전부 빈손이 된다.\"
        continue
      fi
      echo \"--- \$s\"
      # **tail 이 검산을 버린다.** report() 가 20줄 넘게 찍는데 마지막 3줄만 남아,
      # 05 가 새로 넣은 크기 상한 판정 3종이 배포 경로에서는 보이지도 않았다.
      #
      # 그리고 파이프 끝이 tail 이라 **종료 코드가 항상 0** 이다. report() 가
      # SystemExit(1) 을 내도 여기서는 성공으로 읽힌다.
      #
      # 전문을 파일로 남기고 FAIL 만 따로 건져 올린다. 화면은 그대로 3줄이다.
      .venv/bin/python preprocessing/\$s.py 2>&1 | tee /tmp/\$s.log | tail -3
      if grep -q FAIL /tmp/\$s.log; then
        echo \"  !! \$s 검산 FAIL — 전문 /tmp/\$s.log\"
        grep -n FAIL /tmp/\$s.log | head -5 | sed 's/^/     /'
        FAILED=\"\$FAILED \$s\"
      fi
    done
    if [ -n \"\$FAILED\" ]; then
      echo
      echo \"  ** 검산 FAIL:\$FAILED **\"
      echo \"  청크 크기 상한이 안 지켜졌다. 임베딩을 시작하면 안 된다.\"
      exit 1
    fi"

  # 만들어진 DB 가 실제로 채워졌는지 센다. 단계가 조용히 실패해도 여기서 보인다.
  say "적재 확인"
  ssh "$HOST" "cd $REMOTE && .venv/bin/python - <<'PY'
import sqlite3
c = sqlite3.connect('data/agent.db')
for t in ('documents', 'events', 'corrections', 'correction_items', 'chunks'):
    try:
        n = c.execute(f'SELECT count(*) FROM {t}').fetchone()[0]
    except sqlite3.OperationalError:
        print(f'  {t:18} 테이블 없음'); continue
    flag = '   <- 비어 있다' if n == 0 else ''
    print(f'  {t:18} {n:>9,}{flag}')
PY"
fi

say "서비스 설치·재시작"
# **덮어쓰는 내용이 라이브와 같아야 한다.**
# 여기서 HTTP-only conf 를 넣으면 443 이 사라진다. nginx -t 도 통과하고
# 127.0.0.1:8000 헬스체크도 통과해서 **조용히 죽는다** — 평가 서버만
# connection refused 를 본다.
#
# 처음에는 'managed by Certbot' 주석을 보고 건너뛰는 방식이었는데, 가드가
# 주석 문자열 한 줄에 매달리는 구조였다. 인증서 디렉터리 유무로 바꿨다 —
# --check 가 443 을 볼지 정할 때 쓰는 것과 같은 기준이다.
ssh "$HOST" "
  set -e
  sudo cp $REMOTE/deploy/agent.service /etc/systemd/system/agent.service

  NGINX_CONF=/etc/nginx/sites-available/agent

  # **인증서 유무로 소스를 고른다.** 주석 마커에 기대지 않는다.
  #   있음 -> nginx-agent-https.conf (80+443, 지금 서비스 중인 것과 같다)
  #   없음 -> nginx-agent.conf       (부트스트랩. ssl_certificate 가 없어야 뜬다)
  #
  # 이 분기가 없으면 --nginx 가 HTTP-only conf 로 라이브 443 을 덮는다.
  # nginx -t 는 통과하고 앱 헬스체크도 통과해서 평가 서버만 못 붙는다.
  # certbot 이 덮어쓰는 것과 같은 실패 모드인데 들어오는 문만 다르다.
  if [ -d /etc/letsencrypt/live ]; then
    SRC=$REMOTE/deploy/nginx-agent-https.conf
    echo '  인증서 있음 -> nginx-agent-https.conf'
  else
    SRC=$REMOTE/deploy/nginx-agent.conf
    echo '  인증서 없음 -> nginx-agent.conf (부트스트랩)'
  fi

  sudo cp \$SRC \$NGINX_CONF
  sudo ln -sf \$NGINX_CONF /etc/nginx/sites-enabled/agent
  sudo rm -f /etc/nginx/sites-enabled/default
  sudo nginx -t
  sudo systemctl daemon-reload
  sudo systemctl enable agent >/dev/null
  sudo systemctl restart agent
  sudo systemctl reload nginx
"

say "확인"
sleep 3
ssh "$HOST" 'curl -s -m 10 http://127.0.0.1:8000/health; echo'
echo "외부에서:"
echo "  curl -s http://<SERVER_IP>/health"
