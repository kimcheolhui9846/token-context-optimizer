# 핸드오프: B7 원본 재질의 (Tier E)

- 결과: [../../../research/results/b7-original-requery/README.md](../../../research/results/b7-original-requery/README.md)
- 계획: [../../../research/plans/2026-11-29-b7-original-requery.md](../../../research/plans/2026-11-29-b7-original-requery.md)
- 채점 결과: [../../../research/results/b7-original-requery/openai-scored.json](../../../research/results/b7-original-requery/openai-scored.json)
- 고정 상태: 코퍼스 `4bb1711`, 요청 명단 `376e4c9`, 제품 기준 `976c403`. 유료 요청 전에 헤더의 레코드 번호를 지웠고, 정답 48개는 바뀌지 않았다.

## 역할 분담

사용자의 역할 명확화 이전에는 GPT-6.2 Astra가 생성기와 유료 실행기를 설계·작성했고, GPT-6.2 Sol이 첫 view 실행을 준비했으며, Claude Sonnet 5.5가 독립 검증기를 맡았다. 명확화 이후에는 Claude Code Opus가 채점, 검증, 결과 문서 작성과 Draft PR을 주도했고, 최종 검토는 Astra가 맡는다.

## 상태: 승인된 부분 마일스톤

- 독립 Opus 점검이 GPT 결과와 부분 Draft를 PASS로 판정했다(blocker 0, major 0, minor 1, note 3). minor(역할 귀속 명시)는 반영했다.
- 연구 전체는 Haiku 401 때문에 **BLOCKED** 상태다. 이 마일스톤은 GPT-4o 한 모델만 다룬다.
- 사용자 전역 기본 설정이 작업 브랜치의 일반 push와 Draft PR 생성을 미리 승인했다. **merge는 승인되지 않았다.**

## GPT-4o (`gpt-4o-2024-11-20`)

- 응답 72건을 모두 받았다. 분모는 48이다.
- 업무 집계: 첫 응답 정답 30, 최종 정답 47, 재질의 24, 회복 17, 퇴행 0, 개선 없는 추가 호출 7, 계속 오답 1(q044 lookup이 `UNREADABLE`로 남음).
- 비용: 반환된 usage에 리스트 가격을 곱한 계량 추정치로 합계 $0.1080525(캐시 0이라 uncached 기준과 같음), 이 중 증분 $0.0496100. 청구서 금액이 아니다.

## Haiku 4.5 (`claude-haiku-4-5-20251001`)

**측정되지 않았다.** 과금되지 않는 사전 점검(models, count_tokens)에서 자격 증명이 HTTP 401로 거부됐다. 추론은 0건이다. 이것은 사전 점검 실패이며 측정 결과가 아니다. 점수를 추정하거나 GPT-4o와 비교하지 않았다.

## 검증

- 오프라인 재채점(명령은 결과 문서의 "오프라인 재채점" 절) 결과가 openai-scored.json과 일치했다.
- 실제 view 검증 21개, 대상 테스트 3 + 6개 통과. `diff --check` 깨끗함. manifest 검증 통과.
- 루트 전체 게이트 모두 exit 0, test는 4640 passed / 5 skipped.
- 두 모델에 걸친 효과 검증은 하지 않았다.
- 제품 코드는 수정하지 않았다.

## 남은 일

- Haiku 자격 증명을 갱신한 뒤 과금되지 않는 사전 점검부터 다시 시작해 Haiku 측정 72건을 수행한다. 이미 끝난 GPT-4o 요청은 반복하지 않는다.
- Haiku 결과의 독립 검증.
- 위 두 가지 외에 남은 일은 없다. merge는 별도 승인이 필요하다.
