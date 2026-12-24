"""연속 실행(run_batch.py) 테스트. 실제 실행·LDPlayer 없이 명령과 이어 하기만 봅니다."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import run_batch as batch  # noqa: E402
from score import condition_of  # noqa: E402

GAME = batch.load_games()["anipang 2"]
BY_NAME = {experiment.name: experiment for experiment in batch.EXPERIMENTS}


def _finish(root: Path, name: str, run: str, **settings) -> Path:
    experiment = BY_NAME[name]
    folder = root / batch.SYSTEMS[experiment.system].format(game=GAME.slug) / run
    folder.mkdir(parents=True)
    summary = {"experiment": name, "run": run, "budget": 100, "steps": 60, "stop": "converged", **settings}
    (folder / "run.json").write_text(json.dumps(summary), encoding="utf-8")
    return folder


class RunBatchTests(unittest.TestCase):
    def test_plan_has_the_54_runs_of_the_minimum_version(self) -> None:
        self.assertEqual(len(batch.EXPERIMENTS) * 3 * 2, 54)
        self.assertEqual(len(BY_NAME), len(batch.EXPERIMENTS))

    def test_command_and_condition_per_system(self) -> None:
        autodrive = batch.command(BY_NAME["M3-no-nav-bar"], GAME.title, 100)
        self.assertIn("--new-run", autodrive)
        self.assertEqual(autodrive[-2:], ["--game", "Anipang 2"])
        kobe = batch.command(BY_NAME["M2-uikobe"], GAME.title, 100)
        self.assertEqual(kobe[1:5], ["baselines/uikobe/run_kobe.py", "--models", "autodrive", "--taps"])
        env = batch.environment(BY_NAME["M3-no-nav-bar"])
        self.assertEqual((env["KNOWLEDGE_OFF"], env["OPENAI_TAP_MODEL"]), ("nav_bar", batch.QWEN))

    def test_only_completed_runs_of_the_same_condition_count(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            done = _finish(root, "M1-qwen", "a")
            _finish(root, "M1-qwen", "b", stop="error")
            _finish(root, "M1-qwen", "c", budget=10)
            _finish(root, "M4-terra", "d")
            runs = batch.finished_runs(BY_NAME["M1-qwen"], GAME, 100, root)
            self.assertEqual([run["run"] for run in runs], ["a"])
            self.assertEqual(condition_of(done), " [M1-qwen]")
            self.assertEqual(condition_of(done / "navigation"), " [M1-qwen]")
            self.assertEqual(condition_of(root), "")

    def test_repeated_failures_stop_the_batch(self) -> None:
        with (
            patch.object(batch, "finished_runs", return_value=[]),
            patch.object(batch, "connection"),
            patch.object(batch, "prepare") as prepare,
            patch.object(batch.subprocess, "run") as run,
        ):
            self.assertEqual(batch.main(["--only", "M1", "M4"]), 1)
        self.assertEqual((prepare.call_count, run.call_count), (2, 2))


if __name__ == "__main__":
    unittest.main()
