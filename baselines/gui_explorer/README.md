# GUI-explorer input_text 실패 수정 (F1, 2026-12-17)

## 결론

- 드림 run `explorer_2026-12-17_14-09-08`의 input_text 89번 실패는 어댑터 훅 `acted`의 인수 이름이 원본과 달라서 났다. 이름을 원본과 같게 바꿨다(F1, 사용자 승인).
- 캔디 09:28 run에는 input_text가 한 번도 없다(click 98, scroll 48). 영향 없음, 그대로 쓴다.

## 원인

| 근거 | 내용 |
|---|---|
| GUI-explorer `MLLM_Agent/GUI_explorer.py:685-696` | input_text면 먼저 칸을 누르려고 `execute_adb_action(action=..., device_controller=..., screen_elements=..., screen_size=...)`를 **키워드로** 다시 부름. 이 이름은 모듈 전역이라 어댑터의 `acted`로 바뀌어 있음 |
| `baselines/gui_explorer/adapter.py:347`(수정 전) | `acted(action, controller, elements=None, screen_size=None)` → `device_controller`를 못 받아 TypeError → 원본이 'Failed to execute action'으로 처리 |

## 구현

| 파일 | 바뀐 것 |
|---|---|
| `adapter.py` | `acted`의 인수를 원본 이름(`device_controller`, `screen_elements`)으로. 본문 호출 한 줄도 같이. `**kwargs` 안 씀 |
| `test_adapter.py` | `test_input_text_taps_the_field_then_types`: 칸을 누르고 글자를 치는지. 8 → 9개 통과. 수정 전 코드로는 같은 에러로 실패함을 확인 |

PC 반영: 두 파일을 `SugarCrushSoda_GA\baselines\gui_explorer\`에 덮어쓰고 `python -m unittest baselines/gui_explorer/test_adapter.py` → 9개 OK.

## 참고 (고치지 않음)

- input_text 한 번이 이제 스텝 2개로 기록된다(`input_text`, 그 안의 `click`). 기기에서 실제로 탭과 입력이 따로 일어나므로 그대로 둔다.
- 경로 재생 중 input_text가 나오면 안쪽 click은 'replay'가 아니라 'explore'로 기록된다. 드물어서 두되, 다시 문제가 보이면 따로 다룬다.
- 드림 14:09 run은 본 실험에서 빼고 인스턴스 복원 후 다시 돌린다(D1).
