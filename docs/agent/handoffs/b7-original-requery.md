# 핸드오프: B7 원본 재질의 (Tier E)

- 결과: [README](../../../research/results/b7-original-requery/README.md)
- 계획: [plan](../../../research/plans/2026-11-29-b7-original-requery.md)
- 채점: [GPT-4o](../../../research/results/b7-original-requery/openai-scored.json), [Haiku](../../../research/results/b7-original-requery/anthropic-scored.json)
- 기록: [journal](../../../research/results/b7-original-requery/journal.jsonl), [freeze](../../../research/results/b7-original-requery/freeze.json)
- 브랜치 `codex/b7-original-requery`, 기존 Draft #178.
- 고정: 코퍼스 `4bb1711`, 요청 명단 `376e4c9`, 제품 기준 `976c403`. 헤더 레코드 번호 제거 후에도 정답 48개는 동일.

## 상태: 두 모델 측정 완료

- 2026-11-30 모델 확인과 토큰 계수 점검 HTTP 200. Haiku 신규 호출 72건. (이전의 401은 해소된 과거 이력)
- 같은 freeze 사용. 보관한 원본·크롭 이미지의 해시 72개가 동결 기록과 일치.
- GPT-4o 재호출 없음. 결합 journal은 기존 바이트로 시작하고 GPT 채점 변화는 `inputSha256.journal`뿐.

## 결과 (모델별 분모 48, 기술 통계이며 우열 주장 아님)

| 지표 | GPT-4o `gpt-4o-2024-11-20` | `claude-haiku-4-5-20251001` |
|---|---:|---:|
| 첫 정답 → 최종 정답 | 30 → 47 | 30 → 46 |
| broad crop 기회 / 재질의 | 24 / 24 | 24 / 24 |
| 회복 / 퇴행 | 17 / 0 | 16 / 0 |
| 계속 정답 / 계속 오답 | 30 / 1 | 30 / 2 |
| 판독 불가(첫 / 재) | 1 / 0 | 0 / 0 |
| 개선 없음(이미 정답 + 오답 미회복) | 7 (7 + 0) | 8 (7 + 1) |
| 증분 / 총비용(USD) | 0.0496100 / 0.1080525 | 0.0288760 / 0.0430040 |

- 비용 합계 $0.1510565 (상한 $0.50). 반환 usage 기준 세전 추정치이며 청구서가 아니다.
- Haiku q044는 `UNREADABLE`에 설명을 덧붙여 판독 불가가 아닌 오답으로 집계됐다.

## 재현 (저장소 루트, 오프라인, `--out`은 새 경로)

```
python -B research/tools/b7-verify.py --manifest research/results/b7-original-requery/manifest.json --gold research/results/b7-original-requery/ledger-gold.json --views research/results/b7-original-requery/views.jsonl --journal research/results/b7-original-requery/journal.jsonl --provider openai --out rescored-openai.json
python -B research/tools/b7-verify.py --manifest research/results/b7-original-requery/manifest.json --gold research/results/b7-original-requery/ledger-gold.json --views research/results/b7-original-requery/views.jsonl --journal research/results/b7-original-requery/journal.jsonl --provider anthropic --out rescored-anthropic.json
```

## 검증과 역할

- 당시 GREEN(부분 마일스톤): view 21개, 대상 3 + 6개, 루트 게이트 exit 0(test 4640 passed / 5 skipped), Opus PASS.
- 원 세션 역할은 결과 README의 "역할 분담" 참조(Astra/Sol/Sonnet/Opus).
- 이번: primary 실행·검증, Claude Sonnet 5.5 (`claude-sonnet-5-5`) 문서 초안, Sol ledger/정답 독립 분석.

- Claude Opus 5.5 (`claude-opus-5-5`)가 오프라인 검산을 직접 실행해 PASS로 판정했다. 지적은 blocker 0, major 0, minor 1, note 3이었다. Sonnet 실제 모델을 명시하고 q044 설명을 다듬었으며 원장에서 사례와 비용 세부값을 확인했다.
- 독립 검산에서 문항별 정오, 원장 288개 이벤트, 유효 응답 144개, 모델별 비용이 일치했다. 두 모델을 오프라인 재채점해 저장된 결과와 바이트 단위로 대조했다.
- 검증은 Python 채점 fixture 3개, B7 대상 테스트 27개, 연구 전체 160개, 제품 4,640개 통과·5개 건너뜀이었다. 빌드, 타입 검사, MCP 스모크 테스트, 플러그인 검증, 벤치마크가 모두 종료 코드 0을 반환했다.

## 한계

- 영어 합성 문서 24장. 첫 view 48개가 모두 crop이라 원본 우선 경로는 미관찰. 일반화 추정 없음.
- 제품 코드·정책 변경 없음.

## 남은 일

- 측정과 오프라인 검증을 완료했다. 기존 Draft #178에서 검토한다.
- 유료 호출은 반복하지 않는다. merge는 승인되지 않았으며 별도 승인이 필요하다.
