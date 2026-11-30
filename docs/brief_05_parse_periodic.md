# 작업 브리프: 05_parse_periodic (periodic 파싱 + 청킹)

담당 A 영역 작업이다. repo 최신 main 기준으로 진행한다.

## 0. 시작 전 필독 (순서대로)

1. `docs/analysis-method.md` 함정 9가지 전부 (특히 ①②④⑨)
2. `docs/analysis-periodic.md` (앵커 + 상대경로 주소 체계)
3. `docs/analysis-tables.md` (TE/TU, 단위 표, 격자 펼치기)
4. `preprocessing/schema.sql`의 chunks 테이블 주석
5. `analysis/c02_periodic_toc.py`와 `analysis/d02_table_stats.py` (이관 원본)

## 1. 산출물

- `preprocessing/lib/table.py`: d02의 `table_to_markdown()` 이관. 격자 펼치기(rowspan/colspan), 단위 1x1 표와 본표와 각주표 3표 세트 결합, 값은 TD가 아니라 TE/TU에서 읽기, 행 수 상한(기본 200행, 초과 시 앞뒤 유지 + "(중략, 전체 N행)" 표기) 포함.
- `preprocessing/05_parse_periodic.py`: periodic 문서를 청크로 변환, `data/interim/periodic_chunks.jsonl` 출력. 컬럼은 schema.sql의 chunks와 1:1 (chunk_id, doc_id, corp_code, base_year, base_month, assoc, sub_index, title, path, n_chars, n_tables, text).
- `tests/test_parse_periodic.py`: 아래 검증 기준을 코드로.

DB 적재는 하지 않는다 (10_build_db가 jsonl을 읽는 구조, 별도 작업).

## 2. 확정 설계 결정 (이대로 구현)

**청크 단위**: AASSOCNOTE 보유 섹션(58종)이 1차 단위. 앵커 없는 하위 SECTION의 본문은 가장 가까운 앵커 조상 청크에 귀속시킨다. 섹션 자기 몫 텍스트(own content)만 세고, 하위 앵커 섹션의 서브트리는 그쪽 몫이다 (함정 ② 재귀 방식, c02의 own_content 그대로).

**분할 규칙**: 한 앵커 청크가 10,000자를 넘으면 sub_index로 분할한다. 분할 경계는 TABLE-GROUP의 TITLE(표 캡션) 또는 하위 SECTION 제목 단위. sub_index=0은 항상 앵커 섹션 도입부.

**chunk_id**: `{doc_id}#{assoc}#{sub_index}`. 앵커 조상이 아예 없는 최상위 잔여 콘텐츠는 `assoc='_root'`로 묶는다 (희소 케이스, 별도 카운트해서 보고).

**path**: 사람이 읽는 용도. `앵커 섹션 제목 > 하위 상대경로` 형식. 루트부터의 절대경로는 쓰지 않는다 (54% 함정).

**title**: 해당 청크의 대표 제목. despace_chars 적용 (정 정 신 고 류).

**text**: 마크다운. 섹션 제목(##) + 본문 텍스트 + 표는 table_to_markdown 결과. 태그 제거는 lib.text.strip_tags 계열 사용.

**목차 판정**: SECTION-1~4 요소만 섹션. TITLE의 부모가 TABLE-GROUP이면 표 캡션이지 섹션이 아니다. ATOC="N"은 목차 트리에서 제외하되 본문 텍스트에는 포함.

**100자 미만 청크**: 저장은 한다 (read_section은 반환해야 함). n_chars 필드로 남겨서 나중에 BM25 인덱스 단계에서 제외한다. 여기서 버리지 않는다.

**라벨/제목 정규화**: 반드시 `lib.text`의 nospace, label_key, despace_chars, contains_all 사용. 자체 정규화 함수 새로 만들지 않는다.

## 3. 구현 제약 (위반 시 재작업)

- lxml 파서: `etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)`. 32MB 파일 대응.
- `id()`로 노드 신원 판별 금지 (함정 ①). 부모 태그 직접 확인.
- `el.iter()` + continue로 중첩 제외 금지 (함정 ②). 재귀에서 SECTION 만나면 서브트리째 스킵.
- 텍스트 검색 전 태그 제거 (함정 ④).
- 모든 스크립트 상단 `sys.stdout.reconfigure(errors="replace")` (함정 ⑥, `_paths.setup_stdout()` 재사용 가능).
- 경로는 `analysis/_paths.py`의 corpus_root() 방식과 동일하게 (CORPUS_DIR 환경변수 우선). 하드코딩 금지.
- 파일 찾기는 manifest의 file_path 기준 glob이되, `body_source != 'xml'` 3건은 xml glob에서 빠지므로 명시 분기 (아래 4단계).
- 다른 영역 파일 수정 금지: preprocessing/02~04, 06, 07, app/agent, schema.sql은 건드리지 않는다. chunks 컬럼 추가가 필요하면 구현하지 말고 스키마 단독 PR 초안만 작성해서 보고.

## 4. 단계별 진행 (각 단계 통과 후 다음으로)

**Phase 1: 삼성전자 1건**
- 대상: doc_id periodic_20260310002820 (사업보고서 2025)
- 검증:
  - D-0-3-1-0 청크가 존재하고, 그 text 안에 연결 요약재무 수치가 있다. contains_all(text, "333,605,938") 또는 환산 표기 확인. 골드셋 Q1의 근거 숫자가 실제로 뽑혀야 한다.
  - 청크들의 n_chars 합계가 c02가 잰 이 문서 자기몫 텍스트 총량과 오차 5% 이내 (data/interim/periodic_toc.jsonl에서 해당 doc 섹션 합산과 대조).
  - 표가 있는 섹션에서 table_to_markdown 결과에 단위 표기가 결합돼 있다 (예: "(단위: 백만원)" 이 표 상단에).
- 이 단계 결과(청크 수, D-0-3-1-0 text 앞 500자)를 사람이 볼 수 있게 출력.

**Phase 2: 전량 1,051건**
- 검산 필수 출력:
  - 처리 문서 수 == 1,051 (xml 기준), 실패 목록 0건 목표, 실패 시 rcept_no와 원인 전부 출력
  - 전체 청크 자기몫 글자수 합계가 338M자 (c02 전수치) 대비 오차 3% 이내
  - assoc='_root' 청크 수와 비율 보고
  - 문서당 청크 수 분포 (중앙값이 c02 섹션 중앙값 53과 같은 자릿수인지)
- 소요 시간 참고: 목차 전량 6~8분이었으니 본문 포함 시 더 걸린다. 진행 로그 200건 단위.

**Phase 3: 예외 3건 + 대형 파일**
- 한화에어로 20260513000860: viewer.html 브랜치. HTML을 strip 후 같은 청킹 규칙 적용이 어려우면 (앵커 없음) 문서 전체를 목차 휴리스틱으로 대분할하고 assoc='_html' 청크로 저장. 최소 요건: 2026 1분기 질의에 본문이 검색되는 것 (골드셋 Q2-hanwha-aero).
- KB금융 20260619000667, 한화오션 20240514001522: 청크 생성하지 않는다. documents의 body_source='pdf'가 이미 한계 고지 경로. 스크립트는 이 2건을 스킵하며 로그로 명시.
- 삼성생명 30.7MB 2건 포함 대형 파일이 메모리 문제 없이 도는지 확인 (huge_tree로 충분할 것).

## 5. 보고 형식

각 Phase 종료 시: 무엇을 했고, 검산 수치가 기준과 어떻게 대조됐고, 실패/보류가 무엇인지. 검산 안 돌린 항목을 통과했다고 쓰지 않는다. 커밋은 Phase 단위, 브랜치 feat/a-parse-periodic, PR은 Phase 3까지 끝난 뒤 하나로.
