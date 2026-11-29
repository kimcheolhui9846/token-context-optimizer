# D03 재현 패키지 실행 안내

ZIP을 푼 뒤 [독자용 원고 열기](READER.ko.md)를 선택한다. 본문에서 그림 네 장과 분석 문서 두 곳을 오프라인으로 열 수 있다. 미수록 자료를 인용한 여덟 곳에는 원래 저장소 경로를 표시했다. 과학 판정에는 `expected/manuscript/`의 원본을 사용한다. 각 자료의 동봉·재배포 범위는 매니페스트의 권리 항목에서 확인한다.

로컬 검토용 재현 패키지(압축 파일 `d03-repro.zip`, 풀면 `d03-repro/` 폴더)의 사용 설명이다. 독자는 이 저장소와 Git 이력 없이 패키지만 받은 사람이다. 이 문서는 패키지의 `README.ko.md`에 대응한다. 판정 규칙의 원문은 `docs/research/d03-reproduction-rules.md`이며 패키지에는 `RULES.ko.md`로 들어간다.

## 1. 목적과 범위

- 아래 판본에 해당하는 논문 원고(`docs/research/image-first-paper-draft.ko.md`)의 표 1–3과 그림 1–4를 기록된 원자료에서 다시 만들고 원고와 대조한다. (`docs/research/d03-reproduction-rules.md:3,7-17`)
- 새 모델 호출과 과금은 없다.
- 범위 밖: R09 외적 타당도 확장 자료와 일반화 주장. 이 패키지는 D03의 기존 실험을 다룬다. (`docs/research/d01-claim-alignment.md:5`)
- 이 대조는 원고 수치와 그림이 기록된 원자료에서 다시 나오는지만 본다. 정성 판단 자체의 타당성은 다시 평가하지 않는다. (`docs/research/d03-reproduction-rules.md:37`)

### 판본별 안내

아래 표의 원고 판본은 세 가지이며, 원고·부록 짝 판본은 표 뒤에 따로 적는다. 이 안내의 독자용 원고와 PDF 인도 검사는 11월 26일판·27일판에 새 도구를 조합한 패키지(`d03-manifest-3`, `deliveryVersion: 1`)에서 제공한다. 이전 도구로 만든 ZIP의 구성과 판정은 해당 ZIP에 들어 있는 안내를 따른다.

| 판본 | 데이터(소스) 커밋 | 도구 커밋 | 패키지 생성 인자(유지관리자용) | ZIP SHA-256 |
|---|---|---|---|---|
| 기존판 | `33d68436621b3db90fbed4b4cc6385e76b4961d3` | 지정하지 않음(단독 구성) | `--commit`만 쓴다. 같은 ZIP이 재현된다 | `e7d3cdfce2b91398957450f01e1eba679d6d5203cf6c9c4289eb4136ed0ad607` |
| 개정 논문판(2026-11-26) | `5270a65a0eaa8263aaa1e041d5f3a1ec7b7fbe78` | `79db78e6c7c7b56658be0f10e45bd4c1f5752d3c` | `--commit <source> --tools-commit <도구 커밋 전체 해시> --out <새 폴더>` | `cdeba5e8814923822c6c9c7ed526be286a03e832a316f74f48b8d655090a144c` |
| 2026-11-27판 | `a768783cd894f9ab2b715de7d28707b59da279bf` | 새 독자용 실행기 커밋(필수). 전체 해시는 인계 기록 또는 빌드 기록에서 확인해 지정한다 | `--commit <source> --tools-commit <도구 커밋 전체 해시> --out <새 폴더>` | 이 안내에는 적지 않는다 |

- 보존한 11월 27일 ZIP의 도구 커밋은 `45473e113bfa27cbe49d0e07c32bac0ed2145c88`이고 SHA-256은 `d19c1d2ea4186a45cd6b3b63c84ef1322f5f3b9b9e3081c63d881cf60dc8270f`다. 새 도구 조합의 지문과 도구 커밋은 작업 인계에 기록한다.
- 결정적으로 다시 만들려면 도구 커밋을 전체 해시로 명시해 고정해야 한다. 유지관리자가 개정 논문판이나 2026-11-27판의 `--tools-commit`을 생략하면 현재 저장소 HEAD를 사용한다. 배포용 사본을 다시 만들 때는 매니페스트에 기록된 전체 도구 커밋을 지정한다. 패키지를 받은 독자의 이 README에 따른 확인과 `all` 실행(5절)에는 여전히 Git이 필요 없다.
- 2026-11-26 개정 논문판 ZIP은 위 도구 커밋으로 만든 그대로 보관한다. 같은 데이터는 새 독자용 실행기 커밋으로도 만들 수 있지만 ZIP 바이트가 달라지며, 보관한 ZIP과 같은 파일이 아니다.
- 2026-11-27판은 새 독자용 실행기가 필요하다.
- 개정 논문판과 2026-11-27판의 메타데이터에는 `baseCommit`, `manuscriptBlob`, `toolsCommit`을 기록하고, 도구 커밋에서 가져온 독자용 실행기와 안내 파일에는 파일별 `sourceCommit`을 기록한다.
- 개정 논문판과 2026-11-27판의 F2에는 그림 2 캡션 수치 대조가 추가된다. 새 독자용 실행기에는 F2 검사가 더 있다(7절).

### 원고·부록 짝 판본 (로컬 식별용)

원고 한 개와 결과 부록 한 개를 고정한 판본이다. 위 표의 판본과 그 보관 ZIP은 바뀌지 않는다.

| 대상 | 커밋 | 경로 | Git blob | SHA-256 |
|---|---|---|---|---|
| 원고 | `baea232391b2ab84c0f2d5d638afbc0edb927f9d` | `docs/research/image-first-paper-draft.ko.md` | `fa7bea5354158a935d6577929467cb69f697f3cb` | `6c9d3f2701c04f724cf90a5449eb2af03a51ad5fa172b7f93940f852c3f39bbe` |
| 부록 | `8867a806f005ffcde8137fc0b454ef5d8ded251b` | `docs/research/2026-10-16-experiment2-results.md` | `0ea0feabab4ef2986a4cb3307927c1c886d63aad` | `f8a4c6896db37a6e76a8233fe385814a3300974e013dc75e09c225291af2c2f8` |

- **익명 심사 파일이 아니다.** 고정 원고 원문에 저자를 식별할 수 있는 공개 주소가 있다. 이 ZIP은 로컬 기술 재현용이며, 별도로 확인하는 익명 PDF·HWP·HTML과 섞지 않는다. 외부로 보내지 않는다.
- 유지관리자 생성: `--commit baea232391b2ab84c0f2d5d638afbc0edb927f9d --tools-commit <짝 판본을 선언한 도구 커밋 전체 해시> --out <새 폴더>`. 원본은 작업 사본이 아니라 Git 객체에서 읽는다. 커밋·경로·blob·SHA-256 중 하나라도 다르거나 객체가 없으면 출력 폴더를 만들지 않고 종료 코드 2다. 이전 도구 커밋은 거부한다.
- 추가 파일: `expected/appendix/2026-10-16-experiment2-results.md`(부록 원본 바이트 그대로)와 `PAIRED-TABLE.ko.md`(부록 66–87행, A·D 짝 표 8열 × 10행). 짝 표의 행은 원문 그대로이고 결과 파일 링크 대상만 패키지 경로로 바꾼다.
- `READER.ko.md`에서는 부록의 공개 주소 링크 한 곳만 `PAIRED-TABLE.ko.md`로 바꾼다. `expected/manuscript/`의 원고는 고치지 않는다. 부록 전문 안의 상대 링크는 원문 그대로라 패키지에서 열리지 않을 수 있다.
- `verify-manifest`·`all`·`compare`는 부록이나 짝 표가 없거나 바뀌었거나, 매니페스트의 `pairedEdition`·커밋 기록이 고정값과 다르면 종료 코드 2로 거부한다. 매니페스트의 해시를 함께 고쳐도 통과하지 않는다. 원래 파일을 되돌리면 다시 통과한다.
- 7개 항목의 판정 범위는 같다. 짝 표의 칸을 원자료에서 다시 계산하는 일은 이 실행기의 판정에 들어 있지 않으며 별도의 독립 점검으로 한다.

## 2. 대상 7항목

| ID | 원고 위치 | 재생성 경로 |
|---|---|---|
| T1 | 표 1 (정성 문헌 비교) | 고정 사양 `table1-spec.json`에서 표를 다시 만들고 인용 대응을 확인 |
| T2 | 표 2 (실험 2 가설) | `summarize.mjs` → `exp2-analyze.mjs`(seed 20261016) |
| T3 | 표 3 (실험 3 가설과 비용 패널) | `session-summarize.mjs` → `session-analyze.mjs`(seed 20261015) |
| F1 | 그림 1 `fig1_rq1_billed_tokens` | `make_figures.py`의 `fig1_rq1` |
| F2 | 그림 2 `exp2/heldout/fig5_exp2_accuracy_vs_tokens` | 재생성한 `graded.jsonl` → `exp2_figures.py` |
| F3 | 그림 3 `fig2_heldout_accuracy_vs_tokens` | `figure-data.mjs` → `make_figures.py`의 `fig2_accuracy_tokens` |
| F4 | 그림 4 `fig3_heldout_late_recall` | 같은 데이터 → `fig3_late_recall` |

(근거: `docs/research/d03-reproduction-rules.md:7-15`)

그림 번호는 원고의 링크 순서이며 파일 이름의 번호와 다르다. (`docs/research/d03-reproduction-rules.md:17`)

## 3. 요구 환경

| 항목 | 요구 | 작성자 재현 환경 |
|---|---|---|
| 운영체제 | Windows, macOS, Linux | 작성자 기록은 Windows 한 가지이며 다른 OS 검증은 확인 불가 |
| Node.js | 22 이상(`research/package.json`의 `engines`), `node`가 PATH에 있어야 한다 | v24.18.0. 다른 버전은 검증하지 않았다 |
| Python | 3.12 | 3.12.10 |
| Python 패키지 | 패키지의 `requirements.txt`(matplotlib 3.11.1, numpy 2.5.1, PDF 렌더러 pypdfium2 5.15.1과 의존 패키지 고정 버전) | 같음 |
| 그림 글꼴 | matplotlib에 포함된 DejaVu Sans | 같음 |

- npm 설치는 필요 없다. 재생성 스크립트는 Node 내장 모듈만 쓴다.
- 원 실험 시점의 Node·Python 버전과 원래 그림을 만든 시점의 OS·폰트 렌더러는 기록이 없으면 미상이며 이번 재현 환경과 구분한다. (`docs/research/d03-reproduction-rules.md:95`)

## 4. 단계 A: 최초 의존성 설치

이 단계만 네트워크를 쓴다. 허용된 사전 준비다.

```text
python -m venv <venv폴더>
<venv의 python> -m pip install --require-hashes -r d03-repro/requirements-win-cp312.lock
```

- 해시 잠금 파일 `requirements-win-cp312.lock`은 Windows x64·CPython 3.12용 PyPI wheel의 SHA-256을 담는다. PDF 렌더러의 wheel 지문은 2026-11-27에 확인했다. 이 조합에서 쓴다.
- 다른 OS·Python에서는 버전만 고정한 `requirements.txt`를 쓴다: `<venv의 python> -m pip install -r d03-repro/requirements.txt`. 이 경우 wheel 해시는 검증되지 않는다.
- venv의 python은 Windows에서 `<venv>\Scripts\python.exe`, 그 외 `<venv>/bin/python`이다.

## 5. 단계 B: 오프라인 재생성과 대조

네트워크를 차단한 상태에서 실행한다. 출력 폴더는 아직 없는 새 폴더여야 한다.

```text
<venv python> d03-repro/tools/d03_repro.py all --package d03-repro --out <새 출력 폴더>
```

하위 명령을 따로 쓸 수 있다.

| 하위 명령 | 하는 일 | 인자 |
|---|---|---|
| `verify-manifest` | 패키지 파일 해시 확인 | `--package`만 |
| `guard-check` | 네트워크 차단 음성 대조(차단이 실제로 거부하는지) | `--package`, `--out` |
| `regenerate` | 매니페스트를 먼저 확인한 뒤 생성기 실행과 표 1–3 파일 작성. 손상·누락·추가 파일이 있으면 아무것도 실행하지 않고 종료 코드 2 | `--package`, `--out` |
| `compare` | 표·그림 7항목과 필수 PDF 4개 재대조 | `--package`, `--out` |

동작과 제한은 다음과 같다. (`docs/research/d03-reproduction-rules.md:80-85`)

- 출력 폴더가 이미 있으면 거부한다.
- 패키지 안에는 쓰지 않는다. 실행 전후 패키지 파일 해시를 비교한다.
- 공급자 API 키 환경변수(`OPENAI_API_KEY`, `ANTHROPIC_API_KEY` 등)는 하위 프로세스에서 제거한다.
- Node 하위 프로세스에는 fetch·TCP·UDP·DNS 차단 preload(`tools/guard/node-netguard.cjs`)를 `NODE_OPTIONS`로 적용한다.
- Python 하위 프로세스에는 `tools/guard/py/sitecustomize.py`를 `PYTHONPATH`로 적용한다.
- 차단 범위는 해당 프로세스와 하위 프로세스다. 시스템 방화벽은 바꾸지 않는다. 단계 A의 pip는 차단 밖이다.
- 한계: Python을 `-I`·`-E`·`-S`로 띄우거나 Node·Python이 아닌 실행 파일을 부르면 차단이 걸리지 않는다. 이번 생성기는 그런 호출을 하지 않는다.
- 오프라인 조건은 두 가지를 따로 확인한다.
  - 사전 음성 대조(`guard-check`): 일부러 네트워크를 호출해 차단되는지 본다. 기록은 `logs/network-guard-check.jsonl`이다.
  - 재생성 자체의 오프라인 조건: 재생성 단계마다 차단 장치가 시작된 기록이 있어야 하고, 차단된 호출은 0건이어야 한다. 기록은 `logs/network.jsonl`이다.
- 재생성 조건이 깨지면 7항목 판정과 별도로 미통과다. 종료 코드는 4이고, 보고서에 가드 없는 단계와 차단 기록 수를 적는다.
- 가드 기록은 단계 이름(`D03_STEP`)과 인터프리터 종류(Node·Python)로 대조한다. 단계마다 그 단계를 실행한 인터프리터가 차단 장치를 시작한 기록이 있어야 하고, 그 인터프리터는 실행기가 띄운 프로세스 자신이거나 그 직접 자식이어야 한다(기록의 pid·ppid로 확인). 그래서 venv의 `python.exe`처럼 실제 인터프리터를 자식으로 띄우는 런처를 써도 되고, 더 먼 프로세스의 기록은 인정하지 않는다. 검증한 환경은 Windows의 `node.exe`, 해시 잠금 venv의 `python.exe`, 전역 `python.exe`다.
- `logs/*.log`의 첫 줄에는 실행한 명령이 로컬 절대 경로로 남는다. 출력 폴더를 다른 사람과 나눌 때는 `report.json`·`runs.json`·`outputs-manifest.json`을 쓴다. 이 세 파일은 경로를 `<out>`·`<package>`로 적는다.
- `report.json`과 `report.md`는 원래 `all` 실행의 기록이다. 이후 출력 파일을 바꿔 재대조했다면 **최근 시도는 `compare.json`**에서 확인한다. 완료된 시도는 `compare.md`, `outputs-manifest.json`, 명령 출력에도 같은 `runId`(실행 ID)를 기록한다. `startedAt`·`finishedAt`은 UTC 시각이다.
- `status`가 `passed`이면 이번 재대조가 통과했고, `failed`이면 필수 검사를 통과하지 못했다. `refused`는 입력 전제조건이 충족되지 않았다는 뜻이며, 수행하지 않은 검사 수치는 `null`이다. `running`은 아직 종료 결과를 기록하지 않은 상태다. 중단 직후 Markdown에 같은 ID가 있어도 JSON의 상태를 우선한다. `lastSuccess`는 **이번 시도 직전의 성공 요약**이다. 이전 버전 기록에 실행 ID나 시각이 없으면 해당 값을 `null`로 둔다.
- 보조 파일은 `secondaryEqualCount`/`secondaryTotal`로 읽고, 바이트가 다른 파일은 `secondaryWarnings`에서 확인한다. 과학 판정 7/7과 필수 PDF 4/4가 통과했다면 보조 차이는 경고로 남고 종료 코드는 0이다. 생성 분석 JSON을 해석할 수 없으면 이를 사용하는 각 항목에 `NOT-REPRODUCIBLE`과 파일 경로가 붙으며 종료 코드는 1이다. 독립적인 항목과 PDF는 계속 검사한다.
- `compare`에는 성공한 재생성 기록 `runs.json`이 필요하다. 이를 읽을 수 없거나 패키지 매니페스트 검증에 실패하면 종료 코드 2, 재생성의 오프라인 조건을 확인할 수 없으면 4다. 기존 실행 기록이 있는 폴더에는 최근 거부 결과를 남긴다. 빈 폴더에는 비교 보고서를 만들지 않는다. 다른 프로세스가 작성 중이거나 출력 파일을 쓸 수 없다는 오류가 나면 새 실행 ID가 발급됐는지와 명령 종료 코드를 확인한다. 새 ID가 없으면 기존 파일을 이번 시도의 결과로 인용하지 않는다. 충돌이 해소된 뒤 다시 실행한다. 디스크에 남아 있는 `.compare.lock` 파일 자체는 실행 상태를 뜻하지 않는다.
- 빈 출력 폴더에 기준 이미지나 집계표를 복사해 성공으로 처리하지 않는다. 기준 파일은 `expected/`에만 있고 생성기 작업 폴더에 들어가지 않는다.

## 6. 결과 읽기

| 경로 | 내용 |
|---|---|
| `<out>/report.md` | 사람이 읽는 판정 보고 |
| `<out>/report.json` | 항목별 판정(MATCH / MATCH-WITHIN-TOLERANCE / MISMATCH / NOT-REPRODUCIBLE)과 세부 검사 |
| `<out>/env.json` | 실제 사용한 Node·Python·패키지 버전, 폰트 파일 |
| `<out>/logs/` | 명령별 표준출력, 종료 코드, 소요 시간 |
| `<out>/generated/tables/table1.md`, `table2.md`, `table3.md` | 재생성한 논문 표 1–3. 표 3에는 가설 판정 패널과 비용 패널이 모두 있다. T1–T3 판정은 이 파일에서 읽은 셀을 원고 표와 대조한 결과다 |
| `<out>/generated/` | 그 밖의 재생성 산출물(집계 JSON, 그림 PNG·PDF, 세션 자료). 표 파일을 포함해 36개다 |
| `<out>/outputs-manifest.json` | 출력 기록. 입력 `MANIFEST.json`의 SHA-256, 7개 대상별 파일 상대경로·크기·SHA-256, 그 파일을 만든 재생성 단계와 명령, 대조 명령, 판정, 생성 파일 전체 목록 |
| `<out>/runs.json` | 재생성 단계별 명령(경로는 `<out>`·`<package>`로 표기), 종료 코드, 소요 시간, pid, 오프라인 조건 |
| `<out>/probe-*.json` | 그림 객체 기록(축, 계열, 오차 막대, 라벨, 범례) |

종료 코드는 다음과 같다.

| 코드 | 뜻 |
|---|---|
| 0 | 과학 판정 7/7, PDF 인도 판정 4/4, 재생성 오프라인 조건 통과 |
| 1 | 판정 실패 또는 불일치 |
| 2 | 매니페스트·입력 오류. 재생성 전에 멈춘다 |
| 3 | 사전 네트워크 차단 음성 대조 실패. 재생성 전에 멈춘다 |
| 4 | 재생성이 오프라인 조건을 깨뜨림(가드 기록이 없는 단계, 또는 차단된 호출). 7항목 판정과 별도로 보고한다 |

## 7. 판정 규칙 요약

원문은 패키지의 `RULES.ko.md`(저장소의 `docs/research/d03-reproduction-rules.md`)다. 아래는 요약이다.

- 판정 네 가지. (`docs/research/d03-reproduction-rules.md:19-24`)
  - MATCH: 모든 검사가 정확히 일치한다.
  - MATCH-WITHIN-TOLERANCE: 수치·구조 검사는 모두 일치하고 렌더 허용 범위 안의 차이만 있다.
  - MISMATCH: 검사 하나라도 허용 범위를 넘는다. 입력·원고·판정 기준은 고치지 않고 차이를 보고한다.
  - NOT-REPRODUCIBLE: 필요한 입력·seed·생성기가 없어 실행할 수 없다.
- 패키지 합격은 MATCH와 MATCH-WITHIN-TOLERANCE의 합이 7/7이고 필수 그림 PDF 4개가 인도 검사를 통과하며, 매니페스트 무결성, 빈 경로 재실행과 오프라인 검증, 공개 범위 점검이 모두 통과한 경우다. (`docs/research/d03-reproduction-rules.md:26`)
- T1: 사양과의 셀 단위 일치, 인용 번호와 참고문헌 대응, 참고문헌 작업 기록과의 문자열 일치, 표가 처음 들어간 판과의 일치. (`docs/research/d03-reproduction-rules.md:28-37`)
- T2·T3: 고정한 사양(bootstrap 10,000회, 각 seed, percentile 95%, margin −5%p)으로 재생성 JSON에서 셀 문자열을 만들어 원고 셀과 비교한다. 재생성한 분석·요약 파일의 기준 커밋 파일과의 바이트 일치는 보조 증거다. (`docs/research/d03-reproduction-rules.md:39-60`)
- F1–F4: 기초 수치(허용 오차 절댓값 1e-9), 축과 표식, 렌더 순으로 본다. (`docs/research/d03-reproduction-rules.md:62-76`)
  - 렌더가 바이트 동일이거나 해독한 RGBA 배열이 같으면 렌더 일치다.
  - 다르면 크기가 같고, 다른 픽셀 비율 0.5% 이하, 평균 절대 차이 2/255 이하이며 앞 두 단계가 모두 통과한 경우에만 허용 범위 안으로 본다.
  - 크기가 다르거나 범위를 넘으면 MISMATCH다.
  - PDF의 SHA-256은 파일 식별용으로 기록한다. 각 PDF의 한 페이지를 직접 렌더링해 매니페스트로 확인한 대응 PNG와 시각적으로 대조한다.
- 개정 논문판과 2026-11-27판의 F2는 한국어 그림 2 캡션의 수치도 대조한다. (`RULES.ko.md` 8절)
  - GPT-4o와 Haiku 4.5 각각에 대해 A, B, C, D, E, D′의 여섯 점을 확인한다. D′는 탐색 조건이다.
  - 질의당 평균 총 입력 토큰은 정수로, family 평균 내용 정확도는 소수 첫째 자리로 반올림한다(half-up, 예: 81.25 → 81.3). 대조하는 수치는 모두 24개다.
  - 점의 누락, 중복, 잘못된 라벨, 틀린 수치가 있으면 F2는 실패다. 다른 6개 항목의 판정 방식은 그대로다.
  - 결과는 `report.json`의 `compare.items` 중 F2 `data.caption`(`matchedValues`, `totalValues`, `points`)과 같은 F2의 `data.problems`에서 확인한다. `report.md`에는 개수가 표시된다.
- 새 독자용 실행기는 다음을 추가로 적용한다. (`RULES.ko.md` 8절)
  - F2 자료: 모델·arm마다 기대 질문 식별자를 확인하고, 질문마다 서로 다른 실제 조건 4개가 있는지 확인한다(36×4).
  - F2 렌더: 기존 전체 허용 범위에 더해 겹치지 않는 32×32 타일을 검사한다. RGBA는 흰 배경에 합성한다. 8비트 기준으로 보이는 RGB 채널 차이의 최댓값이 32 이상인 픽셀이 한 타일에 52개 이상이면 MISMATCH다. 가장자리의 부분 타일에도 같은 52개 기준을 쓴다.
  - 이 타일 검사는 작거나 흩어진 변화의 검출을 보장하지 않는다.
  - 다른 그림은 기존 전체 기준을 그대로 쓴다. 해독한 배열의 형태(shape)가 달라지면 거부한다.
- 육안 대조(독립 마일스톤 검토자의 나란히 보기)는 원 규칙의 4단계다. 실행기의 자동 판정은 1–3단계만 계산하고 `report.json`의 그림 항목에 `visual: pending-reviewer`로 남긴다. 육안 대조 결과는 검토자가 따로 기록한다.
- 확인하지 못한 값은 미상으로 적는다. (`docs/research/d03-reproduction-rules.md:93-95`)

## 8. 패키지 구성

| 경로 | 내용 |
|---|---|
| `README.ko.md` | 이 안내 |
| `READER.ko.md` | 오프라인 근거를 연결한 독자용 파생 원고 |
| `METHODS.ko.md` | 방법 보충(`selectWindow` 의사코드 전문, 판정자 모델, 보존할 범위, D02 편집 대응) |
| `RULES.ko.md` | 판정 규칙 |
| `MANIFEST.json` | 파일별 SHA-256, 바이트, 역할, 원 저장소 경로와 Git blob, 권리, 배포 등급 |
| `requirements.txt` | Python 패키지 고정 버전(해시 없음, 모든 플랫폼) |
| `requirements-win-cp312.lock` | 같은 버전의 Windows x64·CPython 3.12 wheel SHA-256 잠금 |
| `tools/` | 실행기 `d03_repro.py`, 대조 `d03_checks.py`, 그림 기록 `d03_figprobe.py`, 차단 장치 `guard/` |
| `research/` | 생성기 코드와 원자료 |
| `expected/` | 고정 원고, 기준 산출물, 표 1 사양. 생성기 작업 폴더에는 들어가지 않는다 |

## 9. 자료별 공개 상태

세 등급이다: 공개 가능 / 제한 / 미확정.

| 자료 | 등급 | 근거와 조건 |
|---|---|---|
| 연구 코드(`research/src` 일부, `research/figures/*.py`, `tools/`) | 공개 가능 | 저장소 `LICENSE`(MIT License)로 이미 공개 저장소에 있다. (`LICENSE:1`) 라이선스 파일은 저작권자 이름이 있어 익명 심사용 사본에서 뺐다. 외부 배포 때 저작권 표기와 익명성의 처리는 별도 결정 대상이다 |
| 원자료(`rows.jsonl`, `responses.jsonl`, `calls.jsonl`, 세션 결과, `config.json`, 매니페스트) | 미확정 | 공개 저장소에 이미 커밋돼 있으나 공급자 모델 출력이 포함돼 있다. 외부 재배포는 공급자 이용약관 재확인 전까지 미확정이다 |
| 고정 원고(`expected/manuscript`)와 원고에서 가져온 표 1 사양·첫 판 발췌(`expected/table1-spec.json`, `expected/provenance/table1-abdaade.md`) | 제한(패키지 사본 기준) | 원고와 표 1 사양의 원본 파일은 이미 공개 저장소에 있다. 패키지로 묶어 외부에 배포하는 것만 익명 심사 때문에 보류한다 |
| 기준 그림·집계(`expected/`) | 공개 가능 | 공개 저장소에 있다. 단 원고와 묶은 배포는 심사 익명성 때문에 보류한다 |
| 조판본 HWP/PDF와 심사본 | 패키지에 넣지 않음 | D02 산출물은 공개 저장소에도 넣지 않았다. (`research/plans/2026-11-23-d02-ieie-typesetting.md:5`) |

외부 배포, 호스팅, DOI·URL 발급, 송부, 제출은 하지 않았다. 모두 별도 승인 대상이다.

## 10. 투고처 근거

- 대한전자공학회 투고규정 7항은 국문요약, 영문요약, 본문, 부록, 참고문헌의 순서를 정해 본문 부록을 열거한다. 공식 정규논문 양식 안내는 익명 심사를 명시한다. 이 두 자료만으로는 별도 온라인 보충 파일을 접수하는지 확인하지 못했다. 미확인으로 유지한다. (`research/plans/2026-11-23-d02-ieie-typesetting.md:12-16`)
- 출처:
  - https://www.theieie.org/download/paper_submission_guideline.pdf
  - https://www.theieie.org/board/?_0000_method=view&ncode=a008&num=4&page=1
- 확인일 2026-11-23(PM 확인). 이 문서의 작성자는 위 주소에 직접 접속하지 않았다. 위 내용은 D02 기록(`research/plans/2026-11-23-d02-ieie-typesetting.md`)과 PM 전달에 의존한다.

## 11. 승인에 관한 문장

이 안내는 새 행위(배포, 모델 호출, 과금)에 대한 승인을 만들지 않는다. 해당 행위는 그때마다 사용자의 별도 승인을 받는다.
