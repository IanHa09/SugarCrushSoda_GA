# UI-KOBE를 LDPlayer에서 돌리기 (베이스라인 실험용)

UI-KOBE는 원래 Android 에뮬레이터와 AITK 컨트롤러에서 돈다. 이 폴더는 옆 폴더에 받아 둔 UI-KOBE를 autodrive와 같은 환경(LDPlayer 창 캡처, 마우스 탭, adb 뒤로, 탭 뒤 화면 대기, 같은 스텝 예산)에서 돌리는 어댑터다. **UI-KOBE 코드(`UI-KOBE/ui_kobe/`)는 고치지 않는다.** 실행 중에만 함수 몇 개를 감쌌다가 끝나면 되돌린다.

| 파일 | 하는 일 |
|---|---|
| `run_kobe.py` | 실행 진입점. 설정 확인, 모델 고르기, 결과 폴더 만들기 |
| `../ld_device.py` | LDPlayer 입출력(gui_explorer 어댑터와 공용). SugarCrushSoda_GA의 캡처·탭·뒤로·화면 대기 코드를 import해서 씀 |
| `adapter.py` | UI-KOBE가 부르는 컨트롤러 모양(`get_state`, `exe_action`), 채점용 기록, 안전 규칙, 함수 감싸기 |
| `test_adapter.py` | 가짜 기기·가짜 VLM으로 UI-KOBE의 실제 탐색 루프를 돌리는 테스트(체크포인트의 노드 합치기·경로 재생 포함) |

## 준비 (한 번)

1. `Documents\GitHub` 아래에 `SugarCrushSoda_GA`와 `UI-KOBE`가 나란히 있어야 한다. autodrive가 실제로 돌아가는 `.env`(창 제목, 캡처 위치, `ADB_PATH`, `OPENAI_API_KEY`)를 그대로 쓴다.
2. UI-KOBE가 쓰는 패키지를 SugarCrushSoda_GA 가상환경에 설치하고 어댑터 테스트를 돌린다(에뮬레이터·API 없이 돈다).
   ```
   .venv\Scripts\python -m pip install networkx pillow
   .venv\Scripts\python -m unittest baselines/uikobe/test_adapter.py
   ```

## 실행

게임을 홈 화면에 두고 SugarCrushSoda_GA 폴더에서 실행한다. 시험 실행은 개발용 게임(캔디·애니팡)으로 하고, 평가용 드림 매니아는 코드를 커밋으로 고정하고 LDPlayer 인스턴스를 복원한 뒤 본 실험에서만 돌린다(`eval/README.md` 공정성 규칙).

```
.venv\Scripts\python baselines\uikobe\run_kobe.py --game "Candy Crush Soda Saga" --steps 5           # 1) 누르지 않고 기록만
.venv\Scripts\python baselines\uikobe\run_kobe.py --game "Candy Crush Soda Saga" --steps 10 --taps   # 2) 짧게 실제로
.venv\Scripts\python baselines\uikobe\run_kobe.py --game "Dream Mania" --steps 150 --taps            # 3) 본 실험
```

- 1)은 캡처·LLM 호출·기록이 되는지만 본다. 누르지 않으므로 같은 화면에서 계획만 바뀐다. 이때는 게임 창을 앞으로 올리지 않으니 LDPlayer가 가려지지 않게 둔다.
- `--taps`는 `.env`의 `DRY_RUN=false`일 때만 누른다(autodrive와 같은 이중 잠금).
- 멈추기: `Ctrl+C`(그래프와 기록은 저장됨) 또는 마우스를 화면 구석으로(pyautogui 안전장치).

결과는 `baselines/uikobe/runs/<게임>/uikobe_<시각>/`에 남는다(`.gitignore`로 커밋 안 됨).

| 파일 | 내용 |
|---|---|
| `journeys.jsonl`, `llm_usage.jsonl`, `frames/` | 채점용 기록. autodrive와 같은 형식(`SugarCrushSoda_GA/eval/README.md`의 'run 기록 형식') |
| `graph/` | UI-KOBE가 만든 그래프(노드 대표 스크린샷 포함) |
| `run.json` | 설정과 결과 요약: 모델, 좌표 형식, 스텝, 막은 탭 수, 노드별 UI-KOBE 설명 |
| `kobe.log` | UI-KOBE 로그 |

채점도 같은 폴더에서 한다. 끝날 때 명령이 출력된다.

```
python eval/score.py dream_mania "<결과 폴더>" --add-unlabeled   # 라벨 없는 노드를 라벨 CSV에 추가
python eval/score.py dream_mania "<결과 폴더>" --edges 20        # gt_id를 채운 뒤 점수와 간선 확인 페이지
```

## autodrive와 맞춘 것

| 항목 | 어떻게 |
|---|---|
| 캡처·입력·화면 대기 | SugarCrushSoda_GA의 `capture_modes`, `action_executor`, `tap_effect`를 그대로 import한다. 캡처 전 창 올리기는 autodrive의 `_bring_game_to_front`(다른 창이 앞에 있으면 게임 창을 올리고 0.5초 기다림, 실패해도 계속)를 그대로 쓴다. 탭은 autodrive와 같은 `execute_button_tap`, 뒤로는 adb, 탭 뒤에는 화면이 멈출 때까지 기다린다 |
| 스텝 | `journeys.jsonl` 한 줄이 1스텝이다. 실행한 탭·뒤로·게임 다시 실행·경로 재생, 안전 규칙이 막은 지시, 기다리기를 모두 센다. UI-KOBE가 자체로 세는 스텝(경로 재생과 게임 밖 처리는 안 셈)과 다르다 |
| 안전 규칙 | autodrive의 장르 지식(`knowledge/ui_knowledge.json`의 `play_entry_labels`, `external_labels`)으로 지시문을 본다. 구매 버튼과 가격이 적힌 버튼(`game_knowledge.is_purchase`)도 막는다. 따옴표 안 글자를 보고, 없으면 지시문 전체를 본다. 걸리면 누르지 않고 `blocked`로 기록하고, UI-KOBE에는 같은 화면을 돌려줘 그 요소를 탐색한 것으로 처리하게 한다(추가 LLM 호출 없음). `--no-guard`로 끈다 |
| 모델 | `--models autodrive`(기본): 화면 설명·계획은 autodrive 조사 모델(`OPENAI_SURVEY_MODEL`, 기본 gpt-4o-mini), 좌표 찾기는 탭 확인 모델(`OPENAI_TAP_MODEL`, 기본 gpt-4.1-mini), 임베딩은 UI-KOBE 기본값 text-embedding-3-small(그래서 Qwen으로 돌려도 `OPENAI_API_KEY`가 필요함). 접속 주소·키·추론 설정·제공사는 `candy_soda_agent/models.py`를 따른다. `--models paper`: UI-KOBE `.env`의 `UI_KOBE_*`(논문 설정 gpt-5.4, gemini-embedding, qwen3.5-plus) |

## UI-KOBE 쪽에서 알아 둘 것

- **좌표 형식**: UI-KOBE의 좌표 변환은 Qwen처럼 0~1000 좌표를 기대한다. 그런데 행동 프롬프트는 '해상도 WxH(축소 이미지)'를 알려 주므로 GPT는 그 픽셀로 답한다. 그래서 픽셀로 답하는 모델이면 0~1000으로 바꾼다(`--coords pixel`). 어느 쪽인지는 `candy_soda_agent/models.py`의 `relative_coords`로 정한다(Qwen, Gemini는 비율). 바꾸지 않으면 탭이 화면 왼쪽 위로 쏠린다.
- **언어 규칙**: UI-KOBE의 계획 프롬프트에는 앱이 영어가 아니면 곧바로 영어로 되돌리라는 규칙이 있다. 한국어 게임에서 언어 설정을 찾느라 스텝을 써서, 모든 게임에 "이 앱은 원래 한국어이니 언어를 바꾸지 말라"는 한 문장(`KOREAN_APP`)을 더한다. 원본 UI-KOBE는 고치지 않는다.
- **노드 이름**: UI-KOBE는 화면 설명이 바뀌면 노드 이름을 바꾼다(`s12_shop` → `s12_coin_shop`). 기록에는 앞 번호(`s12`)를 쓴다. UI-KOBE가 나중에 합친 노드는 끝날 때 남은 노드 번호로 바꾸고 원래 값은 `seen_as`에 둔다. 게임 밖 화면은 UI-KOBE와 같은 `ext_<패키지>`다.
- **경로 재생**: UI-KOBE는 50스텝마다 덜 탐색한 노드를 골라 '시작 노드부터 저장된 행동을 화면 확인 없이' 재생한다. 그 스텝은 화면을 보지 않았으므로 `screen_id`가 비어 있고 `strategy`가 `replay`다.
- **논문 설정 그대로**: 같은 화면 판정 유사도 0.84, 50스텝마다 커버리지 체크포인트(후보 15개).
- **예상되는 약점(측정 대상)**: gpt-4.1-mini는 확대 격자 없이 좌표를 내므로 빗나갈 수 있다(autodrive는 같은 모델로 확대 재확인을 한다). 유사도 0.84는 gemini 임베딩 기준이라 text-embedding-3-small에서는 화면이 더 갈리거나 합쳐질 수 있다. 둘 다 M2·M3·M5에서 보인다.
- 행동 모델이 화면 밖 좌표를 내면 누르지 않고 `strategy=off_screen`으로 기록한다. 기기의 `adb input tap`도 그런 좌표는 무시하는데, autodrive 탭 함수는 예외를 내서 run 전체가 멈추기 때문이다.
- 화면 전환 중이라 앞에 있는 앱을 못 읽으면 직전 앱으로 본다(빈 값이면 UI-KOBE가 다른 앱 화면으로 세서 노드가 갈림).
- 예산이 경로 재생 도중에 끝나면 UI-KOBE가 그 예외를 잡아 `Coverage checkpoint navigation ... failed: 스텝 예산 ...` 경고를 남기고, 바로 다음 계획 전에 멈춘다. 정상이다.
- 예산으로 멈추면 UI-KOBE의 마지막 간선 정리(`normalize_all_edges`)는 하지 않는다. 탐색과 채점에는 영향이 없다. 로그의 `Exploration crashed at step N`도 예산 종료라 정상이다.
- 실행하면 SugarCrushSoda_GA의 `output/current_game.txt`가 고른 게임으로 바뀐다(autodrive `--game`과 같음).
