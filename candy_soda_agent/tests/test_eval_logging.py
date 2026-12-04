"""채점용 기록(스텝 캡처·LLM 사용량) 테스트. 기록만 하고 탐색 동작은 바꾸지 않아야 합니다."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

PACKAGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE_DIR))

import llm_request
from llm_request import request_structured_vision, usage_sink
from navigation.graph import GraphStore
from navigation.navigator import run_autodrive
from schemas import SurveyDecision
from test_navigation import _patched_storage_paths, _tiny_bundle


class _FakeResponses:
    def __init__(self, result=None, error: Exception | None = None):
        self.result = result
        self.error = error

    def parse(self, **request):
        if self.error is not None:
            raise self.error
        return self.result


def _client(result=None, error: Exception | None = None) -> SimpleNamespace:
    return SimpleNamespace(responses=_FakeResponses(result, error))


def _response(parsed="ok", input_tokens=1200, output_tokens=80, cached=0) -> SimpleNamespace:
    return SimpleNamespace(
        output_parsed=parsed,
        usage=SimpleNamespace(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            input_tokens_details=SimpleNamespace(cached_tokens=cached),
        ),
    )


def _ask(client):
    return request_structured_vision(
        client,
        model="gpt-4o-mini",
        system_prompt="system",
        prompt="prompt",
        full_image=np.zeros((4, 4, 3), dtype=np.uint8),
        board_image=None,
        board_note="",
        text_format=object,
        max_output_tokens=100,
        timing_label="SURVEY TIMING",
        missing_response_message="응답 없음",
    )


class UsageSinkTests(unittest.TestCase):
    def test_records_model_tokens_and_label_per_call(self) -> None:
        """호출 한 번에 사용량 한 건: 라벨(콘솔 TIMING과 같은 이름), 모델, 토큰."""
        records: list[dict] = []
        with usage_sink(records.append):
            result = _ask(_client(_response(input_tokens=1500, output_tokens=90, cached=256)))

        self.assertEqual(result, "ok")
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["label"], "SURVEY TIMING")
        self.assertEqual(record["model"], "gpt-4o-mini")
        self.assertTrue(record["ok"])
        self.assertEqual(
            (record["input_tokens"], record["cached_tokens"], record["output_tokens"]),
            (1500, 256, 90),
        )
        self.assertGreaterEqual(record["seconds"], 0)

    def test_sink_is_off_outside_the_block(self) -> None:
        """블록을 나오면 기록이 꺼집니다(플레이 분석 등 다른 경로는 기록하지 않음)."""
        records: list[dict] = []
        with usage_sink(records.append):
            pass
        _ask(_client(_response()))

        self.assertEqual(records, [])
        self.assertIsNone(llm_request._usage_sink)

    def test_failed_call_is_recorded_and_error_still_raised(self) -> None:
        """API가 실패해도 호출 한 건으로 남기고(ok=False), 오류는 그대로 올라갑니다."""
        records: list[dict] = []
        with usage_sink(records.append), self.assertRaises(TimeoutError):
            _ask(_client(error=TimeoutError("timeout")))

        self.assertEqual(len(records), 1)
        self.assertFalse(records[0]["ok"])
        self.assertIsNone(records[0]["input_tokens"])

    def test_broken_sink_does_not_change_the_result(self) -> None:
        """기록 함수가 실패해도 응답은 그대로 돌려줍니다."""

        def broken(record: dict) -> None:
            raise OSError("disk full")

        with usage_sink(broken):
            self.assertEqual(_ask(_client(_response())), "ok")


class FrameTests(unittest.TestCase):
    def test_frame_is_saved_as_jpeg_under_navigation_folder(self) -> None:
        with tempfile.TemporaryDirectory() as directory, _patched_storage_paths(directory):
            store = GraphStore()
            image = np.full((32, 24, 3), 200, dtype=np.uint8)

            relative = store.save_frame("s1_001", image)

            self.assertEqual(relative, "frames/s1_001.jpg")
            saved = cv2.imread(str(Path(directory) / "navigation" / relative))
            self.assertEqual(saved.shape, image.shape)

    def test_unsavable_frame_returns_none_instead_of_raising(self) -> None:
        with tempfile.TemporaryDirectory() as directory, _patched_storage_paths(directory):
            store = GraphStore()

            self.assertIsNone(store.save_frame("bad", np.zeros((0, 0, 3), dtype=np.uint8)))


class AutodriveEvalLogTests(unittest.TestCase):
    def test_journey_has_frame_and_usage_is_logged_with_step(self) -> None:
        """autodrive 한 스텝: journeys에 캡처 경로, llm_usage에 같은 세션·스텝의 호출 기록."""
        decision = SurveyDecision(screen_type="home")  # 버튼 없음 -> 1스텝 뒤 탐색 완료

        def analyze(client, image, board, **kwargs):
            # 조사 호출만 성공시킵니다. 탭바·나가기 찾기는 object() 클라이언트라 실패 호출로 남습니다.
            _ask(_client(_response(input_tokens=1000, output_tokens=50)))
            return decision

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "navigation"
            with (
                _patched_storage_paths(directory),
                patch("navigation.navigator.CAPTURE_MODE", "window"),
                patch("navigation.navigator.DRY_RUN", False),
                patch("navigation.navigator.mss.MSS") as mss_mock,
                patch("navigation.navigator.capture_bundle", return_value=_tiny_bundle(7)),
                patch("navigation.navigator.analyze_survey_screen", side_effect=analyze),
                patch("navigation.navigator.load_recent_survey_records", return_value=[]),
                patch("navigation.navigator.load_all_survey_records", return_value=[]),
                patch("navigation.navigator.record_survey_screen"),
                patch("navigation.navigator.write_survey_report", return_value=Path("r.md")),
            ):
                mss_mock.return_value.__enter__.return_value = object()
                summary = run_autodrive(object(), max_steps=1, allow_taps=True)

            journey = [json.loads(line) for line in (root / "journeys.jsonl").read_text("utf-8").splitlines()]
            usage = [json.loads(line) for line in (root / "llm_usage.jsonl").read_text("utf-8").splitlines()]

            self.assertEqual(len(journey), 1)
            frame = journey[0]["frame"]
            self.assertEqual(frame, f"frames/{summary.session_id}_001.jpg")
            self.assertTrue((root / frame).exists())
            self.assertEqual(usage[0]["label"], "SURVEY TIMING")
            self.assertEqual(usage[0]["input_tokens"], 1000)
            self.assertTrue(all(u["session_id"] == summary.session_id and u["step"] == 1 for u in usage))
            self.assertIsNone(llm_request._usage_sink)


if __name__ == "__main__":
    unittest.main()
