"""추가 실험을 연속으로 돌립니다. 조건표는 EXPERIMENTS 하나이고, run마다 게임을 처음 상태로 되돌립니다.

사용법(SugarCrushSoda_GA 폴더에서 그 가상환경의 파이썬으로):
    python eval/run_batch.py --dry-run                         # 남은 run 목록만 보기
    python eval/run_batch.py --only M1 --games "Anipang 2" --steps 10 --rounds 1   # 짧은 시험
    python eval/run_batch.py --backup C:\\backup\\exp.ldbk       # 전부, run마다 LDPlayer 백업 복원

끝난 run은 결과 폴더의 run.json(실험 이름·게임·스텝 예산)으로 알아보므로, 멈췄다가 같은 명령을 다시 실행하면
남은 것만 이어서 돌립니다. 키·창 위치·ADB_PATH·DRY_RUN은 평소처럼 candy_soda_agent/.env를 씁니다.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "candy_soda_agent"
sys.path[:0] = [str(AGENT_DIR), str(ROOT / "eval")]

from dotenv import load_dotenv  # noqa: E402

from game_knowledge import GameEntry, load_games  # noqa: E402
from models import connection  # noqa: E402
from score import SYSTEMS  # noqa: E402

QWEN, TERRA, HYDROGEN = "qwen3.8-flash", "gpt-6.1-terra", "gemini-4-hydrogen"
# 이 이유로 끝난 run은 끝난 것으로 세지 않고 다음에 다시 돌립니다.
FAILED_STOPS = {"error", "cancelled", "blocked", "apk_error"}
MAX_FAILURES_IN_A_ROW = 2  # 잔액 부족·창 문제처럼 계속 실패할 상황이면 멈춥니다
BOOT_TIMEOUT = 180  # LDPlayer가 켜질 때까지(초)
GAME_LOAD_WAIT = 40  # 게임이 홈 화면까지 뜰 때까지(초)


@dataclass(frozen=True)
class Experiment:
    name: str
    system: str
    model: str
    knowledge_off: str = ""


EXPERIMENTS = [
    Experiment("M1-qwen", "autodrive", QWEN),
    Experiment("M2-uikobe", "UI-KOBE", QWEN),
    Experiment("M2-gui-explorer", "GUI-explorer", QWEN),
    Experiment("M3-no-layout-hints", "autodrive", QWEN, "layout_hints"),
    Experiment("M3-no-nav-bar", "autodrive", QWEN, "nav_bar"),
    Experiment("M3-no-screen-types", "autodrive", QWEN, "screen_types"),
    Experiment("M3-no-knowledge", "autodrive", QWEN, "all"),
    Experiment("M4-terra", "autodrive", TERRA),
    Experiment("M4-hydrogen", "autodrive", HYDROGEN),
]


def command(experiment: Experiment, game: str, steps: int) -> list[str]:
    if experiment.system == "autodrive":
        args = ["candy_soda_agent/main.py", "--autodrive", "--survey-taps", "--new-run", "--autodrive-steps", steps]
    else:
        script = {"UI-KOBE": "uikobe/run_kobe.py", "GUI-explorer": "gui_explorer/run_explorer.py"}[experiment.system]
        args = [f"baselines/{script}", "--models", "autodrive", "--taps", "--steps", steps]
    return [sys.executable, *map(str, args), "--game", game]


def environment(experiment: Experiment) -> dict[str, str]:
    """조건은 환경변수로 넘깁니다. .env보다 먼저 적용됩니다."""
    return {
        **os.environ,
        "EXPERIMENT": experiment.name,
        "OPENAI_SURVEY_MODEL": experiment.model,
        "OPENAI_TAP_MODEL": experiment.model,
        "KNOWLEDGE_OFF": experiment.knowledge_off,
    }


def finished_runs(experiment: Experiment, game: GameEntry, steps: int, root: Path = ROOT) -> list[dict]:
    """이 조건으로 끝까지 돈 run들의 run.json."""
    folder = root / SYSTEMS[experiment.system].format(game=game.slug)
    runs = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*/run.json"))]
    return [
        run for run in runs
        if run.get("experiment") == experiment.name and run["budget"] == steps and run["stop"] not in FAILED_STOPS
    ]


# -- LDPlayer ------------------------------------------------------------------


def _run(*command: str) -> str:
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    return result.stdout.strip()


def ldconsole(action: str, *args: str) -> str:
    """LDPlayer 명령줄 도구. adb.exe와 같은 폴더에 있습니다."""
    tool = Path(os.environ["ADB_PATH"]).with_name("ldconsole.exe")
    return _run(str(tool), action, "--index", os.getenv("LDPLAYER_INDEX", "0"), *args)


def adb(*args: str) -> str:
    serial = os.getenv("ADB_SERIAL", "")
    return _run(os.environ["ADB_PATH"], *(["-s", serial] if serial else []), *args)


def wait_until(ready, what: str) -> None:
    deadline = time.monotonic() + BOOT_TIMEOUT
    while not ready():
        if time.monotonic() > deadline:
            raise SystemExit(f"[BATCH] {BOOT_TIMEOUT}초를 기다려도 {what}")
        time.sleep(3)


def game_window():
    import pygetwindow

    return next(iter(pygetwindow.getWindowsWithTitle(os.environ["GAME_WINDOW_TITLE"])), None)


def restore_ldplayer(backup: Path) -> None:
    """LDPlayer를 끄고 백업으로 덮어쓴 뒤 다시 켭니다. 캡처 영역이 맞도록 창을 원래 자리에 둡니다."""
    before = game_window()
    if before is None:
        raise SystemExit("[BATCH] LDPlayer 창을 찾지 못했습니다. 창을 캡처 위치에 띄운 뒤 시작하세요.")
    place = before.left, before.top, before.width, before.height
    ldconsole("quit")
    wait_until(lambda: ldconsole("isrunning") != "running", "LDPlayer가 꺼지지 않습니다.")
    ldconsole("restore", "--file", str(backup))
    ldconsole("launch")
    wait_until(lambda: adb("shell", "getprop", "sys.boot_completed") == "1", "LDPlayer가 켜지지 않습니다.")
    wait_until(game_window, "LDPlayer 창이 보이지 않습니다.")
    window = game_window()
    window.resizeTo(*place[2:])
    window.moveTo(*place[:2])


def prepare(game: GameEntry, backup: Path | None) -> None:
    """run을 시작할 상태로: (백업 복원) → 게임을 껐다 켬 → 홈 화면이 뜰 때까지 대기."""
    if backup:
        restore_ldplayer(backup)
    adb("shell", "am", "force-stop", game.package)
    ldconsole("runapp", "--packagename", game.package)
    time.sleep(GAME_LOAD_WAIT)


# -- 실행 ----------------------------------------------------------------------


def parse_args(argv=None) -> argparse.Namespace:
    games = [game.title for game in load_games().values()]
    parser = argparse.ArgumentParser(description="추가 실험 연속 실행")
    parser.add_argument("--only", nargs="+", default=[""], help="실험 이름의 앞부분. 예: M1 M3 M4-terra. 비우면 전부")
    parser.add_argument("--games", nargs="+", default=games, choices=games, help="비우면 games.txt 전부")
    parser.add_argument("--rounds", type=int, default=2, help="조건마다 돌릴 횟수")
    parser.add_argument("--steps", type=int, default=100, help="스텝 예산")
    parser.add_argument("--backup", type=Path, help="run마다 복원할 LDPlayer 백업(.ldbk). 비우면 게임만 다시 켬")
    parser.add_argument("--pause", action="store_true", help="run마다 화면을 확인하고 Enter를 누르면 시작")
    parser.add_argument("--dry-run", action="store_true", help="실행하지 않고 남은 run만 보여 줌")
    args = parser.parse_args(argv)
    if args.backup and not args.backup.is_file():
        parser.error(f"백업 파일이 없습니다: {args.backup}")
    return args


def main(argv=None) -> int:
    load_dotenv(AGENT_DIR / ".env")
    args = parse_args(argv)
    games = [game for game in load_games().values() if game.title in args.games]
    experiments = [e for e in EXPERIMENTS if e.name.startswith(tuple(args.only))]

    # 회차를 가장 바깥에 둡니다. 중간에 멈춰도 모든 조건이 고르게 돌아 있습니다.
    plan = [
        (number, game, experiment)
        for number in range(1, args.rounds + 1) for game in games for experiment in experiments
        if len(finished_runs(experiment, game, args.steps)) < number
    ]
    print(f"[BATCH] 남은 run {len(plan)}개 (run마다 최대 {args.steps}스텝)")
    if args.dry_run:
        for number, game, experiment in plan:
            print(f"  {number}회차 / {game.title} / {experiment.name} / {experiment.model}")
        return 0
    for model in {experiment.model for _, _, experiment in plan}:
        connection(model)  # 키가 없으면 LDPlayer를 건드리기 전에 멈춥니다

    failures = 0
    for index, (number, game, experiment) in enumerate(plan, 1):
        print(f"\n[BATCH] {index}/{len(plan)}: {number}회차 / {game.title} / {experiment.name}")
        done = len(finished_runs(experiment, game, args.steps))
        prepare(game, args.backup)
        if args.pause:
            input("[BATCH] 게임 홈 화면인지 확인하고 Enter를 누르세요. ")
        subprocess.run(command(experiment, game.title, args.steps), cwd=ROOT, env=environment(experiment))
        runs = finished_runs(experiment, game, args.steps)
        if len(runs) > done:
            failures = 0
            print(f"[BATCH] 끝({runs[-1]['stop']}): {runs[-1]['steps']}스텝, {runs[-1]['run']}")
            continue
        failures += 1
        print("[BATCH] 실패했습니다(위 출력 확인). 같은 명령을 다시 실행하면 이 run을 다시 돌립니다.")
        if failures >= MAX_FAILURES_IN_A_ROW:
            print(f"[BATCH] {failures}번 이어서 실패해 멈춥니다.")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
