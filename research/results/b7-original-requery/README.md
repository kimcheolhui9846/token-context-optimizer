# B7 원본 재질의(original requery): 새 합성 문서 결과

계획: [../../plans/2026-11-29-b7-original-requery.md](../../plans/2026-11-29-b7-original-requery.md)

**상태: 두 모델 측정 완료.** GPT-4o와 Haiku 4.5 모두 72/72 응답을 받았고, 채점 상태는 `complete`, 증거 상태는 `evaluable`이다.

이 문서는 **기술 통계만 담은 소규모 파일럿**이다. 신뢰구간을 내지 않으며, 두 모델의 수치를 나란히 적는 것은 기술(description)일 뿐 우열 주장이 아니다. 두 모델의 정답 수를 합친 정확도는 계산하지 않는다. 실험 데이터는 공개 가능한 합성 데이터뿐이다.

## 입력과 고정 조건

- 문서: 새로 생성한 영어 합성 문서 24장(생성 시드 `2026112907`). 문서마다 sum 또는 max 질문 하나와 이름 붙은 사이트 lookup 질문 하나가 있어 **질문은 48개**다. 레이아웃 2종(dispatch/storage), 인쇄된 합계 유무, 질문 유형을 완전 교차했고 셀당 3장이다.
- 고정: 코퍼스 `4bb1711`, 요청 명단 `376e4c9`, 제품 기준 커밋 `976c403`. 해시는 [freeze.json](freeze.json)에 있다(manifest `ef268d81…`, ledger `d9108b52…`, views `a72d1414…`).
- 유료 요청 전에 이미지 헤더에 보이던 원본 레코드 번호를 지웠다. 바뀐 것은 헤더 픽셀뿐이고 ledger, 질문, 정책, 레이아웃, 채점, 정답 48개는 그대로다. 두 로컬 view 캡처는 모두 수정된 코퍼스를 사용했다.
- 첫 view: 48개 모두 `crop`이었다([views.jsonl](views.jsonl)). 넓은 질문(sum/max)의 crop 기회는 24개로 사전 기준(6개 이상)을 넘는다. 두 모델 모두 **재질의 24건**이 발동했고 전부 넓은 질문이다. 좁은 lookup 24건에는 발동하지 않았다.
- 요청은 이미지 한 장과 같은 질문만 담는다. 대화 이력, 정답, 문서 식별자는 넣지 않았다. temperature 0, 최대 출력 40토큰이며 단계와 스냅샷마다 응답은 한 번만 받았다. temperature 0이 결정성을 보장한다는 뜻은 아니다.

## 실행 이력

| 모델 | 응답 수 |
|---|---|
| `gpt-4o-2024-11-20` (Chat Completions, 이미지 detail high) | 72 / 72 (첫 응답 48 + 재질의 24) |
| `claude-haiku-4-5-20251001` | 72 / 72 (첫 응답 48 + 재질의 24) |

- 이전 부분 마일스톤에서는 Haiku 자격 증명이 비과금 사전 점검에서 HTTP 401로 거부돼 추론이 0건이었다.
- 2026-11-30에 모델 확인과 토큰 계수 점검이 모두 HTTP 200이었고, 같은 고정 조건으로 Haiku 72건을 새로 호출했다.
- 보관한 원본·크롭 이미지가 동결한 이미지 해시 72개와 모두 일치했다.
- GPT-4o는 다시 호출하지 않았다. 새 결합 journal은 이전 journal과 동일한 바이트로 시작하며, GPT-4o 채점에서 달라진 항목은 `inputSha256.journal`뿐이다. 이전에 공개한 GPT-4o 수치는 바뀌지 않았다.

## 결과 (모델별 분모 48 질문)

출처: [openai-scored.json](openai-scored.json), [anthropic-scored.json](anthropic-scored.json), 원본 응답 기록 [journal.jsonl](journal.jsonl)

| 지표 (단위: 건) | GPT-4o | Haiku 4.5 |
|---|---:|---:|
| 첫 응답 정답 | 30 / 48 | 30 / 48 |
| 정책 적용 후 최종 정답 | 47 / 48 | 46 / 48 |
| 넓은 질문 crop 기회 / 재질의 발동 | 24 / 24 | 24 / 24 |
| 회복 (오답 → 정답) | 17 | 16 |
| 퇴행 (정답 → 오답) | 0 | 0 |
| 정오 불변 (계속 정답 + 계속 오답) | 31 (30 + 1) | 32 (30 + 2) |
| 첫 응답 / 재질의 판독 불가(abstention) | 1 / 0 | 0 / 0 |
| 개선 없는 재질의 | 7 | 8 |
| 그중 첫 응답이 이미 정답 (재질의 후에도 정답) | 7 | 7 |
| 그중 첫 응답 오답, 회복 없음 | 0 | 1 |
| 순회복 (회복 − 퇴행) | 17 | 16 |
| 순회복 1건당 추가 호출 | 24 / 17 ≈ 1.41 | 24 / 16 = 1.50 |

판독 불가 수는 채점기의 분류를 따른다. 아래 q044처럼 `UNREADABLE`로 시작해도 설명이 덧붙은 Haiku 응답은 판독 불가로 집계되지 않고 오답으로 남았다.

### 질문 유형별

| 모델 | 유형 | n | 첫 정답 | 최종 정답 | 재질의 | 회복 | 퇴행 | 개선 없음 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| GPT-4o | sum | 12 | 6 | 12 | 12 | 6 | 0 | 6 |
| GPT-4o | max | 12 | 1 | 12 | 12 | 11 | 0 | 1 |
| GPT-4o | lookup | 24 | 23 | 23 | 0 | 0 | 0 | 0 |
| Haiku 4.5 | sum | 12 | 6 | 11 | 12 | 5 | 0 | 7 |
| Haiku 4.5 | max | 12 | 1 | 12 | 12 | 11 | 0 | 1 |
| Haiku 4.5 | lookup | 24 | 23 | 23 | 0 | 0 | 0 | 0 |

### 레이아웃별 (n=24)

| 모델 | 레이아웃 | 첫 정답 | 최종 정답 | 재질의 | 회복 |
|---|---|---:|---:|---:|---:|
| GPT-4o | dispatch | 16 | 24 | 12 | 8 |
| GPT-4o | storage | 14 | 23 | 12 | 9 |
| Haiku 4.5 | dispatch | 16 | 24 | 12 | 8 |
| Haiku 4.5 | storage | 14 | 22 | 12 | 8 |

### 사례

- **q001** (lookup, 정답 `168`): 두 모델 모두 crop 첫 응답이 `168`로 정답이었고 재질의는 없었다.
- **q044** (lookup, 정답 `22`): 두 모델 모두 계속 오답이며 재질의는 없었다. GPT-4o는 `UNREADABLE`, Haiku는 `UNREADABLE` 뒤에 이미지에는 TOTAL UNITS 870만 보이고 ELM 수량 정보가 없다는 설명을 덧붙였다.
- **GPT-4o q004** (max): `ASPEN` → 전체 이미지 재질의 `CEDAR`(정답). 회복.
- **GPT-4o q010** (sum): `21` → `717`(정답). 회복.
- **GPT-4o q002** (sum): `741` → `741`(정답). 불필요했던 추가 호출.

GPT-4o의 sum에서 첫 응답이 맞은 6건(q002, q016, q025, q028, q029, q033)은 모두 인쇄된 합계가 crop 안에 온전히 들어간 경우였다(`printedTotalContainment: full`). 인쇄된 합계가 없는 6건은 첫 응답이 모두 틀렸고 재질의 후 모두 맞았다. 표본이 작은 GPT-4o 관찰이며 인과관계로 해석하지 않는다.

## 사용량과 비용

**청구서 금액이 아니다.** 응답이 반환한 usage 토큰에 실험 당시의 표준 리스트 가격을 곱한 세전 추정치다. 할인과 크레딧도 반영하지 않았다. 적용 단가는 100만 토큰당 GPT-4o 입력 $2.50, 출력 $10이고 Haiku 4.5 입력 $1, 출력 $5다. 캐시 토큰은 0이다. 원장의 기록 단위는 nanoUSD이며 1e9로 나눠 달러로 바꿨다.

| 모델 | 단계 | 호출 | 입력 토큰 | 출력 토큰 | 추정 비용(USD) |
|---|---|---:|---:|---:|---:|
| GPT-4o | 첫 응답 | 48 | 23,113 | 66 | $0.0584425 |
| GPT-4o | 재질의(증분) | 24 | 19,692 | 38 | $0.0496100 |
| GPT-4o | **합계** | 72 | 42,805 | 104 | **$0.1080525** |
| Haiku 4.5 | 첫 응답 | 48 | 12,718 | 282 | $0.0141280 |
| Haiku 4.5 | 재질의(증분) | 24 | 28,236 | 128 | $0.0288760 |
| Haiku 4.5 | **합계** | 72 | 40,954 | 410 | **$0.0430040** |

- 두 모델 지출 추정 합계는 **$0.1510565**이며 합산 상한 $0.50 안이다.
- 첫 응답 비용 대비 증분 비용: GPT-4o 약 0.849배, Haiku 약 2.044배.
- 순회복 1건당 증분 비용: GPT-4o $0.0496100 ÷ 17 ≈ $0.00292, Haiku $0.0288760 ÷ 16 ≈ $0.00180.
- GPT-4o에서 첫 응답이 이미 맞았던 재질의 7건의 비용은 $0.0144650다(sum 6건 $0.0123950, max q037 1건 $0.0020700).
- 영구 예약액(지출이 아닌 상한 관리용): GPT-4o $0.2988, Haiku $0.1584, 합계 $0.4572(실험 전체 예약 상한 $0.4572). GPT-4o 사전 추정은 $0.17178였다.

## 오프라인 재채점

저장소 루트에서 실행한다. 네트워크, 자격 증명, 유료 호출이 필요 없다. `--out` 경로가 이미 있으면 덮어쓰지 않고 실패하므로 새 경로를 준다.

```
python -B research/tools/b7-verify.py --manifest research/results/b7-original-requery/manifest.json --gold research/results/b7-original-requery/ledger-gold.json --views research/results/b7-original-requery/views.jsonl --journal research/results/b7-original-requery/journal.jsonl --provider openai --out rescored-openai.json
```

```
python -B research/tools/b7-verify.py --manifest research/results/b7-original-requery/manifest.json --gold research/results/b7-original-requery/ledger-gold.json --views research/results/b7-original-requery/views.jsonl --journal research/results/b7-original-requery/journal.jsonl --provider anthropic --out rescored-anthropic.json
```

출력은 각각 [openai-scored.json](openai-scored.json), [anthropic-scored.json](anthropic-scored.json)과 같아야 한다.

## 한계

- 영어 합성 문서 24장, 질문 48개의 파일럿이다. 템플릿이 반복되고 질문 문법, 프롬프트, 선택기(pruning) 한계가 고정돼 있어 일반화된 효과를 추정하지 않는다.
- 48개 첫 view가 모두 crop이어서 처음부터 원본을 보내는 경로(선택 창 없음)는 관찰되지 않았다.
- OCR 전처리가 이전 연구와 다르다.
- 응답은 한 번씩만 받아 반복 실행 간 변동은 측정하지 않았다.
- 이미 끝난 유료 호출은 반복하지 않았다.

## 검증 기록

### 부분 마일스톤 당시(GPT-4o, 이번에 새로 통과를 주장하는 항목이 아님)

- 오프라인 채점으로 GPT-4o 수치 재현.
- 실제 view 검증 테스트 21개 통과.
- 대상 테스트: fixture 3개 OK, hosted 6개 통과·실패 0. `diff --check` 깨끗함.
- manifest, 이미지 경로, 반복 view 검증 통과(두 번의 view 캡처가 바이트 단위로 같음).
- 루트 전체 게이트 baseline/pre: build, typecheck, smoke, validate, benchmark 모두 exit 0, test 4640 passed / 5 skipped.
- 독립 Opus 점검: GPT 결과와 부분 Draft에 PASS(blocker 0, major 0, minor 1, note 3). minor는 역할 귀속 명시였고 반영했다.

### 이번 이어하기

- 사전 점검 HTTP 200, 이미지 digest 72개 일치, journal 앞부분 바이트 동일, GPT-4o 채점 변화는 `inputSha256.journal`뿐임을 확인했다.
- Claude Opus 5.5 (`claude-opus-5-5`)가 오프라인 검산을 직접 실행해 PASS로 판정했다. 지적은 blocker 0, major 0, minor 1, note 3이었다. Sonnet 실제 모델을 명시하고 q044 설명을 다듬었으며 원장에서 사례와 비용 세부값을 확인했다.
- 독립 검산에서 문항별 정오, 원장 288개 이벤트, 유효 응답 144개, 모델별 비용이 일치했다. 두 모델을 오프라인 재채점해 저장된 결과와 바이트 단위로 대조했다.
- 검증은 Python 채점 fixture 3개, B7 대상 테스트 27개, 연구 전체 160개, 제품 4,640개 통과·5개 건너뜀이었다. 빌드, 타입 검사, MCP 스모크 테스트, 플러그인 검증, 벤치마크가 모두 종료 코드 0을 반환했다.

**제품 코드와 제품 정책은 변경하지 않았다.**

## 역할 분담

- **원 세션:** 사용자의 역할 명확화 이전에는 GPT-6.2 Astra가 생성기와 유료 실행기를 설계·작성했고, GPT-6.2 Sol이 첫 view 실행을 준비했으며, Claude Sonnet 5.5가 독립 검증기를 맡았다. 명확화 이후에는 Claude Code Opus가 채점, 검증, 결과 문서와 Draft PR을 주도했고, 최종 검토는 Astra 담당으로 정했다.
- **이번 이어하기:** primary가 실행과 검증을 맡았다. Claude Sonnet 5.5 (`claude-sonnet-5-5`)가 README, 핸드오프, PR 본문 초안을 작성했고, Sol이 ledger/정답을 독립 분석했다.
