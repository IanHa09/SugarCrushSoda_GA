"""action_executor의 앱 활성화·전면전환·swap 실행 로직을 검증합니다."""

from __future__ import annotations

import sys
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


PACKAGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE_DIR))

from action_executor import (
    SEND_BUTTONS,
    _activate_windows,
    _send_image,
    active_application_name,
    activate_application,
    ensure_game_fills,
    execute_button_tap,
    execute_decision,
    take_send_blocked,
)
from capture_modes import _capture_game
from schemas import AgentDecision


class ActionExecutorTests(unittest.TestCase):
    def test_macos_uses_frontmost_application_name(self) -> None:
        """macOS에서 전면 앱 이름을 AppKit으로 조회하는지 확인합니다."""

        application = SimpleNamespace(localizedName=lambda: "BlueStacks Air")
        workspace = SimpleNamespace(frontmostApplication=lambda: application)
        ns_workspace = SimpleNamespace(sharedWorkspace=lambda: workspace)
        appkit = SimpleNamespace(NSWorkspace=ns_workspace)

        with (
            patch("action_executor.sys.platform", "darwin"),
            patch.dict(sys.modules, {"AppKit": appkit}),
        ):
            self.assertEqual(active_application_name(), "BlueStacks Air")

    def test_live_swap_accepts_bluestacks_name(self) -> None:
        """이미 전면인 창 이름이 일치하면 그대로 swap을 실행하는지 확인합니다."""

        decision = AgentDecision(
            board_status="stable",
            detected_ui_state="playing",
            action="swap",
            source={"row": 1, "col": 1},
            target={"row": 1, "col": 2},
            confidence=0.9,
        )
        region = {"left": 100, "top": 200, "width": 90, "height": 70}

        with (
            patch("action_executor.active_application_name", return_value="BlueStacks Air"),
            patch("pyautogui.moveTo") as move_to,
            patch("pyautogui.dragTo") as drag_to,
        ):
            result = execute_decision(
                decision,
                region,
                dry_run=False,
                expected_window_title="BlueStacks",
            )

        self.assertTrue(result)
        move_to.assert_called_once()
        drag_to.assert_called_once()

    def test_macos_activation_falls_back_to_open_bundle(self) -> None:
        """직접 활성화가 실패하면 open -b 번들 명령으로 대체하는지 확인합니다."""

        application = SimpleNamespace(
            localizedName=lambda: "BlueStacks Air",
            bundleIdentifier=lambda: "com.bluestacks.air",
            processIdentifier=lambda: 42,
            activationPolicy=lambda: 0,
            activateWithOptions_=lambda options: True,
        )
        workspace = SimpleNamespace(runningApplications=lambda: [application])
        appkit = SimpleNamespace(
            NSApplicationActivateAllWindows=1,
            NSApplicationActivateIgnoringOtherApps=2,
            NSApplicationActivationPolicyRegular=0,
            NSWorkspace=SimpleNamespace(sharedWorkspace=lambda: workspace),
        )

        with (
            patch("action_executor.sys.platform", "darwin"),
            patch.dict(sys.modules, {"AppKit": appkit}),
            patch(
                "action_executor._wait_until_active",
                side_effect=[False, True],
            ),
            patch("action_executor._run_focus_command") as run_focus,
        ):
            activate_application("BlueStacks")

        run_focus.assert_called_once_with(
            ["/usr/bin/open", "-b", "com.bluestacks.air"]
        )

    def test_live_swap_activates_bluestacks_when_code_is_frontmost(self) -> None:
        """다른 앱이 전면일 때 게임 창을 활성화한 뒤 swap을 실행하는지 확인합니다."""

        decision = AgentDecision(
            board_status="stable",
            detected_ui_state="playing",
            action="swap",
            source={"row": 1, "col": 1},
            target={"row": 1, "col": 2},
            confidence=0.9,
        )
        region = {"left": 100, "top": 200, "width": 90, "height": 70}

        with (
            patch(
                "action_executor.active_application_name",
                side_effect=["Code", "BlueStacks Air"],
            ),
            patch("action_executor.activate_application") as activate,
            patch("pyautogui.moveTo"),
            patch("pyautogui.dragTo"),
        ):
            result = execute_decision(
                decision,
                region,
                dry_run=False,
                expected_window_title="BlueStacks",
            )

        self.assertTrue(result)
        activate.assert_called_once_with("BlueStacks")

    def test_dynamic_grid_shape_is_used_for_coordinates(self) -> None:
        """rows/cols가 바뀌어도 좌표 계산에 실제 그리드 크기가 반영되는지 확인합니다."""

        decision = AgentDecision(
            board_status="stable",
            detected_ui_state="playing",
            action="swap",
            source={"row": 1, "col": 9},
            target={"row": 2, "col": 9},
            confidence=0.9,
        )
        region = {"left": 0, "top": 0, "width": 900, "height": 700}

        with (
            patch("action_executor.active_application_name", return_value="BlueStacks"),
            patch("pyautogui.moveTo") as move_to,
            patch("pyautogui.dragTo") as drag_to,
        ):
            result = execute_decision(
                decision,
                region,
                dry_run=False,
                expected_window_title="BlueStacks",
                rows=7,
                cols=9,
            )

        self.assertTrue(result)
        move_to.assert_called_once_with(850, 50)
        drag_to.assert_called_once_with(
            850,
            150,
            duration=0.20,
            button="left",
        )

    @unittest.skipUnless(sys.platform == "win32", "Windows 전용")
    def test_tap_clicks_only_when_the_game_is_at_that_point(self) -> None:
        """활성 창 제목이 맞아도 누를 자리에 다른 창이 있으면 누르지 않습니다. 음수 좌표도 그대로 넘깁니다."""

        button = SimpleNamespace(center=SimpleNamespace(x=0.5, y=0.5), label="X", role="structure")
        region = {"left": -200, "top": -100, "width": 100, "height": 100}
        for title, clicks in (("LDPlayer", 1), ("Windows PowerShell", 0)):
            user32 = MagicMock()
            user32.GetWindowTextW.side_effect = lambda window, buffer, size: setattr(buffer, "value", title)
            with (
                self.subTest(title=title),
                patch("action_executor.active_application_name", return_value="LDPlayer"),
                patch("ctypes.WinDLL", return_value=user32),
                patch("action_executor.is_sending", return_value=False),
                patch("pyautogui.moveTo"),
                patch("pyautogui.click") as click,
            ):
                tap = partial(execute_button_tap, button, region, dry_run=False, allow_taps=True,
                              expected_window_title="LDPlayer")
                if clicks:
                    self.assertTrue(tap())
                else:
                    with self.assertRaisesRegex(RuntimeError, "PowerShell"):
                        tap()
                self.assertEqual(click.call_count, clicks)
                point = user32.WindowFromPoint.call_args.args[0]
                self.assertEqual((point.x, point.y), (-150, -50))

    @unittest.skipUnless(sys.platform == "win32", "Windows 전용")
    def test_untitled_front_window_is_replaced_by_the_game_or_nothing_is_clicked(self) -> None:
        """맨 앞이 제목 없는 창(작업 표시줄 팝업 등)이면 게임을 올리고, 그래도 게임이 아니면 누르지 않습니다."""

        button = SimpleNamespace(center=SimpleNamespace(x=0.5, y=0.5), label="탭", role="structure")
        region = {"left": 0, "top": 0, "width": 100, "height": 100}
        for after, clicks in (("LDPlayer", 1), ("", 0)):
            front = iter(["", after])
            user32 = MagicMock()
            user32.GetForegroundWindow.side_effect = lambda: next(front)
            user32.GetAncestor.return_value = "LDPlayer"
            user32.GetWindowTextW.side_effect = lambda window, buffer, size: setattr(buffer, "value", window)
            with (
                self.subTest(after=after),
                patch("ctypes.WinDLL", return_value=user32),
                patch("action_executor.activate_application") as activate,
                patch("action_executor.is_sending", return_value=False),
                patch("pyautogui.moveTo"),
                patch("pyautogui.click") as click,
            ):
                tap = partial(execute_button_tap, button, region, dry_run=False, allow_taps=True,
                              expected_window_title="LDPlayer")
                if clicks:
                    self.assertTrue(tap())
                else:
                    with self.assertRaises(RuntimeError):
                        tap()
                activate.assert_called_once_with("LDPlayer")
                self.assertEqual(click.call_count, clicks)

    @unittest.skipUnless(sys.platform == "win32", "Windows 전용")
    def test_buttons_that_can_message_real_people_are_never_clicked(self) -> None:
        """발송 창의 '예', '카카오 친구초대', 친구 목록의 모르는 오른쪽 버튼만 막고 나머지는 그대로 누릅니다."""

        import cv2
        import numpy as np

        region = {"left": 0, "top": 0, "width": 1030, "height": 1834}
        blank = np.zeros((1834, 1030, 3), np.uint8)
        screens = {}
        for key, (left, top, right, bottom), _ in SEND_BUTTONS:
            screens[key] = blank.copy()
            screens[key][round(top * 1834):round(bottom * 1834), round(left * 1030):round(right * 1030)] = _send_image(key)
        friends = screens["kakao_friends"]
        # 둘째 줄(y=0.63)에만 '깨우기'가 있는 목록. 450x800에서 자른 글자를 화면 크기로 되돌려 붙입니다.
        word = cv2.resize(_send_image("kakao_wake"), (119, 50))
        friends[1155:1205, 829:948] = word
        for name, screen, x, y, clicks in (
            ("예", screens["kakao_send"], 0.66, 0.6, 0),
            ("아니요", screens["kakao_send"], 0.34, 0.6, 1),
            ("다른 화면", blank, 0.66, 0.6, 1),
            ("카카오 친구초대", screens["kakao_invite"], 0.5, 0.89, 0),
            ("초대 화면 닫기", screens["kakao_invite"], 0.93, 0.1, 1),
            ("깨우기", friends, 0.86, 0.63, 1),
            ("깨우기가 아닌 버튼", friends, 0.86, 0.77, 0),
            ("친구 목록 탭", friends, 0.75, 0.165, 1),
        ):
            button = SimpleNamespace(center=SimpleNamespace(x=x, y=y), label=name, role="structure")
            with (
                self.subTest(name=name),
                patch("action_executor._ensure_game_window_active"),
                patch("action_executor.ensure_game_window_at"),
                patch("mss.MSS"),
                patch("capture.capture_bgr", return_value=screen),
                patch("pyautogui.moveTo"),
                patch("pyautogui.click") as click,
            ):
                tap = partial(execute_button_tap, button, region, dry_run=False, allow_taps=True)
                self.assertTrue(tap())  # 막아도 누른 것으로 돌려줘 run이 이어집니다
                self.assertEqual(click.call_count, clicks)
                self.assertEqual(take_send_blocked(), not clicks)

    @unittest.skipUnless(sys.platform == "win32", "Windows 전용")
    def test_raising_a_refused_window_never_changes_its_size(self) -> None:
        window = MagicMock(title="LDPlayer", isMinimized=False)
        window.activate.side_effect = OSError
        with (
            patch("pygetwindow.getAllWindows", return_value=[window]),
            patch("action_executor._force_foreground") as force,
        ):
            _activate_windows("LDPlayer")
        force.assert_called_once_with(window._hWnd)
        window.minimize.assert_not_called()
        window.restore.assert_not_called()

    def test_region_with_another_window_in_a_corner_is_refused(self) -> None:
        def at(x, y):
            if (x, y) == (99, 199):
                raise RuntimeError("바탕화면")

        with patch("action_executor.ensure_game_window_at", side_effect=at):
            ensure_game_fills({"left": 0, "top": 0, "width": 99, "height": 199})
            with self.assertRaises(RuntimeError):
                ensure_game_fills({"left": 0, "top": 0, "width": 100, "height": 200})

    def test_covered_capture_waits_then_gives_up(self) -> None:
        """안 가리면 바로 찍고, 찍는 사이 가려진 그림은 버리고 다시 찍고, 계속 가려지면 멈춥니다."""
        covered = RuntimeError("팝업")
        for checks, sleeps, result in (
            ([None, None], 0, "shot1"),
            ([covered, None, covered, None, None], 2, "shot2"),
            ([covered] * 99, 20, None),
        ):
            clock = [0.0]
            with (
                self.subTest(sleeps=sleeps),
                patch("capture_modes.ensure_game_fills", side_effect=checks),
                patch("capture_modes.capture_bgr", side_effect=["shot1", "shot2"]),
                patch("capture_modes.time.monotonic", side_effect=lambda: clock[0]),
                patch("capture_modes.time.sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)) as sleep,
            ):
                if result:
                    self.assertEqual(_capture_game(None, {}), result)
                    self.assertEqual(sleep.call_count, sleeps)
                else:
                    with self.assertRaises(RuntimeError):
                        _capture_game(None, {})
                    self.assertGreaterEqual(clock[0], 10)


if __name__ == "__main__":
    unittest.main()
