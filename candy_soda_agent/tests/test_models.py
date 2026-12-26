"""모델 교체(models.py)와 회사별 요청·좌표 처리 테스트. API는 부르지 않습니다."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from llm_request import request_structured_vision, usage_sink  # noqa: E402
from models import connection, from_pixels, request_args, to_pixels  # noqa: E402
from schemas import SurveyButtonCandidate, SurveyDecision, TapLocation  # noqa: E402
from survey import analyze_survey_screen  # noqa: E402
from tap_refine import find_exit_target, refine_tap_target  # noqa: E402

QWEN, TERRA, HYDROGEN = "qwen/qwen3.8-flash", "gpt-6.1-terra", "gemini-4-hydrogen"


class Answer(BaseModel):
    text: str


class FakeClient:
    """정해 둔 글을 차례로 답하고 받은 요청을 모아 둡니다."""

    def __init__(self, *answers: str):
        self.answers = list(answers)
        self.requests: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.requests.append(request)
        message = SimpleNamespace(content=self.answers.pop(0))
        # 추론 토큰을 completion_tokens에서 빼는 회사 흉내: 전체 150 = 입력 100 + 답 20 + 추론 30
        usage = SimpleNamespace(prompt_tokens=100, completion_tokens=20, total_tokens=150)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)

    def prompt(self, index: int = 0) -> str:
        return self.requests[index]["messages"][1]["content"][0]["text"]


def ask(client, model: str):
    return request_structured_vision(
        client, model=model, system_prompt="s", prompt="질문", full_image=np.zeros((4, 4, 3), np.uint8),
        board_image=None, board_note="", text_format=Answer, max_output_tokens=100,
        timing_label="TEST", missing_response_message="응답 없음",
    )


class ModelSpecTests(unittest.TestCase):
    def test_each_vendor_gets_its_own_key_and_address(self) -> None:
        keys = {"OPENAI_API_KEY": "o", "OPENROUTER_API_KEY": "r", "GEMINI_API_KEY": "g"}
        with patch.dict(os.environ, keys):
            self.assertEqual(connection(TERRA), {"api_key": "o", "base_url": None})
            self.assertEqual(connection(QWEN), {"api_key": "r", "base_url": "https://openrouter.ai/api/v1"})
            self.assertEqual(connection(HYDROGEN)["api_key"], "g")

    def test_missing_key_names_the_variable(self) -> None:
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}), self.assertRaisesRegex(SystemExit, "OPENROUTER_API_KEY"):
            connection(QWEN)

    def test_reasoning_is_off_or_lowest(self) -> None:
        self.assertEqual(request_args(QWEN)["reasoning_effort"], "none")
        self.assertEqual(request_args(TERRA), {"reasoning_effort": "none"})
        self.assertEqual(request_args(HYDROGEN), {"reasoning_effort": "low"})
        self.assertEqual(request_args("gpt-4o-mini"), {})

    def test_only_qwen_is_pinned_to_one_provider(self) -> None:
        only = {"only": ["alibaba/us-east-1"], "allow_fallbacks": False, "require_parameters": True}
        self.assertEqual(request_args(QWEN)["extra_body"], {"provider": only})

    def test_only_relative_models_are_converted(self) -> None:
        self.assertEqual(to_pixels(QWEN, 500, 250, 1030, 1834), (515, 458.5))
        self.assertEqual(to_pixels(TERRA, 500, 250, 1030, 1834), (500, 250))
        self.assertEqual(from_pixels(HYDROGEN, 515, 917, 1030, 1834), (500, 500))


class RequestTests(unittest.TestCase):
    def test_schema_is_written_in_the_prompt_only_for_qwen(self) -> None:
        for model, schema_in_prompt in ((QWEN, True), (TERRA, False), (HYDROGEN, False)):
            client = FakeClient('{"text": "a"}')
            ask(client, model)
            with self.subTest(model=model):
                self.assertEqual(client.requests[0]["response_format"]["type"], "json_object" if schema_in_prompt else "json_schema")
                self.assertEqual('"text"' in client.prompt() and "JSON" in client.prompt(), schema_in_prompt)
                self.assertEqual(client.prompt() == "질문", not schema_in_prompt)

    def test_malformed_answer_is_asked_once_more_and_both_calls_are_logged(self) -> None:
        client, usage = FakeClient('{"text": "잘린', '{"text": "ok"}'), []
        with usage_sink(usage.append):
            self.assertEqual(ask(client, QWEN).text, "ok")
        self.assertEqual([u["output_tokens"] for u in usage], [50, 50])  # 추론 토큰 포함

    def test_two_malformed_answers_raise(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "응답 없음"):
            ask(FakeClient("", "{}"), QWEN)


class CoordinateTests(unittest.TestCase):
    """세로로 긴 화면(500 x 2000)의 같은 자리를 두 좌표 형식으로 답해도 같은 곳을 누릅니다."""

    image = np.zeros((2000, 500, 3), np.uint8)

    def survey(self, model: str, box: dict) -> tuple[SurveyDecision, str]:
        button = SurveyButtonCandidate(label="상점", role="structure", bbox=box, confidence=0.9)
        client = FakeClient(SurveyDecision(screen_type="home", button_candidates=[button]).model_dump_json())
        with patch("survey.SURVEY_MODEL", model):
            return analyze_survey_screen(client, self.image, None), client.prompt()

    def test_survey_box_lands_on_the_same_button(self) -> None:
        pixel, pixel_prompt = self.survey(TERRA, {"x1": 100, "y1": 1000, "x2": 200, "y2": 1200})
        relative, relative_prompt = self.survey(QWEN, {"x1": 200, "y1": 500, "x2": 400, "y2": 600})
        for decision in (pixel, relative):
            button = decision.button_candidates[0]
            self.assertAlmostEqual(button.center.x, 0.3)
            self.assertAlmostEqual(button.center.y, 0.55)
            self.assertEqual((button.bbox.x1, button.bbox.y2), (100, 1200))
        self.assertIn("0 <= x < 500, 0 <= y < 2000", pixel_prompt)
        self.assertIn("0 <= x < 1000, 0 <= y < 1000", relative_prompt)
        self.assertIn("0~1000 비율", relative_prompt)

    def test_exit_finder_converts_answer_and_failed_points(self) -> None:
        answer = '{"kind": "button", "label": "X", "cell": "", "x": 900, "y": 100, "confidence": 0.9}'
        client = FakeClient(answer)
        target = find_exit_target(client, self.image, failed_points=[(250, 1000)], model=QWEN)
        self.assertTrue(target.found)
        self.assertAlmostEqual(target.x, 450, delta=1)
        self.assertAlmostEqual(target.y, 200, delta=1)
        self.assertIn("(500, 500)", client.prompt())


if __name__ == "__main__":
    unittest.main()
