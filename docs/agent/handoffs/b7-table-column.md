# B7 본문 행·수량 열 확인 실험 핸드오프

- Tier E. 비교 대상은 Draft #182, 기준 커밋 f80e9c8. 산출물은 [한국어 실험 결과와 재현 명령](../../../research/results/b7-table-column/README.md)에 있다.
- 24개의 새 합성 영어 표에 대해 원본을 성공적으로 제공할 때 확보할 수 있는 근거와 추가 요청을 비교했다. 실제 외부 판독기 및 2단계 원본 요청은 0회다.
- [사전 계획](../../../research/plans/2026-11-30-b7-table-column.md) → 규칙과 검산 도구 → 코퍼스와 정답 장부 순서로 커밋한 뒤 원본 선택기·OCR을 실행했다. seed 2026113012를 유지했다. 기존 두 자료 세트와 PNG·RGB·수량 벡터가 겹치지 않음을 확인했고 숫자형 코드 8개를 픽셀로 검산했다.
- 새 합성 표 24장에서 기존 규칙으로 근거가 확보되는 문항은 16개, 본문 행·열 확인을 추가하면 24개였다. 원본 제공이 성공한다는 가정에서 추가로 근거가 확보된 문항은 8개였고, 첫 화면에 정답 행이 있는데도 원본을 더 요청하는 문항은 7개였다. 사전 기준을 충족하지 못했다. 현 단계에서는 제품 적용을 보류한다. 이 24건에서 새 규칙은 항상 원본을 요청한 정책과 요청 수가 같았다.
- 두 실행의 전체 OCR/판정 파일은 각각 바이트 단위로 재현됐으며, 24개 원본 글자 영역·단어 쌍·헤더 쌍·정책 수치 및 원본 바이트를 독립 재계산했다.
- Opus 5.5가 최초 계획에서 주요 지적 2건을 반환했다. 비교 기준과 사전 무결성 실패 시 중단을 명문화해 수정 계획이 통과했다.
- Sonnet 5.5가 JS 판정기와 테스트를 작성하고 집계를 보조 검산했다. Sol은 별도 구현한 Python 채점기에서 결과를 대조했다. Opus 5.5 마일스톤 PASS. The random per-review receipt confirms execution only. Study inputs and decisions have separate SHA-256 digests. A local boundary probe containing zero-area decoys and a valid pair returned the same keep in JS and Python. No paper/product change follows from the full-original behavior.
- RED는 구현 전 실패와 공백 경계 차이를 확인했다. GREEN은 새 JS 17개, Python 5개, 기존 Python 7개를 통과했다. 저장소 검증은 연구 205개 및 제품 4,640개 통과·5개 건너뜀, 빌드·타입·MCP 스모크·플러그인 검증·벤치마크 통과.
- 주 세션은 실제 diff, 바이트 재현, 원격 Draft head와 로컬 결과를 검증한다. 승인을 받은 연구 범위에서 플러그인·원고는 보존한다.
