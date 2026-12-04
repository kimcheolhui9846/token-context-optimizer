# B7 재현 부록

이 부록은 [B7 연구 원고](manuscript.ko.md)의 결과를 고정된 공개 관측표와 판정 기록에서 다시 세는 방법을 설명한다. 첫 화면의 충분성은 주석에 기록된 대상 지점명과 정답 수량의 글자 영역이 모두 화면에 완전히 들어온 경우다. 충분성과 OCR의 판독 성공은 별도 열로 기록한다.

## 원자료

- #184 문구 대조의 24개 페이지와 12개 문구 쌍. [관측표](https://github.com/kimcheolhui9846/token-context-optimizer/blob/faeec115b563c774169c8236117246d518f85e78/research/results/b7-number-context/observations.csv) · [문구 판정](https://github.com/kimcheolhui9846/token-context-optimizer/blob/faeec115b563c774169c8236117246d518f85e78/research/results/b7-number-context/context-decisions.jsonl) · [정상 문서의 표지 노출](https://github.com/kimcheolhui9846/token-context-optimizer/blob/faeec115b563c774169c8236117246d518f85e78/research/results/b7-number-context/normal-opportunities.json) · [집계](https://github.com/kimcheolhui9846/token-context-optimizer/blob/faeec115b563c774169c8236117246d518f85e78/research/results/b7-number-context/summary.json) · [실행 기록](https://github.com/kimcheolhui9846/token-context-optimizer/blob/faeec115b563c774169c8236117246d518f85e78/research/results/b7-number-context/replay.json)
- #185는 #184의 정상 수량 페이지 12개를 네 조건에서 다시 관측했다. `natural`은 선택기가 반환한 JPEG다. `row_native`는 정답 주석을 이용해 잘라낸 원래 크기의 행에 PSM 6을 적용한 오라클 조건이다. `row_zoom`과 `row_line`은 동일한 3배 확대 행에 각각 PSM 6, PSM 7을 적용한 조건이다. 네 조건의 48행은 같은 12개 페이지에 대한 반복 관측이다. [관측표](https://github.com/kimcheolhui9846/token-context-optimizer/blob/56e2e7a1b2521a549c77117114e4b4595d6c5e8c/research/results/b7-visible-quantity/observations.csv) · [그룹 배정](https://github.com/kimcheolhui9846/token-context-optimizer/blob/56e2e7a1b2521a549c77117114e4b4595d6c5e8c/research/results/b7-visible-quantity/roster.json) · [OCR 및 판정](https://github.com/kimcheolhui9846/token-context-optimizer/blob/56e2e7a1b2521a549c77117114e4b4595d6c5e8c/research/results/b7-visible-quantity/decisions.jsonl) · [조건별 집계](https://github.com/kimcheolhui9846/token-context-optimizer/blob/56e2e7a1b2521a549c77117114e4b4595d6c5e8c/research/results/b7-visible-quantity/summary.json) · [실행 기록](https://github.com/kimcheolhui9846/token-context-optimizer/blob/56e2e7a1b2521a549c77117114e4b4595d6c5e8c/research/results/b7-visible-quantity/replay.json)
- #187은 새 양식으로 독립 작성한 24개 페이지에서 자연 선택기로 얻은 조회 결과다. [관측표](https://github.com/kimcheolhui9846/token-context-optimizer/blob/84ea6aa7b6d8bf749612f3dc1e6a1313ce567acf/research/results/b7-independent-holdout/observations.csv) · [문구 판정](https://github.com/kimcheolhui9846/token-context-optimizer/blob/84ea6aa7b6d8bf749612f3dc1e6a1313ce567acf/research/results/b7-independent-holdout/context.jsonl) · [집계](https://github.com/kimcheolhui9846/token-context-optimizer/blob/84ea6aa7b6d8bf749612f3dc1e6a1313ce567acf/research/results/b7-independent-holdout/summary.json)

## 관측표에서 다시 세기

링크의 CSV를 UTF-8로 열고 아래의 열과 값으로 행을 필터링한다. 두 정책의 요청 수는 해당 행동 열에서 `fallback`인 행 수다. 각 정책의 예상 전송량은 그 행들의 원본 PNG 바이트 합계이며, 증분은 두 합계의 차이다. 처음에 충분했거나 해당 정책이 원본을 요청한 행을 세면 원본의 성공적 제공을 가정한 최종 근거 확보 건수를 얻는다.

| 자료와 입력 조건 | #182 → #184 원본 요청 | 추가 근거 회복 예상 | 추가 중복 요청 | 예상 전송량 증분 |
| --- | ---: | ---: | ---: | ---: |
| #184 자연 선택 | 9 → 17 | 8 | 0 | +308,300 B |
| #185 자연 선택 JPEG | 9 → 9 | 0 | 0 | 0 B |
| #185 오라클 원래 크기 행, PSM 6 | 1 → 4 | 0 | 3 | +106,142 B |
| #187 자연 선택 | 3 → 3 | 0 | 0 | 0 B |

### #184 문구 대조

1. `page_id`의 고유값은 24개, `pair_id`의 고유값은 12개다. `legacy_action`과 `context_action`에서 요청을 각각 세고, `initial_both=True` 또는 각 행동 열이 `fallback`인 행을 세면 최종 근거 확보 예상은 12 → 20/24장이다.
2. `legacy_action=keep`, `context_action=fallback`인 8행의 `original_bytes` 합은 308,300 B다. 모두 `initial_both=False`이며 `initial_both=True`인 추가 요청은 0건이다.
3. `page_class=legitimate`, `legacy_action=keep`, `initial_both=True`의 교집합은 q013, q019, q027이다. 관측표의 `window`와 문구 판정의 `windowTokens`를 대조하면 등록 표지를 읽은 사례는 0/3건이다. 두 음성 대조에는 표지가 없었고, q019의 `reference`는 `eferen`으로 읽혔다.

### #185 정상 수량 재관측

1. `qid` 12개와 `condition` 4개를 확인한다. 각 조건에서 `legacy_action`, `context_action`으로 요청을 세고 `bytes_original`을 합산한다. `adequate`는 첫 화면에 두 글자 영역이 모두 들어왔는지 나타낸다.
2. `condition=natural`, `group=high_risk`인 4행에서 `adequate=True`와 `joint=True`는 각각 0건이다. 명시적 표지가 있는 `group=high_risk` 또는 `group=protected` 전체에서도 `joint=True`는 0/8건이다. `joint=True`는 지점·정답 수량을 올바른 위치에서 유일한 쌍으로 읽고 예상 표지까지 수량 오른쪽 판정 창에서 읽었다는 뜻이다. 자연 조건의 조건부 오경보율에는 분모가 없다.
3. `condition=row_native`에서 `legacy_action=keep`, `context_action=fallback`인 3행은 모두 `adequate=True`다. q019와 q035의 `window`는 각각 `unis purchase reference`, `unis shipment ref`이며 두 행의 `unit_before=False`다. 바이트 합은 35,275 + 35,256 = 70,531 B다. q041은 `site=BIRCH`, `units=162`, `expected_marker=code`, `window=shement code`이며 35,611 B를 더한다. OCR 단어는 JSONL에서 CSV의 `id`와 `condition`을 함께 맞춰 확인한다.
4. 같은 원래 크기 조건에서 `group=high_risk` 4행은 모두 `adequate=True`다. 추가 요청과 `joint=True`는 둘 다 q041 한 건이므로 사전 지정 그룹에서 1/4, 동시 판독을 분모로 하면 1/1이다. 두 확대 조건은 각각 8 → 8건이며 두 조건 모두 고위험군의 `joint=True`는 0건이다.

### #187 독립 작성 문서

1. `page_id` 고유값 24개 중 `class=business`와 `class=quantity`는 각각 12개다. 24행 모두 `first_kind=crop`, `ocr_error=False`, `technical_failure=False`다. `initial_both=True`는 18행이다.
2. `neighbor_action`과 `context_action`의 `fallback`은 각각 3건이다. `paired_transition=request/request`인 q021, q025, q027은 모두 `initial_both=True`다. 공통 중복 요청 세 건의 `original_bytes` 합은 정책별 139,228 B이며 증분은 0 B다.
3. `first_kind=crop`, `neighbor_action=keep`에서 `initial_both=False` 6행이 추가 회복의 분모, `initial_both=True` 15행이 추가 중복 요청의 분모다. 각 분모에서 `paired_transition=keep/request`는 0건이다. 기준 정책이 이미 요청한 3행은 두 분모에서 빠진다.
4. `neighbor_action=keep`, `neighbor_reason=unique_pair`인 21행의 `id`를 문구 판정 JSONL에 연결한다. `windowTokens`와 등록 표지 집합 `id`, `ref`, `no`, `number`, `code`, `reference`, `identifier`가 겹치는 행은 0/21건이다. 표지가 노출된 상황의 오류율에는 분모가 없다. [등록 표지를 정의한 판정 코드](https://github.com/kimcheolhui9846/token-context-optimizer/blob/faeec115b563c774169c8236117246d518f85e78/research/tools/b7-number-context.mjs)

## #187의 독립 작성과 반복 실행 기록

- #187의 작성 명세와 작성 기록에 따르면 코디네이터는 이전 실험의 결과나 규칙을 작성자에게 제공하지 않았다. 중립 검사와 생성 기록에 표시된 실제 모델은 `claude-sonnet-5-5`였고 도구·MCP·스킬·플러그인·훅 목록은 비어 있었다. [작성 명세](https://github.com/kimcheolhui9846/token-context-optimizer/blob/84ea6aa7b6d8bf749612f3dc1e6a1313ce567acf/research/results/b7-independent-holdout/author-brief.txt) · [작성 기록](https://github.com/kimcheolhui9846/token-context-optimizer/blob/84ea6aa7b6d8bf749612f3dc1e6a1313ce567acf/research/results/b7-independent-holdout/author-receipt.json)
- #187의 사전 봉인 기록과 실행기는 신규 24장 안에서, 그리고 #178 `b7-original-requery`, #182 `b7-lookup-guard/corpus`, #183 `b7-table-column/corpus`, #184 `b7-number-context/corpus`의 각 24장과 대조한 절차를 기록한다. 공개 결과에 따르면 원본 PNG 해시, RGB 픽셀 해시, 지점명 순으로 정렬한 여섯 수량의 벡터에서 모두 중복은 없었다. [봉인 기록](https://github.com/kimcheolhui9846/token-context-optimizer/blob/84ea6aa7b6d8bf749612f3dc1e6a1313ce567acf/research/results/b7-independent-holdout/seal.json) · [비교 자료와 중복 검사를 정의한 실행기](https://github.com/kimcheolhui9846/token-context-optimizer/blob/84ea6aa7b6d8bf749612f3dc1e6a1313ce567acf/research/tools/b7-independent-replay.py)
- #187의 `repeatability.json`에서 `runs["1"]`과 `runs["2"]`의 `digests`와 `images`를 항목별로 대조한다. 공개 기록의 두 오프라인 실행은 준비된 이미지, 화면 목록, OCR·문구 판정, 채점 파일의 해시가 일치한다. 본 종합에서 다시 수행한 검증의 범위는 공개 기록과 집계의 대조다. [두 실행의 해시](https://github.com/kimcheolhui9846/token-context-optimizer/blob/84ea6aa7b6d8bf749612f3dc1e6a1313ce567acf/research/results/b7-independent-holdout/repeatability.json)

세 연구에서 실제 2단계 원본 전송과 외부 판독 호출은 각각 0회였다. 조건별 요청 수와 예상 전송량은 동일 뷰의 OCR에 적용한 정책 판정과 원본 PNG 크기로 계산했다. [#184 실행 기록](https://github.com/kimcheolhui9846/token-context-optimizer/blob/faeec115b563c774169c8236117246d518f85e78/research/results/b7-number-context/replay.json) · [#185 실행 기록](https://github.com/kimcheolhui9846/token-context-optimizer/blob/56e2e7a1b2521a549c77117114e4b4595d6c5e8c/research/results/b7-visible-quantity/replay.json) · [#187 연구 기록](https://github.com/kimcheolhui9846/token-context-optimizer/blob/84ea6aa7b6d8bf749612f3dc1e6a1313ce567acf/research/results/b7-independent-holdout/README.md)
