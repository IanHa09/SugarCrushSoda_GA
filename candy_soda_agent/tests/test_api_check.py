"""run 시작 전 API 확인(check_api): 잔액 부족·키 오류를 탐색 전에 알립니다(12-17 잔액 부족으로 run 3개가 끊김)."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from llm_request import check_api  # noqa: E402


class FakeClient:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.options: dict = {}
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def with_options(self, **options):
        self.options = options
        return self

    def _create(self, **request):
        if self.error:
            raise self.error


class CheckApiTests(unittest.TestCase):
    def test_ok_without_retries(self):
        client = FakeClient()
        self.assertIsNone(check_api(client, "gpt-4o-mini"))
        self.assertEqual(client.options["max_retries"], 0)

    def test_openrouter_429_is_retried(self):
        client = FakeClient()
        self.assertIsNone(check_api(client, "qwen/qwen3.8-flash"))
        self.assertEqual(client.options["max_retries"], 50)

    def test_error_becomes_reason(self):
        problem = check_api(FakeClient(RuntimeError("429 insufficient_quota")), "gpt-4o-mini")
        self.assertIn("gpt-4o-mini", problem)
        self.assertIn("insufficient_quota", problem)


if __name__ == "__main__":
    unittest.main()
