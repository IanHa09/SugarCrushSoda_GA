"""연속 실행(run_batch.py) 테스트. 실제 실행·LDPlayer 없이 명령과 이어 하기만 봅니다."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, call, patch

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
        self.assertEqual(sum(name.startswith("M") for name in BY_NAME) * 3 * 2, 54)
        self.assertEqual(len(BY_NAME), len(batch.EXPERIMENTS))

    def test_command_and_condition_per_system(self) -> None:
        autodrive = batch.command(BY_NAME["M3-no-nav-bar"], GAME.title, 100)
        self.assertIn("--new-run", autodrive)
        self.assertEqual(autodrive[-2:], ["--game", "Anipang 2"])
        kobe = batch.command(BY_NAME["M2-uikobe"], GAME.title, 100)
        self.assertEqual(kobe[1:5], ["baselines/uikobe/run_kobe.py", "--models", "autodrive", "--taps"])
        vlm = batch.command(BY_NAME["E1-terra"], GAME.title, 100)
        self.assertEqual(vlm[1:], ["baselines/vlm_only/run_vlm.py", "--taps", "--steps", "100", "--game", "Anipang 2"])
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

    def test_waits_until_the_window_is_right_for_a_while(self) -> None:
        with (
            patch.object(batch, "screen_problem", side_effect=["x", "", "", "y", *[""] * batch.STEADY_CHECKS]) as problem,
            patch.object(batch, "window_place", return_value=None),
            patch.object(batch, "maximize_window") as maximize,
            patch.object(batch.time, "sleep"),
            patch("winsound.Beep") as beep,
        ):
            batch.wait_for_window()
        self.assertEqual(maximize.call_count, batch.MAXIMIZE_TRIES)
        self.assertEqual(problem.call_count, 4 + batch.STEADY_CHECKS)
        beep.assert_called_once()

    def test_screen_needs_the_maximized_place_and_only_the_game_in_view(self) -> None:
        window = Mock()
        window.left, window.top, window.width, window.height = batch.GAME_WINDOW_PLACE
        with patch.object(batch, "game_window", return_value=window), patch.object(batch.subprocess, "run") as run:
            run.return_value = Mock(returncode=0, stdout="", stderr="")
            self.assertEqual(batch.screen_problem(), "")
            run.return_value = Mock(returncode=1, stdout="다른 창", stderr="")
            self.assertEqual(batch.screen_problem(), "다른 창")
            run.reset_mock()
            window.height = 1920  # F11 전체화면
            self.assertIn("1920", batch.screen_problem())
            run.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows 전용")
    def test_a_window_that_keeps_the_front_is_a_problem(self) -> None:
        """윈도우 검색 창처럼 자리를 내주지 않는 창이 있으면 시작하지 않고, 그 창을 알려 줍니다."""
        blocked = RuntimeError("actual='검색'")
        for error, code in ((None, 0), (blocked, 1)):
            output = io.StringIO()
            with (
                self.subTest(code=code),
                patch("mss.MSS"),
                patch("capture.make_absolute_region"),
                patch("action_executor.ensure_game_fills"),
                patch("action_executor.bring_game_to_front", side_effect=error),
                patch.object(batch, "front_process", return_value="SearchHost.exe"),
                redirect_stdout(output),
            ):
                self.assertEqual(batch.check_screen(), code)
        self.assertIn("SearchHost.exe", output.getvalue())
        self.assertIn("검색", output.getvalue())

    def test_every_run_restores_then_waits_before_and_after_the_game_loads(self) -> None:
        """실패한 run 다음에도 복원과 창 확인을 처음부터 다시 합니다."""
        steps = Mock()
        with (
            patch.object(batch, "finished_runs", return_value=[]),
            patch.object(batch, "connection"),
            patch.object(batch, "restore_ldplayer", steps.restore),
            patch.object(batch, "wait_for_window", steps.wait),
            patch.object(batch, "park_mouse", steps.park),
            patch.object(batch, "reach_home"),
            patch.object(batch, "suspend_chrome", steps.chrome),
            patch.object(batch, "adb"),
            patch.object(batch, "ldconsole", steps.game),
            patch.object(batch.time, "sleep"),
            patch.object(batch.subprocess, "run", steps.agent),
        ):
            self.assertEqual(batch.main(["--only", "M4-terra", "--backup", __file__]), 1)
        order = [c[0] for c in steps.mock_calls]
        self.assertEqual(order, ["restore", "wait", "chrome", "game", "park", "wait", "agent"] * 2)

    def test_only_anipang_gets_one_tap_on_its_start_screen(self) -> None:
        for game in batch.load_games().values():
            with (
                self.subTest(game=game.title),
                patch.object(batch, "adb") as adb,
                patch.object(batch, "ldconsole"),
                patch.object(batch, "reach_home") as home,
                patch.object(batch, "suspend_chrome"),
                patch.object(batch.time, "sleep"),
            ):
                batch.prepare(game, None)
            self.assertEqual(home.call_count, game.slug in batch.POPUP_CLOSE)
            taps = [c.args for c in adb.mock_calls if "tap" in c.args]
            self.assertEqual(taps, [("shell", "input", "tap", "450", "1303")] if game == GAME else [])

    def test_without_backup_the_window_is_not_checked(self) -> None:
        with (
            patch.object(batch, "adb"),
            patch.object(batch, "ldconsole"),
            patch.object(batch.time, "sleep"),
            patch.object(batch, "reach_home"),
            patch.object(batch, "suspend_chrome"),
            patch.object(batch, "wait_for_window") as wait,
        ):
            batch.prepare(GAME, None)
        wait.assert_not_called()

    def test_a_run_does_not_start_unless_chrome_is_suspended(self) -> None:
        with patch.object(batch, "adb", return_value="User 0: suspended=true"), redirect_stdout(io.StringIO()):
            batch.suspend_chrome()
        with (
            patch.object(batch, "adb", return_value="User 0: suspended=false"),
            patch.object(batch, "ldconsole") as start_game,
            self.assertRaises(SystemExit),
        ):
            batch.prepare(GAME, None)
        start_game.assert_not_called()

    def _reach_home(self, *names: str, slug: str = GAME.slug) -> tuple[list, str]:
        """names 순서로 화면이 바뀔 때 누른 곳과 출력."""
        folder, output = batch.START_SCREENS / slug, io.StringIO()
        blank = batch.np.zeros((1600, 900, 3), batch.np.uint8)
        screens = [blank if n == "?" else batch.cv2.imread(str(folder / f"{n}.jpg")) for n in names]
        with (
            patch.object(batch, "screenshot", side_effect=screens),
            patch.object(batch, "adb") as adb,
            patch.object(batch.time, "sleep"),
            patch("winsound.Beep"),
            redirect_stdout(output),
        ):
            batch.reach_home(slug)
        return [c.args[-2:] for c in adb.mock_calls], output.getvalue()

    def test_known_popups_are_closed_until_home_stays(self) -> None:
        taps, output = self._reach_home("attendance", "home", "update", "notice", *["home"] * batch.STEADY_CHECKS)
        self.assertEqual(taps, [("450", "1308"), ("768", "384"), ("804", "146")])
        self.assertNotIn("창 기다림", output)

    def test_dream_update_notice_is_closed_only_when_shown(self) -> None:
        home = ["home"] * batch.STEADY_CHECKS
        self.assertEqual(self._reach_home("update", *home, slug="dream_mania")[0], [("826", "202")])
        self.assertEqual(self._reach_home(*home, slug="dream_mania")[0], [])

    def test_unknown_or_endless_popups_wait_for_a_person(self) -> None:
        home, many = ["home"] * batch.STEADY_CHECKS, 2 * batch.STEADY_CHECKS
        taps, output = self._reach_home(*["?"] * many, *home)
        self.assertEqual((taps, output.count("창 기다림")), ([], 1))
        taps, output = self._reach_home(*["notice"] * (batch.MAX_POPUPS + many), *home)
        self.assertEqual((len(taps), output.count("창 기다림")), (batch.MAX_POPUPS, 1))


if __name__ == "__main__":
    unittest.main()
