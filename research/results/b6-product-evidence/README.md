# 실제 제품에서 재생한 정답 근거

기존 실험에서 원본(A)으로 맞혔지만 연구용 선택 이미지(D)로 틀렸고 재요청도 하지 않은 사례를 조사했다. GPT-4o의 14건과 Haiku의 11건 중 7건이 겹쳤다. 고유 오답은 11개 합성 문서·차트·화면 패밀리에 걸친 18개 질문·입력조건 조합이다. 두 모델 모두 맞힌 별도 대조군 18건을 사전 규칙으로 짝지었다.

| 실제 제품이 반환한 요청 영역의 정답 위치 | 과거 오답 18건 | 정답 대조군 18건 |
|---|---:|---:|
| 전체 포함 | 7 | 18 |
| 일부 포함 | 2 | 0 |
| 영역 밖 | 8 | 0 |
| 영역 반환 거절 | 1 | 0 |

### 사례에서 확인한 차이

- F01–F05에서는 가장 긴 막대를 물었지만 요청 영역에 정답 월과 해당 막대가 모두 빠졌다. F10–F12는 송장 본문의 품목 행을 담았으나 하단의 총액과 통화 표시가 빠졌다. F16–F17은 대시보드 카드 이름이 남고 숫자의 위쪽이 잘렸다. 원본과 512픽셀 개요는 모두 전체 프레임을 담고 있었다.
- F06–F07은 요청 영역에 최고점 표식과 값이 모두 남았다. F08–F09, F13–F14, F18은 과거에 선택 좌표가 없어 제품이 원본 파일을 그대로 가리켰다. 이 7건의 과거 오답은 좌표상 누락으로 설명할 수 없다. F15는 1,896 × 276 요청에 `resize_required`를 반환했다. 원본과 개요는 성공했다. 제품이 실제로 반환한 영역 이미지가 없어 근거 포함 여부는 미측정이다.
- 대조군도 전체 맥락이 항상 남지는 않았다. C08–C11은 품목명과 정답 값이 포함됐고 열 제목은 영역 밖이었다. 양쪽 모델은 이 사례들을 맞혔다. 추가 구성 요소 전체 포함은 오답 7/18, 대조군 14/18이었다.
- 18쌍 모두 입력 조건·도메인·레이아웃 계열이 일치했으며, 더 세분한 원본 템플릿까지 일치한 것은 16쌍이었다. 차이가 난 두 쌍은 F12와 F16이다. 앞선 사례가 먼저 대조군을 고르는 규칙이고 패밀리가 반복되므로 이 비율은 모집단의 오류율이나 정확도 효과를 추정하지 않는다.

### 해석 범위

제품은 호출자가 준 좌표를 처리했다. 이 실험은 제품의 자동 선택이나 모델의 새 답변을 측정하지 않았다. 역사적 D 입력과 현재 반환된 영역의 바이트가 일치한 사례는 비교 가능한 35건 중 0건이었다. 특히 좌표가 없던 13건의 제품 응답은 원본 참조였으며, 연구 D 입력에는 별도의 이미지 변환이 적용됐다. 두 경로의 결과를 동일시할 수 없다. 글자 상자는 생성기의 근사치이며 작은 숫자를 사람이나 모델이 실제로 읽을 수 있는지는 별도 실험이 필요하다.

### 기록과 재현

[측정 전 고정한 계획](../../plans/2026-11-29-b6-product-evidence-replay.md) · [36건과 좌표](plan.json) · [실제 출력 영수증](receipt.json) · [행별 출력 지문](views.jsonl) · [영역별 점수](scored.json) · [집계·버전·당시 D 이미지 규격](summary.json)

독립 검산은 Python 표준 라이브러리로 저장소 루트에서 실행할 수 있다.

```sh
python -B research/test/b6-evidence-regression.py
python -B research/tools/b6-product-verify.py research/results/exp2-heldout research/results/b6-product-evidence/plan.json research/results/b6-product-evidence/scored.json
```

제품 재생에는 기록된 SHA와 일치하는 144개 A 및 144개 D 이미지가 든 기존 실험 아카이브, 연구 디렉터리의 잠금 버전 Node 의존성, Python Pillow가 필요하다. 아카이브는 Git에 포함되지 않는다. 제품과 계획은 아래와 같이 Git 원문 바이트로 추출한다. 계획 동결 커밋은 `47c79e382edb3f1f45dcbb7bd25d28eb5150280e`이다. 입력을 재동결하려면 먼저 논문 데이터 커밋 `8867a806f005ffcde8137fc0b454ef5d8ded251b`과 제품 커밋을 로컬에 확보한 뒤 `b6-freeze.py --assets <archive> --out <new-plan>`을 실행한다.

```sh
python -c "import pathlib,subprocess; pathlib.Path('b6-plan.json').write_bytes(subprocess.check_output(['git','show','47c79e3:research/results/b6-product-evidence/plan.json'])); pathlib.Path('b6-bundle.mjs').write_bytes(subprocess.check_output(['git','show','976c403d:bin/token-context-optimizer.mjs']))"
node research/tools/b6-product-replay.mjs --plan b6-plan.json --freeze-sha 9d9f724f1c7bc90616d965ee8d69df360e8248bee76182e7f4ac5579e37c0f7c --source-root <archive> --bundle b6-bundle.mjs --out <run1>
```

새 디렉터리 `<run2>`로 한 번 더 실행한다. 두 실행에서 각각 36개 원본, 36개 개요, 35개 영역 출력과 영역 거절 1개를 기록했다. 예상되는 F15 거절 때문에 실행기는 기록을 저장한 뒤 종료 코드 1을 반환한다. 검산기는 두 영수증과 107개씩의 파일을 직접 비교한다. 같은 환경에서 두 결과의 상태와 반환된 바이트가 모두 일치했다. 아래 경로는 존재하지 않는 새 출력 파일·디렉터리로 지정한다.

```sh
python -B research/tools/b6-product-score.py b6-plan.json <run1> <run2> <new-scored.json>
python -B research/tools/b6-casebook.py b6-plan.json <run1> <new-scored.json> <casebook>
```

사례집의 `index.html`에서 36건을 볼 수 있다. 썸네일의 표시선을 누르면 전체 크기 원본·개요·요청 영역이 열린다. F15에는 거절 사유를 표시한다.
