"""VLM 단독 에이전트 테스트: 가짜 기기·가짜 답으로 돌립니다(에뮬레이터·API 없이).

실행(SugarCrushSoda_GA 폴더에서): python -m unittest baselines/vlm_only/test_vlm_agent.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

HERE = Path(__file__).resolve().parent
SCGA = HERE.parents[1]
sys.path[:0] = [str(SCGA / "candy_soda_agent"), str(HERE.parent / "gui_explorer"), str(HERE)]

import vlm_agent  # noqa: E402
from adapter import BudgetExhausted, Recorder  # noqa: E402
from game_knowledge import load_game_profile  # noqa: E402
from vlm_agent import Decision, build_prompt, explore, points  # noqa: E402

GAME = "com.example.match3"
QWEN, TERRA = "qwen/qwen3.8-flash", "gpt-6.1-terra"


def tap(target: str, x=500, y=500) -> Decision:
    return Decision(action="tap", target=target, x=x, y=y)


class ExploreTests(unittest.TestCase):
    def run_agent(self, answers, *, packages=None, dry_run=False, history=0):
        """answers만큼 스텝을 돌리고 (기기, 기록 줄, 모델이 받은 프롬프트)를 돌려줍니다."""
        steps = len(packages or answers)
        ld = Mock()
        ld.grab.return_value = np.zeros((200, 100, 3), np.uint8)
        ld.focus.side_effect = [(package, "") for package in packages or [GAME] * steps]
        ask = Mock(side_effect=answers)
        with tempfile.TemporaryDirectory() as folder, patch.object(vlm_agent.time, "sleep"):
            recorder = Recorder(Path(folder), steps, GAME, 0.1)
            with self.assertRaises(BudgetExhausted):
                explore(ld, ask, recorder, load_game_profile("Anipang 2"), model=QWEN, dry_run=dry_run, history=history)
            lines = [json.loads(line) for line in (Path(folder) / "journeys.jsonl").read_text("utf-8").splitlines()]
        return ld, lines, [call.args[0] for call in ask.call_args_list]

    def test_actions_reach_the_device_as_screen_ratios(self) -> None:
        swipe = Decision(action="swipe", target="목록", x=500, y=800, x2=500, y2=200)
        ld, lines, _ = self.run_agent([tap("상점", 250, 900), swipe, Decision(action="back")])
        ld.tap.assert_called_once_with(0.25, 0.9)
        ld.swipe.assert_called_once_with(0.5, 0.8, 0.5, 0.2, vlm_agent.SWIPE_SECONDS)
        ld.back.assert_called_once_with()
        self.assertTrue(all(line["executed"] and line["frame"] for line in lines))

    def test_guard_blocks_what_the_other_systems_do_not_tap(self) -> None:
        labels = {"플레이": "play_entry", "레벨 '13' 플레이": "play_entry", "공유하기": "external", "가입하기": "external",
                  "보내기": "external", "하트 요청": "external", "₩1,200": "purchase"}
        ld, lines, _ = self.run_agent([tap(label) for label in labels])
        self.assertEqual([line["blocked"] for line in lines], list(labels.values()))
        self.assertFalse(any(line["executed"] for line in lines))
        ld.tap.assert_not_called()

    def test_unreadable_or_off_screen_answers_cost_a_step_without_a_tap(self) -> None:
        ld, lines, _ = self.run_agent([None, tap("상점", 1500, 10), Decision(action="tap", target="상점")])
        self.assertEqual([line["strategy"] for line in lines], ["invalid", "off_screen", "off_screen"])
        ld.tap.assert_not_called()

    def test_outside_the_game_it_goes_back_then_relaunches_without_asking(self) -> None:
        store = "com.android.vending"
        ld, lines, prompts = self.run_agent([tap("상점")], packages=[store, store, GAME])
        ld.back.assert_called_once_with()
        ld.launch.assert_called_once_with(GAME)
        self.assertEqual([line["screen_id"] for line in lines], [f"ext_{store}", f"ext_{store}", "g0"])
        self.assertEqual(len(prompts), 1)

    def test_dry_run_touches_nothing(self) -> None:
        ld, lines, _ = self.run_agent([tap("상점")], packages=[GAME, "com.android.vending", "com.android.vending"], dry_run=True)
        self.assertEqual({name for name, *_ in ld.method_calls}, {"grab", "focus"})
        self.assertFalse(any(line["executed"] for line in lines))

    def test_past_actions_are_given_only_when_asked(self) -> None:
        answers = [tap("상점"), tap("플레이"), tap("설정")]
        _, _, prompts = self.run_agent(answers)
        self.assertEqual(len(set(prompts)), 1)
        _, _, prompts = self.run_agent(answers, history=1)
        self.assertNotIn("상점", prompts[2])
        self.assertIn('tap "플레이" (실행 안 됨', prompts[2])


class CoordinateTests(unittest.TestCase):
    def test_each_model_answers_in_its_own_coordinates(self) -> None:
        self.assertEqual(points(tap("", 500, 500), QWEN, 1000, 2000), [0.5, 0.5])
        self.assertEqual(points(tap("", 500, 500), TERRA, 1000, 2000), [0.5, 0.25])
        self.assertIn("0 <= y <= 1000", build_prompt(QWEN, 1000, 2000))
        self.assertIn("0 <= y <= 2000", build_prompt(TERRA, 1000, 2000))


if __name__ == "__main__":
    unittest.main()
