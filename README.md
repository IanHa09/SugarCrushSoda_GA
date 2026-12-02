# Candy Crush Soda LLM Agent

Candy Crush Soda 화면을 캡처해 비전 LLM으로 분석하고, 로컬 안전 검증을 통과한 인접 셀 `swap`을 실행하는 데스크톱 실험용 에이전트입니다. 행동 뒤 보드 변화를 관찰해 실패한 수를 기억하며, 별도의 **Survey Mode**로 화면·버튼·보상·부스터 같은 게임 구조를 수집해 Markdown 보고서로 만들 수 있습니다.

**Autodrive**는 Survey 기록을 남기면서 안전한 버튼을 직접 눌러 화면 전환 그래프를 만듭니다. 누르기 직전 버튼 위치를 확대해 다시 확인하고, 탭 뒤 화면 변화를 픽셀로 판정하며, 같은 화면은 이미지 지문으로 알아봅니다. 세션을 반복 실행하면서 적중률과 누적 화면·전환 수를 지표로 남깁니다.

기본값은 `DRY_RUN=true`입니다. LLM 분석과 좌표 검증은 수행하지만 실제 마우스 입력은 하지 않습니다.

## 파일 지도(무엇이 어디 있나)

`candy_soda_agent/`의 파이썬 파일은 세 묶음입니다. 지금 주력은 **화면 조사·구조도**이고, **게임 플레이**는 나중에 연결할 보드 퍼즐 풀기 코드라 autodrive에서는 쓰지 않습니다. 동작은 파이썬에, 바꿀 수 있는 지식(낱말 목록·프롬프트·장르 지식·화면 타입)은 `knowledge/`에 둡니다.

| 묶음 | 파일 | 하는 일 |
| --- | --- | --- |
| 화면 조사·구조도 | `navigation/navigator.py` | autodrive 본체: 캡처 → 분석 → 탭 → 탈출 |
| | `navigation/frontier.py` | 다음에 누를 버튼과 가는 길 계획 |
| | `navigation/graph.py`, `screen_index.py`, `observer.py` | 화면 노드·간선 저장, HOG로 같은 화면 판정, 화면 ID |
| | `navigation/ledger.py`, `policy.py` | 버튼별 시도 기록(원장), 버튼 이름 정리 |
| | `survey.py`, `survey_utils.py` | 화면 분석 프롬프트, 버튼 후보 정리 |
| | `tap_refine.py`, `tap_effect.py` | 누르기 전 위치 확인·나가기 찾기·탭바 찾기, 누른 뒤 화면 변화 판정 |
| | `ui_chrome.py` | 여러 화면에 공통인 탭바·버튼 |
| | `game_knowledge.py` | `knowledge/` 파일 읽기 |
| | `survey_report.py`, `survey_metrics.py`, `debug_survey_points.py` | 보고서, 지표, 클릭 위치 그림 |
| 게임 플레이(보드) | `agent.py`, `play_session.py`, `run_loop.py` | 보드를 보고 바꿀 칸 묻기, 한 프레임 처리, F8/F9 반복 |
| | `grid_detector.py`, `coordinate_mapper.py`, `reward.py`, `safety_guard.py` | 보드 격자, 칸 → 화면 좌표, 수 결과 판정, 실행 전 검사 |
| | `calibrate_region.py`, `preview_capture.py` | 보드 영역 보정·미리보기 도구 |
| 공통 | `main.py`, `cli.py`, `config.py`, `hotkeys.py` | 실행 진입점, 옵션, 설정 |
| | `capture.py`, `capture_modes.py`, `image_utils.py` | 화면 캡처, 이미지 가공 |
| | `llm_request.py`, `schemas.py` | OpenAI 호출, 응답 형식 |
| | `action_executor.py`, `storage.py` | 실제 탭·드래그·뒤로·게임 재시작, 기록 저장 |
| 지식(코드 아님) | `knowledge/games.txt`, `ui_knowledge.json`, `screen_types.json` | 게임 → 장르, 장르 수준 UI 형태·플레이/외부 버튼 이름, 화면 타입 |
| | `knowledge/map_knowledge.json` | 장르 화면 지도(기대 그래프): 화면 역할 노드와 흔한 전환 간선 |
| | `knowledge/label_rules.json` | 버튼 이름 낱말 목록: UI 명사, 별칭, 꾸밈 낱말, 위험 낱말 |
| | `knowledge/prompts/*.txt` | 누르기 전 확인(`tap_refine`), 나가기 찾기(`exit_finder`), 탭바 찾기(`nav_tabs`) 프롬프트 |

## 다른 게임 추가하기

코드는 특정 게임을 모르게 짰지만, 다른 게임에서는 아직 검증하지 않았습니다. 아래 순서로 설정만 바꿔 시험 run을 돌려 보고, 문제가 보이는 항목부터 고칩니다.

1. **게임 목록**: `candy_soda_agent/knowledge/games.txt`에 `게임제목, 장르, 패키지` 한 줄을 더합니다. 매치3면 `match3`, 아니면 우선 `_default`(장르 공통 지식만 씀). 패키지는 `adb shell pm list packages <일부 이름>`으로 확인합니다. `.env`는 고치지 않습니다.
2. **게임 고르기**: 실행할 때마다 `game_select.py`가 정합니다. 순서는 `--game "게임제목"`(`make autodrive GAME="Royal Match"`) → adb로 지금 앞에 떠 있는 앱의 패키지와 같은 줄 → 목록에서 번호 선택(Enter = 지난번 게임)입니다.
   - 시작 로그 `[GAME] 제목 (adb 감지) -> output/<폴더>/` 줄에서 고른 게임과 결과 폴더를 확인합니다.
   - 결과 폴더는 제목에서 만듭니다(`Royal Match` → `output/royal_match/`). 게임마다 폴더가 갈려 그래프가 섞이지 않습니다.
   - 고른 게임은 `output/current_game.txt`에 남아, `make metrics`·`make debug-points`도 같은 게임 폴더를 봅니다.
   - `GAME_WINDOW_TITLE`(`.env`): 캡처할 에뮬레이터 창 제목(`CAPTURE_MODE=window`일 때). 같은 에뮬레이터면 그대로 둡니다.
3. **새 장르라면** `knowledge/ui_knowledge.json`의 `genres`에 그 장르를 더합니다(`layout_hints`, `nav_bar.position`/`max_tabs`, `play_entry_labels`, `play_exit_labels`, `home_screen_types`). `nav_bar.position`이 `none`이면 탭바 찾기가 꺼집니다. 화면 타입은 모든 장르 공통(`"*"`)이라 보통 그대로 둡니다. `knowledge/map_knowledge.json`의 `genres`에도 그 장르 층(장르에만 있는 화면 역할·전환)을 더하면 조사 프롬프트의 화면 역할 목록과 보고서의 Genre Map이 그 장르에 맞춰집니다. 안 더하면 `_default`(모바일 게임 공통) 지도만 씁니다.
4. **UI 언어가 한국어·영어가 아니면** 그 언어의 낱말을 더합니다: `ui_knowledge.json`의 `play_entry_labels`·`external_labels`, `label_rules.json`의 `action_aliases`·`risky_exit_tokens`. 안 더하면 플레이 진입·결제·공유 버튼을 못 거릅니다.
5. **시험 run**: `make autodrive-new STEPS=20 REPEAT=1`로 짧게 돌리고 확인합니다.
   - `[NAV] … 탭바 탭` 줄: 탭을 다 찾는지(탭바 찾기는 화면 아래 16%만 봅니다. 위·옆 메뉴는 아직 안 됨).
   - `[AUTODRIVE 진단] … 노드가 N개가 됐습니다`: 같은 화면이 쪼개지면 `SCREEN_HOG_MAX_DISTANCE`(기본 0.15, 이 게임 캡처로 정한 값)를 조금 올리고, 다른 화면이 합쳐지면(보고서의 `합쳐짐 의심`) 내립니다.
   - `[TAB] … 탭 화면이 열렸습니다`: 탭바 탭 좌표가 빗나간 것입니다. 자주 나오면 탭바 찾기 좌표를 봐야 합니다.
   - `[SKIP]` 줄: 플레이 진입·게임 밖·광고·뽑기 버튼을 제대로 거르는지.
   - `[POPUP]` 줄: 팝업에서 더 볼 것이 없을 때 X부터 차례로 눌러 나가는지.

알려진 한계: 세로 화면·안드로이드 에뮬레이터(adb) 기준으로만 써 봤고, 게임 재시작은 `monkey` 명령을 써서 이 명령이 없는 에뮬레이터(실측: LDPlayer)에서는 실패합니다.

## 현재 구현 상태

| 영역 | 상태 | 설명 |
| --- | --- | --- |
| 화면 캡처 | 구현 | MSS로 보드, 게임 창 또는 모니터 캡처 |
| 보드 크기 감지 | 구현 | 반복 경계로 행·열을 추정하고 실패하면 고정값 사용 |
| 행동 추천 | 구현 | OpenAI 비전 모델의 구조화 응답으로 `wait` 또는 `swap` 선택 |
| 로컬 안전 검증 | 구현 | UI 상태, 보드 안정성, 좌표 범위, 인접성, 최소 확신도 검사 |
| 실제 마우스 조작 | 선택적 구현 | `DRY_RUN=false`이고 게임 창을 확인한 경우에만 드래그·탭 |
| 결과 관찰·메모리 | 구현 | 화면 변화로 결과를 분류하고 실패한 수와 역방향 수를 제외 |
| 게임 구조 조사 | 구현 | 화면 요소와 안전·위험 버튼 후보를 기록하고 보고서 생성 |
| 자동 탐색(Autodrive) | 구현 | 프론티어(안 눌러본 화면·행동)를 따라 이동하며 전환 그래프와 시도 원장 갱신 |
| 화면 식별 | 구현 | 이미지 지문(dHash)을 1차 기준으로, 버튼 목록을 보조 기준으로 같은 화면 판정 |
| 클릭 정확도 보정 | 구현 | 픽셀 bbox 좌표, 누르기 직전 확대 재확인, 탭 효과(빗나감) 판정 |
| 탈출 사다리 | 구현 | 갇히면 Android 뒤로(adb) → 나가기 요소 찾기 → 닫기류 다시 누르기 → 다시 분석 → 다른 버튼 눌러보기 → 게임 재시작. 같은 화면 2개 이하를 오가면(순환) 다시 분석부터 |
| 공통 UI(네비게이션 바) | 구현 | 화면들이 공유하는 위/아래 띠를 이미지로 찾고, 공통 버튼은 한 번만 눌러 지름길로 사용 |
| 게임 지식 파일 | 구현 | `knowledge/`의 게임·장르 목록, 장르별 UI 관례, 화면 타입 분류표를 조사 프롬프트와 탐색 규칙에 사용 |
| 장르 화면 지도 | 구현 | 장르 수준 기대 그래프(`map_knowledge.json`)로 화면마다 역할(`screen_role`)을 붙이고, 보고서에서 찾은·못 찾은 역할과 지도에 없는 전환을 보여 줌. 탐색 순서에는 아직 안 씀 |
| 플레이 회피 | 구현 | 플레이 진입 버튼은 기록만 하고, 플레이 화면에 들어가면 나가기 버튼·탈출 사다리로 홈까지 나옴(`PLAY_POLICY`) |
| 탐색 지표 | 구현 | 세션별 탭 적중률과 누적 화면·전환 수를 `metrics.md`/`metrics.csv`로 저장 |
| 영상 분석 | 현재 미포함 | 과거 파이프라인은 제거되었으며 필요하면 별도 모듈로 복원 가능 |
| 규칙 기반 최적 솔버 | 미구현 | 가능한 수 전체의 점수·목표 달성도를 계산하지 않음 |

주요 알고리즘과 자료구조는 [ALGORITHMS.md](ALGORITHMS.md)에 정리되어 있습니다.

## 동작 흐름

```mermaid
flowchart TD
    A[화면 캡처] --> B[보드 crop 및 행·열 감지]
    B --> C[보드 fingerprint와 과거 실패 수 조회]
    C --> D[LLM 화면 분석]
    D --> E{로컬 안전 검증}
    E -->|wait 또는 차단| F[판단·메모리 저장]
    E -->|유효한 swap| G{DRY_RUN}
    G -->|true| F
    G -->|false| H[게임 창 확인 후 마우스 drag]
    H --> I[행동 후 보드 관찰]
    I --> J[결과·보상 저장]
    J --> F
    A --> K[Survey Mode]
    K --> R{아는 화면인가}
    R -->|아니오: LLM 분석| L[화면 요소·버튼 후보 bbox 기록]
    R -->|예: 첫 분석 재사용| N
    L --> N[Autodrive: 프론티어 선택]
    N --> O[확대 재확인 후 탭]
    O --> P[화면 안정 대기·탭 효과 판정]
    P --> Q[지문으로 노드 판정·그래프/원장 갱신]
    Q --> K
    L --> M[중복 제거 및 Markdown 보고서·지표]
```

플레이 모드의 행동 결과는 다음처럼 처리합니다.

| 결과 | 의미 | 보상 | 후속 처리 |
| --- | --- | ---: | --- |
| `accepted` | 최종 보드 변화가 기준 이상 | `+1` | 정상 진행 |
| `rejected` | 변화가 생겼다가 원래 보드로 복귀 | `-1` | 같은 수와 역방향 수 제외 |
| `no_change` | 의미 있는 변화가 없음 | `-1` | 같은 수와 역방향 수 제외 |
| `unclear` | 제한 시간 안에 결과가 안정되지 않음 | `0` | 판단 보류 |

포커스, 권한, 마우스 제어 오류 같은 실행 환경 문제는 게임 규칙 실패로 학습하지 않고 보상 `0`으로 저장합니다.

## 설치

Python 3.9 이상의 데스크톱 환경에서 가상환경을 만든 뒤 의존성을 설치합니다.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r candy_soda_agent/requirements.txt
cp candy_soda_agent/.env.example candy_soda_agent/.env
```

Windows PowerShell에서는 가상환경 활성화 명령으로 `.\.venv\Scripts\Activate.ps1`을 사용합니다. `make`가 있다면 `make setup` 한 번으로 위 과정을 대신할 수 있습니다.

## 설정

`candy_soda_agent/.env`에 API와 실행 정책을 설정합니다. 이 파일은 Git에서 제외되므로 실제 API 키를 커밋하지 마세요.

```env
OPENAI_API_KEY=
OPENAI_MODEL=gpt-5-mini
OPENAI_SURVEY_MODEL=gpt-4o-mini
FULL_IMAGE_DETAIL=low
BOARD_IMAGE_DETAIL=high
LLM_MAX_OUTPUT_TOKENS=600
SURVEY_LLM_MAX_OUTPUT_TOKENS=900
AUTO_GRID=true
MONITOR_INDEX=1
CAPTURE_MODE=window
DRY_RUN=true
GAME_WINDOW_TITLE=
SURVEY_ALLOW_TAPS=false
SURVEY_MIN_BUTTON_CONFIDENCE=0.60
SURVEY_DEDUP_SCAN_LIMIT=500
# 클릭 정확도: 누르기 직전 확대 재확인(true/false)과 그때 쓰는 모델
TAP_REFINE=true
OPENAI_TAP_MODEL=gpt-4.1-mini
# 막혔을 때 보낼 Android 뒤로. ADB_PATH가 있으면 adb로 보냅니다(권장, 따옴표 없이 전체 경로)
ADB_PATH=C:\LDPlayer\LDPlayer14\adb.exe
ADB_SERIAL=
# ADB_PATH가 비어 있을 때만 쓰는 키보드 키. 빈 값이면 끔
BACK_KEY=
# 공통 UI 감지(게임 재시작 패키지는 knowledge/games.txt의 패키지 칸)
CHROME_DETECTION=true
```

주요 환경변수는 다음과 같습니다.

| 설정 | 설명 |
| --- | --- |
| `CAPTURE_MODE` | `board`, `window`, `monitor` 중 LLM에 보낼 화면 범위 |
| `DRY_RUN` | `true`면 실제 마우스 입력 차단 |
| `GAME_WINDOW_TITLE` | 실제 입력 전에 확인할 앱(에뮬레이터) 창 이름. 실동작 시 필수 |
| `AUTO_GRID` | 이미지 기반 행·열 자동 감지 사용 여부 |
| `FULL_IMAGE_DETAIL`, `BOARD_IMAGE_DETAIL` | 전체 UI와 보드 이미지의 API detail 수준 |
| `SURVEY_ALLOW_TAPS` | 조사 모드에서 안전 후보 버튼 탭 허용 여부 |
| `OPENAI_MODEL` / `OPENAI_SURVEY_MODEL` / `OPENAI_TAP_MODEL` | 플레이 모드(다음 수 추론, reasoning 모델 필요), 조사 모드(구조 문서화만), 탭 직전 위치 재확인(위치 인식이 나은 모델)에 각각 쓰는 모델. 기본값은 `gpt-5-mini` / `gpt-4o-mini` / `gpt-4.1-mini` |
| `TAP_REFINE` | 누르기 직전 확대 재확인 사용 여부. `false`면 조사 모델 좌표를 그대로 누름 |
| `ADB_PATH`, `ADB_SERIAL` | Android 뒤로와 게임 재시작에 쓰는 adb 경로(LDPlayer 설치 폴더의 `adb.exe`, 따옴표 없이)와 기기 이름. 에뮬레이터가 하나면 `ADB_SERIAL`은 비워 둠 |
| `BACK_KEY` | `ADB_PATH`가 비어 있을 때만 쓰는 키보드 뒤로 키. 기본은 빈 값(끔). LDPlayer는 ESC가 뒤로로 동작하지 않음 |
| `PLAY_POLICY` | `avoid`(기본): 플레이 진입 버튼은 안 누르고 플레이 화면에 들어가면 나옴. `handoff`: 나중에 플레이 전용 코드로 넘길 자리(지금은 avoid와 같음) |

Autodrive의 세부 동작은 아래 값으로 조정합니다. 모두 선택 항목이며 기본값으로 충분합니다.

| 설정 | 기본값 | 설명 |
| --- | ---: | --- |
| `SCREEN_HOG_MAX_DISTANCE` | `0.15` | 대표 화면 전체 중 HOG 거리(코사인)가 가장 가까운 노드가 이 값 이하면 화면 타입과 상관없이 같은 화면. `0`이면 끔 |
| `SCREEN_REUSE_MAX_DISTANCE` | `0.10` | 아는 화면 분석 재사용 기준. HOG 거리가 이 값 이하거나 직전과 픽셀이 같으면 LLM을 부르지 않고 그 화면의 첫 분석 결과를 다시 씀. `0`이면 끔(매번 분석) |
| `SCREEN_FINGERPRINT_MAX_DISTANCE` | `0.05` | 같은 화면 타입에서 이미지 지문 거리가 이 값 이하면 같은 화면. `0`이면 지문 매칭 끔 |
| `SCREEN_MATCH_MAX_BUTTON_DIFF` | `1` | 지문으로 못 찾았을 때, 버튼 목록이 이 개수 이하로만 다르면 같은 화면 |
| `SAME_SCREEN_PIXEL_THRESHOLD` | `0.01` | 두 캡처의 픽셀 차이가 이보다 작으면 "화면 그대로"(탭 빗나감·같은 노드 판정) |
| `TAP_REFINE_CROP_FRACTION` | `0.40` | 확대 재확인에서 잘라낼 정사각형 한 변(화면 긴 변 대비 비율) |
| `TAP_REFINE_MIN_CONFIDENCE` | `0.5` | 확대본에서 확신이 이보다 낮으면 전체 화면으로 한 번 더 찾음 |
| `TAP_REFINE_FULL_FALLBACK` | `false` | 위 전체 화면 재탐색 사용 여부. 실측에서 전체 화면 결과가 엉뚱한 곳(수백 px 밖)을 가리켜 기본으로 끔 |
| `POST_TAP_MIN_WAIT`, `POST_TAP_INTERVAL`, `POST_TAP_TIMEOUT` | `0.6`, `0.25`, `5.0` | 탭 뒤 화면이 멈출 때까지 기다리는 최소 대기·캡처 간격·최대 대기(초) |
| `POST_TAP_STABLE_FRAMES`, `POST_TAP_STABLE_THRESHOLD` | `2`, `0.01` | 연속 몇 프레임이 이 차이보다 작으면 "멈췄다"고 볼지 |
| `TAP_MISS_RETRIES` | `1` | 빗나감(`missed`) 뒤 다시 누르는 횟수 |
| `STUCK_BACK_KEY_MAX` | `2` | 탈출 사다리 1단계(뒤로)가 화면을 못 바꾼 횟수가 이만큼 쌓이면 다음 단계로 |
| `ESCAPE_EXIT_FINDER`, `ESCAPE_EXIT_FINDER_MAX` | `true`, `2` | 2단계(나가기 요소 찾기) 사용 여부와, 효과 없는 시도 허용 횟수 |
| `NEW_SCREEN_EXIT_FINDER` | `true` | 새 화면을 처음 분석할 때 나가기 요소 찾기를 한 번 돌려 찾은 X·닫기·홈 탭을 버튼 후보에 더함(홈·플레이 화면 제외) |
| `NAV_TAB_FINDER` | `true` | 새 화면을 처음 분석할 때 화면 아래 띠만 잘라 고해상도로 탭바 탭을 왼쪽부터 찾고, 조사 모델이 적은 탭바 후보를 그 결과로 바꿈(선택된 탭 제외, 게임 지식의 탭바 위치가 bottom/varies일 때만). 선택된 탭의 순서와 그 아래 뜬 이름은 그래프 노드의 `tab_index`·`tab_name`에 남겨 빗나간 탭 판정과 보고서 탭 이름에 씀. 팝업 화면(아래 [팝업 나가기](#팝업-나가기)의 판정)은 찾지 않음(띠만 잘라 봐서 팝업 뒤로 비친 탭을 다시 넣던 문제) |
| `ESCAPE_MAX_STREAK` | `8` | 정상 탭 없이 탈출이 이만큼 이어지면 바로 게임 재시작 단계로 |
| `STUCK_RESURVEY` | `true` | 탈출 사다리 4단계: 막힌 화면을 "막힘" 설명(눌러 본 버튼·화면에 없는 버튼, 탭바 포함 지시)을 붙여 한 번 더 분석하고 새 버튼을 그 화면 후보에 더함(화면당 세션 1번) |
| `STUCK_OTHER_BUTTONS_MAX` | `4` | 탈출 사다리 5단계: 그 화면의 다른 안전 버튼을 눌러 보는 최대 개수(화면당) |
| `STUCK_CYCLE_STEPS` | `6` | 새 화면·프론티어 탭 없이 이만큼 관찰하는 동안 화면이 2개 이하면 순환으로 보고 4단계부터 씀. `0`이면 끔 |
| `APP_RESTART_MAX`, `APP_RESTART_WAIT` | `2`, `20` | 세션당 게임 재시작 최대 횟수, 재시작 뒤 대기(초) |
| `CHROME_DETECTION`, `CHROME_MIN_SCREENS` | `true`, `3` | 공통 띠(네비게이션 바 등) 감지 사용 여부와, 띠로 인정할 최소 화면 수 |
| `CHROME_MASK_IDENTITY` | `true` | 같은 화면 판정(이미지 지문)에서 공통 띠를 빼고 비교 |
| `GLOBAL_ACTION_MIN_SCREENS`, `GLOBAL_ACTION_MAX_SPREAD_PX` | `3`, `30` | 같은 이름·같은 자리 버튼을 공통 버튼으로 볼 최소 화면 수와 위치 허용 오차(px) |
| `AUTODRIVE_STEP_PAUSE` | `0.5` | 스텝 사이 고정 대기(초) |
| `PLAY_EXIT_MAX_STEPS` | `8` | 플레이 화면에서 나오는 데 이 스텝 수를 넘기면 게임 재시작(못 하면 세션 중단 `play_stuck`) |
| `HOME_RESET_MAX_BACK_TAPS` | `6` | 루트로 돌아갈 때 home 버튼이 안 보이면 back을 누르는 최대 횟수 |
| `FRONTIER_MAX_REPLAN_ATTEMPTS`, `FRONTIER_MAX_MISSES` | `2`, `2` | 경로 재생 실패 시 루트 리셋 후 다시 시도하는 횟수 / 미시도 버튼이 연속으로 안 보이면 정리(`not_visible`)하는 관찰 횟수 |
| `FRONTIER_RETRY_MAX` | `1` | 프론티어가 바닥났을 때 실패로 닫힌 항목(`no_change`·`not_found`·`blocked`)을 다시 여는 횟수(항목별, run 전체 기준). `0`이면 끔 |
| `RUN_ID` | 자동 | 이어서 쓸 run 폴더 강제 지정 |

게임 제목·패키지·결과 폴더는 더 이상 `.env`에 두지 않습니다(`GAME_TITLE`, `GAME_PACKAGE`, `GAME_SLUG`가 남아 있으면 시작할 때 지워도 된다고 알려 줍니다). [다른 게임 추가하기](#다른-게임-추가하기)를 보세요.

화면 좌표와 감지 임계값은 `candy_soda_agent/config.py`에서 관리합니다.

- `MONITOR_INDEX`: 게임이 표시되는 모니터 번호
- `BOARD_OFFSET`: 선택한 모니터 기준 보드 영역
- `WINDOW_OFFSET`: `CAPTURE_MODE=window`에서 사용할 게임 창 영역
- `ROWS`, `COLS`: 자동 그리드 감지 실패 시 사용할 행·열 수
- `STABLE_THRESHOLD`, `NEW_BOARD_THRESHOLD`: 안정 화면과 새 보드 판단 기준
- `MAX_API_CALLS`, `API_COOLDOWN`: 자동 모드의 호출 상한과 최소 간격

레이아웃이나 해상도가 바뀌면 `BOARD_OFFSET`과 `WINDOW_OFFSET`을 다시 맞춰야 합니다. 자동 그리드는 행·열 수만 찾으며 보드의 화면 위치는 자동으로 찾지 않습니다.

## 실행

저장소 루트에서 `make`만 실행하면 모든 실행 명령을 확인할 수 있습니다. `Makefile`을 실행 명령의 단일 진입점으로 사용합니다.

```bash
# 처음 한 번만 실행: 가상환경·의존성 설치, .env 예시 파일 복사
make setup

# 가능한 명령과 설명 확인
make

# 캡처/보정
make preview
make calibrate

# 플레이
make once
make auto

# 구조 조사 및 보고서
make survey-once
make autodrive
make autodrive STEPS=20
make autodrive-repeat REPEAT=5
make autodrive-new REPEAT=5 STEPS=40
make survey-report

# 지표와 클릭 위치 진단
make metrics
make debug-points

# 단축키 모드와 테스트
make hotkeys
make test
```

파이썬 경로 기본값은 Windows에서 `.venv/Scripts/python.exe`, 그 외 환경에서 `.venv/bin/python`입니다. 다른 가상환경을 쓴다면 `make once PYTHON=python3`처럼 `PYTHON`을 넘길 수 있습니다. `make survey-auto`는 기존 `--survey-auto --survey-taps` 조합을 유지한 호환 명령입니다.

`make` 없이 직접 실행할 때 쓰는 주요 CLI 옵션은 다음과 같습니다. 전체 목록은 `python candy_soda_agent/main.py --help`로 확인합니다.

| 옵션 | 설명 |
| --- | --- |
| `--once`, `--auto` | 플레이 모드 한 번 분석 / 안정된 새 보드를 계속 분석 |
| `--survey-once` | 현재 화면의 게임 구조를 한 번 기록 |
| `--autodrive` (`--survey-auto`) | 자동 구조 조사. 실제 탭은 `--survey-taps` 필요 |
| `--autodrive-steps N` | 세션 하나의 최대 단계 수(기본 40) |
| `--autodrive-repeat N` | 세션을 N번 이어서 실행(같은 run에 누적, 세션마다 지표 갱신) |
| `--autodrive-pause 초` | 반복 실행에서 세션 사이 대기(기본 3초) |
| `--new-run` | 새 run 폴더로 시작. `current_run.txt`도 바뀌어 다음 실행부터 이 run을 이어감 |
| `--game 제목` | 조사할 게임(`games.txt`의 제목). 안 주면 adb로 감지하고, 못 하면 목록에서 고름 |
| `--survey-report` | 저장된 조사 로그로 보고서 재생성 |
| `--survey-metrics` | 현재 run의 세션별 지표(`metrics.md`/`metrics.csv`)를 계산하고 종료 |
| `--hotkeys` | F8/F9/ESC 단축키 모드 |

`--hotkeys`를 함께 사용하면 F8은 한 번 분석, F9는 자동 분석 시작·중지, ESC는 종료입니다. macOS에서는 단축키 라이브러리 문제를 피하기 위해 `--once` 또는 `--auto`를 권장합니다. `--autodrive`/`--survey-auto`와도 함께 쓸 수 있으며, 이때는 ESC만 의미가 있고(F8/F9는 대상 없음) 누르면 진행 중이던 탭까지 취소하고 지금까지 기록으로 보고서를 남긴 뒤 멈춥니다. 프로그램이 `BACK_KEY`로 ESC를 직접 보내는 동안에는 그 입력을 종료 요청으로 보지 않습니다.

실제 동작 전에는 반드시 `DRY_RUN=true`로 캡처 영역, 격자 번호, 추천 좌표를 확인하세요. `DRY_RUN=false`에서는 `GAME_WINDOW_TITLE`이 필요하며, macOS에서는 실행 앱에 **화면 기록**과 **손쉬운 사용** 권한을 부여해야 합니다.

`--survey-once`는 현재 화면만 기록합니다. `--autodrive`는 화면마다 같은 Survey 기록을 남기면서 실제 전환 그래프를 갱신합니다. `--survey-auto`는 호환 별칭이며, 실제 탭에는 `DRY_RUN=false`와 `SURVEY_ALLOW_TAPS=true` 또는 `--survey-taps`가 필요합니다. 구매, 광고 시청, 로그인, 계정 연결, 권한 요청 후보는 기록만 하고 누르지 않습니다.

### 클릭 정확도와 반복 실험

Autodrive는 탭 한 번을 이렇게 처리합니다.

0. 캡처하기 전에 게임 창(`GAME_WINDOW_TITLE`)이 맨 앞인지 보고, 아니면 앞으로 올린 뒤 0.5초 기다립니다(실제로 누르는 모드에서만). 캡처는 화면의 정해진 영역을 그대로 찍어서, 다른 창이 덮고 있으면 그 창을 분석하기 때문입니다(실측: 애니팡 1스텝에 Claude 앱을 찍고, 그 버튼 자리를 게임에서 눌러 환경설정이 열림). 못 올리면 `[FOCUS]` 줄을 찍고 계속합니다.
1. 조사 모델(`OPENAI_SURVEY_MODEL`)이 버튼마다 픽셀 bbox를 적고, 그 중심을 탭 좌표로 씁니다.
2. 누르기 직전 그 주변을 잘라 확대하고 열 글자/행 숫자 격자를 그려 `OPENAI_TAP_MODEL`(기본 `gpt-4.1-mini`)에게 위치를 다시 묻습니다(`TAP_REFINE=true`). 못 찾으면 누르지 않습니다(`not_found`, `TAP_REFINE_FULL_FALLBACK=true`면 전체 화면으로 한 번 더 찾음). 찾은 자리에 보인 글자가 누르면 안 되는 버튼(광고·뽑기·외부·플레이 진입, `never_tap`)이면 역시 누르지 않습니다(`not_found`, 실측: '무료 뽑기'가 바로 위 '광고 보고 무료 뽑기'로 옮겨져 광고에 5번 들어감). API 호출 자체가 실패하면 탐색을 멈추지 않고 처음 좌표로 누릅니다.
3. 탭 뒤 화면이 멈출 때까지 기다리고(`POST_TAP_*`), 픽셀이 그대로면 빗나감(`missed`)으로 보고 `TAP_MISS_RETRIES`번 다시 누른 뒤 `no_change`로 닫습니다. 탭바 탭(`넷째 탭 …`)을 눌렀는데 도착 화면에서 선택된 탭의 순서가 다를 때도 빗나감입니다(`[TAB]` 로그. 실측: 친구 화면에서 탭 좌표가 반 칸 밀려 넷째 탭 대신 홈을 눌렀고, 그 "넷째 탭 → 홈"이 공통 버튼 지름길로 퍼져 리셋이 팀↔상점을 오감). 빗나간 탭으로는 간선을 만들지 않고 공통 버튼 목적지로도 배우지 않습니다. 빗나간 버튼을 다시 누를 때는 처음 좌표 주변을 잘라 보지 않고 화면 전체에서 다시 찾습니다(`TAP_REFINE_FULL_FALLBACK`과 상관없이. 실측: 친구 화면 메시지함의 처음 좌표가 x=243, 실제는 약 530이라 확대 확인이 4번 다 옆 '친구' 칸을 골랐음).
4. 다음 캡처가 직전과 픽셀로 같으면(`SAME_SCREEN_PIXEL_THRESHOLD`) LLM이 화면 타입을 다르게 불러도 같은 노드로 셉니다.
5. 남은 프론티어가 없으면 끝내기 전에 실패로 닫힌 항목(`no_change`·`not_found`·`blocked`) 중 지금 화면에서 가는 길을 아는 것을 다시 엽니다(`[RETRY]` 로그, 항목마다 `FRONTIER_RETRY_MAX`번까지). 그래도 남은 실패 항목 수는 종료 메시지에 나옵니다.
6. 가는 길을 모르는 화면에 갇히면 아래 [탈출 사다리](#탈출-사다리)로 빠져나옵니다. 루트에서는 탈출하지 않습니다. 이어서 하는 run(또는 게임 재시작 직후)이 루트가 아닌 화면에서 시작하면 먼저 루트로 돌아갑니다.

```bash
make autodrive-new REPEAT=5 STEPS=40   # 새 run 폴더에서 40스텝 세션 5번
make autodrive-repeat REPEAT=5         # 현재 run에 이어서 5번
make metrics                           # 세션별 적중률·누적 화면/전환 (run 폴더의 metrics.md, metrics.csv)
make debug-points                      # 클릭 위치·bbox·보정 화살표를 캡처 위에 그려 확인
```

반복 실행은 프론티어가 소진(`converged`)되거나 취소·오류·클릭 차단이면 남은 세션을 건너뛰고, 가는 길을 몰라 끝난 세션(`unreachable`)은 다음 세션이 루트 정렬부터 다시 시작합니다. 세션마다 `metrics.md`를 갱신하며, 누적 화면·누적 전환이 세션을 거듭해도 거의 늘지 않으면 그래프가 수렴한 것입니다.

`survey_metrics.py`와 `debug_survey_points.py`는 `config.py`를 불러오지 않아 새 run 포인터를 만들지 않으므로 아무 때나 돌려도 됩니다. 특정 run을 보려면 `--run run_YYYY-MM-DD_HH-MM-SS`를 넘깁니다. 기준선 진단(run_2026-09-21_10-51-14)에서는 탭 24번 중 13번이 화면을 바꾸지 못해 적중률이 46%였습니다.

### Android 뒤로(adb)

뒤로는 `ADB_PATH`가 있으면 adb(`adb shell input keyevent 4`)로 보내고, 없으면 키보드 키 `BACK_KEY`를 누르며, 둘 다 비어 있으면 끕니다. LDPlayer는 ESC가 뒤로로 동작하지 않아(run_2026-10-02_08-33-21에서 73번 중 1번만 화면이 바뀜) adb를 권장합니다.

- 경로는 따옴표 없이 적습니다(큰따옴표 안의 `\a` 같은 글자는 이스케이프로 바뀝니다).
- LDPlayer 설정 > 기타 설정에서 ADB 디버깅(로컬 연결)을 켜야 할 수 있습니다.
- 에뮬레이터가 여러 개 떠 있으면 `adb devices`에 나온 이름(예: `emulator-5554`)을 `ADB_SERIAL`에 적습니다.
- autodrive는 시작할 때 `adb get-state`로 연결을, `pm list packages`로 게임 패키지(`games.txt`의 패키지 칸) 설치 여부를 확인합니다. adb 연결이 안 되면 API를 쓰기 전에 멈추고, 패키지만 없으면 게임 재시작 단계만 끕니다.

### 팝업 나가기

팝업은 들렀다 나가는 곳으로 봅니다. 아래 둘 중 하나면 팝업 화면입니다. 탭바 찾기 건너뛰기와 팝업 나가기가 같은 판정(`_is_popup_screen`)을 씁니다.

- 화면 아래 10% 띠(탭바 자리)의 평균 밝기가 루트 화면의 0.7~1.3배 밖: 팝업이 탭바까지 어둡게 덮었거나 탭바가 없는 화면(전체 화면 메뉴·광고)입니다. 실측(애니팡·캔디 19화면)에서 탭 화면은 1.00~1.01, 팝업·광고·전체 화면 메뉴는 0.07~0.38 또는 1.44~2.54로 갈렸습니다. 루트를 아직 모르는 첫 화면에서는 이 기준을 쓰지 않습니다.
- 조사 모델이 팝업 안(`region=popup`)에 나가기 버튼(X·닫기·확인·나중에·취소)을 적음. 조사 모델은 X를 빠뜨리거나(GIFT BOX) top_bar로 적기도(환경설정) 해서 이것만으로는 뒤로 비친 탭을 눌렀습니다.

팝업 화면에서는:


- 그 화면의 나가기 버튼은 프론티어(눌러 볼 후보)로 등록하지 않고 나가는 수단으로만 씁니다. 같은 팝업의 X와 확인을 따로 시험하려고 팝업을 다시 여는 왕복이 없어집니다(실측: 캔디 활동 안내 팝업).
- 팝업에 다른 버튼(메뉴 등)이 있으면 그것부터 눌러 봅니다. 더 볼 것이 없고 아는 길(간선)로 나갈 수도 없으면, 화면이 바뀔 때까지 아래 순서로 하나씩 씁니다(`POPUP_EXIT_STAGES`, `[POPUP]` 로그). 눌러도 그대로면 다음 수단으로 넘어갑니다.
  1. 화면의 나가기 버튼: X·닫기 → 뒤로·홈 → 확인·나중에·취소
  2. 나가기 요소 찾기: X를 찾고, 없으면 팝업 바깥의 어두운 곳(앞에서 눌러도 그대로였던 점은 피함)
  3. Android 뒤로
  4. 게임 재시작
- 나갈 때 쓴 버튼은 간선(팝업 → 원래 화면)으로 남아 구조도에 보입니다. 전부 확인해 탐색이 끝날 때도 팝업 위에서 끝내지 않고 나간 뒤 끝냅니다.
- 탭바 찾기를 하지 않습니다(`[NAV] … 팝업 화면으로 보고 탭바 찾기를 건너뜁니다`).
- '확인'이 다른 화면(예: 이벤트 화면)으로 보내는 팝업은 X가 먼저 먹히면 그 화면을 못 봅니다. '보러가기'·'이동'처럼 나가기 말이 아닌 버튼은 평소처럼 눌러 봅니다.

### 탈출 사다리

갇혔거나(남은 버튼으로 가는 길을 모름) 루트로 돌아가는데 홈/뒤로 버튼이 안 보이면 아래 순서로 시도합니다. 화면을 바꾼 단계는 계속 쓰고, 효과가 없으면 다음 단계로 넘어갑니다.

1. Android 뒤로(adb 또는 `BACK_KEY`): 효과 없으면 `STUCK_BACK_KEY_MAX`번까지
2. 나가기 요소 찾기(`OPENAI_TAP_MODEL`): 화면 전체에 격자를 그려 X/닫기/확인/홈 탭을 찾고, 없으면 팝업 바깥 어두운 곳을 누릅니다. 결제·광고·로그인 요소는 고르지 않고, 효과 없던 자리는 다시 고르지 않습니다(`ESCAPE_EXIT_FINDER_MAX`번까지).
3. 화면 후보 중 닫기·뒤로·확인류 버튼을 하나씩 다시 누르기(예전에 빗나간 것 포함, 확대 재확인 적용). 이 화면에서 이미 못 찾았거나(`not_found`) 눌러도 그대로였던(`no_change`) 버튼은 건너뜁니다.
4. 다시 분석(`STUCK_RESURVEY`): 저장된 분석을 두고 "이미 눌러 본 버튼 / 화면에 없는 버튼 / 탭바가 또렷하면 팝업이 아니니 탭을 모두 넣을 것"을 붙여 한 번 더 분석합니다. 새로 찾은 버튼은 그 화면의 저장된 분석(`decisions/`) 앞쪽에 더해져 다음 스텝에 평소 프론티어로 눌립니다(화면당 세션 1번, `[STUCK]` 로그).
5. 다른 버튼 눌러보기: 그 화면의 안전 버튼을 나가기류 → 이동 → 구조 → 진행 순으로 하나씩 누릅니다. 화면에 없음·화면 그대로·오가던 화면으로 가는 버튼, 결제·플레이 진입 버튼은 빼고 화면당 `STUCK_OTHER_BUTTONS_MAX`개까지입니다.
6. 게임 재시작: `adb shell am force-stop` 후 다시 실행(세션당 `APP_RESTART_MAX`번, 실행 뒤 `APP_RESTART_WAIT`초 대기). 재시작 뒤에는 직전 화면과 잇지 않고 첫 관찰처럼 시작합니다.

**순환 감지.** 새 화면도 프론티어 탭도 없이 `STUCK_CYCLE_STEPS`번 관찰하는 동안 본 화면이 2개 이하면(2026-10-12 실측: 친구 화면 ↔ 안내 팝업 14스텝 왕복) 막힌 것으로 봅니다. 경로 재생·리셋을 멈추고 위 4단계부터 쓰며, 오가던 화면 밖으로 나오거나 새 버튼을 누르면 풀립니다. 다 써도 못 나오면 `unreachable`로 끝나고, adb가 없으면 종료 메시지에 `ADB_PATH` 안내가 붙습니다.

**같은 길로 다시 빠지지 않게(2026-10-27 실측: 뒤로가 안 먹는 팀 화면에서 예전 "뒤로" 간선을 세션마다 다시 골라 맴돎).**
- 고장 난 간선: 경로를 따라가다 연달아 2번 예상한 화면으로 못 간 간선은 길 찾기에서 뺍니다(`graph.json`의 `failures`, `[PATH]` 로그). 그 전환이 실제로 다시 일어나면 되살아납니다.
- 아는 길로 루트 돌아가기: 리셋(시작 화면 정렬 포함)은 그래프에서 루트로 가는 길을 알면 그 길(예: 별 모양 탭 → 홈)로 갑니다. 모를 때만 닫기 → 홈 → 뒤로 버튼을 찾습니다. 홈 탭 이름을 몰라도, 뒤로가 안 먹는 탭 화면에서도 돌아갈 수 있습니다.
- 반복 맴돌기 포기: 같은 화면에서 맴돌기를 3번째 감지하면 그 화면들과 그쪽으로 가던 목표의 남은 프론티어를 포기(blocked)하고 다른 곳을 탐색합니다. 남은 곳이 없으면 세션이 끝납니다.

갇히기 전에 막는 장치도 있습니다. 조사 모델이 작은 X나 탭바를 후보에서 자주 빠뜨려(2026-10-12 실측: 레벨 시작 팝업의 X, 상점의 탭바) 분석을 재사용하는 동안 그 화면에서 나갈 버튼이 없던 문제가 있어, 새 화면을 처음 분석할 때 2단계의 나가기 요소 찾기를 한 번 돌려 찾은 버튼을 그 화면 후보(`decisions/`)에 더합니다(`NEW_SCREEN_EXIT_FINDER`, 홈·플레이 화면 제외). 같은 때 탭바도 따로 찾습니다(`NAV_TAB_FINDER`): 조사 모델이 글자 없는 아이콘 탭(팀·활동)을 빠뜨리고 탭 좌표를 왼쪽으로 몰아 적어 탭바 5개 중 3개만 탐색하던 문제(2026-10-12 실측) 때문입니다. 루트로 돌아갈 때는 닫기(X) → 홈 → 뒤로 순서로 버튼을 고릅니다. 닫기가 보이면 대개 팝업이라 그 뒤의 홈 탭은 가려져 눌리지 않기 때문입니다. 라벨이 "X"뿐인 버튼도 닫기로 봅니다. 그 화면에서 이미 못 찾은 버튼(없는 X 등)은 건너뛰고 다음 순서로 갑니다. 조사 프롬프트는 화면 모서리의 작은 아이콘(톱니바퀴, i, 프로필 사진 등)도 넣고, 레벨 번호처럼 숫자만 다른 버튼은 하나만 넣으라고 합니다(실측: 홈의 설정 톱니가 후보에 없었고, 같은 키인 레벨 8·9·10이 후보 칸 셋을 차지함). 조사 모델이 낸 후보 수는 `journeys.jsonl`의 `survey_buttons`에 남고, 상한(`button_limit`)에 닿으면 `[SURVEY]` 줄이 찍힙니다(잘려서 빠진 버튼이 있을 수 있음).

정상 탭 없이 탈출이 `ESCAPE_MAX_STREAK`번 이어지면 바로 6단계(재시작)로 갑니다. 팝업 바깥 탭과 재시작은 다시 재생할 버튼이 없어 그래프 간선으로 남기지 않습니다. `metrics.md`에는 세션별 탈출·재시작 횟수가 나옵니다.

### 공통 UI(네비게이션 바)

- 노드 대표 이미지들을 행 단위로 비교해, 서로 다른 화면 `CHROME_MIN_SCREENS`개 이상이 공유하는 위/아래 띠를 공통 UI로 찾습니다. 무늬 없는 줄(어두운 팝업 배경)은 비교에서 빼서, 실측에서는 아래 150px 탭 바만 잡혔습니다.
- 공통 버튼 판정(닫기·뒤로·확인류는 제외): ① 같은 이름의 버튼이 서로 다른 화면 `GLOBAL_ACTION_MIN_SCREENS`개에서 같은 자리(`GLOBAL_ACTION_MAX_SPREAD_PX` 이내)에 보임, ② 공통 띠 안에서 2개 화면, ③ 조사 모델이 버튼마다 적는 영역(`region`)이 2개 화면에서 `bottom_nav`/`top_bar`이고 실제로 화면 맨 아래/맨 위에 있음. ③은 조사 모델 좌표가 탭 하나 폭만큼 어긋나는 경우(실측 '홈' 탭 103px 차이)를 보완합니다.
- 공통 버튼은 화면마다가 아니라 전체에서 한 번만 누릅니다(원장의 `__global__` 항목). 판정 전에 이미 눌러 본 적이 있으면 그 결과를 이어 씁니다.
- 공통 버튼을 눌러 간 곳은, 그 버튼이 보이는 모든 화면에서 쓰는 지름길로 경로 계획에 씁니다.
- `CHROME_MASK_IDENTITY=true`면 같은 화면 판정(이미지 지문)에서 공통 띠를 빼고 비교해, 탭 강조나 배지 숫자 차이로 노드가 갈리지 않게 합니다.
- 결과는 run 폴더의 `navigation/ui_chrome.json`과 보고서의 `Persistent UI` 섹션에 남습니다.

### 게임 지식 파일(knowledge/)

autodrive는 시작할 때 고른 게임 제목으로 아래 파일을 읽고(`game_knowledge.py`), 시작 로그에 `[GAME] 제목 / 장르 / 탭바 / 화면 타입 수 / 화면 지도 역할 수`를 찍습니다. 분류 기준이나 UI 힌트를 바꿀 때는 코드 대신 이 파일들을 고칩니다.

| 파일 | 내용 | 쓰이는 곳 |
| --- | --- | --- |
| `games.txt` | `게임제목, 장르, 패키지` 한 줄씩(패키지는 생략 가능) | 실행할 게임 고르기(`--game`·adb 감지·목록), 장르 찾기, 게임 재시작 패키지, 결과 폴더 이름 |
| `ui_knowledge.json` | 장르 수준 UI 형태(특정 게임을 모름): "이런 형태도 있고 저런 형태도 있다" 식의 레이아웃 힌트(홈: 사가 지도형/로비형/보드 반복형, 네비게이션 바: 아래 탭바/아이콘 탭/옆·위 메뉴/없음), 네비게이션 바 설정, 플레이 진입/나가기 버튼 이름, 홈 화면 타입, 나가기 힌트. 게임별 덧붙임(`games`)은 비워 둠 | 조사 프롬프트의 UI 힌트·탭바 규칙, 플레이 회피 |
| `screen_types.json` | 큰 화면 타입 10개(play, home, level, popup, menu, shop, ad, tutorial, loading, unknown)의 id·라벨·설명·처리 방식(`explore`/`leave`/`wait`)·적용 장르, 그리고 고르는 원칙(`rules`) | 조사 응답 스키마의 `screen_type` 값, 프롬프트의 타입 목록·원칙, 보고서 라벨, autodrive 처리 방식 |
| `screen_types_review.md` | 큰 화면 타입안 검수표(지난 run 화면 예시, 예전 타입 대응표) | 사람이 보는 문서 |
| `map_knowledge.json` | 장르 화면 지도(기대 그래프). 노드 = 화면 역할(상점, 설정, 레벨 시작 등: `screen_types` 후보, 흔한 정도 `prevalence`, 탭 여부 `tab`, 벗어나는 방법 `leave_by`, 홈 형태 `forms`, 등급 근거 분류 `element_categories`), 간선 = 역할 사이 흔한 전환(`trigger` tap/auto, `action`, 버튼 위치 `where`, 위험 `risk`). 층은 `_default`(모바일 게임 공통) → 장르 → 게임 | 조사 응답의 `screen_role` 허용 값·프롬프트 역할 목록, 그래프 노드의 `role`, 보고서의 Genre Map |
| `label_rules.json` | 버튼 이름 낱말 목록: 끝에 붙어도 같은 UI 명사(`ui_nouns`), 같은 뜻 표기 묶음(`action_aliases`), 별칭과 함께 있어도 되는 꾸밈 낱말·꼬리, 나가기·다른 버튼에서 고르지 않는 위험 낱말(`risky_exit_tokens`) | 버튼 키(같은 버튼 판정), 탈출 단계의 위험 버튼 거르기 |
| `prompts/*.txt` | `tap_refine`(누르기 전 확인), `exit_finder`(나가기 찾기), `nav_tabs`(탭바 찾기). 첫 부분이 시스템 프롬프트, `---` 줄 아래가 본문이고 `{width}` 같은 자리에 값이 들어갑니다 | `tap_refine.py` |

- 화면 타입은 버튼·요소가 아니라 화면 전체가 무엇을 하는 곳인지만 나눕니다(버튼·요소는 `button_candidates`·`game_elements`가 기록). 팝업이 떠 있으면 팝업 기준, 겹치면 `play > level > ad > shop > tutorial > loading > popup·menu > home > unknown` 순서입니다.
- 화면 타입 id는 그래프·기록에 남는 값이라 바꾸면 예전 run과 이어지지 않습니다. autodrive는 시작할 때 그래프에 분류표에 없는 타입(예전 16개 타입 등)이 있으면 API를 쓰기 전에 멈추고 새 run(`make autodrive-new`)을 안내합니다. 설명과 원칙은 자유롭게 고쳐도 됩니다.
- `nav_bar.position`: `bottom`/`top`/`left`/`right`(확실히 아는 위치), `varies`(게임마다 다름), `none`(정보 없음). 탭 이름(`tabs`)을 알면 "그 탭들을 후보에 반드시 넣기" 규칙을, 이름은 모르고 `max_tabs`만 있으면 "아이콘 탭 포함, 보이는 탭을 먼저 넣기" 규칙을 프롬프트에 넣습니다. 버튼 후보 상한은 6개에서 (탭 수 − 1)만큼 늘어납니다(최대 10개, 매치3는 `max_tabs` 5라 10개).
- 파일 형식이 틀리면 어느 파일 몇째 줄인지 알려 주고 시작 전에 멈춥니다.
- 화면 지도는 간선을 줄이려고 두 규칙을 둡니다: `tab` 화면끼리는 탭바로 오가고, `leave_by`로 나가면 연 화면으로 돌아갑니다(둘 다 간선을 따로 적지 않음). 화면 역할은 같은 화면 판정에 쓰지 않으므로 모델이 역할을 흔들려 답해도 노드가 갈리지 않습니다. 노드의 역할은 처음 정한 값을 지키고, 비었거나 `unknown`일 때만 나중 분석으로 채웁니다.
- 보고서 Genre Map은 찾은 역할(지도 후보와 다른 화면 타입 표시), 못 찾은 역할(common → often → some, 플레이·결제·광고·게임 밖을 거쳐야 하는 역할은 따로), 지도에 없는 전환(역할을 잘못 붙였거나 게임 밖으로 나간 흔적일 수 있는 간선)을 보여 줍니다. 실측: run_2026-10-27_05-44-27의 지도에 없는 전환 4개가 모두 LDPlayer 설정 창 주변이었습니다.
- 낱말 목록과 프롬프트에는 특정 게임의 버튼 이름을 넣지 않습니다. 탭바 찾기는 글자 없는 탭에 기능 이름을 지어 붙이지 않고 왼쪽부터의 순서로 부릅니다(예: `넷째 탭 (사람 두 명 아이콘)`, 괄호 안은 버튼 키에서 빠져 화면마다 묘사가 달라도 같은 탭). 보이는 글자가 있으면 그 글자, 홈 탭이 분명하면 `홈`입니다. 보고서에서는 탭마다 이름을 하나로 씁니다: 들어가 본 탭은 그 화면에서 선택된 탭 아래 뜬 이름으로 `둘째 탭 (친구)`, 안 들어가 본 탭은 처음 기록된 라벨입니다. 나가기 찾기가 고른 버튼은 위치를 이미 찍었으므로 누르기 전 확대 확인을 건너뜁니다. 탭바 찾기가 고른 탭은 확대 확인을 거칩니다: 가로로 긴 띠에서 받은 좌표가 한 칸씩 왼쪽으로 밀려 `N번째 탭`이 N-1번째 아이콘을 눌렀고(실측: 애니팡 홈의 넷째 탭이 곰 아이콘을 눌러 "넷째 탭 → 카드 수집 안내"라는 틀린 간선이 생기고 하트 탭은 한 번도 안 눌림), 확인을 건너뛰면 빗나감 재시도도 같은 자리를 다시 눌렀습니다. 확인이 빗나가면 화면 전체에서 다시 찾고(빗나감 재시도), 그래도 실패로 닫힌 탭은 전부 확인한 뒤 `FRONTIER_RETRY_MAX`번 다시 엽니다. 예전에는 확인이 아이콘 탭을 기능 이름(팀·활동)으로 찾다 거부했지만, 지금 라벨은 아이콘 모양(`넷째 탭 (하트와 화살표 아이콘)`)이라 그대로 찾습니다.

### 플레이 회피(PLAY_POLICY)

autodrive는 화면 조사·구조도 생성용이라 기본(`avoid`)으로 플레이에 들어가지 않습니다.

1. 플레이 진입 버튼(`play_entry_labels`: 플레이, 시작, play, 재도전 등. 낱말 단위로 맞춰 '플레이어'는 해당 없음)은 원장에 `play_entry`로 닫고 누르지 않습니다. 레벨 번호 버튼은 눌러서 레벨 시작 팝업(목표·부스터)까지는 기록합니다. 게임 밖(공유 시트·메신저·브라우저)으로 나가는 공유·초대·고객센터 버튼과 광고 시청·뽑기 버튼(`external_labels`: 공유, 초대하기, 친구 더 추가하기, 고객 센터, 광고, 광고보기, 뽑기, 가챠, share, invite, watch ad 등)도 같은 방식으로 원장에 `external`로 닫고 누르지 않습니다. 조사 모델이 광고·구매를 `risky_*`로 분류하면 원래 안 누르지만, 진행 버튼으로 잘못 분류해도 이름으로 한 번 더 막습니다. 나가기 찾기·탭바 찾기·다른 버튼 눌러보기에서도 고르지 않습니다.
2. 그래도 `policy=leave` 화면(플레이 화면)에 들어가면 "플레이 흐름"이 시작됩니다. 그 화면 버튼은 프론티어로 등록하지 않고 나오는 동작만 합니다.
   - 플레이 화면: Android 뒤로 → 나가기 요소 찾기(나가기 힌트 포함) → 닫기류 다시 누르기 → 게임 재시작
   - 나가는 도중의 확인창·메뉴: 나가기 버튼(`play_exit_labels`: 레벨 종료, 그만하기, 나가기 등) → 나가기 요소 찾기 → 뒤로 → 닫기류 → 재시작
   - 루트, 홈 타입(`home_screen_types`, 기본 `home`) 또는 흐름 전부터 알던 화면에 오면 흐름이 끝나고 탐색을 이어갑니다.
   - 흐름 중에 처음 본 화면은 그래프 노드에 `play_flow: true`로 표시되고 프론티어로 등록되지 않으며, 경로 계획도 플레이 화면과 이런 화면을 지나가지 않습니다.
   - `PLAY_EXIT_MAX_STEPS`를 넘기면 게임 재시작, 재시작도 못 하면 세션을 `play_stuck`으로 멈춥니다(반복 실행도 멈춤).
3. 플레이 화면은 루트가 되지 않습니다. 사가형 매치3는 레벨을 시작한 뒤 나가면 생명이 1개 줄어드는 경우가 많습니다. 홈 없이 보드가 이어지는 보드 반복형은 플레이를 피하면 탐색할 화면이 거의 없어, 나중에 handoff에서 다룰 대상입니다.
4. `handoff`는 나중에 플레이 전용 코드로 넘길 자리(`navigator._try_play_handoff`)입니다. 지금은 avoid와 같게 동작합니다.

### 화면 식별과 시도 원장

LLM이 보고하는 버튼 목록은 같은 화면을 봐도 관찰마다 달라 화면 노드가 쪼개지는 주원인이었습니다. 그래서 새 관찰은 다음 순서로 기존 노드에 붙입니다.

1. 대표 화면 **전체**와 HOG 특징 거리를 비교해 가장 가까운 노드가 `SCREEN_HOG_MAX_DISTANCE` 이하면 그 노드. 화면 타입은 보지 않습니다(`navigation/screen_index.py`)
2. 같은 화면 타입 노드 중 이미지 지문(dHash) 거리가 `SCREEN_FINGERPRINT_MAX_DISTANCE` 이하인 노드
3. 화면 타입 + 정규화 버튼 목록이 정확히 같은 노드(지문이 크게 다르면 거부)
4. 버튼 1개 차이까지 허용한 매칭(여기도 지문 충돌은 거부)

HOG 비교는 이렇게 동작합니다. 화면(공통 띠 제외)을 흑백 128x256으로 줄이고, 16px 칸마다 밝기 변화 방향을 9칸 히스토그램으로 모은 뒤 이웃 2x2 칸끼리 정규화해 길이 3780 벡터를 만듭니다. 노드 대표 이미지들의 벡터를 행렬 하나(노드 수 x 3780)로 쌓아 두고, 새 화면 벡터를 곱해 모든 대표 화면과의 거리(1 - 코사인 유사도)를 한 번에 구합니다. 밝기 변화에는 거의 반응하지 않아, 화면 전체가 어둡게 덮인 상태는 같은 화면으로 봅니다. 색인은 실행할 때 `representatives/` 이미지로 다시 만들고(한 장 약 5ms), 공통 띠가 바뀌면 다시 만듭니다. 각 스텝의 가장 가까운 노드와 거리는 `journeys.jsonl`의 `hog_nearest`에 남습니다.

기본 임계값 0.15는 run_2026-10-02_08-33-21 캡처 31장으로 정했습니다. 같은 노드 캡처끼리는 최대 0.071, 서로 다른 화면끼리는 최소 0.272(지도와 지도 위 하트 팝업)였습니다. 이 캡처들을 순서대로 다시 넣어 보면, HOG 없이(지문만)는 지도 화면이 둘로 갈려 노드 10개, HOG를 켜면 갈림 없이 9개가 됩니다. 그 뒤 run_2026-10-27_06-35-53에서는 틀이 같은 안내 팝업 둘(활동 탭의 i, 친구 탭의 i: 보라 배경·X·제목·확인 버튼 배치가 같고 그림·글만 다름)이 거리 0.146으로 한 노드가 됐습니다. 이 게임에서 그런 팝업을 나누려면 `.env`에 `SCREEN_HOG_MAX_DISTANCE=0.10`을 둡니다(같은 화면 최대 0.071과 0.146 사이).

**아는 화면 분석 재사용.** 위 판정보다 먼저, 직전 캡처와 픽셀이 같거나 HOG 거리가 `SCREEN_REUSE_MAX_DISTANCE`(기본 0.10, 같은 노드 판정 0.15보다 엄격) 이하인 대표 화면이 있는지 봅니다. 있으면 LLM을 부르지 않고 그 화면을 처음 분석한 결과(`navigation/decisions/<노드>.json`)를 다시 쓰고, 조사 기록에는 캡처를 새로 저장하지 않고 대표 이미지 경로를 남깁니다. 다시 분석할 때마다 버튼 이름이 조금씩 달라 같은 버튼이 새 프론티어로 잡히고 이름만 다른 간선이 쌓이던 문제가 이것으로 없어집니다. 0.10~0.15 사이 화면은 같은 노드로 붙이되 분석은 다시 하고, 이어 쓰는 run의 예전 노드는 처음 다시 만났을 때 한 번 분석해 저장합니다. 첫 분석에서 놓친 버튼은 다시 찾지 않으므로 그런 버튼은 프롬프트나 `knowledge/` 파일 쪽에서 보완합니다. 세션 끝에 `[REUSE] 분석을 건너뛴 스텝: N/M`이 찍히고, 스텝별 여부는 `journeys.jsonl`의 `reused_analysis`에 남습니다.

어디에도 맞지 않으면 새 노드를 만듭니다. 예전처럼 상점·설정 같은 화면 타입을 이름만으로 한 노드에 묶지 않습니다. 2026-10-11부터 화면 타입은 큰 타입 10개라, 같은 화면을 모델이 세부 타입으로 다르게 불러 노드가 갈리는 일이 줄었습니다(지난 run에서 같은 화면 2개가 social_friends/event_or_mission으로 갈렸던 사례).

`(화면, 행동)` 시도 결과는 `ledger.json`에 기록되며, 판정 값은 `new_screen`, `known_screen`, `no_change`, `blocked`, `failed`, `not_visible`, `missed`(빗나감, 재시도 대기), `not_found`(확대 재확인에서 못 찾아 정리), `global`(공통 버튼으로 합쳐짐), `play_entry`(플레이 진입 버튼이라 누르지 않음), `external`(외부 공유·초대라 누르지 않음)입니다. 보고서의 프론티어 섹션도 이 값을 따라 나뉩니다.

## 저장 결과

출력 경로는 명령을 실행한 현재 디렉터리를 기준으로 정해집니다. 저장소 루트에서 실행하는 것을 권장합니다. 조사·탐색 기록은 run 단위 폴더에 모이고, 플레이 모드 기록은 `output/` 바로 아래에 남습니다.

```text
output/
├── preview_raw.png                 보드 캡처 미리보기
├── preview_grid.png                격자 오버레이 미리보기
├── captures/                       분석 전후 및 조사 증거 이미지
├── runs.jsonl                      플레이 모드 LLM 판단, 그리드, 검증 결과
├── current_game.txt                마지막에 고른 게임 제목(game_select.py)
└── candy_crush_soda_saga/          게임 폴더(게임 제목에서 만든 이름)
    ├── current_run.txt             이어서 쓸 run_id
    └── runs/<run_id>/
        ├── game_survey.jsonl       게임 구조 조사 기록
        ├── game_survey_report.md   조사 기록과 실제 전환 통합 보고서
        ├── metrics.md, metrics.csv 세션별 적중률·누적 화면/전환
        ├── debug_points/           클릭 위치 진단 이미지와 summary.md
        └── navigation/
            ├── graph.json          Autodrive 화면 전환 그래프(노드마다 화면 타입·역할·선택된 탭)
            ├── ledger.json         (화면, 행동) 시도 원장
            ├── ui_chrome.json      공통 띠·공통 버튼 관찰
            ├── journeys.jsonl      탐색 단계 기록(frame: 그 스텝 캡처 경로)
            ├── llm_usage.jsonl     LLM 호출마다 모델·토큰·시간(채점용)
            ├── frames/             스텝마다 캡처 JPEG(채점용, run당 수십 MB)
            ├── decisions/          화면별 첫 분석 결과(아는 화면 재사용)
            └── representatives/    화면별 대표 이미지
memory.jsonl                        행동 결과, 보상, fingerprint, 교훈
```

보고서의 구조도·화면 계층은 `graph.json`을 그대로 그리지 않고 읽기 쉽게 바꿉니다.

- 탭 화면(선택된 탭이 보이고 그 탭을 눌러 온 화면, 또는 루트)은 루트 아래 탭 순서대로 나란히 둡니다. 탭 화면끼리 오간 간선은 그리지 않고 개수만 적습니다(탭바는 어느 탭에서나 보여 탭끼리는 다 이어지므로). `graph.json`에는 그대로 남아 길 찾기에 씁니다.
- 화면 이름은 탭 화면이면 탭 이름(`친구`), 아니면 화면 타입 이름이고, 같은 이름이 여럿이면 발견 순서로 `Popup(1)`, `Popup(2)`입니다.
- Overview의 `합쳐짐 의심`: 같은 화면의 같은 버튼이 서로 다른 화면으로 간 경우입니다(뒤로 가기는 뺌). 서로 다른 화면이 한 노드로 합쳐졌다는 신호일 수 있어 그 화면의 캡처들을 비교합니다. 닫기류는 연 화면으로 돌아가는 정상일 수도 있습니다.

`frames/`와 `llm_usage.jsonl`은 베이스라인 비교 채점(`eval/score.py`)에 쓰는 기록이고, 탐색 판단에는 쓰지 않습니다. 사용량 줄의 `label`은 콘솔의 `[... TIMING]` 이름과 같고, `session_id`·`step`으로 `journeys.jsonl`의 스텝과 이어집니다.

JSONL 파일은 실행할 때마다 기존 내용을 덮어쓰지 않고 한 줄씩 추가됩니다. 새 탐색을 따로 시작하려면 `--new-run`(또는 `make autodrive-new`)을 쓰거나 `RUN_ID`를 지정합니다.

## 프로젝트 구조

```text
SugarCrushSoda_GA/
├── README.md
├── ALGORITHMS.md               주요 알고리즘·자료구조 정리
├── Makefile                    실행 명령 단일 진입점
├── memo.txt                    CLI 명령 모음
├── eval/                       베이스라인 비교: 정답 화면 목록, 노드 라벨, 채점(score.py). 에이전트 코드는 읽지 않음
└── candy_soda_agent/
    ├── main.py                 실행 진입점, Autodrive 반복 세션·지표 출력
    ├── cli.py                  CLI 옵션과 실행 모드 조합 검증
    ├── config.py               좌표, 임계값, 모델, run 폴더, 저장 경로 설정
    ├── schemas.py              플레이·조사·탭 재확인 구조화 응답 모델
    ├── llm_request.py          비전 LLM 구조화 요청 공통 함수
    ├── run_loop.py             F8 단발·F9 자동 분석 실행 루프
    ├── play_session.py         플레이 한 프레임 분석과 행동 결과 기록
    ├── hotkeys.py              F8/F9/ESC 단축키(프로그램이 보낸 ESC는 무시)
    ├── capture.py              MSS 캡처와 프레임 차이 계산
    ├── capture_modes.py        board/window/monitor 캡처 구성
    ├── grid_detector.py        이미지 기반 행·열 감지
    ├── image_utils.py          격자 오버레이, 인코딩, fingerprint(dHash)
    ├── agent.py                플레이 모드 LLM 요청과 응답 검증
    ├── coordinate_mapper.py    셀을 화면 좌표로 변환
    ├── action_executor.py      앱 포커스 확인, 마우스 입력, Android 뒤로(adb/키보드), 게임 재시작
    ├── safety_guard.py         취소 검사(연결됨: play_session/autodrive 실행 직전)
    ├── reward.py               행동 결과 분류와 보상 계산
    ├── storage.py              이미지·JSONL·메모리 저장과 조회
    ├── game_knowledge.py       knowledge/ 파일 읽기: 장르, UI 관례, 화면 타입, 플레이 버튼 판정
    ├── game_select.py          실행할 게임 고르기(--game → adb 감지 → 목록), current_game.txt
    ├── knowledge/
    │   ├── games.txt           게임제목, 장르, 패키지
    │   ├── ui_knowledge.json   장르 수준 UI 형태(홈·네비게이션 바 형태, 플레이 진입/나가기 버튼)
    │   ├── screen_types.json   큰 화면 타입 10개(설명, 처리 방식, 고르는 원칙)
    │   ├── label_rules.json    버튼 이름 낱말 목록(UI 명사, 별칭, 꾸밈 낱말, 위험 낱말)
    │   ├── prompts/            tap_refine.txt, exit_finder.txt, nav_tabs.txt (시스템 프롬프트 --- 본문)
    │   └── screen_types_review.md  화면 타입 검수표(예시 이미지 review/)
    ├── survey.py               조사 분석·기록 공통 계층, bbox → 탭 좌표 변환
    ├── survey_utils.py         조사 중복 키와 버튼 우선순위
    ├── survey_report.py        조사·전환 통합 보고서 생성
    ├── survey_metrics.py       세션별 탐색 지표(metrics.md/csv)
    ├── tap_refine.py           누르기 직전 확대 재확인, 나가기 요소 찾기, 탭바 찾기(프롬프트는 knowledge/prompts/)
    ├── ui_chrome.py            공통 띠(네비게이션 바) 감지와 공통 버튼 판정
    ├── tap_effect.py           탭 뒤 화면 안정 대기와 빗나감 판정
    ├── debug_survey_points.py  클릭 위치 진단 이미지 생성
    ├── navigation/
    │   ├── navigator.py        Autodrive 메인 루프
    │   ├── frontier.py         프론티어 이동·루트 리셋(FrontierWalker)
    │   ├── graph.py            전환 그래프와 화면 식별(HOG·지문·버튼 매칭)
    │   ├── screen_index.py     대표 화면 전체와 HOG 거리 비교 색인
    │   ├── ledger.py           (화면, 행동) 시도 원장
    │   ├── observer.py         화면 ID와 버튼 정규화
    │   └── policy.py           화면별 미탐색 안전 버튼 선택
    ├── preview_capture.py      캡처·격자 미리보기
    ├── calibrate_region.py     보드 영역 보정 도구
    ├── .env.example            환경변수 예시
    ├── requirements.txt
    └── tests/                  핵심 로직 단위 테스트
```

## 테스트

네트워크나 실제 마우스 입력 없이 핵심 로직을 검증합니다.

```bash
make test
# 또는
python -m unittest discover -s candy_soda_agent/tests -v
```

현재 347개 테스트가 채점용 기록(스텝 캡처·LLM 사용량, 기록 실패해도 탐색 계속), 팝업 판정(탭바 띠 밝기·팝업 안 나가기 버튼, 탭바 찾기와 팝업 나가기가 같이 씀), 확대 확인이 누르면 안 되는 버튼으로 옮기면 안 누르기, 팝업 나가기(나가기 버튼은 프론티어 아님·X부터 차례로·메뉴 먼저·끝날 때도 나감), 광고·뽑기 기록만 하기, 캡처 전 게임 창 올리기, 팝업에 덮인 화면의 탭바 찾기 건너뛰기, 고객센터 외부 처리, 탭 화면(선택된 탭 기록·빗나간 탭·구조도 탭 묶기·화면 이름·합쳐짐 의심), 빗나간 버튼 재시도의 화면 전체 찾기, 조사 후보 수 기록, 게임 고르기(--game·adb 감지·목록·지난번 게임)와 게임별 결과 폴더 찾기, 고장 난 간선 빼기·아는 길로 루트 돌아가기·반복 맴돌기 포기, 탭 순서 이름·탭은 확대 확인·나가기 찾기는 건너뛰기, 외부 공유·초대 버튼 기록만 하기, 탭바 찾기(좌표 복원·가림·선택 탭 제외), 막힘 대응(이름 합치기 범위, 리셋이 못 찾은 버튼 건너뛰기, 다시 분석·다른 버튼·순환 감지), 실패 항목 재시도(판정별·상한·가는 길 확인), 새 화면 나가기 찾기(X 후보 추가·홈/플레이 화면 제외·리셋 시 닫기 우선)와 조사 프롬프트 규칙, 아는 화면 분석 재사용(첫 분석 고정·엄격 기준·LLM 미호출·대표 이미지 기록), HOG 특징·색인·타입 무관 화면 매칭, 게임 지식 파일 읽기·병합·형식 오류, 장르 수준 탭바 설정, 예전 화면 타입 run 차단, 플레이 진입 차단과 플레이 화면에서 나오기에 더해 자동 그리드, 좌표 변환, 앱 포커스, 행동 검증·관찰, 실패 수 메모리, Survey 저장, Autodrive 연계·취소 연결, 보고서 생성에 더해 이미지 지문 기반 화면 식별, bbox 중심 계산, 확대 재확인 좌표 복원, 탭 효과(빗나감) 판정, adb 뒤로·게임 재시작·탈출 사다리 단계 전환, 공통 띠 감지와 공통 버튼(한 번만 누르기·지름길), Mermaid 라벨 따옴표 처리, 반복 실행 지원을 검사합니다. 실제 OpenAI API 호출과 에뮬레이터 마우스 입력은 사용자 환경에서 별도로 확인해야 합니다.

## 현재 한계와 권장 로드맵

| 우선순위 | 제안 | 이유 |
| --- | --- | --- |
| P0 | (완료) `safety_guard.cancellation_reason`을 `execute_decision`/`execute_button_tap` 실행 직전에 연결 | ESC 또는 F9 중지 시 실행 중이던 클릭까지 취소. play 모드는 항상 켜져 있고, autodrive는 `--hotkeys`를 함께 줘야 ESC가 동작 |
| P0 | (완료) 클릭 정확도 개선: bbox 좌표, 확대 재확인, 탭 효과 판정, 뒤로 키 탈출, 세션 지표 | 기준선에서 조사 모델 좌표의 58%가 x=0.5였고 탭 적중률이 46%였음 |
| P0 | `--new-run`으로 40스텝 x 5세션 실험 후 `metrics.md` 비교 | 적중률이 기준선(46%)보다 오르는지, 누적 화면·전환이 평평해지는지 확인 필요 |
| P0 | `.env`에 `ADB_PATH` 설정, LDPlayer ADB 디버깅 켜기 | LDPlayer는 ESC가 뒤로로 동작하지 않음(73번 중 1번). 탈출 사다리 1·6단계(뒤로·재시작)가 adb에 의존함 |
| P0 | `safety_guard.validate_fresh_board`(최신 보드 재검증)는 아직 미연결 | LLM 응답을 기다리는 동안 보드가 바뀐 경우를 잡으려면 실행 직전 재캡처와 임계값 설정이 추가로 필요함(취소 검사와는 별도 작업) |
| P0 | 점수, 남은 수, 목표 달성, 레벨 완료를 결과 판정에 추가 | 현재는 픽셀 변화량이 주 신호라 애니메이션을 성공으로 오인할 수 있음 |
| P1 | 실행별 세션 요약과 사람이 읽기 쉬운 로그 포맷 제공 | Autodrive는 `metrics.md`로 세션 요약이 생겼지만 플레이 모드는 저장 헬퍼가 메인 루프와 연결되지 않아 문제 원인과 비용을 한눈에 보기 어려움 |
| P1 | 제거된 영상 분석을 독립적인 오프라인 도구로 재도입 | 과거 플레이를 학습·회귀 데이터셋으로 활용할 수 있음. 기존 구현은 Git 커밋 `71ef5fd`의 부모에서 복구 가능 |
| P1 | `.env`, `config.py`, CLI 설정을 하나의 검증된 설정 계층으로 통합 | 현재 일부 좌표는 코드 수정이 필요하고 예시 환경변수와 실제 읽는 값 사이에 차이가 있음 |
| P2 | 규칙 기반 후보 생성 후 LLM이 후보를 평가하도록 분리 | 좌표 환각을 줄이고 여러 수를 비교해 전략 품질과 테스트 가능성을 높일 수 있음 |

영상 기능은 기존 코드를 그대로 되돌리기보다, 현재 `memory.jsonl` 스키마와 보상 체계에 맞춘 별도 `offline_video/` 모듈로 복원하는 편이 안전합니다. 영상 디코딩·최초 swap 감지는 로컬에서 처리하고, LLM은 목표·점수·결과처럼 시각적 의미 판정에만 사용하는 구성이 적합합니다.

이 프로젝트는 아직 실험 단계이며, 실제 점수 증가나 목표 달성을 직접 계산하는 게임 규칙 엔진은 포함하지 않습니다.
