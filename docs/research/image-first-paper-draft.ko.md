# 에이전트 작업 흐름을 위한 원본 보존형 멀티모달 컨텍스트 최적화: 공급자 청구 토큰과 정확도의 실측

**Source-preserving multimodal context optimization for agent workflows: measuring provider-billed tokens and accuracy**

## 국문요약

에이전트 세션은 누적된 텍스트와 이미지를 다시 전송한다. 문맥을 줄이는 손실 요약(compact)은 앞선 증거를 잃을 수 있다. 원본을 외부에 보존하고 출처와 함께 필요한 부분을 발췌하는 방식으로 compact를 보완해, 세 실험에서 공급자 청구 토큰과 정확도를 측정했다. 실험 1에서 GPT-4o의 detail high 이미지 토큰은 66개 사례 모두 공개 회계식과 일치했다. 단일 질의 실험 2에서 영역 선택과 조건부 원본 재요청(D)은 배정 원본(A) 대비 입력 토큰을 GPT-4o 23.0%, Haiku 4.5 43.8% 줄였으나 두 모델 모두 정확도 비열등성을 입증하지 못했다. 실험 3의 사전 등록 held-out 세션에서 GPT-4o의 늦은 회상은 compact 모사 단독(S1) 13.9%, 발췌·compact 결합(S3) 81.9%, 전체 유지(S0) 93.1%였다. S3이 S1보다 높다는 가설은 GPT-4o에서만 지지됐다. 발췌 단독(S2)과 S0의 세션 정확도 차이(S2−S0)는 GPT-4o −4.7%p(세션 쌍 부트스트랩 95% 신뢰구간 −8.9~−0.5), Haiku 4.5 −13.0%p(−17.2~−8.3)였다. 두 모델 모두 비열등성을 입증하지 못했고, Haiku의 구간 전체가 사전 기준 −5%p 아래였다. GPT-4o에서 S2의 S0 대비 비용 절감률은 정가 28.5%에서 캐시 반영 시 9.1%로 줄었다. Haiku에서 S2는 두 가격 기준 모두 S0보다 비쌌다. 고정 실행 순서와 도구 왕복, Haiku의 조건별 출력 상한 때문에 회상·비용 차이의 원인을 분리하기 어렵다. 결과는 두 모델과 실험 조건에 한정된다. [출처: `research/results/rq1-sweep-001/README.md:29`, `research/results/exp2-heldout/README.md:28-29`, `research/results/s3-heldout/gpt4o/analysis.md:11-14,24`, `research/results/s3-heldout/haiku/analysis.md:11-14`, `research/results/s3-heldout/README.md:28,37,44`, `research/plans/2026-11-20-r04-output-budget-design.md` §9, `research/plans/2026-11-22-r06-order-cache-design.md` §11, E3-5–E3-14]

**주제어:** 멀티모달 컨텍스트, 원본 보존, 에이전트 세션, 청구 토큰, 정확도

## English Abstract

Agent sessions retransmit accumulated text and images. Lossy compaction can discard earlier evidence. We preserve sources outside the context and retrieve excerpts with provenance. Three experiments measured provider-billed tokens and accuracy. In experiment 1, billed GPT-4o image tokens at high detail matched the published rule in all 66 cases. In experiment 2 (single queries), region selection with conditional re-request of the original (D) reduced input tokens relative to the assigned original (A) by 23.0% for GPT-4o and 43.8% for Haiku 4.5. Neither model met the accuracy non-inferiority criterion. In the preregistered held-out sessions of experiment 3, GPT-4o late recall was 13.9% with simulated compaction (S1), 81.9% with retrieval plus compaction (S3), and 93.1% with full retention (S0). Only GPT-4o supported the hypothesis that S3 exceeds S1. For retrieval alone versus full retention (S2−S0), paired session accuracy differences were −4.7 percentage points for GPT-4o (95% bootstrap CI −8.9 to −0.5) and −13.0 for Haiku 4.5 (−17.2 to −8.3). Neither established non-inferiority. The entire Haiku interval lay below the prespecified −5-point margin. GPT-4o savings with S2 versus S0 fell from 28.5% at list prices to 9.1% with caching. Haiku S2 cost more than S0 under both price calculations. The fixed condition order, tool round trips, and differing output caps across Haiku conditions limit causal interpretation of recall and cost differences. Results apply to these models and conditions. [Sources: `research/results/rq1-sweep-001/README.md:29`, `research/results/exp2-heldout/README.md:28-29`, `research/results/s3-heldout/gpt4o/analysis.md:11-14,24`, `research/results/s3-heldout/haiku/analysis.md:11-14`, `research/results/s3-heldout/README.md:28,37,44`, `research/plans/2026-11-20-r04-output-budget-design.md` §9, `research/plans/2026-11-22-r06-order-cache-design.md` §11, E3-5–E3-14]

**Keywords:** multimodal context, source preservation, agent sessions, billed tokens, accuracy

## I. 서론: 문제와 경계

에이전트 세션에는 텍스트와 이미지가 누적되며 다음 요청에 다시 전송된다. compact는 손실 요약으로 누적 문맥을 줄이지만 앞선 증거를 잃을 수 있다. 원본을 외부에 두고 필요한 증거를 출처와 함께 발췌하는 구조는 compact를 보완한다. 원본 보존·재조회 컨텍스트 관리는 텍스트 에이전트의 DTOC [1] 및 ACM [2]에서 제안되었다. 본 연구는 이를 이미지 입력과 공급자 청구 토큰으로 확장하고, compact와의 관계를 사전 등록 실험으로 측정한다.

이미지는 문서 질의응답, 차트 해석, 앱 화면 이해에서 답의 근거를 직접 담는다 [3]–[6]. 파일 바이트가 줄었다는 사실만으로 입력 최적화가 안전하다고 결론지을 수 없다. 질문에 맞춘 축소가 답을 결정하는 증거를 지울 수 있다.

본 제안은 질문과 이미지의 제한된 신호를 이용해 후보 영역을 선택하고 고정된 출력 변환을 적용한다. 단일 질의에서 `UNREADABLE` 표지가 있으면 같은 배정 variant를 최대 한 번 다시 요청한다. 소프트웨어 아티팩트(경로·해시·변환 이력)와 시각적 손상 아티팩트(축소·재인코딩·잘림으로 변한 픽셀)를 구분한다. 현재 제품에는 호출자가 영역을 정하는 `crop_image_artifact`와 전체 개요 `overview_image_artifact`가 있으나, 이 실험은 연구용 OCR 선택기 경로를 평가했으며 제품 이미지 도구를 평가하지 않았다.

범위는 텍스트와 정적 이미지이며 영상은 후속 연구로 남긴다. 현재 제품은 입력 검증·해시·치수 추적과 호출자 지정 crop·전체 개요를 제공하나 영구 원본 보관이나 OCR 결합기는 제공하지 않는다. 구체적인 프로필과 한계는 [입력 계약](../image-artifacts.md)에 기록한다. 새 crop·pruning 알고리즘의 우월성이나 최초 평가를 주장하지 않는다.

**RQ1.** 클라이언트 변환(resize, JPEG 재인코딩, crop)은 공급자별 청구 이미지 토큰을 어떻게 바꾸는가? **RQ2.** 단일 질의에서 질의 인식 발췌와 판독 불가 기반 원본 재요청은 정확도를 유지하며 토큰을 줄이는가? **RQ3.** 다중 턴 세션에서 원본 보존 발췌는 전체 유지 및 compact 단독과 비교해 누적 청구 토큰, 과제 정확도와 늦은 회상을 어떻게 바꾸는가?

**C1 — 측정.** GPT-4o와 Claude Haiku 4.5의 이미지 청구 토큰을 클라이언트 변환별로 측정하고 공개 회계식과 대조한다.

**C2 — 시스템.** 텍스트 에이전트에서 제안된 원본 보존·재조회 구조 [1], [2]를 이미지 입력으로 확장하는 MCP 플러그인 설계다. 이미지는 원래 해상도 영역 crop, 저해상도 전체 썸네일, 원본 재요청으로 다룬다. 영역은 호출자가 정하며, 실험에서는 OCR 기반 질의 인식 선택기를 호출자로 사용한다. 텍스트는 LLM 없이 원문 줄과 출처를 붙여 발췌한다. 이미지 확장 설계와 현재 제품의 구현 범위는 III장에서 구분한다.

**C3 — 세션 평가.** 다중 턴 세션에서 전체 유지, compact 모사, 원본 보존 발췌, 그 조합을 사전 등록 held-out으로 비교한다. 비용은 두 공급자의 청구 토큰으로 정가와 캐시 반영을 나눠 잰다.

**C4 — 경계와 부정적 결과.** 사전 등록 비열등성은 입증되지 않았고, 고정 순서로 실행한 세션에서 발췌 단독(S2)의 전체 유지(S0) 대비 비용 절감은 GPT-4o에서 캐시를 반영하면 9.1%로 줄었으며, Haiku에서는 S2의 캐시 반영 비용이 S0보다 높았다. 실험 2에서 두 모델의 정확도 차이 구간은 비열등성 기준 −5%p를 가로질렀다. 또한 이 결과는 원본 재요청의 안전성이나 모든 공급자에서의 비용 절감을 뜻하지 않는다. [출처: `research/results/exp2-heldout/README.md:28-29`, `research/results/s3-heldout/README.md:25-37`, E2-7–E2-11, E3-5–E3-8]

사전 등록한 단일 질의 실험과 세션 실험에서 이 설계를 평가한 결과는 V·VI장과 두 결과 부록에 보고한다.

## II. 관련 연구와 제안의 위치

DocVQA·TextVQA·ChartQA·ScreenQA [3]–[6]는 문서·문자·차트·화면의 픽셀 증거를 평가한다. QuietPrune·Rethinking Token Reduction [7], [8]은 모델 내부 축소이고, LLMLingua·RECOMP [9], [10]는 텍스트 압축이다. DTOC·ACM [1], [2]은 외부 원본 보존·재조회의 선행 연구이며, The Complexity Trap·Screenshots or Tools?·HiconAgent [11]–[13]는 관측 축소를 다룬다. 본 연구는 원본 보존을 새 원리로 주장하지 않고 공급자 API 앞단 crop·썸네일·재요청과 청구 비용을 측정한다.

표 1. 관련 연구와 본 연구의 개입 위치 비교.

| 연구 | 매체 | 개입 위치 | 평가 단위 | 경계 |
|---|---|---|---|---|
| [7], [8] 시각 토큰 축소 | 이미지·텍스트 | 모델 내부 | 시각 질의 | 외부 변환·과금과 별개 |
| [9], [10] 텍스트 압축 | 텍스트 | API 앞단 | 프롬프트·검색 | 문장 선택 |
| [1], [2] DTOC·ACM | 텍스트 | 외부 저장·관리 | 에이전트 세션 | 원본 재조회 선행 연구 |
| [11] 관측 마스킹 | 텍스트 | 컨텍스트 관리 | 에이전트 세션 | 요약 대비 관측 마스킹 |
| [12] GUI–MCP 에이전트 | 이미지·텍스트 | 관측 규칙·RL | GUI–MCP 과제 | 제거 이미지 재조회와 구분 |
| [13] HiconAgent | 이미지·텍스트 | 내부 토큰 제거·정책 | GUI 과제 | 제거 이미지 재조회와 구분 |
| 본 연구: 원본 보존 발췌 | 텍스트·이미지 | 공급자 API 앞단 | 단일 질의·세션 | crop·썸네일·재요청·청구 비용 |

파일 바이트·내부 연산량 감소와 공급자 청구 토큰 감소는 다르므로 공개 회계식·실제 사용량·캐시·재요청 비용을 함께 계산한다.

## III. 제안 방법

### 3.1 원본 보존 인터페이스

실험 하네스는 원문 전체 대신 아티팩트 카드(ID·종류·제목·크기)를 전달하고 필요한 증거를 ID로 조회한다. 제품의 `index_artifact`는 ID·경로·해시·바이트 수·줄 수·라벨 메타데이터를 반환한다. `query_artifact`는 LLM 없이 원문 줄과 줄 번호·해시를 반환하며, 실험의 `query_text_artifact`가 실제 MCP 도구를 호출한다.

이미지 확장 설계의 `query_image_artifact`는 호출자가 정한 영역 crop과 전체 썸네일을 반환하고 원본 해시·좌표로 출처를 연결한다. `get_original_image`는 ID에 해당하는 원본을 요청한다. 이 두 도구는 제품 MCP에 구현되지 않았으며 연구용 하네스가 모사한다. 실험에서는 OCR 선택기를 호출자로 사용한다. 현재 제품의 `crop_image_artifact`는 호출자가 영역을 제공하는 도구이고, `overview_image_artifact`의 전체 개요는 연구 하네스 썸네일(sharp lanczos3)과 리샘플링이 달라 픽셀·측정이 호환되지 않는다. 두 도구 모두 이 실험의 평가 대상이 아니다. [출처: `docs/image-artifacts.md` MCP crop use·MCP overview use]

compact 요약에는 아티팩트 ID를 남긴다. 이는 실험 하네스의 지시이며 제품 compact 내부 동작이나 영구 원본 보관 기능을 구현했다는 뜻이 아니다. 이미지 입력 검증·원본 추적과 아래 연구 평가 경로를 구분한다.

### 3.2 이미지 선택과 재요청

선택기는 질문과 배정된 픽셀의 OCR 신호만 사용한다. 숨은 정답·gold evidence와 손상 조건의 canonical clean 이미지는 제공하지 않는다. family 안의 변형과 near-duplicate를 교차 split하지 않는다. 선택기는 영역만 정하며 출력 형식이나 quality를 고르지 않는다. 활성 출력은 긴 변 1536 이하 downscale(확대 없음) 뒤 JPEG quality 75다. crop을 사용하는 arm은 crop 뒤 같은 변환을 적용한다. 연구 encoder 출력은 4:4:4 baseline이지만 APP0 JFIF가 없어 목표 프로필 `jpeg-ycbcr8-baseline-444-v1`을 충족하지 않았다. 목표 프로필은 실행 조건이 아니었고 연구 경로는 제품 검증기를 거치지 않았으므로 전송 바이트와 결과는 바뀌지 않는다. 실험 2가 전송한 JPEG(648슬롯, 고유 458개)는 현재 제품의 기본 strict 검증에서 458/458 거부되고(APP0 부재) 이후 추가된 opt-in 프로필 `jpeg-ycbcr8-tolerant-v1`에서는 458/458 통과한다. 원본을 보존하지 않은 실험 1의 JPEG 7개는 이 분모에 넣지 않았다. [출처: `research/results/p612/2026-11-02.json`, `research/results/r08-parity/jpeg-summary.json`, `docs/research/r08-research-product-parity.md` §3] 세부 입력·변환 규칙은 [프로토콜](./image-first-evaluation-protocol.md)에 둔다.

선택기는 `selectWindow`, OCR은 `tesseract.js 5.1.1`이며 실험 2 하네스·분석은 held-out 호출 전에 동결했다. 연구 경로의 sharp 0.35.4/libvips 8.18.6과 제품 jpeg-js probe를 구분한다. 제품 probe의 확인을 연구 encoder의 출력 적합성으로 옮기지 않는다. [출처: `research/src/selector.mjs:81`, `research/package.json:21`, `research/results/exp2-heldout/README.md:5`, `research/plans/2026-10-18-task38-number-sheet.md` §6, E2-1]

실험 2의 C·D와 실험 3의 S2·S3은 같은 `selectWindow` 규칙을 쓴다. 요약하면 다음과 같다(좌표는 원본 픽셀, h는 줄 높이).

```text
selectWindow(OCR 줄 목록, 질문, W, H)
  K ← 질문 토큰 중 길이 3 이상, 불용어·yes·off 제외
  각 줄의 점수 ← 줄 단어와 일치하는 K의 개수 (4자 이상은 앞부분 일치도 허용)
  best ← 점수가 가장 높은 줄. 점수가 같으면 OCR confidence가 높은 줄
  모든 점수가 0이면 → 미발견 반환
  anchor ← best 줄에서 키워드와 일치한 단어들의 경계 상자 (없으면 줄 전체)
  h ← max(8, best 줄 높이)
  축 행(단어 8개 이상, 평균 길이 4 이하, anchor 폭 < 줄 폭의 25%)이면
      열 창: 가로 anchor 중심 ± max(1.5 × anchor 폭, 3h), 세로 anchor 위 0.75H ~ anchor 아래 6h
  그렇지 않으면
      행 창: 가로 줄 왼쪽 − 4h ~ 줄 오른쪽 + 8h, 세로 줄 위 − 3h ~ 줄 아래 + 6h
  창을 가운데 기준으로 최소 256 × 128까지 넓힌 뒤 이미지 경계로 자른다
```

OCR confidence는 동점 처리에만 쓰며 신뢰도 임계값은 없다. 미발견이면 실험 2의 C·D는 B와 같은 전체 1536/q75 변환을, 실험 3은 썸네일 없이 전체 arm 변환 이미지를 쓴다. 이 의사코드는 실험 경로의 규칙을 기술한 것이며 일반 crop 알고리즘으로서의 우월성을 뜻하지 않는다. [출처: `research/src/selector.mjs:13,35-41,79-112`, `research/src/variants.mjs:85-94`, `research/src/session-harness.mjs:166-167`]

사전 OCR guard는 없으며 첫 응답의 대소문자 구분 없는 `UNREADABLE` substring만 검사한다. 표지가 있으면 같은 배정 variant를 변환 없이 최대 한 번 재요청한다. 손상 조건에서 원본 재요청은 손상된 입력으로 돌아갈 뿐 숨은 clean 이미지를 복구하지 않는다. 응답·실제 variant·crop 경계·변환 이력을 기록하며 재요청이 가독성을 보장한다고 해석하지 않는다.

### 3.3 비용과 관측

파일 바이트, 전처리·선택 지연, 공급자 사용량, 오류·timeout을 분리 계측한다. 사용량이 없으면 0이 아니라 unknown으로 남긴다. 정가와 캐시 반영 비용을 함께 계산하고 회계식과 실제 사용량을 구분한다. 원본 보존·경로 안전성·manifest 완전성은 모델 정확도와 별도로 확인한다.

## IV. 공급자 회계와 실험 1

공식 문서의 예제 치수 회계는 gpt-4o-2024-11-20 [14], [15] (비교 대상), gpt-5.6-sol [14], [16] (별도 회계 계열의 대조), claude-haiku-4-5-20251001 [17]–[19] (비교 대상), claude-sonnet-5-5 [17], [18], [20] (별도 회계 계열의 대조), gemini-3.8-flash [21]–[24] (비교 대상)를 다룬다. 이 값은 공개 회계식의 산술이며 실제 사용량·실측 절감률·파일럿 모델 선정·청구액이 아니다. `gemini-3.8-flash`의 명목 budget 비교는 Δ=0이지만 실제 사용량은 unknown이고 [21]–[24], GPT-5.6 Sol의 거부는 자동 축소가 아니다 [14], [16]. 상세 계산은 [계산 예제와 상세 근거](./image-token-cost-models.md)에 둔다.

실험 1은 GPT-4o와 Claude Haiku 4.5의 변환 입력 사용량을 공개 회계식과 대조했다. 전체 66장은 49개 격자 측정, 10개 경계 사례, 7개 JPEG q75 재전송으로 구성됐고 그림 1에는 대표 종횡비의 격자점 28개만 표시했다. GPT-4o detail high는 66/66에서 예측과 일치했고, Haiku는 단일 이미지 요청에서 예측보다 3토큰 많았다. PNG와 JPEG q75의 7개 재전송 쌍은 두 공급자에서 같았다. [출처: `research/results/rq1-sweep-001/README.md:8-11,29-35`, `research/figures/README.md:30,36-46`, R1-2–R1-8]

![그림 1. 긴 변과 종횡비에 따른 청구 이미지 토큰](../../research/figures/fig1_rq1_billed_tokens.png)

그림 1. GPT-4o와 Haiku 4.5의 공급자 청구 이미지 토큰 실측. [출처: `research/figures/README.md:36-46`]

## V. 실험 2: 단일 질의

실험 2는 사전 등록한 36개 held-out family에 clean, JPEG q50, 1024 축소, 1024 축소+JPEG 조건을 적용했다. A는 배정 원본, B는 전체 1536/q75 변환, C는 OCR 영역 선택, D는 C와 같은 입력으로 따로 첫 호출을 하고 응답에 `UNREADABLE`이 있으면 원본을 한 번 재요청하며, E는 정답 영역 진단이다. D는 두 호출 사용량을 합산한다. held-out 호출 전 개정 1에서 D 정의와 primary를 D−A로 고정했다. D′는 개정 전 규칙의 탐색 결과다. 상세 설계는 [프로토콜](./image-first-evaluation-protocol.md)에, 짝별 정답 수와 조건별 결과는 [별첨 「실험 2 결과표」](https://github.com/kimcheolhui9846/token-context-optimizer/blob/8867a806f005ffcde8137fc0b454ef5d8ded251b/docs/research/2026-10-16-experiment2-results.md#L66-L87)에 제시한다. [출처: `research/results/exp2-heldout/README.md:7-17,36-41`, `research/plans/2026-10-16-experiment2-preregistration-draft.md:79-104`, E2-1–E2-9]

표 2. 실험 2 사전 등록 가설 판정. 괄호는 family 단위 짝 bootstrap 95% CI다. 토큰은 재요청을 포함한 질의당 평균 총 입력 토큰이다. [출처: `research/results/exp2-heldout/gpt4o/exp2-analysis.md:7-9`, `research/results/exp2-heldout/haiku/exp2-analysis.md:7-9`, E2-7–E2-9]

| 가설 | GPT-4o | Haiku 4.5 | 판정 |
|---|---:|---:|---|
| H1: D−A, 하한 > −5%p이고 D 토큰 < A | −6.9%p [−15.3, 0.7], 635 < 824 | −4.2%p [−13.2, 3.5], 765 < 1,361 | 지지 안 됨 |
| H2: D−C | +6.3%p [1.4, 12.5] | +9.0%p [2.8, 16.7] | 기술 통계 |
| H3: C−B | −11.8%p [−22.9, −2.1] | −13.9%p [−25.0, −3.5] | 기술 통계 |

두 모델 모두 H1의 비열등성 기준을 충족하지 못했다. 조건별 기술 통계에서 clean과 JPEG q50의 A·D 정확도는 모두 88.9%였다. clean과 JPEG q50에서 두 모델의 A와 D는 각 조건에서 모두 32/36개를 맞혔지만, 같은 질문을 짝지으면 A만 맞힌 경우와 D만 맞힌 경우가 각각 2개였다. 36개 원천의 네 조건을 합친 모델별 144쌍에서 A만 정답인 경우와 D만 정답인 경우는 각각 GPT-4o 14쌍과 4쌍, Haiku 4.5 11쌍과 5쌍이었다. 1024 축소에서 정답 수(A→D)는 GPT-4o 33/36→27/36, Haiku 4.5 27/36→25/36이었다. 네 조건을 합친 D의 질의당 입력 토큰은 A보다 각각 23.0%, 43.8% 적었다. 네 조건 전체에서 모델별 144질의 중 재요청은 각각 11건과 16건이었고, 그중 정답은 9/11과 13/16이었다. D 최종 오답 중 재요청 없이 끝난 비율은 각각 29/31, 30/33이었다. D′와 레이아웃별 탐색 결과는 부록에 제시한다. [출처: `research/results/exp2-heldout/README.md:28-29,47-50,59-66,74-83`, `research/results/exp2-heldout/{gpt4o,haiku}/graded.jsonl`, E2-10–E2-11, E2-18–E2-30]

![그림 2. 실험 2 held-out arm별 정확도와 재요청을 포함한 질의당 평균 총 입력 토큰](../../research/figures/exp2/heldout/fig5_exp2_accuracy_vs_tokens.png)

그림 2. 실험 2 held-out에서 각 표식의 가로축 값은 재요청을 포함한 질의당 평균 총 입력 토큰(Mean total input tokens per query (including re-requests)), 세로축 값은 콘텐츠 일치 기준 family 평균 정확도(%)다. D는 첫 호출과 재요청 호출의 입력 토큰을 질의마다 합산한다. GPT-4o D는 91,438토큰 ÷ 144개 질의 = 635, Haiku 4.5 D는 110,139토큰 ÷ 144개 질의 = 765이며, API 호출 수(155·160회)로 나눈 호출당 값(590·688)과 다르다. A·B와 D·D′는 가로축 값이 같거나 가까워 표식이 겹칠 수 있다. 괄호 안은 각 표식의 (토큰 수, 정확도)다. D′는 개정 전 규칙을 적용한 탐색 결과다. GPT-4o A (824, 85.4%), B (824, 84.0%), C (572, 72.2%), D (635, 78.5%), E (374, 89.6%), D′ (629, 79.2%). Haiku 4.5 A (1,361, 81.3%), B (1,361, 81.9%), C (621, 68.1%), D (765, 77.1%), E (129, 82.6%), D′ (765, 76.4%). 오차 막대는 각 arm의 정확도에 대한 기술 통계용 family bootstrap 95% 구간이다. 사전 등록 가설에 사용한 arm 간 짝비교와 차이의 95% 구간은 표 2에 제시한다. [출처: `research/figures/exp2/README.md:16-26`, `research/results/exp2-heldout/{gpt4o,haiku}/graded.jsonl`, `research/src/run.mjs:268`, `research/results/paper-review-fixes/README.md`, [GPT-4o 분석](../../research/results/exp2-heldout/gpt4o/exp2-analysis.md), [Haiku 4.5 분석](../../research/results/exp2-heldout/haiku/exp2-analysis.md)]

## VI. 실험 3: 에이전트 세션

### 6.1 프로토콜과 재현 경로

세 템플릿의 8턴 고정 대본과 24 held-out 세션의 설계는 [실험 3 프로토콜](./2026-10-15-experiment3-protocol.md)에, 결과는 [결과 부록](./2026-10-15-experiment3-results.md)에 둔다. 재현에는 실행 당시 작업 트리의 번들을 사용한다. 당시 텍스트 도구는 최고점 줄 주변 한 구간만 반환했으며, 다중 반환으로 바뀐 현재 제품 번들로 재실행한 결과는 동일 재현이 아니다(고정 규칙 질의의 비교는 VII장). [출처: `research/results/s3-heldout/README.md:3-19`, `docs/research/2026-10-15-experiment3-protocol.md:68-77`, E3-1–E3-4]

### 6.2 조건과 측정

S0은 전체 유지, S1은 compact 모사, S2는 원본 보존 발췌, S3는 발췌+compact, S4는 1536/q75 축소 유지다. S1·S3은 턴 3·6 뒤 고정 일정으로 요약한다. S2·S3의 이미지 조회는 OCR 영역 crop과 전체 썸네일을 반환하며, 영역 미발견 시에는 썸네일 없이 전체 arm 변환 이미지를 반환한다. `UNREADABLE` 응답에는 그 턴에 제시했거나 마지막으로 조회한 이미지 원본을 최대 한 번 자동 제공한다. 도구 왕복과 compact 호출도 누적 사용량에 포함한다. [출처: `docs/research/2026-10-15-experiment3-protocol.md:26-38,52`, E3-1]

출력 한도는 공급자와 조건에 따라 다르다. GPT-4o는 일반 답변·도구 왕복·자동 원본 호출이 모두 `max_tokens` 60이다. Haiku 4.5는 S0·S1·S4의 답변이 60이고, 도구를 쓰는 S2·S3에서는 모든 응답 호출에 512를 준다. 개발 실행에서 Haiku가 도구 호출 앞에 짧은 서두를 쓰다 60토큰에서 도구 입력이 잘렸기 때문이며, 값만 답하라는 지시는 같다. compact 요약 호출은 두 공급자 모두 400이고 요약 지시는 250단어 이하다. 한 턴의 도구 왕복은 최대 3회이며 그 뒤 호출은 도구 없이 답한다. [출처: `research/src/session-harness.mjs:28-29,80,142-144,211`, `research/src/session-anthropic.mjs:17-20,52,134`, `research/results/s3-heldout/{gpt4o,haiku}/config.json`]

두 공급자 모두 24세션 각각에서 S0→S1→S2→S3→S4 순서로 실행했다. 조건 사이에 캐시를 초기화하거나 순서를 상쇄하지 않았다. [출처: `research/src/session-harness.mjs:19,238-239`, `research/results/s3-heldout/{gpt4o,haiku}/calls.jsonl`, `research/results/paper-review-fixes/README.md`]

### 6.3 분할과 지표

주 분석은 GPT-4o, 보조 분석은 Haiku 4.5다. 기존·새 레이아웃은 각각 12세션이며 주 지표는 세션 평균 내용 정확도다. 내용 정확도는 content-match 채점이다. 숫자 정답은 답변 안에 같은 수가 단독으로 있으면 맞음이다. yes/no·on/off는 그 단어가 있고 반대 단어가 없으면 맞음이다. 월은 정규화한 답변이 약어나 전체 이름과 같으면 맞음이다. 그 밖의 문자열은 정규화한 답변에 정답이 포함되면 맞음이다. 이 지표는 답에 정답 값이 들어 있는지를 볼 뿐 답변의 완결성이나 과제 완수를 평가하지 않는다. 설명이 붙거나 문장이 끝나지 않은 답변도 정답 값을 포함하면 맞음으로 세며, 이 한계는 [결과 부록](./2026-10-15-experiment3-results.md)에 적었다. 채점 함수는 하네스와 함께 동결했고 사후에 바꾸지 않았다. [출처: `research/src/session-score.mjs:1-21`, `docs/research/2026-10-15-experiment3-results.md:90`] 늦은 회상은 턴 6–8의 정확도다. 세션 단위 짝 bootstrap은 10,000회, 기준 seed `20261015`, percentile 95%로 고정했고 가설별 스트림은 프로토콜에 둔다. 실패·timeout은 오답, `not_started`는 별도로 보고하며 세션을 제외하지 않는다. 미실행이 있으면 완료 연구로 보고하지 않는다. 이번 실행은 실패·미실행이 없었다. [출처: `research/results/s3-heldout/README.md:7-19`, `docs/research/2026-10-15-experiment3-protocol.md:26,48,52-56`, E3-2–E3-4]

### 6.4 결과

가격과 캐시 배율은 2026-10-18 확인한 공급자 공개 가격표를 따른다 [25], [26]. GPT-4o는 캐시 입력 읽기 0.5배, Haiku 4.5는 5분 캐시 쓰기 1.25배와 읽기 0.1배를 적용했다. 가격표에는 `gpt-4o-2024-11-20` 스냅샷의 별도 행이 없어 같은 `gpt-4o` 행을 적용했다. [출처: `research/results/s3-heldout/README.md:50-54`, `research/plans/2026-10-18-task38-number-sheet.md` §4, C-1–C-2]

표 3. 실험 3 가설 판정과 S0–S3 세션당 비용(USD) 패널. 괄호는 세션 단위 짝 bootstrap 95% CI다. Haiku 4.5에서 H4는 형식상 성립하지만 S2 비용은 S0보다 높다. 절감률은 반올림 전 세션 평균 비용으로 계산했다. 비용 패널의 S1·S3 행과 S0 대비 비율은 기존 결과의 기술 통계이며 사전 등록 가설·검정이 아니다. 모든 세션을 S0→S4 고정 순서로 실행했고 Haiku 4.5 S2·S3의 응답 상한은 512다(VII장). [출처: `research/results/s3-heldout/gpt4o/analysis.md:9-14`, `research/results/s3-heldout/haiku/analysis.md:9-14`, `research/results/s3-heldout/README.md:23-37,42-48`, `research/results/s3-heldout/{gpt4o,haiku}/summary.json`, E3-5–E3-14]

| 가설 | GPT-4o | Haiku 4.5 | 판정 |
|---|---:|---:|---|
| H1: S2−S0 정확도 하한 > −5%p, 토큰 S2 < S0 | −4.7%p [−8.9, −0.5], 23,295 < 33,892 | −13.0%p [−17.2, −8.3], 56,696 > 46,143 | 지지 안 됨 |
| H2: S1−S0 늦은 회상 상한 < 0 | −79.2%p [−88.9, −69.4] | −20.8%p [−29.2, −12.5] | 지지 |
| H3: S3−S1 늦은 회상 하한 > 0 | +68.1%p [+58.3, +77.8] | +1.4%p [−15.3, +18.1] | GPT-4o 지지, Haiku 지지 안 됨 |
| H4: S2 캐시 절감률 < 정가 절감률(기술 통계) | 28.5% → 9.1% | −33.0% → −266.4% | 두 공급자 모두 성립 |

| 조건 | GPT-4o 정가 / 캐시 | GPT-4o 캐시 S0 대비 절감 | Haiku 정가 / 캐시 | Haiku 캐시 S0 대비 절감 |
|---|---:|---:|---:|---:|
| S0 전체 유지 | $0.0850 / $0.0518 | 기준 | $0.0464 / $0.0148 | 기준 |
| S1 compact 모사 (기술 통계) | $0.0430 / $0.0294 | 43.1% | $0.0268 / $0.0114 | 22.9% |
| S2 원본 보존 발췌 | $0.0608 / $0.0470 | 9.1% | $0.0617 / $0.0544 | −266.4% |
| S3 발췌+compact (기술 통계) | $0.0615 / $0.0499 | 3.5% | $0.0653 / $0.0553 | −272.8% |

GPT-4o의 S1 늦은 회상은 13.9%, S3은 81.9%였고 S0은 93.1%였다. S3은 S1보다 늦은 회상이 높지만 S0 수준을 회복하지는 못했다. 같은 조건의 기술 통계로 보면 GPT-4o S3의 전체 정확도는 83.9%, 캐시 반영 세션당 비용은 $0.0499로 S0 대비 3.5% 낮았다. 이 비용은 S1($0.0294, 43.1% 절감)과 S2($0.0470, 9.1% 절감)보다 높다. 초록과 H4의 9.1%는 S2의 값이며 S3의 값이 아니다. [출처: `research/results/s3-heldout/gpt4o/analysis.md:24`, `research/results/s3-heldout/gpt4o/summary.json`, `research/results/s3-heldout/README.md:42-48`, E3-6–E3-7] S2 정확도는 84.9%, S0은 89.6%였고 입력은 23,295 대 33,892토큰으로 31% 낮았다. [출처: `research/results/s3-heldout/gpt4o/analysis.md:20`, `research/results/s3-heldout/gpt4o/summary.md:7-11`, `research/results/s3-heldout/README.md:31`, E3-9–E3-14] Haiku에서는 S3이 S1보다 높다는 가설(H3)이 지지되지 않았고 S2 토큰·비용이 줄지 않았다. [출처: `research/results/s3-heldout/haiku/analysis.md:24`, `research/results/s3-heldout/README.md:31-37`]

GPT-4o의 발췌·compact 결합 관찰과 공급자 간 차이는 DTOC의 ablation 및 모델별 차이 [1]와 방향을 같이한다. 캐시를 반영한 비용 해석은 요약 시 캐시 재사용이 제한된다는 관측 마스킹 연구 [11]의 논의와 연결된다. 이 관측에는 Haiku 4.5의 출력 상한 차이와 고정 순서에서 기록상 추론되는 캐시 이월이 섞여 있다(VII장). 데이터·개입이 달라 동일 효과나 인과 검증으로 해석하지 않는다.

![그림 3. 실험 3 held-out 정확도와 입력 토큰](../../research/figures/fig2_heldout_accuracy_vs_tokens.png)

그림 3. held-out 24세션의 조건별 세션 평균 정확도와 세션당 평균 입력 토큰. 오차 막대는 기술 통계인 세션 bootstrap 95% 구간이다. [출처: `research/figures/README.md:48-52`]

![그림 4. 실험 3 held-out 늦은 회상](../../research/figures/fig3_heldout_late_recall.png)

그림 4. held-out 24세션의 조건별 늦은 회상 정확도. 오차 막대는 기술 통계인 세션 bootstrap 95% 구간이다. [출처: `research/figures/README.md:54-56`]

## VII. 논의와 한계

합성 이미지와 고정 대본은 실제 문서 다양성과 자율 에이전트 행동을 대표하지 않는다. 공급자별 모델·회계·캐시 조건의 차이로 결과를 다른 공급자에 일반화할 수 없다. compact는 공개 규칙의 모사이며 제품 내부 compact의 성능 평가가 아니다. 이탈과 표지 없는 오답 사례는 결과 부록에 둔다.

실험 3의 출력 한도 종료는 공급자와 조건에 따라 달랐다. Haiku 4.5 유효 호출에서 compact 요약이 400토큰 한도(`max_tokens`)로 끝난 것은 S1 48건 중 24건(50.0%; 턴 3 뒤 9건, 턴 6 뒤 15건), S3 48건 중 1건(2.1%; 턴 6 뒤)이다. S1 일반 답변도 192건 중 2건(턴 4)이 60토큰 한도로 끝났다. GPT-4o 유효 호출 1,453건(중단된 시도 1개의 호출 7건 제외)은 종료 사유(`finish_reason`)를 기록하지 않아 같은 분석을 할 수 없다. 기록된 완료 토큰으로는 GPT-4o 요약 96건이 모두 213토큰 이하라 400토큰 한도에 닿지 않았음을 알 수 있다. 반면 완료 토큰이 한도 60과 같은 GPT-4o 응답 호출(S2 18건, S3 22건)의 종료 사유는 판정할 수 없다. 요약 192개 중 층화 표본 24개를 두 모델 판정자(Claude Sonnet 5.5, GPT-6.2 Sol)가 각각 판정한 결과, 평가 가능한 22개는 모두 직전 답변의 목표 사실 하나를 보존했다(판정 일치 24/24, 평가 불가 2). 이는 요약당 사실 하나에 대한 결과이며, 사람 판정과 대조하지 않았고 판정자 중 하나가 수집 모델과 같은 공급자 계열이라 일치가 정확성의 독립 증명은 아니다. 늦은 회상 정답 값의 보존이나 전체 손실률은 대조하지 않았다. 따라서 한도 종료가 특정 정답의 소실이나 조건·공급자 간 정확도 차이를 얼마나 설명하는지는 알 수 없다. compact 조건의 결과에는 원본 조회나 모델 능력 외에 출력 예산과 요약 종료 상태가 함께 작용했을 수 있다. Haiku 4.5에서는 S2·S3(512)과 S0·S1·S4(60)의 답변 한도가 달랐다. 이처럼 도구 사용 경로의 출력 상한이 공급자와 조건에 따라 달랐으므로, 관측된 회상 차이에서 출력 예산과 검색 도구 각각의 인과 효과를 분리해 추정할 수 없다. 사전 등록 결과와 가설 판정은 바꾸지 않는다. [출처: `research/results/s3-heldout/{gpt4o,haiku}/calls.jsonl`, 각 `*.S1.json`·`*.S3.json`의 `turns[].summary`, `research/results/paper-review-fixes/README.md`, `research/results/r03-error-audit/README.md`, `research/plans/2026-11-20-r04-output-budget-design.md` §9]

캐시 반영 비용은 S0→S1→S2→S3→S4 고정 순서, 조건별 프롬프트 접두부, 실제 실행 간격에서 관측한 값이다. 캐시 초기화나 순서 상쇄가 없었으므로 다른 순서나 간격에 그대로 옮길 수 없다. 같은 시도의 앞선 요청으로는 만들 수 없는 캐시 읽기가 Haiku 4.5 S1 24/24 시도와 S3 5/24 시도, GPT-4o S1의 2턴 호출 14/24에서 관측됐다. 공급자는 읽은 캐시의 출처를 반환하지 않으므로, 이를 직전 조건(S1은 S0, 일부 Haiku S3은 S2)이 만든 캐시로 보는 것은 기록과 접두부 구조에서 추론한 것이다. 조건 순서·캐시 상태·시간 효과를 조건 효과와 분리할 수 없으므로 비용과 정확도의 조건 간 차이를 인과 효과로 해석하지 않으며, 순서 영향의 방향과 크기는 측정하지 않았다. [출처: `research/results/s3-heldout/{gpt4o,haiku}/calls.jsonl`, `research/plans/2026-11-22-r06-order-cache-design.md` §2.1·§3·§11]

실험 당시 텍스트 도구는 최고점 줄 하나 주변 한 구간을 반환했다. 고정 규칙 벤치에서는 식별자 질의의 동점 때문에 근거 줄을 놓쳤다. 이후 제품 개선(동점 구간 기본 최대 5개와 `moreMatches`) 뒤에도 고정 규칙 질의 231개를 같은 런타임에서 실험 당시 번들과 비교하면 현재 제품의 첫 발췌는 231/231 같았고, 차이는 entity 동점 11건에 더해진 두 번째 발췌다. held-out entity 질의의 근거 줄 포함은 첫 발췌 기준 20/24로 같고, 반환된 어느 발췌든 기준으로는 20/24에서 24/24가 됐다. 이는 발췌 출력의 값이며 모델 정확도가 아니다. 모델이 실제로 보낸 세션 질의는 기록되지 않아 다시 실행하지 않았고, 오답과는 세션 일치까지만 확인했으며 원인을 확정하지 않는다. 기존 held-out 결과는 유지하며 개선 효과를 정확도로 주장하려면 새 사전 등록이 필요하다. [출처: `research/results/excerpt-bench-001/README.md` §1, `research/results/excerpt-bench-002/README.md:27-43`, `research/results/s3-heldout/README.md:63-77`, `research/results/r08-parity/excerpt-summary.json`, `docs/research/r08-research-product-parity.md` §2·§4, E3-21]

## VIII. 결론과 후속 연구

단일 질의에서 두 모델 모두 정확도 비열등성을 입증하지 못했다. 세션에서 발췌·compact 결합(S3)의 늦은 회상이 compact 모사 단독(S1)보다 높다는 가설은 GPT-4o에서만 지지됐다. 실행 순서가 고정됐고 도구 왕복이 추가됐으며 Haiku의 호출당 출력 상한도 조건에 따라 달랐다. 발췌 단독과 전체 유지의 정확도 차이(S2−S0)에 대한 95% 신뢰구간은 GPT-4o에서 사전 기준 −5%p를 가로질렀고, Haiku에서는 구간 전체(상한 −8.3%p)가 기준 아래였다. Haiku의 S2·S3 캐시 반영 비용도 S0보다 높았다. 연구 당시 번들과 현재 제품에서는 동일 입력의 발췌 결과와 JPEG 수락 여부만 비교했다. 모델 정확도·비용·속도는 다시 측정하지 않았다. 후속 연구에서는 공급자·데이터·대본을 넓히고 원본 재요청과 캐시 비용을 사전 등록해야 한다.

남은 작업: 결과 파일과 하네스는 저장소의 `research/`에 있다. 독립 독자가 검증할 수 있도록 DOI·버전이 고정된 재현 묶음과 제출용 보충자료를 공개해야 하며, 그 주소는 아직 정하지 않았다[미정].

## 참고문헌

[1] A. Chaturvedi, S. Bhattacharya, R. Gopalkrishnan, and P. van der Putten, "DTOC: Dynamic tool output compression for adaptive context management in AI agents," in *Discovery Science (DS 2026)*, Lect. Notes Comput. Sci., vol. 17130, pp. 333–347, Mainz, Germany, Oct. 2026, doi: 10.1007/978-3-032-41086-3_22, arXiv:2609.26121.

[2] X. Li, R. Ming, M. Chu, S. Shao, R. Jin, and C. Xiong, "ACM: Agentic context management for long horizon tasks," arXiv:2607.23809, 2026.

[3] M. Mathew, D. Karatzas, and C. V. Jawahar, "DocVQA: A dataset for VQA on document images," in *Proc. IEEE/CVF Winter Conf. Appl. Comput. Vis. (WACV)*, pp. 2199–2208, Waikoloa, HI, USA, Jan. 2021, doi: 10.1109/WACV48630.2021.00225.

[4] A. Masry, D. X. Long, J. Q. Tan, S. Joty, and E. Hoque, "ChartQA: A benchmark for question answering about charts with visual and logical reasoning," in *Findings Assoc. Comput. Linguist.: ACL 2022*, pp. 2263–2279, Dublin, Ireland, May 2022, doi: 10.18653/v1/2022.findings-acl.177.

[5] Y.-C. Hsiao, F. Zubach, G. Baechler, S. Sunkara, V. Carbune, J. Lin, M. Wang, Y. Zhu, and J. Chen, "ScreenQA: Large-scale question-answer pairs over mobile app screenshots," in *Proc. 2025 Conf. Nations Americas Chapter Assoc. Comput. Linguist.: Hum. Lang. Technol. (NAACL), Vol. 1 (Long Papers)*, pp. 9427–9452, Albuquerque, NM, USA, Apr. 2025, doi: 10.18653/v1/2025.naacl-long.477.

[6] A. Singh, V. Natarajan, M. Shah, Y. Jiang, X. Chen, D. Batra, D. Parikh, and M. Rohrbach, "Towards VQA models that can read," in *Proc. IEEE/CVF Conf. Comput. Vis. Pattern Recognit. (CVPR)*, pp. 8309–8318, Long Beach, CA, USA, Jun. 2019, doi: 10.1109/CVPR.2019.00851.

[7] T. Gao, S. Zhao, S. Fang, S. Zhu, and C. Ma, "QuietPrune: Query-guided early token pruning for vision-language models," in *Proc. IEEE/CVF Conf. Comput. Vis. Pattern Recognit. (CVPR)*, pp. 3553–3562, Denver, CO, USA, Jun. 2026.

[8] Y. Wang, H. Zhang, Q. Huang, A. Cao, G. Fang, W. Wang, X. Jin, J. Song, M. Song, and X. Wang, "Rethinking token reduction for large vision-language models," in *Proc. IEEE/CVF Conf. Comput. Vis. Pattern Recognit. (CVPR)*, pp. 24727–24737, Denver, CO, USA, Jun. 2026.

[9] H. Jiang, Q. Wu, C.-Y. Lin, Y. Yang, and L. Qiu, "LLMLingua: Compressing prompts for accelerated inference of large language models," in *Proc. 2023 Conf. Empirical Methods Natural Lang. Process. (EMNLP)*, pp. 13358–13376, Singapore, Dec. 2023, doi: 10.18653/v1/2023.emnlp-main.825.

[10] F. Xu, W. Shi, and E. Choi, "RECOMP: Improving retrieval-augmented LMs with context compression and selective augmentation," in *Proc. Int. Conf. Learn. Represent. (ICLR)*, pp. 43478–43502, Vienna, Austria, May 2024.

[11] T. Lindenbauer, I. Slinko, L. Felder, E. Bogomolov, and Y. Zharov, "The complexity trap: Simple observation masking is as efficient as LLM summarization for agent context management," in *4th Workshop Deep Learn. Code (DL4C), NeurIPS 2025*, San Diego, CA, USA, Dec. 2025, arXiv:2508.21433.

[12] S. Fan, M. Li, X. Ma, W. Tan, X. Huang, J. Wu, L. Zhang, S. Shang, and W. Chen, "Screenshots or tools? Eliciting tool use and managing multimodal context in hybrid GUI–MCP computer-use agents," arXiv:2608.03327v2, 2026.

[13] X. Zhou, G. Chen, Y. Xie, Z. Li, K. Zhou, S. Wang, S. Yang, Z. Tian, and R. Shao, "HiconAgent: History context-aware policy optimization for GUI agents," in *Proc. IEEE/CVF Conf. Comput. Vis. Pattern Recognit. (CVPR)*, pp. 13028–13038, Denver, CO, USA, Jun. 2026.

[14] OpenAI, "Images and vision," OpenAI API documentation. Accessed: Oct. 7, 2026. [Online]. Available: https://developers.openai.com/api/docs/guides/images-vision

[15] OpenAI, "GPT-4o," OpenAI API documentation. Accessed: Oct. 7, 2026. [Online]. Available: https://developers.openai.com/api/docs/models/gpt-4o

[16] OpenAI, "GPT-5.6 Sol," OpenAI API documentation. Accessed: Oct. 7, 2026. [Online]. Available: https://developers.openai.com/api/docs/models/gpt-5.6-sol

[17] Anthropic, "Vision," Claude platform documentation. Accessed: Oct. 7, 2026. [Online]. Available: https://platform.claude.com/docs/en/build-with-claude/vision

[18] Anthropic, "Vision coordinates and bounding boxes," Claude platform documentation. Accessed: Oct. 7, 2026. [Online]. Available: https://platform.claude.com/docs/en/build-with-claude/vision-coordinates

[19] Anthropic, "Models overview," Claude platform documentation. Accessed: Oct. 7, 2026. [Online]. Available: https://platform.claude.com/docs/en/models/overview

[20] Anthropic, "Sonnet 5.5 model overview," Claude platform documentation. Accessed: Oct. 7, 2026. [Online]. Available: https://platform.claude.com/docs/en/models/sonnet-5-5/overview

[21] Google, "Media resolution," Gemini API documentation. Accessed: Oct. 7, 2026. [Online]. Available: https://ai.google.dev/gemini-api/docs/media-resolution

[22] Google, "Image understanding," Gemini API documentation. Accessed: Oct. 7, 2026. [Online]. Available: https://ai.google.dev/gemini-api/docs/image-understanding

[23] Google, "Pricing," Gemini API documentation. Accessed: Oct. 7, 2026. [Online]. Available: https://ai.google.dev/gemini-api/docs/pricing

[24] Google, "Gemini 3.8 Flash," Gemini API documentation. Accessed: Oct. 7, 2026. [Online]. Available: https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash

[25] OpenAI, "Pricing," OpenAI API documentation. Accessed: Oct. 18, 2026. [Online]. Available: https://developers.openai.com/api/docs/pricing

[26] Anthropic, "Pricing," Claude platform documentation. Accessed: Oct. 18, 2026. [Online]. Available: https://platform.claude.com/docs/en/about-claude/pricing
