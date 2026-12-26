"""LDPlayer 쪽 입출력. SugarCrushSoda_GA(candy_soda_agent)의 창 올리기·캡처·탭·뒤로·화면 대기 코드를 그대로 씁니다.

베이스라인을 autodrive와 같은 환경에서 비교하려고 복사하지 않고 import합니다(실행 스크립트가 sys.path에 넣고 .env를 읽은 뒤).
uikobe와 gui_explorer 어댑터가 함께 씁니다.
좌표는 캡처 이미지 기준 비율(0~1)로 받습니다.
"""

from __future__ import annotations

import json
import re
import time
from contextlib import contextmanager
from types import SimpleNamespace

import action_executor as executor
from capture import capture_bgr
from capture_modes import capture_configured
from config import ADB_PATH, ADB_SERIAL, BACK_KEY
from navigation.navigator import _bring_game_to_front
from tap_effect import wait_for_settle

# dumpsys window의 포커스 줄: mCurrentFocus=Window{1a2b u0 com.king.x/com.king.x.MainActivity}
# (game_select.py와 같은 줄을 읽되, 액티비티 이름까지 가져옵니다.)
_FOCUS = re.compile(r"(?:mCurrentFocus|mFocusedApp)=.*?([A-Za-z]\w*(?:\.\w+)+)/([\w.$]+)")


class WindowBlocked(BaseException):
    """다른 창이 게임을 가려 캡처하거나 누를 수 없습니다. run을 error로 끝냅니다(autodrive와 같음).

    두 베이스라인은 Exception을 잡아 모델의 잘못된 행동으로 보고 계속하므로 BaseException입니다."""


@contextmanager
def _window_blocked():
    try:
        yield
    except executor.GameWindowError as error:
        raise WindowBlocked(str(error)) from error


class LdDevice:
    def __init__(self, sct, *, allow_taps: bool, journeys=None):
        self.sct = sct
        self.allow_taps = allow_taps
        self.serial = ADB_SERIAL
        self.region: dict[str, int] | None = None
        self.journeys = journeys  # 스텝 기록 파일. 두 어댑터는 누르기 전에 그 스텝의 줄을 씁니다.

    def adb_command(self, *args: str) -> list[str]:
        return executor._adb_command(ADB_PATH, ADB_SERIAL, *args)

    def _adb(self, *args: str) -> str:
        return executor._run_adb(self.adb_command(*args)).stdout or ""

    @_window_blocked()
    def grab(self):
        if self.allow_taps:
            # autodrive와 같은 함수: 다른 창이 앞에 있으면 게임 창을 올리고 0.5초 기다린 뒤 찍습니다(실패해도 계속).
            # 기다리지 않으면 창이 복원되는 도중을 찍습니다(12-02 시험 run 4번째 캡처).
            _bring_game_to_front()
        bundle = capture_configured(self.sct, require_game=self.allow_taps)
        self.region = bundle.full_region
        return bundle.full_image

    def focus(self) -> tuple[str, str]:
        """(지금 앞에 있는 앱 패키지, 액티비티). 못 읽으면 빈 문자열."""
        match = _FOCUS.search(self._adb("shell", "dumpsys", "window"))
        return (match.group(1), match.group(2)) if match else ("", "")

    def _point(self, x: float, y: float) -> tuple[int, int]:
        region = self.region
        return region["left"] + round(x * region["width"]), region["top"] + round(y * region["height"])

    def _mark_send_blocked(self) -> None:
        """방금 누르기를 발송 버튼이라 뺐으면 그 스텝(마지막 줄)에 표시합니다. autodrive의 send_blocked와 같습니다."""
        if executor.take_send_blocked() and self.journeys:
            *lines, last = self.journeys.read_text(encoding="utf-8").splitlines()
            lines.append(json.dumps({**json.loads(last), "send_blocked": True}, ensure_ascii=False))
            self.journeys.write_text("\n".join(lines) + "\n", encoding="utf-8")

    @_window_blocked()
    def tap(self, x: float, y: float) -> None:
        button = SimpleNamespace(center=SimpleNamespace(x=x, y=y), label="baseline", role="baseline")
        executor.execute_button_tap(button, self.region, dry_run=False, allow_taps=True)
        self._mark_send_blocked()

    @_window_blocked()
    def long_press(self, x: float, y: float, seconds: float) -> None:
        import pyautogui

        executor.bring_game_to_front()
        point = self._point(x, y)
        pyautogui.moveTo(*point, duration=0.2)
        executor.ensure_game_window_at(*point)
        if executor.is_sending(*point, self.region):
            return self._mark_send_blocked()
        pyautogui.mouseDown()
        time.sleep(seconds)
        pyautogui.mouseUp()

    @_window_blocked()
    def swipe(self, x1: float, y1: float, x2: float, y2: float, seconds: float) -> None:
        import pyautogui

        executor.bring_game_to_front()
        start, end = self._point(x1, y1), self._point(x2, y2)
        pyautogui.moveTo(*start, duration=0.2)
        executor.ensure_game_window_at(*start)
        executor.ensure_game_window_at(*end)
        if executor.is_sending(*start, self.region):
            return self._mark_send_blocked()
        pyautogui.dragTo(*end, duration=seconds, button="left")

    def back(self) -> None:
        executor.execute_back_key(key=BACK_KEY, adb_path=ADB_PATH, adb_serial=ADB_SERIAL, dry_run=False, allow_taps=True)

    def launch(self, package: str) -> None:
        """게임을 끄지 않고 켜기만 합니다(원본 monkey 명령 자리)."""
        component = executor.launch_component(lambda *args: self._adb("shell", *args), package)
        self._adb("shell", "am", "start", "-n", component)

    def key(self, code: str) -> None:
        self._adb("shell", "input", "keyevent", code)

    def text(self, value: str) -> None:
        self._adb("shell", "input", "text", value.replace(" ", "%s"))

    def settle(self, before) -> None:
        """행동 뒤 화면이 멈출 때까지 기다립니다(autodrive와 같은 tap_effect.wait_for_settle)."""
        try:
            wait_for_settle(lambda: capture_bgr(self.sct, self.region), before)
        except Exception as error:  # noqa: BLE001 - 대기 실패로 탐색을 멈추지 않습니다(autodrive와 같음).
            print(f"[LD] 화면 대기 실패({error}); 1.5초 고정 대기합니다.")
            time.sleep(1.5)
