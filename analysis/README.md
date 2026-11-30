# analysis/

코퍼스 실측 분석 스크립트. 결과는 `docs/analysis-*.md`, 산출물은 `data/interim/`.

실행법·환경·주의사항은 [docs/analysis-method.md](../docs/analysis-method.md).

경로는 `_paths.py` 의 `corpus_root()` 가 결정한다 (`CORPUS_DIR` → `data/corpus` → `data/` 탐색). 스크립트에 경로를 하드코딩하지 않는다.

`preprocessing/` 과 달리 **일회성 조사 코드**다. 파이프라인에 편입할 것은 아래 이관 계획을 따른다.

## ⚠ 여기 코드를 그대로 베끼지 말 것

**`analysis/` 는 `preprocessing/lib/` 가 생기기 전에 쓴 것이다.** 33개 중 `lib` 을 쓰는 스크립트는 0개고, 그 뒤에 발견한 함정 몇 가지가 **고쳐지지 않은 채 남아 있다.** 조사 당시의 재현성을 위해 일부러 그대로 둔다.

파서를 짤 때 참고할 정본은 `analysis/` 가 아니라 `preprocessing/lib/` 다.

| 함정 | 남아 있는 스크립트 | 정본 |
| --- | --- | --- |
| `.//TR` 이 중첩 표의 행까지 훑는다 | `d01` `d02` `e01` `z01` 등 15곳 | `lib.dart.own_rows()` |
| 셀을 `TD`/`TH` 로만 센다 (`TE`/`TU` 누락) | `d01` `d02` `e01` `z01` | `lib.table.CELL_TAGS` |
| `id()` 로 노드 신원 판별 | `c04` `z01` | `z03` 이 바로잡음. 부모 태그를 직접 본다 |
| `정정 전`(한 칸) 미처리 | `a03` `b03` `z02` | `z08` 이 바로잡음. `lib.text.contains_all()` |
| 복구 파서가 셀 안에 넣은 셀 | 전부 | `lib.dart.row_cells()` |

**`d02_table_stats.py` 를 특히 주의한다.** 표 변환의 이관 원본으로 지목돼 있는데, 위 함정 중 둘(`.//TR`, `TD/TH` 만)을 갖고 있다. 실제로 `lib/table.py` 로 이관하면서 두 개를 다 고쳤다 — `to_grid` 는 `own_rows` 와 `CELL_TAGS` 를 쓴다. **d02 를 다시 베끼면 그 수정이 되돌아간다.**

각 스크립트가 만든 수치 중 결론을 바꿀 만한 것은 `z01~z08` 전수 감사에서 다시 쟀다. → [docs/audit-2026-08-07.md](../docs/audit-2026-08-07.md)

## 스크립트

| 스크립트 | 하는 일 | 결론 |
| --- | --- | --- |
| `a01_corrections.py` | 정정 연결 필드가 manifest·본문에 있는가 | manifest에 없음, 본문 접수번호도 거의 없음 |
| `a02_correction_body.py` | 정정 본문 구조 확인 | `정정대상 제출일` + `정정전/정정후` 표 발견 |
| `a03_correction_link.py` | 제출일 기반 매칭률 | 날짜 추출 100%, 원본 1건 확정 45% |
| `a04_chain_depth.py` | 체인 깊이·코퍼스 밖 비율 | 원본 49% / 이전 정정본 18% / **코퍼스 밖 31%** |
| `b01_exchange_shape.py` | 거래소공시 DOM 구조 | 단일 테이블, 라벨/값 + rowspan 그룹 |
| `b02_exchange_fields.py` | subtype별 라벨 커버리지 | 4 subtype, 핵심 필드 92~100% |
| `b03_exchange_normalize.py` | **정규화기** | 1,469건 실패 0 → `exchange.jsonl` |
| `c01_periodic_shape.py` | 정기공시 XML 구조 | `SECTION` 중첩 + `TITLE`, `AASSOCNOTE` 발견 |
| `c02_periodic_toc.py` | 목차 전량 집계 | 섹션 55,566개 → `periodic_toc.jsonl` |
| `c03_toc_by_subtype.py` | 경로 vs `AASSOCNOTE` | 경로 54% vs ID 100% (표준 섹션 1개 기준) |
| `c04_assoc_denominator.py` | `AASSOCNOTE` 분모 확인 | `TITLE` 기준 41%, `SECTION` 기준 85% |
| `d01_table_shape.py` | 표 구조 | 단위/본표/각주 3표 세트 |
| `d02_table_stats.py` | 표 통계 + **마크다운 변환기** | 격자 펼치기 구현·검증 |
| `d03_tu_check.py` | `AUNIT` 위치 | `<TU>`는 `<TR>` 자식, 단위 아닌 필드 코드 |
| `e01_goldset.py` | 참고 질의 실제 풀이 | **주최 측 예시 답변 재현** |
| `e02_related_field.py` | `관련공시` 필드 조사 | 날짜+서류명 형태 |
| `e03_anchor_links.py` | `<a>` 태그 접수번호 | DART 번호라 조인 불가 |
| `e04_termination_link.py` | 해지→원계약 연결 | **연결 가능분 8/8 (100%)** |
| `f01_major_shape.py` | major 유형 분포 | `doc_subtype` 비어 있음, `report_nm`에서 28종 |
| `f02_major_values.py` | 값 위치 확인 | **값은 `<TE>`/`<TU>`, `<TD>` 아님** |
| `f03_major_normalize.py` | **정규화기** | 598+1,083건 실패 0 → `major.jsonl`, `holding.jsonl` |
| `f04_holding_shape.py` | holding 표 구조 | 요약정보 표에 직전/이번 보유비율 |
| `g01_company_alias.py` | 별칭 수집 | universe + 문서 표지 |
| `g02_alias_augment.py` | 영문명·자간 정규화 | 70개사 410표기, 충돌 0. **적재된 건 202표기뿐** (미이관) |
| `z01_audit_periodic.py` | 전수 감사 (표·목차) | 표본 수치 재검증 |
| `z02_audit_corrections.py` | 전수 감사 (정정·텍스트) | 대비표 99.0% (검출 버그. z08 이후 99.7%), 텍스트 360M자 |
| `z03_audit_assoc_fix.py` | `z01` 버그 수정 재측정 | 검산 통과 |
| `z04_periodic_nodiff.py` | 대비표 없는 정정 특정 | (검출 버그로 10건 오집계. z08 참고) |
| `z05_xml_missing_docs.py` | XML 미제공 3건 구성·is_latest 영향 | 체인에서 빼면 최신본 오판 |
| `z06_hanwha_aero_check.py` | 한화에어로 정정 여부 | **정정본 아님** (관련공시 인용문) |
| `z07_narrative_reason.py` | 서술형 8건 정정사유 추출 | 8/8 성공 — **대비표도 있었음** |
| `z08_diff_detect_fix.py` | 대비표 검출 공백 변형 수정 | 99.8%. **이후 재측정 99.7%, 없는 건 3건** (복구 파서 건) |

## `preprocessing/` 이관 계획

| 이 스크립트 | → | 상태 |
| --- | --- | --- |
| `b03_exchange_normalize.py` | `preprocessing/02_parse_exchange.py` | 그대로 이관 가능 |
| `f03_major_normalize.py` | `preprocessing/03_parse_major.py` | 그대로 이관 가능 |
| `f03` + `f04` | `preprocessing/04_parse_holding.py` | 행 지향 재작성. ~~담당자 마스킹~~ **철회** — 저장하고 검색 인덱스에서만 뺀다 (docs/agent-policy.md §6) |
| `c02_periodic_toc.py` | `preprocessing/05_parse_periodic.py` | 청킹·본문 추출 추가 필요 |
| `d02` 의 `table_to_markdown()` | `preprocessing/lib/table.py` | 격자 펼치기 검증 완료 |
| `a03` + `a04` + `e04` | `preprocessing/06_corrections.py` | 체인 구성 통합 |
| `g01` + `g02` | `preprocessing/10_build_db.py` | 표지 스캔만 이관(`cover_aliases`). 202 → 368건. **`company_alias.json` 은 파이프라인이 안 읽는다** — `analysis/` 산출물에 기대면 서버에서 조용히 202건으로 돌아간다 |
| `e01_goldset.py` | `tests/goldset.yaml` + `tests/test_goldset_schema.py` | 이관 완료 |
