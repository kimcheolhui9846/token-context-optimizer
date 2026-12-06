# Windows에서 Vitest 기본 워커를 최대 4개로 제한

Tier C. 기준은 `main`의 `d166b99`이며, 사용자 요청은 Windows 테스트 기본 설정을 별도 Draft PR로 검증하는 것이다. 이 저장소의 단일 Vitest 프로젝트에 적용한다.

## 변경과 사용법

`npm test`는 Windows에서 Vitest가 자동 선택할 워커 수가 4개를 초과할 때 프로젝트의 상한을 4개로 설정한다. 자동값이 더 작으면 Vitest에 맡긴다. Vitest 4.1.12에서는 사용 가능한 CPU가 6개일 때 일반 실행의 기본값은 5에서 4로 줄고 watch의 기본값은 3으로 유지된다. 명시적인 CLI·환경 설정과 직렬 실행은 Vitest가 해석한 값을 사용한다. 다른 OS와 benchmark 모드에서는 이 설정을 적용하지 않는다.

| 실행 | 이 Windows 장비에서 확인한 값 |
|---|---:|
| `npm test` | 4 |
| `npm test -- --maxWorkers=1` | 1 |
| `npm test -- --maxWorkers=6` | 6 |
| `npm test -- --maxWorkers=50%` | 12 |
| `VITEST_MAX_WORKERS=7` | 7 |
| `npm test -- --no-file-parallelism` | 1 |

## 검증 근거

- Windows x64, Node 24.18.0, Vitest 4.1.12. 기준 버전은 가용 병렬도 24에서 자동값 23을 사용했고, 독립 작업 8개가 실제로 겹쳐 실행됐다. 기준의 기본 전체 테스트는 정책 테스트 두 건이 각 5초를 초과해 4,639개 통과·2개 실패·5개 건너뜀이었다.
- 변경 뒤 같은 작업 8개로 측정한 최대 동시 실행 수는 기본 4개, 명시적 1개·6개에서 각각 1개·6개였다. 실제 Windows 러너에서 일반·watch·CLI·환경·직렬 설정을 확인했다. Windows·Linux·macOS와 CPU 수를 바꾼 180개 모의 조합에서도 기대 상한과 일치했다. 다른 OS의 전체 테스트 실행은 이 검증에 포함하지 않았다.
- 변경 전 #173·#174 검증에서는 요약기 비교의 입력 238개·비교 50,346회와 모든 분류 횟수가 일치했다. #174의 자동 병렬은 두 실행 모두 별도 정책 테스트에서 실패했고, 4워커 실행은 두 번 모두 통과했다. [부모 PR #173](https://github.com/kimcheolhui9846/token-context-optimizer/pull/173) · [자식 PR #174](https://github.com/kimcheolhui9846/token-context-optimizer/pull/174)
- 설정 파일 단독 타입 검사 통과. 기본 전체와 명시적 4워커 전체는 각각 60개 파일, 4,641개 통과·5개 건너뜀이었다. 빌드, 저장소 타입 검사, MCP 스모크, 플러그인 검사와 기본 벤치마크 통과.
- Opus 5.5가 실제 훅에서 자동·명시 값의 출처를 확인한 설계에 PASS를 주었다. 마일스톤에서는 설정을 독립 실행해 실제 러너 설정 7개와 모의 조합 180개를 재검증했다. blocker 0, major 0. Sol이 설정을 구현하고 Sonnet이 재현 안내 초안을 작성했다.
- Vitest 업그레이드 시 자동 워커 산식과 프로젝트 설정 해석 순서를 다시 확인한다. 작은 머신·다른 운영체제는 모의 검사로 확인했다.
- Neon은 Draft 범위를 수용했고 Carbon은 버전 업그레이드 시 재확인을 조건으로 통과시켰다. 요청 모델은 gemini-4-neon-medium, gemini-4-carbon-medium이며 CLI 응답은 별도 실행 ID를 반환하지 않았다. Argon은 미설정 값의 실제 타입과 환경·CLI 병행 우선순위를 확인한 뒤 APPROVE했다.
