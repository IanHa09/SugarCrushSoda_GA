"""추가 실험 옵션 테스트: 지식 끄기(KNOWLEDGE_OFF), 답 형식이 틀렸을 때 건너뛰기."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE_DIR))

from game_knowledge import (  # noqa: E402
    KNOWLEDGE_KINDS,
    load_game_profile,
    parse_knowledge_off,
    survey_prompt_block,
    without_knowledge,
)
from llm_request import MalformedAnswer  # noqa: E402
from schemas import SurveyDecision  # noqa: E402
from test_play_policy import AutodriveHarness, _bundle, _button  # noqa: E402

GAME = "Candy Crush Soda Saga"


class KnowledgeOffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.full = load_game_profile(GAME)

    def test_setting_is_parsed_and_typos_are_rejected(self) -> None:
        self.assertEqual(parse_knowledge_off(""), frozenset())
        self.assertEqual(parse_knowledge_off("nav_bar, layout_hints"), {"nav_bar", "layout_hints"})
        self.assertEqual(parse_knowledge_off("all"), KNOWLEDGE_KINDS)
        with self.assertRaises(ValueError):
            parse_knowledge_off("navbar")

    def test_nothing_off_changes_nothing(self) -> None:
        self.assertEqual(without_knowledge(self.full, frozenset()), self.full)

    def test_each_kind_removes_only_its_part_of_the_prompt(self) -> None:
        def block(*off: str) -> str:
            return survey_prompt_block(without_knowledge(self.full, frozenset(off)))

        self.assertNotIn("흔한 UI 형태", block("layout_hints"))
        self.assertIn("탭바 규칙", block("layout_hints"))
        self.assertNotIn("탭바", block("nav_bar").split("화면 타입:")[0])
        self.assertNotIn("탭바 규칙", block("nav_bar"))
        self.assertNotIn("고르는 원칙", block("screen_types"))
        self.assertNotIn("화면 역할", block("screen_types"))
        self.assertIn("- home\n", block("screen_types"))  # 이름은 남고 설명만 빠짐

    def test_safety_rules_stay_on(self) -> None:
        bare = without_knowledge(self.full, KNOWLEDGE_KINDS)
        self.assertTrue(bare.never_tap("플레이!"))
        self.assertTrue(bare.never_tap("초대하기"))
        self.assertEqual(bare.play_exit_labels, self.full.play_exit_labels)

    def test_environment_reaches_profile_and_schema(self) -> None:
        code = (
            "from game_knowledge import active_profile; from schemas import SurveyDecision; "
            "p = active_profile(); print(p.layout_hints, p.nav_max_tabs, p.screen_map, "
            "SurveyDecision.model_json_schema()['properties']['screen_role'].get('const'))"
        )
        result = subprocess.run(
            [sys.executable, "-c", code], cwd=PACKAGE_DIR, capture_output=True, text=True,
            env={**os.environ, "KNOWLEDGE_OFF": "all", "RUN_ID": "test"},
        )
        self.assertEqual(result.stdout.strip(), "() 0 None unknown", result.stderr)


class MalformedAnswerTests(AutodriveHarness):
    def test_malformed_answer_skips_the_step_instead_of_ending_the_run(self) -> None:
        home = SurveyDecision(screen_type="home", button_candidates=[_button("Shop")])
        mocks = self._run(
            captures=[_bundle(0), _bundle(0)], decisions=[MalformedAnswer("형식 오류"), home], max_steps=2,
        )
        self.assertEqual(mocks["tapped"], ["Shop"])


if __name__ == "__main__":
    unittest.main()
