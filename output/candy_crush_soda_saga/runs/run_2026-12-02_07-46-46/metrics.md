# 탐색 지표: run_2026-12-02_07-46-46

## 그래프 상태

- nodes: 4
- edges: 5
- self_loop_edges: 0
- unreached_from_root: 0
- coverage: 4/13
- screen_types: {'home': 1, 'shop': 1, 'popup': 2}
- ledger verdicts: {'new_screen': 3, 'global': 3, 'open': 4, 'external': 1, 'no_change': 1, 'not_found': 1}

## 세션별

| 세션 | 스텝 | 탭 | 화면 바뀜 | 그대로 | 적중률 | 재확인 찾음 | 재확인 못찾음 | 보정 중앙값(px) | 뒤로키 | 탈출 | 재시작 | 새 화면 | 누적 화면 | 새 전환 | 누적 전환 | 종료 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 10 | 8 | 6 | 2 | 75% | 6 | 3 | 101.3 | 0 | 3 | 0 | 4 | 4 | 5 | 5 | other(popup_retry_exit) |

- 적중률 = 화면을 실제로 바꾼 탭 / 판정 가능한 탭. 판정 근거(change_source)는 CSV에 있습니다(tap_effect > pixels > screen_id).
- 누적 화면·누적 전환이 세션을 거듭해도 거의 안 늘면 그래프가 수렴한 것입니다.
