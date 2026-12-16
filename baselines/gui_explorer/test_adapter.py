"""어댑터 테스트: 가짜 기기·가짜 LLM으로 GUI-explorer의 실제 auto_exploration() 루프를 돌립니다(에뮬레이터·API 없이).

실행(SugarCrushSoda_GA 폴더에서): python -m unittest baselines/gui_explorer/test_adapter.py
GUI-explorer가 옆 폴더(또는 GUI_EXPLORER_DIR)에 없으면 건너뜁니다. 패키지는 README의 '준비'를 따릅니다.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import requests

HERE = Path(__file__).resolve().parent
SCGA = HERE.parents[1]
GEX = Path(os.getenv("GUI_EXPLORER_DIR", SCGA.parent / "GUI-explorer"))
sys.path[:0] = [str(SCGA / "candy_soda_agent"), str(HERE)]

from adapter import (  # noqa: E402
    BudgetExhausted, ExplorerDevice, Recorder, ScreenIds, blocked_reason, explorer_hooks, grid_elements, grid_mark,
    load_gui_explorer,
)

GAME = "com.example.match3"


def screen(name: str) -> np.ndarray:
    """화면마다 다른 무늬(HOG가 구분하도록)."""
    image = np.zeros((200, 100, 3), np.uint8)
    step = {"home": 10, "shop": 25, "play": 40}[name]
    if name == "shop":
        image[::step, :] = 255  # 가로줄
    else:
        image[:, ::step] = 255  # 세로줄(간격이 다름)
    return image


class FakeLd:
    """화면 이름 하나를 상태로 가진 가짜 LDPlayer. 위쪽 절반을 누르면 상점, 아래쪽은 플레이."""

    serial = "emulator-5554"

    def __init__(self):
        self.screen = "home"
        self.actions: list[str] = []

    def grab(self):
        return screen(self.screen)

    def focus(self):
        return GAME, "MainActivity"

    def tap(self, x, y):
        self.actions.append(f"tap {self.screen} {y:.2f}")
        if self.screen == "home":
            self.screen = "shop" if y < 0.5 else "play"

    def back(self):
        self.actions.append(f"back {self.screen}")
        self.screen = "home"

    def key(self, code):
        self.actions.append(f"key {code}")

    def long_press(self, *args):
        self.actions.append("long_press")

    def swipe(self, *args):
        self.actions.append("swipe")

    def text(self, value):
        self.actions.append(f"text {value}")

    def settle(self, before):
        pass


class FakeAdb:
    def __init__(self, ld: FakeLd):
        self.ld = ld

    def __call__(self, *args):
        if args[:3] == ("shell", "pm", "path"):
            return f"package:/data/app/{GAME}/base.apk\n"
        if args[0] == "pull":
            Path(args[2]).write_bytes(b"apk")
        if "resolve-activity" in args:
            return f"priority=0\n{GAME}/.MainActivity\n"
        if args[:3] == ("shell", "am", "start"):
            self.ld.actions.append("launch")
            self.ld.screen = "home"
        return ""


class FakeApk:
    def __init__(self, path):
        pass

    get_app_name = staticmethod(lambda: "Match3")
    get_activities = staticmethod(lambda: [f"{GAME}.MainActivity"])
    get_main_activity = staticmethod(lambda: f"{GAME}.MainActivity")
    get_androidversion_code = staticmethod(lambda: "1")
    get_androidversion_name = staticmethod(lambda: "1.0")
    get_package = staticmethod(lambda: GAME)


class FakeResponse:
    """requests.Response 대신. GUI-explorer가 궤적을 pickle로 저장하므로 모듈 수준 클래스여야 합니다."""

    ok, text = True, ""

    def __init__(self, body: dict):
        self.body = body

    def json(self):
        return self.body


class FakeLlm:
    """프롬프트 종류로 답을 고릅니다. 행동은 actions 목록을 차례로 냅니다."""

    def __init__(self, actions: list[tuple[str, dict]]):
        self.actions = list(actions)
        self.calls = 0
        self.action_prompts: list[str] = []

    def __call__(self, url, *args, json=None, **kwargs):
        self.calls += 1
        content = json["messages"][0]["content"]
        text = content if isinstance(content, str) else next(c["text"] for c in content if c["type"] == "text")
        if "practical user tasks" in text:
            answer = "1. Open the shop\n2. Open the settings"
        elif "## Action Catalog" in text:
            self.action_prompts.append(text)
            reason, action = self.actions.pop(0) if self.actions else ("Done.", {"action_type": "status", "goal_status": "complete"})
            answer = f"Reasoning: {reason}\nAction: {__import__('json').dumps(action)}"
        else:
            answer = "The screen changed."
        body = {"model": json["model"], "choices": [{"message": {"content": answer}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 10}}
        return FakeResponse(body)


def profile():
    words = lambda text: set(text.lower().replace("'", " ").replace('"', " ").split())  # noqa: E731
    return SimpleNamespace(
        is_play_entry=lambda text: bool({"play", "start"} & words(text)),
        is_external=lambda text: bool({"ad", "share", "invite"} & words(text)),
    )


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


class UnitTest(unittest.TestCase):
    def test_screen_ids_group_same_screen(self):
        ids = ScreenIds(0.10)
        self.assertEqual([ids.assign(screen(n)) for n in ("home", "shop", "home", "play")], ["g0", "g1", "g0", "g2"])

    def test_guard_reads_quoted_words_first(self):
        self.assertEqual(blocked_reason("Tap the 'Play' button to start", profile()), "play_entry")
        self.assertIsNone(blocked_reason("Close the 'Shop' to avoid the play screen", profile()))
        self.assertEqual(blocked_reason("Tap share", profile()), "external")

    def test_guard_blocks_purchase_anywhere_in_text(self):
        self.assertEqual(blocked_reason("Tap the green button to buy boosters", profile()), "purchase")
        self.assertEqual(blocked_reason("'15' 버튼을 눌러 구매합니다", profile()), "purchase")
        self.assertEqual(blocked_reason("Purchasing the pack starts the level", profile()), "purchase")
        self.assertIsNone(blocked_reason("Open the 'Shop' tab", profile()))
        self.assertIsNone(blocked_reason("Tap the 'Daily' payout reward", profile()))
        self.assertIsNone(blocked_reason("Close the purchase window with the X", profile()))

    def test_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = Recorder(Path(tmp), 1, GAME, 0.1)
            recorder.log_step("back", executed=True, strategy="explore")
            with self.assertRaises(BudgetExhausted):
                recorder.log_step("back", executed=True, strategy="explore")


@unittest.skipUnless((GEX / "MLLM_Agent").is_dir(), f"GUI-explorer 없음: {GEX}")
class ExplorationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.em, cls.gx = load_gui_explorer(GEX.resolve())
        os.environ.update({"OPENAI_API_MODEL": "gpt-4o", "TURN_ON_DEMO_MODE": "False", "LOW_RESOLUTION": "False"})

    def explore(self, actions, *, budget=20, dry_run=False, depth=2):
        tmp = Path(tempfile.mkdtemp())
        ld = FakeLd()
        recorder = Recorder(tmp / "run_2026-12-15", budget, GAME, 0.10)
        device = ExplorerDevice(ld, FakeAdb(ld), recorder, package=GAME, grid=(2, 4), dry_run=dry_run, launch_wait=0)
        llm = FakeLlm(actions)
        stop = "finished"
        with patch.object(requests, "post", llm), patch.object(self.em, "APK", FakeApk), \
                patch.object(self.em.time, "sleep", lambda s: None):
            try:
                with explorer_hooks(self.em, self.gx, device, recorder, profile=profile()):
                    self.em.auto_exploration(GAME, str(recorder.run_dir / "explorer"), ld.serial,
                                             max_exploration_tasks=2, max_exploration_steps=5,
                                             max_exploration_depth=depth)
            except BudgetExhausted:
                stop = "budget"
        steps = read_jsonl(recorder.run_dir / "journeys.jsonl")
        usage = read_jsonl(recorder.run_dir / "llm_usage.jsonl")
        self.llm = llm
        return ld, recorder, steps, usage, stop

    def test_grid_number_is_drawn_at_cell_center(self):
        image = np.zeros((200, 100, 3), np.uint8)
        cells = grid_elements(100, 200, 2, 4)
        grid_mark(image, cells[5], 5)  # 셋째 줄 오른쪽 칸: 가로 50~100, 세로 100~150
        self.assertEqual(image[115:136, 65:86].max(), 255)  # 가운데에 흰 번호 상자
        self.assertEqual(image[102:110, 52:60].max(), 0)  # 왼쪽 위 모서리 안쪽은 비어 있음

    def test_explore_records_steps_guard_and_replay(self):
        # 그리드 2x4: 0~3번 칸은 위쪽 절반(상점), 4~7번은 아래쪽(플레이).
        actions = [
            ("Tap the 'Shop' icon.", {"action_type": "click", "index": 1}),
            ("Go back home.", {"action_type": "navigate_back"}),
            ("Tap the 'Play' button.", {"action_type": "click", "index": 6}),
            ("Shop is open.", {"action_type": "status", "goal_status": "complete"}),
        ]
        ld, recorder, steps, usage, stop = self.explore(actions, budget=40)
        self.assertEqual(stop, "finished")
        strategies = [s["strategy"] for s in steps]
        # 첫 실행(화면 안 봄) → 상점 탭 → 뒤로 → 플레이 막음 → status → 하위 작업 2개(둘째는 재실행 + 경로 재생).
        self.assertEqual(strategies[:5], ["relaunch", "explore", "explore", "guard", "status"])
        self.assertIsNone(steps[0]["screen_id"])
        self.assertEqual([s["screen_id"] for s in steps[1:4]], ["g0", "g1", "g0"])
        self.assertTrue(steps[3]["blocked"] and not steps[3]["executed"])
        self.assertNotIn("tap home 0.62", ld.actions)  # 플레이는 한 번도 누르지 않음(경로 재생 포함)
        # 막은 행동은 무엇을 왜 안 눌렀는지 이력에 남아 다음 행동 프롬프트에 보입니다.
        blocked_note = "click #6 was NOT executed: this element starts gameplay"
        self.assertNotIn(blocked_note, self.llm.action_prompts[2])
        self.assertIn(blocked_note, self.llm.action_prompts[3])
        replays = [s for s in steps if s["strategy"] == "replay"]
        self.assertEqual([s["selected_button"] for s in replays], ["click #1", "navigate_back"])
        self.assertTrue(all(s["screen_id"] is None and s["frame"] is None for s in replays))
        for s in steps:
            if s["frame"]:
                self.assertTrue((recorder.run_dir / s["frame"]).exists())
        self.assertTrue(usage and all(u["model"] == "gpt-4o" and u["input_tokens"] == 100 for u in usage))

    def test_budget_stops_before_next_llm_call(self):
        actions = [("Tap the 'Shop' icon.", {"action_type": "click", "index": 1})] * 10
        _, _, steps, usage, stop = self.explore(actions, budget=3)
        # 첫 실행 + 탭 2번. LLM은 작업 생성 1번 + 스텝마다 행동·요약 2번. 셋째 탭의 행동 호출은 하지 않습니다.
        self.assertEqual((stop, len(steps), len(usage)), ("budget", 3, 5))

    def test_dry_run_does_not_touch_device(self):
        actions = [("Tap the 'Shop' icon.", {"action_type": "click", "index": 1})] * 3
        ld, _, steps, _, _ = self.explore(actions, budget=4, dry_run=True)
        self.assertEqual(ld.actions, [])
        self.assertFalse(any(s["executed"] for s in steps))


if __name__ == "__main__":
    unittest.main()
