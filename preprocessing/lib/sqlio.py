"""여러 단계가 나눠 쓰는 테이블의 적재문.

corrections 는 파서(02·03·04)와 체인 빌더(06)가 각각 다른 컬럼을 채운다.
한쪽이 REPLACE 를 쓰면 다른 쪽 결과가 조용히 사라진다.
"""

# **REPLACE 를 쓰면 안 된다.** corrections 는 두 단계가 나눠 쓴다 —
# 파서(02·03·04)가 '문서 자체 사실'을, 06 이 체인 컬럼을 채운다.
# INSERT OR REPLACE 는 행을 지우고 다시 넣으므로 06 이 채운 체인이 NULL 이 된다.
# 그런데 documents.is_latest 는 그대로 남아 DB 가 조용히 어긋난다.
# 실측: 02 만 다시 돌리면 chain_root 1,004 -> 373, 대상no 673 -> 342.
# 그리고 파서 검증은 그대로 '통과' 라고 찍는다.
UPSERT_CORRECTION = """
    INSERT INTO corrections
        (rcept_no, corrects_rcept_dt, correction_date, correction_reason,
         diff_available, diff_missing_reason)
    VALUES (?,?,?,?,?,?)
    ON CONFLICT(rcept_no) DO UPDATE SET
        corrects_rcept_dt   = excluded.corrects_rcept_dt,
        correction_date     = excluded.correction_date,
        correction_reason   = excluded.correction_reason,
        diff_available      = excluded.diff_available,
        diff_missing_reason = excluded.diff_missing_reason
"""
