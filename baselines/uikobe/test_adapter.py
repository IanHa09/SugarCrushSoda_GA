"""어댑터 테스트: 가짜 기기·가짜 VLM으로 UI-KOBE의 실제 explore() 루프를 돌립니다(에뮬레이터·API 없이).

실행(SugarCrushSoda_GA 폴더에서): python -m unittest baselines/uikobe/test_adapter.py
UI-KOBE가 옆 폴더에 있어야 합니다. 안전 규칙은 진짜 장르 지식(ui_knowledge.json)으로 확인합니다.
"""

from __future__ import annotations

import base64
import inspect
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
SCGA = HERE.parents[1]
AGENT_DIR = SCGA / "candy_soda_agent"
sys.path[:0] = [str(HERE), str(HERE.parent), str(SCGA.parent / "UI-KOBE"), str(AGENT_DIR)]

import ui_kobe.kobe as kobe_module
import ui_kobe.utils.graph_manager as graph_module
import ui_kobe.utils.vlm_utils as vlm
from adapter import (
    KOREAN_APP, AdbShim, BudgetExhausted, KobeController, Recorder, WINDOWS_BAD, blocked_note, blocked_reason, kobe_hooks, node_key,
    pixel_to_norm, reread_action,
)
from ui_kobe.kobe import Kobe

GAME = "com.example.match3"
SCREENS = {  # 이름: (화면 색, 패키지)
    "home": (40, GAME),
    "shop": (80, GAME),
    "event": (100, GAME),
    "browser": (120, "com.android.chrome"),
    "launcher": (160, "com.android.launcher3"),
}


def _profile():
    """진짜 장르 지식이 있으면 그걸, 없으면 같은 규칙의 작은 가짜를 씁니다."""
    if AGENT_DIR.is_dir():
        from game_knowledge import load_game_profile

        return load_game_profile("Dream Mania")
    words = lambda text: text.lower().replace('"', " ").split()  # noqa: E731
    return SimpleNamespace(
        is_play_entry=lambda text: bool({"play", "start"} & set(words(text))),
        is_external=lambda text: bool({"ad", "share", "invite"} & set(words(text))),
    )


class FakeDevice:
    """화면 이름 하나를 상태로 가진 가짜 LDPlayer. taps·backs: {지금 화면: 누른 뒤 화면}."""

    serial = "emulator-5554"

    def __init__(self, taps: dict, backs: dict):
        self.screen = "home"
        self.taps, self.backs = taps, backs
        self.actions: list[str] = []
        self.focus_ok = True

    def grab(self):
        return np.full((40, 20, 3), SCREENS[self.screen][0], dtype=np.uint8)

    def focus(self):
        return (SCREENS[self.screen][1], "MainActivity") if self.focus_ok else ("", "")

    def tap(self, x, y):
        self.actions.append(f"tap {self.screen}")
        self.screen = self.taps.get(self.screen, self.screen)

    def back(self):
        self.actions.append(f"back {self.screen}")
        self.screen = self.backs.get(self.screen, self.screen)

    def long_press(self, x, y, seconds):
        self.actions.append("long_press")

    def swipe(self, x1, y1, x2, y2, seconds):
        self.actions.append("swipe")

    def key(self, code):
        self.actions.append(f"key {code}")

    def text(self, value):
        self.actions.append(f"text {value}")

    def settle(self, before):
        pass

    def launch(self, package):
        self.actions.append(f"launch {package}")
        self.screen = "home"

    def run(self, command, **kwargs):  # AdbShim이 부르는 adb 실행(가짜). LDPlayer처럼 monkey가 없습니다.
        assert "monkey" not in command
        return subprocess.CompletedProcess(command, 0, "", "")


def _screen_name(screenshot_b64: str) -> str:
    image = cv2.imdecode(np.frombuffer(base64.b64decode(screenshot_b64), np.uint8), cv2.IMREAD_COLOR)
    return next(name for name, (value, _) in SCREENS.items() if image[0, 0, 0] == value)


def _call_problem(original, hook) -> str | None:
    """원본을 부르던 두 방식(모두 위치 인수, 모두 키워드 인수)으로 훅을 부를 수 있는지. 안 되면 그 이유."""
    P = inspect.Parameter
    try:
        params = [p for p in inspect.signature(original).parameters.values() if p.kind not in (P.VAR_POSITIONAL, P.VAR_KEYWORD)]
        hook_sig = inspect.signature(hook)
    except (TypeError, ValueError):  # 서명을 못 읽는 내장 함수
        return None
    keyword_only = {p.name: None for p in params if p.kind == P.KEYWORD_ONLY}
    by_position = lambda p: p.kind == P.POSITIONAL_ONLY or p.name == "self"  # noqa: E731 - self는 키워드로 안 부름
    calls = [
        ([None for p in params if p.kind != P.KEYWORD_ONLY], keyword_only),
        ([None for p in params if by_position(p)], {p.name: None for p in params if not by_position(p)}),
    ]
    for args, kwargs in calls:
        try:
            hook_sig.bind(*args, **kwargs)
        except TypeError as error:
            return str(error)
    return None


def hook_call_problems(targets, hooks) -> list[str]:
    """hooks(컨텍스트)가 targets에서 바꾸는 함수마다 원본처럼 부를 수 있는지 봅니다(12-17 GUI-explorer input_text 실패)."""
    before = [{name: getattr(target, name, None) for name in dir(target)} for target in targets]
    problems = []
    with hooks:
        for target, attrs in zip(targets, before):
            for name, original in attrs.items():
                hook = getattr(target, name, None)
                if callable(original) and callable(hook) and hook != original:
                    problem = _call_problem(original, hook)
                    if problem:
                        problems.append(f"{name}: {problem}")
    return problems


def _usage(prompt=100, completion=10):
    return SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion)


class FakeVlm:
    """UI-KOBE의 VLM 함수 자리에 넣는 가짜들. 실제 함수처럼 token_tracker.record로 사용량을 남깁니다."""

    def __init__(self, plans: list[str], merge: tuple[str, str] | None = None, target: str | None = None):
        self.plans = list(plans)
        self.merge = merge  # 커버리지 체크포인트에서 합치자고 할 노드 번호 쌍(예: ("s1", "s2"))
        self.target = target  # 체크포인트에서 고를 노드 번호
        self.graph = None

    def describe(self, client, screenshot_b64, existing_nodes=None, existing_keys=None, model=""):
        vlm.token_tracker.record("page_describe_and_state", model, _usage())
        name = _screen_name(screenshot_b64)
        return f"{name} screen", {}, [{"description": f"{name} button", "position": "center"}]

    def embed(self, client, text, model=""):
        vlm.token_tracker.record("embedding", model, _usage(5, 0))
        return [1.0 if text.startswith(name) else 0.0 for name in SCREENS]

    def verify(self, client, screenshot_new_b64, screenshot_existing_b64, existing_description, model=""):
        vlm.token_tracker.record("node_verify", model, _usage())
        return {"same": True}

    def plan(self, client, screenshot_b64, page_description, explored_edges, app_name="", **kwargs):
        vlm.token_tracker.record("instruction", kwargs.get("model", ""), _usage())
        return self.plans.pop(0)

    def predict(self, client, screenshot_b64, instruction, screen_w=1080, screen_h=1920, **kwargs):
        vlm.token_tracker.record("action", kwargs.get("model", ""), _usage())
        if instruction.startswith("Go back"):
            return {"action": "back"}, "back"
        return {"action": "tap", "x": screen_w // 2, "y": screen_h // 2}, "tap"

    def _full_id(self, key):
        return next(node for node in self.graph.graph if node_key(node) == key)

    def audit(self, client, graph_text, app_name="", model=""):
        vlm.token_tracker.record("node_merge_audit", model, _usage())
        if not self.merge:
            return {"issues": []}
        node_a, node_b = (self._full_id(key) for key in self.merge)
        return {"issues": [{"type": "merge_nodes", "node_a": node_a, "node_b": node_b}]}

    def select(self, client, app_name, candidates, model=""):
        vlm.token_tracker.record("exploration_target", model, _usage())
        return self._full_id(self.target) if self.target else None

    def patches(self):
        return [
            patch.object(graph_module, "describe_page_and_state", self.describe),
            patch.object(graph_module, "get_embedding", self.embed),
            patch.object(graph_module, "verify_same_node", self.verify),
            patch.object(graph_module, "audit_merge_nodes", self.audit),
            patch.object(kobe_module, "plan_next_action", self.plan),
            patch.object(kobe_module, "predict_next_action", self.predict),
            patch.object(kobe_module, "select_exploration_target", self.select),
            patch.object(kobe_module.time, "sleep"),
        ]


def _explore(directory: str, device: FakeDevice, fake: FakeVlm, *, budget: int, checkpoint: int = 0):
    """가짜 기기·가짜 VLM으로 실제 Kobe.explore()를 예산이 끝날 때까지 돌리고 기록을 돌려줍니다."""
    run_dir = Path(directory) / "uikobe_test"
    recorder = Recorder(run_dir, budget=budget, game_package=GAME)
    controller = KobeController(device, recorder, dry_run=False)
    cfg = {"model": "fake", "api_key": "test"}
    kobe = Kobe(
        controller, app_name="Fake Match", package_name=GAME, logger=SimpleNamespace(name="test"),
        vlm_config={"page_detail": cfg, "embedding": cfg, "instruction": cfg, "action": cfg},
        graph_dir=run_dir / "graph", max_steps=budget * 10, coverage_checkpoint_steps=checkpoint,
    )
    fake.graph = kobe.graph
    shim = AdbShim(lambda *args: ["adb", *args], recorder, dry_run=False, launch=device.launch, run=device.run)
    with ExitStack() as stack:
        for item in fake.patches():
            stack.enter_context(item)
        stack.enter_context(kobe_hooks(kobe, recorder, profile=_profile(), coords="pixel", shim=shim))
        try:
            kobe.explore(max_steps=budget * 10)
        except BudgetExhausted:
            pass
    recorder.finish()
    read = lambda name: [json.loads(line) for line in (run_dir / name).read_text("utf-8").splitlines()]  # noqa: E731
    return recorder, read("journeys.jsonl"), read("llm_usage.jsonl"), run_dir


class GuardTests(unittest.TestCase):
    def test_quoted_label_decides(self) -> None:
        profile = _profile()
        self.assertEqual(blocked_reason('Tap the "Play" button on the level popup', profile), "play_entry")
        self.assertEqual(blocked_reason("Tap the 'Invite' button", profile), "external")
        self.assertEqual(blocked_reason("Tap the friend's 'Invite' button", profile), "external")
        # 따옴표 밖 낱말('ad')로는 막지 않습니다: 광고 팝업을 닫는 것은 나가는 행동입니다.
        self.assertIsNone(blocked_reason('Tap the "X" button to close the ad popup', profile))
        self.assertIsNone(blocked_reason('Tap the "Player" profile icon', profile))
        self.assertIsNone(blocked_reason("Go back to the previous screen", profile))

    @unittest.skipUnless(AGENT_DIR.is_dir(), "SugarCrushSoda_GA 없음")
    def test_korean_labels_from_genre_knowledge(self) -> None:
        profile = _profile()
        self.assertEqual(blocked_reason('Tap the "광고 보기" button', profile), "external")
        self.assertEqual(blocked_reason('Tap the "이동하기" button in GIFT BOX', profile), "external")
        self.assertEqual(blocked_reason('Tap the "플레이!" button', profile), "play_entry")
        self.assertIsNone(blocked_reason('Tap the "상점" tab', profile))

    def test_buttons_that_spend_money_are_blocked(self) -> None:
        profile = _profile()
        # 12-26 캔디 68스텝: 이 지시로 골드 7개를 썼습니다.
        paid = "Tap the green button labeled with a gold bar icon and the number '7' in the first row of the list"
        for text in (paid, 'Tap the "₩5,500" button', "Tap the '30' gold bars item", 'Tap the "buy" button'):
            self.assertEqual(blocked_reason(text, profile), "purchase", text)
        for text in ('Tap the "add gold bars" button (yellow bar icon with a green plus sign)', "Tap the level 8 tile",
                     "This is a purchase popup. Tap the close button (X)", "Tap the 'In-App Purchases' support item"):
            self.assertIsNone(blocked_reason(text, profile), text)

    def test_only_the_action_of_a_json_answer_is_checked(self) -> None:
        profile = _profile()
        why = 'Green "플레이" (Play) button: already tried. The \'10\' gold bars item: buy, not allowed.'

        def answer(action: str) -> str:
            return json.dumps({"action": action, "description": why}, ensure_ascii=False, indent=1)

        self.assertIsNone(blocked_reason(answer('Tap the red "X" close button at the top right corner'), profile))
        self.assertIsNone(blocked_reason(answer("Go back to the previous screen"), profile))
        self.assertEqual(blocked_reason(answer('Tap the green "플레이" button'), profile), "play_entry")
        paid = "Tap the green button labeled with a gold bar icon and the number '7' in the first row of the list"
        self.assertEqual(blocked_reason(answer(paid), profile), "purchase")


class CoordinateTests(unittest.TestCase):
    def test_gpt_pixels_on_resized_image_become_device_pixels(self) -> None:
        """1080x1920 화면은 약 750x1333으로 줄여 보냅니다. GPT가 그 이미지 가운데를 찍으면 기기 가운데를 누릅니다."""
        args = pixel_to_norm({"action": "click", "coordinate": [375, 666]}, 1080, 1920, vlm.MAX_PIXELS)
        action = vlm._tool_call_to_aitk(args, 1080, 1920)
        self.assertEqual(action["action"], "tap")
        self.assertAlmostEqual(action["x"], 540, delta=2)
        self.assertAlmostEqual(action["y"], 960, delta=2)

    def test_small_screens_are_not_resized(self) -> None:
        args = pixel_to_norm({"arguments": {"action": "click", "coordinate": [270, 480]}}, 540, 960, vlm.MAX_PIXELS)
        self.assertEqual(vlm._tool_call_to_aitk(args, 540, 960), {"action": "tap", "x": 270, "y": 480})


class ControllerTests(unittest.TestCase):
    def test_off_screen_tap_is_skipped_instead_of_stopping_the_run(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            device = FakeDevice(taps={"home": "shop"}, backs={})
            recorder = Recorder(Path(directory) / "run", budget=5, game_package=GAME)
            controller = KobeController(device, recorder, dry_run=False)
            controller.get_state()

            controller.exe_action({"action": "tap", "x": controller.w * 3, "y": 10})

            line = json.loads((Path(directory) / "run" / "journeys.jsonl").read_text("utf-8"))
            self.assertEqual((line["strategy"], line["executed"]), ("off_screen", False))
            self.assertEqual(device.actions, [])

    def test_unreadable_focus_keeps_the_last_app(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            device = FakeDevice(taps={}, backs={})
            controller = KobeController(device, Recorder(Path(directory) / "run", 5, GAME), dry_run=False)
            controller.get_state()
            device.focus_ok = False

            state = controller.get_state()

            self.assertEqual((state["package"], state["activity"]), (GAME, f"{GAME}/MainActivity"))


@unittest.skipUnless(AGENT_DIR.is_dir(), "SugarCrushSoda_GA 없음")
class LdDeviceTests(unittest.TestCase):
    def test_capture_raises_the_game_window_the_autodrive_way_first(self) -> None:
        """캡처 전 창 올리기는 autodrive 함수 그대로(올렸으면 0.5초 대기). 누르지 않는 실행에서는 안 올립니다."""
        os.environ.setdefault("RUN_ID", "ui_kobe_test")  # config가 autodrive의 current_run.txt를 만들지 않게
        import ld_device
        from navigation import navigator

        self.assertIs(ld_device._bring_game_to_front, navigator._bring_game_to_front)
        calls: list[str] = []
        bundle = SimpleNamespace(full_image=np.zeros((4, 4, 3), np.uint8), full_region={"left": 0, "top": 0, "width": 4, "height": 4})
        with (
            patch.object(ld_device, "_bring_game_to_front", lambda: calls.append("front")),
            patch.object(ld_device, "capture_configured", lambda sct, require_game: calls.append(("capture", require_game)) or bundle),
        ):
            ld_device.LdDevice(object(), allow_taps=True).grab()
            ld_device.LdDevice(object(), allow_taps=False).grab()
        self.assertEqual(calls, ["front", ("capture", True), ("capture", False)])

    def test_long_press_and_swipe_stop_when_another_window_is_there(self) -> None:
        os.environ.setdefault("RUN_ID", "ui_kobe_test")
        import ld_device

        device = ld_device.LdDevice(object(), allow_taps=True)
        device.region = {"left": 0, "top": 0, "width": 100, "height": 100}
        with (
            patch.object(ld_device.executor, "bring_game_to_front"),
            patch.object(ld_device.executor, "ensure_game_window_at", side_effect=[RuntimeError, None, RuntimeError]) as check,
            patch("pyautogui.moveTo"),
            patch("pyautogui.mouseDown") as down,
            patch("pyautogui.dragTo") as drag,
        ):
            with self.assertRaises(RuntimeError):
                device.long_press(0.1, 0.2, 0)
            with self.assertRaises(RuntimeError):  # 시작점은 게임, 끝점은 다른 창
                device.swipe(0.1, 0.2, 0.3, 0.4, 0)
        self.assertEqual([c.args for c in check.mock_calls], [(10, 20), (10, 20), (30, 40)])
        down.assert_not_called()
        drag.assert_not_called()

    def test_send_button_is_skipped_and_marked_without_stopping(self) -> None:
        """발송 버튼은 클릭만 빼고 계속하며, 그 스텝의 줄에만 표시합니다. 두 베이스라인이 함께 씁니다."""
        os.environ.setdefault("RUN_ID", "ui_kobe_test")
        import ld_device

        with tempfile.TemporaryDirectory() as folder:
            journeys = Path(folder) / "journeys.jsonl"
            device = ld_device.LdDevice(object(), allow_taps=True, journeys=journeys)
            device.region = {"left": 0, "top": 0, "width": 100, "height": 100}
            acts = (lambda: device.tap(0.1, 0.2), lambda: device.long_press(0.1, 0.2, 0),
                    lambda: device.swipe(0.1, 0.2, 0.3, 0.4, 0))
            with (
                patch.object(ld_device.executor, "bring_game_to_front"),
                patch.object(ld_device.executor, "_ensure_game_window_active"),
                patch.object(ld_device.executor, "ensure_game_window_at"),
                patch.object(ld_device.executor, "is_send_button", side_effect=[True] * 3 + [False] * 3),
                patch("mss.MSS"),
                patch("capture.capture_bgr"),
                patch("pyautogui.moveTo"),
                patch("pyautogui.click") as click,
                patch("pyautogui.mouseDown") as down,
                patch("pyautogui.mouseUp"),
                patch("pyautogui.dragTo") as drag,
            ):
                for sends in (True, False):
                    for act in acts:
                        with journeys.open("a", encoding="utf-8") as file:
                            file.write('{"selected_button": "예"}\n')
                        act()
                    self.assertEqual([m.call_count for m in (click, down, drag)], [0 if sends else 1] * 3)
            lines = [json.loads(line) for line in journeys.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([line.get("send_blocked", False) for line in lines], [True] * 3 + [False] * 3)

    def test_only_window_errors_stop_the_run(self) -> None:
        """다른 창이 막은 것만 Exception이 아닌 예외로 바꿉니다(원본의 except Exception이 삼키지 않게)."""
        os.environ.setdefault("RUN_ID", "ui_kobe_test")
        import ld_device

        device = ld_device.LdDevice(object(), allow_taps=False)
        covered = ld_device.executor.GameWindowError("다른 창")
        self.assertFalse(issubclass(ld_device.WindowBlocked, Exception))
        for error, expected in ((covered, ld_device.WindowBlocked), (RuntimeError("좌표"), RuntimeError)):
            with (
                patch.object(ld_device, "capture_configured", side_effect=error),
                patch.object(ld_device.executor, "execute_button_tap", side_effect=error),
                patch.object(ld_device.executor, "bring_game_to_front", side_effect=error),
            ):
                for act in (device.grab, lambda: device.tap(0, 0), lambda: device.long_press(0, 0, 0),
                            lambda: device.swipe(0, 0, 1, 1, 0)):
                    with self.assertRaises(expected):
                        act()

    def test_launch_starts_the_game_without_stopping_it(self) -> None:
        os.environ.setdefault("RUN_ID", "ui_kobe_test")
        import ld_device

        device = ld_device.LdDevice(object(), allow_taps=True)
        calls = []

        def adb(*args):
            calls.append(args)
            return f"priority=0\n{GAME}/.MainActivity\n" if "resolve-activity" in args else ""

        with patch.object(device, "_adb", adb):
            device.launch(GAME)
        self.assertEqual(calls[1:], [("shell", "am", "start", "-n", f"{GAME}/.MainActivity")])


class RecorderTests(unittest.TestCase):
    def test_node_key_survives_renames(self) -> None:
        self.assertEqual(node_key("s12_shop_screen"), "s12")
        self.assertEqual(node_key("s12_coin_shop_tab"), "s12")
        self.assertEqual(node_key("ext_com.android.chrome"), "ext_com.android.chrome")

    def test_replay_steps_have_no_screen_and_merges_are_resolved(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            recorder = Recorder(Path(directory) / "run", budget=3, game_package=GAME)
            recorder.identified("s3_shop")
            recorder.log_step({"action": "tap"}, executed=True, strategy="explore")
            recorder.blind = True
            recorder.log_step({"action": "tap"}, executed=True, strategy="explore")
            recorder.blind = False
            recorder.merged["s3"] = "s1"
            recorder.finish()

            lines = [json.loads(line) for line in (Path(directory) / "run" / "journeys.jsonl").read_text("utf-8").splitlines()]
            self.assertEqual((lines[0]["screen_id"], lines[0]["seen_as"]), ("s1", "s3"))
            self.assertEqual((lines[1]["screen_id"], lines[1]["strategy"]), (None, "replay"))
            recorder.log_step({"action": "back"}, executed=True, strategy="explore")
            with self.assertRaises(BudgetExhausted):
                recorder.log_step({"action": "back"}, executed=True, strategy="explore")


class ExploreTests(unittest.TestCase):
    def test_guard_external_app_and_relaunch(self) -> None:
        """home -> shop -> (Play 막음) -> 웹 링크로 게임 밖 -> 뒤로 -> 다시 실행 -> home -> 뒤로, 6스텝에서 멈춤."""
        device = FakeDevice(taps={"home": "shop", "shop": "browser"}, backs={"browser": "launcher", "shop": "home"})
        fake = FakeVlm([
            'Tap the "Shop" icon at the bottom',  # home -> shop
            'Tap the "Play" button',  # 안전 규칙이 막음(플레이 진입)
            'Tap the "Website" link in the corner',  # shop -> browser(게임 밖) -> 뒤로 -> launcher -> 다시 실행
            "Go back to the previous screen",
        ])
        with tempfile.TemporaryDirectory() as directory:
            recorder, journey, usage, run_dir = _explore(directory, device, fake, budget=6)

            self.assertEqual(
                [line["screen_id"] for line in journey],
                ["s0", "s1", "s1", "ext_com.android.chrome", "ext_com.android.launcher3", "s0"],
            )
            self.assertEqual([line["strategy"] for line in journey], ["explore", "guard", "explore", "explore", "relaunch", "explore"])
            self.assertEqual((journey[1]["blocked"], journey[1]["executed"]), ("play_entry", False))
            self.assertNotIn("blocked", journey[2])
            self.assertEqual(device.actions, ["tap home", "tap shop", "back browser", f"launch {GAME}", "back home"])
            self.assertTrue(all((run_dir / line["frame"]).exists() for line in journey))
            self.assertEqual(recorder.blocked_steps, 1)
            self.assertEqual({u["label"] for u in usage}, {"page_describe_and_state", "embedding", "node_verify", "instruction", "action"})
            self.assertTrue(all(1 <= u["step"] <= 7 for u in usage))
            # 막은 스텝은 행동 모델을 부르지 않고, 같은 화면을 다시 판정하지 않습니다(UI-KOBE 캐시).
            step2 = [u["label"] for u in usage if u["step"] == 2]
            self.assertEqual(step2.count("action"), 0)
            self.assertEqual(step2.count("page_describe_and_state"), 1)  # shop 화면을 처음 볼 때 한 번
        # 훅은 끝나면 되돌립니다.
        self.assertEqual(vlm._tool_call_to_aitk.__name__, "_tool_call_to_aitk")
        self.assertIs(kobe_module.subprocess, subprocess)

    def test_blocked_instruction_is_reported_to_the_planner_on_that_screen(self) -> None:
        """막은 지시는 그 화면의 다음 계획에 '실행 안 됨'으로 보이고, 다른 화면에는 보이지 않습니다."""
        device = FakeDevice(taps={"home": "shop"}, backs={"shop": "home"})
        fake = FakeVlm(['Tap the "Play" button', 'Tap the "Shop" icon', "Go back to the previous screen"])
        seen = []
        original_plan = fake.plan

        def plan(*args, **kwargs):
            seen.append([(edge["instructions"], edge["target_description"]) for edge in kwargs["explored_edges"]])
            return original_plan(*args, **kwargs)

        fake.plan = plan
        with tempfile.TemporaryDirectory() as directory:
            _, journey, _, _ = _explore(directory, device, fake, budget=3)
        self.assertEqual([line["strategy"] for line in journey], ["guard", "explore", "explore"])
        notes = [(instructions, target) for instructions, target in seen[1] if target.startswith("NOT executed")]
        self.assertEqual(notes, [(['Tap the "Play" button'], blocked_note("play_entry"))])
        self.assertFalse(any(target.startswith("NOT executed") for _, target in seen[2]))  # shop 화면

    def test_coverage_checkpoint_merges_nodes_and_replays_blind(self) -> None:
        """3스텝마다 체크포인트: UI-KOBE가 s1·s2를 합치고, 덜 탐색한 s1로 시작 노드부터 길을 재생합니다.
        재생 스텝은 화면을 안 보므로 screen_id가 비고, s2였던 스텝은 끝날 때 s1(seen_as s2)로 바뀝니다."""
        device = FakeDevice(taps={"home": "shop", "shop": "event"}, backs={"event": "home"})
        fake = FakeVlm(
            ['Tap the "Shop" icon', 'Tap the "Event" banner', "Go back to the previous screen", 'Tap the "Event" banner'],
            merge=("s1", "s2"),
            target="s1",
        )
        with tempfile.TemporaryDirectory() as directory:
            recorder, journey, usage, _ = _explore(directory, device, fake, budget=5, checkpoint=3)

            self.assertEqual([line["screen_id"] for line in journey], ["s0", "s1", "s1", None, "s1"])
            self.assertEqual(journey[2]["seen_as"], "s2")
            self.assertEqual([line["strategy"] for line in journey], ["explore", "explore", "explore", "replay", "explore"])
            self.assertEqual(device.actions, ["tap home", "tap shop", "back event", "tap home", "tap shop"])
            self.assertEqual(recorder.merged, {"s2": "s1"})
            self.assertIn("node_merge_audit", {u["label"] for u in usage})
            self.assertIn("exploration_target", {u["label"] for u in usage})

    @unittest.skipUnless(AGENT_DIR.is_dir(), "SugarCrushSoda_GA 없음")
    def test_blocked_window_stops_even_while_replaying(self) -> None:
        """체크포인트의 경로 재생은 원본이 Exception을 삼키고 계속합니다. 다른 창이 막았으면 거기서도 멈춥니다."""
        os.environ.setdefault("RUN_ID", "ui_kobe_test")
        from ld_device import WindowBlocked

        device = FakeDevice(taps={"home": "shop", "shop": "event"}, backs={"event": "home"})
        tap = device.tap

        def blocked_on_replay(x, y):
            if len(device.actions) == 3:
                raise WindowBlocked("다른 창")
            tap(x, y)

        device.tap = blocked_on_replay
        fake = FakeVlm(['Tap the "Shop" icon', 'Tap the "Event" banner', "Go back to the previous screen", "남은 계획"],
                       merge=("s1", "s2"), target="s1")
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(WindowBlocked):
            _explore(directory, device, fake, budget=5, checkpoint=3)
        self.assertEqual(fake.plans, ["남은 계획"])

    def _kobe(self, directory: str, device: FakeDevice):
        run_dir = Path(directory) / "uikobe_test"
        recorder = Recorder(run_dir, budget=10, game_package=GAME)
        controller = KobeController(device, recorder, dry_run=False)
        cfg = {"model": "fake", "api_key": "test"}
        kobe = Kobe(
            controller, app_name="Fake Match", package_name=GAME, logger=SimpleNamespace(name="test"),
            vlm_config={"page_detail": cfg, "embedding": cfg, "instruction": cfg, "action": cfg},
            graph_dir=run_dir / "graph", max_steps=100,
        )
        return kobe, recorder, controller

    def test_hooks_accept_the_original_arguments(self) -> None:
        """훅이 원본 함수와 같은 인수를 받는지. 원본 안에서 키워드로 부르는 곳이 있으면 이름까지 같아야 합니다."""
        device = FakeDevice(taps={}, backs={})
        with tempfile.TemporaryDirectory() as directory:
            kobe, recorder, _ = self._kobe(directory, device)
            shim = AdbShim(lambda *args: ["adb", *args], recorder, dry_run=False, launch=device.launch, run=device.run)
            client = kobe.action_client
            targets = [kobe_module, graph_module, vlm, vlm.token_tracker, kobe.graph, kobe, client.chat.completions, client.embeddings]
            hooks = kobe_hooks(kobe, recorder, profile=_profile(), coords="pixel", shim=shim)
            self.assertEqual(hook_call_problems(targets, hooks), [])

    def test_reasoning_setting_is_added_to_chat_requests(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            kobe, recorder, _ = self._kobe(directory, FakeDevice(taps={}, backs={}))
            sent = {}
            kobe.action_client.chat.completions.create = lambda **request: sent.update(request)
            with kobe_hooks(kobe, recorder, chat_args=lambda model: {"reasoning_effort": "none"}):
                kobe.action_client.chat.completions.create(model="qwen/qwen3.8-flash")
            self.assertEqual(sent, {"model": "qwen/qwen3.8-flash", "reasoning_effort": "none"})

    def test_plan_prompt_says_the_app_is_korean(self) -> None:
        """원본 계획 프롬프트에 한 문장만 더해지고, 끝나면 원래대로 돌아옵니다."""
        original = vlm.NEXT_ACTION_PLAN_PROMPT
        with tempfile.TemporaryDirectory() as directory:
            kobe, recorder, _ = self._kobe(directory, FakeDevice(taps={}, backs={}))
            with kobe_hooks(kobe, recorder):
                self.assertEqual(vlm.NEXT_ACTION_PLAN_PROMPT.count(KOREAN_APP), 1)
                self.assertEqual(vlm.NEXT_ACTION_PLAN_PROMPT.replace(KOREAN_APP, ""), original)
        self.assertEqual(vlm.NEXT_ACTION_PLAN_PROMPT, original)

    def test_a_list_answer_to_the_merge_audit_means_nothing_to_merge(self) -> None:
        """원본이 읽는 답은 그대로 두고, 멈추던 목록 답만 원본의 '못 읽은 답'과 같은 결과로 봅니다."""
        issue = {"type": "merge_nodes", "node_a": "s1", "node_b": "s2"}
        client = Mock()

        def ask(text: str) -> dict:
            message = SimpleNamespace(content=text)
            client.chat.completions.create.return_value = SimpleNamespace(
                choices=[SimpleNamespace(message=message)], usage=None)
            return graph_module.audit_merge_nodes(client, "")

        with tempfile.TemporaryDirectory() as directory, patch.object(vlm.token_tracker, "record"):
            kobe, recorder, _ = self._kobe(directory, FakeDevice(taps={}, backs={}))
            unread = ask("not json")
            with kobe_hooks(kobe, recorder), patch.object(vlm.token_tracker, "record"):
                self.assertEqual(ask(json.dumps({"issues": [issue], "summary": "s"})), {"issues": [issue], "summary": "s"})
                self.assertEqual(recorder.unread_audits, 0)
                self.assertEqual(ask("[]"), unread)
                self.assertEqual(ask(json.dumps([issue])), unread)
            self.assertEqual(recorder.unread_audits, 2)

    def test_only_unread_action_answers_are_read_again(self) -> None:
        """실제 Qwen 답 17개(12-26). 원래 읽히던 8개는 결과가 그대로이고, 못 읽던 9개는 답에 적힌 행동이 나옵니다."""
        answers = json.loads((HERE / "qwen_answers.json").read_text(encoding="utf-8"))
        reply = lambda text: SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])  # noqa: E731
        original = [vlm._parse_agent_response(reply(text)) for text in answers]
        with tempfile.TemporaryDirectory() as directory:
            kobe, recorder, _ = self._kobe(directory, FakeDevice(taps={}, backs={}))
            with kobe_hooks(kobe, recorder):
                again = []
                for text, before in zip(answers, original):
                    recorder.reread = False
                    after = vlm._parse_agent_response(reply(text))
                    self.assertEqual(recorder.reread, before[0] is None)
                    if before[0] is None:
                        again.append(after[0])
                        self.assertEqual(after[1:], before[1:])
                    else:
                        self.assertEqual(after, before)
                recorder.reread = True
                recorder.log_step({"action": "tap"}, executed=True, strategy="explore")
                recorder.log_step({"action": "tap"}, executed=True, strategy="explore")
            lines = [json.loads(line) for line in (recorder.run_dir / "journeys.jsonl").read_text("utf-8").splitlines()]
        click = lambda x, y: {"action": "click", "coordinate": [x, y]}  # noqa: E731
        self.assertEqual(again, [
            click(206, 597), click(89, 957), {"action": "system_button", "button": "Back"}, click(89, 937), click(85, 32),
            click(931, 33), click(904, 289), click(278, 957),
            {"action": "swipe", "coordinate": [499, 817], "coordinate2": [499, 317]},
        ])
        self.assertEqual([line.get("reread", False) for line in lines], [True, False])
        self.assertEqual(recorder.reread_steps, 1)

    def test_missing_or_ambiguous_actions_are_not_guessed(self) -> None:
        one = '{"name": "mobile_use", "arguments": {"action": "click", "coordinate": [1, 2]}}'
        tag = "<parameter=action>click</parameter>"
        self.assertEqual(reread_action(one), {"action": "click", "coordinate": [1, 2]})
        for text in ("", "Tap the shop icon.", '{"coordinate": [1, 2]}', one + one, tag + tag, one + tag,
                     one + '{"action": "click", "coordinate": [3', tag + "<parameter=coordinate>[1, </parameter>"):
            with self.subTest(text=text):
                self.assertIsNone(reread_action(text))

    def test_every_action_model_output_reaches_the_device(self) -> None:
        """행동 모델이 낼 수 있는 모든 행동(mobile_use 도구의 enum)을 변환·실행해도 멈추지 않습니다."""
        outputs = [
            {"action": "click", "coordinate": [5, 10]},  # 가짜 화면은 20x40
            {"action": "long_press", "coordinate": [5, 10], "time": 2},
            {"action": "swipe", "coordinate": [5, 30], "coordinate2": [5, 10]},
            {"action": "swipe", "direction": "up"},
            {"action": "type", "text": "abc"},
            {"action": "system_button", "button": "Back"},
            {"action": "system_button", "button": "Home"},
            {"action": "system_button", "button": "Enter"},
            {"action": "system_button", "button": "Menu"},
            {"action": "wait", "time": 1},
            {"action": "end"},
            {"action": "click"},  # 좌표 없음
        ]
        device = FakeDevice(taps={}, backs={})
        with tempfile.TemporaryDirectory() as directory:
            kobe, recorder, controller = self._kobe(directory, device)
            controller.get_state()
            with kobe_hooks(kobe, recorder, profile=None, coords="pixel"):
                for output in outputs:
                    action = vlm._tool_call_to_aitk({"arguments": output}, controller.w, controller.h)
                    if action["action"] not in ("end", "wait"):  # 둘은 kobe.py가 exe_action 없이 처리
                        controller.exe_action(action)
        self.assertEqual(device.actions, ["tap home", "long_press", "swipe", "swipe", "text abc", "back home", "key 3", "key 66"])

    def test_api_error_ends_the_run_without_hanging(self) -> None:
        """LLM 호출이 실패하면(429 등) 예외로 끝나고, 그때까지의 기록은 남습니다."""
        device = FakeDevice(taps={"home": "shop"}, backs={"shop": "home"})
        fake = FakeVlm(['Tap the "Shop" icon', "Go back to the previous screen"])
        original_plan = fake.plan

        def plan(*args, **kwargs):
            if not fake.plans:
                raise RuntimeError("429 Too Many Requests")
            return original_plan(*args, **kwargs)

        fake.plan = plan
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(RuntimeError):
            try:
                _explore(directory, device, fake, budget=10)
            finally:
                journey = (Path(directory) / "uikobe_test" / "journeys.jsonl").read_text("utf-8").splitlines()
                self.assertEqual(len(journey), 2)

    def test_self_merge_from_audit_keeps_the_node(self) -> None:
        """감사가 같은 노드를 짝으로 내도(12-17 드림 run) 노드를 지우지 않고 예산 끝까지 갑니다."""
        device = FakeDevice(taps={"home": "shop", "shop": "event"}, backs={"event": "home"})
        fake = FakeVlm(
            ['Tap the "Shop" icon', 'Tap the "Event" banner', 'Tap the "Event" banner', 'Tap the "Event" banner'],
            merge=("s2", "s2"),
        )
        with tempfile.TemporaryDirectory() as directory:
            recorder, journey, _, _ = _explore(directory, device, fake, budget=4, checkpoint=2)

            self.assertEqual(len(journey), 4)
            self.assertEqual(recorder.merged, {})
            self.assertTrue(any(node_key(node) == "s2" for node in fake.graph.graph))

    def test_node_ids_from_descriptions_with_colons_are_valid_file_names(self) -> None:
        """화면 설명에 시각(4:18)이 들어가도 노드 id·스크린샷 파일 이름에 ':'가 없습니다(12-17 애니팡 run)."""
        device = FakeDevice(taps={"home": "shop", "shop": "event"}, backs={})
        fake = FakeVlm(['Tap the "Shop" icon', 'Tap the "Event" banner', 'Tap the "Event" banner'])
        describe = fake.describe
        fake.describe = lambda *args, **kwargs: (lambda d, s, e: (f"{d} with 4:18 timer", s, e))(*describe(*args, **kwargs))
        with tempfile.TemporaryDirectory() as directory:
            _, journey, _, run_dir = _explore(directory, device, fake, budget=3)

            self.assertEqual(len(journey), 3)
            names = [node for node in fake.graph.graph] + [path.stem for path in run_dir.rglob("*.png")]
            self.assertGreaterEqual(len(names), 4)
            self.assertFalse([name for name in names if WINDOWS_BAD.search(name)])
            self.assertIn(":", fake.graph._renamed_node_id("s9_x", "a:b"))  # 훅은 끝나면 되돌립니다(원본 동작).

    def test_adb_text_output_is_read_as_utf8(self) -> None:
        calls = []
        shim = AdbShim(lambda *args: ["adb", *args], Recorder(Path(tempfile.mkdtemp()), 1, GAME), dry_run=False,
                       launch=None, run=lambda command, **kwargs: calls.append(kwargs))
        shim.run(["adb", "shell", "dumpsys", "input_method"], capture_output=True, text=True, timeout=3)
        shim.run(["adb", "shell", "am", "start"], stdout=subprocess.DEVNULL)
        self.assertEqual((calls[0]["encoding"], calls[0]["errors"]), ("utf-8", "replace"))
        self.assertNotIn("encoding", calls[1])


if __name__ == "__main__":
    unittest.main()
