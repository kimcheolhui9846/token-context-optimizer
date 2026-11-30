# B7 업무용 번호 문맥 실험

- Tier E. [사전등록 계획](../../../research/plans/2026-11-30-b7-number-context.md)과 [결과·재현 명령](../../../research/results/b7-number-context/README.md). 부모 Draft #183, c614bd9. 실험은 로컬 OCR로 진행했다.
- 업무용 번호 12장과 실제 수량 옆 문구 12장을 12쌍으로 구성했다. 고정된 seed에서 생성해 이전 세 자료와 PNG·RGB·여섯 수량 조합 비중복을 검증했다. 선택 전 의도한 온전한 한 줄의 잉크 위치·단어·이상 판정을 봉인했다.
- 성공적인 원본 제공을 가정한 근거 확보/요청은 #182 12/9, 새 규칙 20/17, #183 24/22였다. 추가 요청 8건은 모두 업무용 번호 누락을 복원했으며 명시 표지가 없는 4건은 놓쳤다. 원본 모델 판독 및 2단계 전송 0회.
- 정상 문서 12건 가운데 처음부터 충분한 크롭은 4건, 기존 규칙이 유지한 것은 3건이었다. 3건 모두 OCR 단어 창에 등록 표지가 없어 정상 행의 표지 분기를 시험한 기회는 0건이었다. 이상적인 온전한 한 줄에서는 단위가 없는 정상 행 4건이 오경보였지만 실제 크롭에서는 네 대상 행이 모두 빠졌다. 사전 진입 조건 4개 충족; 강건성 또는 제품 적용은 미검증.
- Claude Opus 5.5 계획 1차 CHANGES REQUIRED(주요 3) → 수정안 PASS. Sonnet 5.5가 판정기/테스트 작성 및 보조 검산, Sol이 자료 생성기/픽셀 검증, 주 세션이 독립 Python 채점 및 최종 검증을 맡았다. Opus 마일스톤 PASS. A major reporting finding was resolved: the three sufficient neighbor keeps contained zero recognized markers (two implicit controls and one OCR miss); no real sufficient example exercised either explicit-reference branch. The separate row-level check confirms that both reference fields failed full containment in q003/q017/q031/q035. Opus re-review PASS; outcome counts and checksum unchanged.
- 생성기·JS·독립 채점의 실패 테스트를 확인한 뒤 Python 생성기 5개, 채점 4개, JS 18개가 통과했다. 최초 JS 테스트의 미등록 지점명을 고쳐 재실행했다. 전체 연구 223개 통과, 제품 4,640개 통과·5개 건너뜀.
- 공식 두 실행의 OCR·헤더·새 규칙 판정 파일은 바이트 단위로 일치했다. q011 JPEG 디코더 경고를 분리 재현했고, 별도 진단 24건 모두 공식 단어와 좌표에 일치했다.
- 다음 후보는 실제 정상 수량·참조 문구가 함께 보이는 전달 크롭에서의 반례 시험이다. 원 선택기의 자연 분모는 별도 유지한다. 제품·원고 개정에는 추가 근거가 필요하다.
