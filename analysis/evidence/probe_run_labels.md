# `probe_run` · `ask` 회차 목록 (2026-08-29)

**§6 집계 때 서로 다른 부분집합을 세서 오탐 수가 갈렸다.** 내가 `1,280건`
중 오탐 1건, A 가 `720건` 중 오탐 0건이었는데 **회차 집합이 달랐고 그 사이에
`_OFFSITE` 를 문장 단위로 좁혔다.** 둘 다 참이었다.

**같은 일이 두 번째다** — `section_num-07` 을 내가 `10/12`, A 가 `11/12` 로
쟀을 때도 회차 집합이 달랐다. **그때 A 가 "회차 집합을 명시하고 세자" 고
했는데 안 지켰다.** 그래서 목록을 저장소에 둔다.

**다시 만들려면** `python analysis/evidence/gen_run_labels.py`

## `probe_run` — 60문항 세트

```
amp_base       20260827_014336  80행  evidence
ans            20260828_171331  60행  evidence
ans_b          20260828_172636  60행  evidence
base118        20260827_134352  60행  evidence
base2          20260827_011038  60행  evidence
base           20260827_005026  60행  evidence
c4             20260828_135710  60행  evidence
c4_b           20260828_140915  60행  evidence
dashpos1       20260830_010736  60행  evidence
dashpos2       20260830_011815  60행  evidence
dedup          20260828_151913  60행  evidence
dedup_b        20260828_152904  60행  evidence
final1         20260830_004506  60행  evidence
final2         20260830_005502  60행  evidence
note1fresh     20260827_155703  60행  evidence
note2          20260827_005857  60행  evidence
note2b         20260827_011818  60행  evidence
notools        20260827_170238  60행  evidence
notools_b      20260827_233857  60행  evidence
pr119          20260827_135253  60행  evidence
retry40009     20260827_154637  60행  evidence
sys2nd         20260827_161848  60행  evidence
sys2nd_b       20260827_162956  60행  evidence
sys3rd         20260828_011530  60행  evidence
sys3rd_b       20260828_012604  60행  evidence
toc1           20260827_164936  60행  evidence
TRUEBASE       20260827_153653  60행  evidence

합계 27벌 · 1640행
```

## ★`_out only` 가 없어졌다 — 그게 네 번 갈린 원인이었다★ (2026-08-30)

A 가 짚었다. **이 문서가 `_out only` 라 표시한 아홉 벌이 A 디스크에 아예
없었다.** 그래서 A 는 `18벌 720행`, 나는 `27벌 1,640행` 을 셌다.

```
amp_base · ans · ans_b · base · base2 · dedup · dedup_b · note2 · note2b
```

**커밋했다(584KB).** 이제 `evidence` 27벌이 전부고 **둘이 같은 것을 센다.**

> **★"커밋 안 된 회차가 있다" 를 표시만 하고 커밋을 안 했다★** — 이 문서를
> 만든 이유가 *"회차 집합을 명시하자"* 였는데, **명시만 하고 공유를 안 하면
> 상대는 여전히 못 센다.** 표시는 진단이지 처방이 아니었다.

## ★날짜와 수가 낡아 있었다★

문서 제목이 `08-29` 인데 `08-30` 회차 넷(`final1`·`final2`·`dashpos1`·
`dashpos2`)이 빠져 있었고, 본문의 `"23벌"` 은 **이 문서가 쓰인 날 이미
낡았다.** 위 목록은 `gen_run_labels.py` 로 다시 생성했다 — **손으로 세지 마라.**

## `ask` — `v05_ask.py` 로 던진 회차

```
leakcheck      20260828_183737   1행
qedate         20260829_132516  16행
qefield        20260829_135341  16행
qefilters      20260829_133057  16행
qemonth        20260829_133638  16행
tail           20260829_142547  15행
trcheck        20260830_003357   2행
v5             20260828_180003  60행
v5_after135    20260828_184437  60행
v5_after138    20260829_145736  60행
x345           20260829_170938  18행
xdash_after139 20260829_164339  24행
xdash_base     20260829_162039  24행
```
