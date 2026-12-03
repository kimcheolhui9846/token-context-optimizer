# B7 정상 수량 재요청 실험

- Tier E. 부모 브랜치 `codex/b7-number-context`, #184 `faeec11`. [사전등록 계획](../../../research/plans/2026-11-30-b7-visible-quantity.md)과 [결과 및 재현 명령](../../../research/results/b7-visible-quantity/README.md).
- 입력 12문서 × 4조건. 원래 크기의 행에서 고위험군 오경보 1/4, 표지와 수량 동시 판독 1/4, 동시 판독 후 오경보 1/1(q041). 단위가 인쇄된 대조군 2건(q019·q035)은 단위 인식 실패로 추가 요청이 발생했다. 세 건의 추가 원본 크기는 106,142 B이며 실제 전송은 0건이다.
- 실제 선택 JPEG 12건의 단어·좌표와 판정이 #184와 일치했다. 입력 봉인 `c0895b7` 뒤의 두 OCR 실행은 바이트 단위로 동일했다. 독립 재채점으로 48건, 16개 그룹 집계 및 공개 CSV·JSON 일치를 확인했다.
- 설계 검토 claude-opus-5-5, 최초 CHANGES REQUIRED(major 7), 수정 계획 PASS. 분담은 Sol의 행 준비기, claude-sonnet-5-5의 OCR 실행기, 주 세션의 독립 채점·보고였다.
- 대상 검증은 Python 이미지 10개, 채점 4개, Node OCR 9개가 통과했다. Draft 전 검증 9단계 통과. 연구 232개 통과, 제품 4,640개 통과·5개 건너뜀.
- 마일스톤 claude-opus-5-5 PASS (blocker 0, major 0, minor 2, note 3). 고위험 결과에 조건을 명시하고 다른 세 문서의 설명을 표 밖으로 옮겼다.
