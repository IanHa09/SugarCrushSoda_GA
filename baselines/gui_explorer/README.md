# GUI-explorer를 LDPlayer에서 돌리기 (베이스라인 실험용)

GUI-explorer(ACL 2025)는 원래 실제 안드로이드 기기와 uiautomator2에서 돈다. 이 폴더는 GUI-explorer의 **탐색 단계**를 autodrive와 같은 환경(LDPlayer 창 캡처, 마우스 탭, adb 뒤로, 탭 뒤 화면 대기, 같은 스텝 예산)에서 돌리는 어댑터다. **GUI-explorer 코드는 고치지 않는다.** 실행 중에만 함수 몇 개를 감쌌다가 끝나면 되돌린다(UI-KOBE 어댑터와 같은 방식).

| 파일 | 하는 일 |
|---|---|
| `run_explorer.py` | 실행 진입점. 설정 확인, 모델 고르기, 결과 폴더 만들기 |
| `adapter.py` | 격자 요소, GUI-explorer가 부르는 Device 모양, 채점용 기록, 안전 규칙, 함수 감싸기 |
| `test_adapter.py` | 가짜 기기·가짜 LLM으로 GUI-explorer의 실제 `auto_exploration()`을 돌리는 테스트 |
| `../ld_device.py` | LDPlayer 입출력. UI-KOBE 어댑터의 `ld_device.py`와 같은 내용 |

## 준비 (한 번)

1. `Documents\GitHub` 아래에 `SugarCrushSoda_GA`와 `GUI-explorer`가 나란히 있어야 한다. autodrive가 돌아가는 `.env`(창 제목, 캡처 위치, `ADB_PATH`, `OPENAI_API_KEY`)를 그대로 쓴다. GUI-explorer의 `.env`는 없어도 된다(없으면 빈 파일을 만든다).
2. SugarCrushSoda_GA 가상환경에 패키지를 넣는다. torch·faiss·uiautomator2는 필요 없다(지식 추출 단계와 기기 쪽 설치를 쓰지 않음).
   ```
   .venv\Scripts\python -m pip install androguard imagehash zstd nest-asyncio aiohttp tqdm requests
   .venv\Scripts\python -m unittest baselines/gui_explorer/test_adapter.py
   ```
3. 게임 화면에 접근성 요소가 정말 없는지 한 번 본다. 노드가 1~3개면 격자를 쓰는 이유가 맞다.
   ```
   adb shell uiautomator dump /sdcard/u.xml && adb shell cat /sdcard/u.xml
   ```

## 실행

게임을 띄워 두고 SugarCrushSoda_GA 폴더에서 실행한다. GUI-explorer는 시작할 때 게임을 껐다 켠다.

```
.venv\Scripts\python baselines\gui_explorer\run_explorer.py --game "Candy Crush Soda Saga" --steps 3            # 1) 누르지 않고 기록만
.venv\Scripts\python baselines\gui_explorer\run_explorer.py --game "Candy Crush Soda Saga" --steps 10 --taps    # 2) 짧게 실제로
.venv\Scripts\python baselines\gui_explorer\run_explorer.py --game "Dream Mania" --steps 150 --taps             # 3) 본 실험
```

- `--taps`는 `.env`의 `DRY_RUN=false`일 때만 누른다(autodrive와 같은 이중 잠금).
- `--models paper`(기본): GUI-explorer 기본 모델 gpt-4o 한 모델. `--models autodrive`: autodrive 조사 모델(`OPENAI_SURVEY_MODEL`).
- 멈추기: `Ctrl+C`(기록은 저장됨) 또는 마우스를 화면 구석으로(pyautogui 안전장치).

결과는 `baselines/gui_explorer/runs/<게임>/explorer_<시각>/`에 남는다(커밋 안 됨).

| 파일 | 내용 |
|---|---|
| `journeys.jsonl`, `llm_usage.jsonl`, `frames/` | 채점용 기록. `eval/README.md`의 'run 기록 형식' |
| `explorer/` | GUI-explorer 원래 기록(작업별 궤적 `.pkl.zst`, `app_info.json`). APK는 읽은 뒤 지운다 |
| `run.json` | 설정과 결과 요약 |

채점(끝날 때 명령이 출력됨):
```
python eval/score.py dream_mania "<결과 폴더>" --add-unlabeled
python eval/score.py dream_mania "<결과 폴더>" --edges 20
```

## 원본과 다른 점

| 항목 | 원본 | 여기 | 이유 |
|---|---|---|---|
| 요소 | 접근성 트리(uiautomator2) | 화면을 6x10 칸으로 나눈 격자(`--grid`) | 게임 화면은 그림 한 장이라 요소가 없다. 번호 붙인 화면에서 번호를 고르는 원래 방식은 그대로 |
| 지식 검색 | 임베딩·검색 서버 | 빈 결과 | 탐색 중인 게임의 지식은 아직 없다. 지식 추출은 요소 지식화(④) 비교 때 다룬다 |
| 앱 끄기 | 서드파티 앱 전부 | 게임만 `am force-stop` | 다른 앱을 건드리지 않는다 |
| 앱 켜기 | `app_start` 후 앞에 뜰 때까지 | 시작 액티비티를 찾아 `am start`, 15초 대기 | LDPlayer에는 `monkey`가 없다. 게임 로딩이 길다 |
| 끝 | 작업 10개 × 깊이 5 | 스텝 예산(기본 150)에서 멈춤 | 세 시스템 같은 예산 |

## 기록 규칙

| 항목 | 어떻게 |
|---|---|
| 스텝 | `journeys.jsonl` 한 줄이 1스텝. 실행한 행동, 앱 다시 켜기, 경로 재생, 안전 규칙이 막은 행동, 행동 없이 끝난 라운드(형식 오류, 범위 밖 번호, `status`)를 모두 센다 |
| 화면 번호 | GUI-explorer는 노드를 만들지 않는다. 채점 라벨용으로 스텝 캡처를 autodrive와 같은 HOG 거리로 묶어 `g0`, `g1` …을 붙인다(`--same-screen` 0.10, 같은 노드 최대 0.071). GUI-explorer 동작에는 영향이 없고, 이 run의 M2(중복)·M3(합쳐짐)은 참고값이다. 게임 밖은 `ext_<패키지>` |
| 경로 재생 | 하위 작업을 시작할 때 게임을 다시 켜고 부모 작업의 행동을 화면 확인 없이 재생한다. 그 스텝은 `screen_id`가 비고 `strategy`가 `replay`다 |
| 안전 규칙 | 모델 이유 글의 따옴표 안 글자(없으면 글 전체)를 autodrive 장르 지식(`play_entry_labels`, `external_labels`)으로 본다. 걸리면 누르지 않고 `blocked`로 기록하고, 경로 재생 때도 누르지 않는다. `--no-guard`로 끈다. 이유 글에 '플레이는 피하고' 같은 말이 따옴표 없이 있으면 막힐 수 있다 |
| `selected_button` | `click #23 \| <이유 글 앞부분>` |
