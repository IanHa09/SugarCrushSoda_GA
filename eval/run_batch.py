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

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from game_knowledge import GameEntry, load_games  # noqa: E402
from models import connection  # noqa: E402
from navigation.screen_index import ScreenIndex  # noqa: E402
from score import SYSTEMS  # noqa: E402

QWEN, TERRA, HYDROGEN = "qwen/qwen3.8-flash", "gpt-6.1-terra", "gemini-4-hydrogen"
# 이 이유로 끝난 run은 끝난 것으로 세지 않고 다음에 다시 돌립니다.
FAILED_STOPS = {"error", "cancelled", "blocked", "apk_error"}
MAX_FAILURES_IN_A_ROW = 2  # 잔액 부족·창 문제처럼 계속 실패할 상황이면 멈춥니다
BOOT_TIMEOUT = 180  # LDPlayer가 켜질 때까지(초)
GAME_LOAD_WAIT = 40  # 게임이 홈 화면까지 뜰 때까지(초)
# 캡처 영역(config.py의 WINDOW_OFFSET)을 맞춘 창 상태: 서브 모니터에서 '최대화'(왼쪽, 위, 너비, 높이).
# F11 전체화면은 제목 줄이 없어 캡처가 어긋나므로 받지 않습니다.
GAME_WINDOW_PLACE = (2553, -494, 1095, 1887)
# 게임 안 링크로 열리면 로그인된 계정 화면까지 갈 수 있어 run 동안 멈춰 두는 앱(게임 안 웹 화면은 그대로 됩니다).
CHROME = "com.android.chrome"
# 켜면 '화면을 터치해주세요!'에서 멈추는 게임: 홈으로 보내려고 한 번 누를 곳(에뮬레이터 화면 900x1600 좌표).
START_TAP = {"anipang_2": (450, 1303)}
START_TAP_WAIT = 15  # 누른 뒤 홈이 뜰 때까지(초)
# 날짜가 바뀌면 홈 위에 안내 창을 띄우는 게임: eval/start_screens/<게임>/<이름>.jpg와 닮은 창만 여기를 눌러 닫습니다.
# 이 표에 없는 창(구매·약관 등)은 누르지 않고 사람을 기다립니다. home.jpg가 홈 화면입니다.
START_SCREENS = ROOT / "eval" / "start_screens"
POPUP_CLOSE = {
    "anipang_2": {"attendance": (450, 1308), "update": (768, 384), "notice": (804, 146)},  # 확인, X, X
    "dream_mania": {"update": (826, 202)},  # X. 12-27: 이 창에서 시작한 우리 에이전트가 1스텝 만에 끝남
}
SAME_SCREEN = 0.1  # HOG 거리. 홈끼리는 0.03 이하, 다른 화면과는 0.18 이상이었습니다
MAX_POPUPS = 6  # 이보다 많이 닫아야 하면 사람을 기다립니다
MAXIMIZE_TRIES = 3  # 창이 어긋나 있으면 먼저 이만큼 직접 최대화해 봅니다
STEADY_CHECKS = 5  # 창이 이만큼 이어서(약 1초 간격) 맞아야 시작합니다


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
    Experiment("E1-terra", "VLM-only", TERRA),
    Experiment("E1-qwen", "VLM-only", QWEN),
]


def command(experiment: Experiment, game: str, steps: int) -> list[str]:
    if experiment.system == "autodrive":
        args = ["candy_soda_agent/main.py", "--autodrive", "--survey-taps", "--new-run", "--autodrive-steps", steps]
    else:
        script = {
            "UI-KOBE": ["uikobe/run_kobe.py", "--models", "autodrive"],
            "GUI-explorer": ["gui_explorer/run_explorer.py", "--models", "autodrive"],
            "VLM-only": ["vlm_only/run_vlm.py"],
        }[experiment.system]
        args = [f"baselines/{script[0]}", *script[1:], "--taps", "--steps", steps]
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


def screenshot() -> np.ndarray:
    serial = os.getenv("ADB_SERIAL", "")
    command = [os.environ["ADB_PATH"], *(["-s", serial] if serial else []), "exec-out", "screencap", "-p"]
    png = subprocess.run(command, capture_output=True, timeout=60).stdout
    return cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)


def wait_until(ready, what: str) -> None:
    deadline = time.monotonic() + BOOT_TIMEOUT
    while not ready():
        if time.monotonic() > deadline:
            raise SystemExit(f"[BATCH] {BOOT_TIMEOUT}초를 기다려도 {what}")
        time.sleep(3)


def game_window():
    import pygetwindow

    return next(iter(pygetwindow.getWindowsWithTitle(os.environ["GAME_WINDOW_TITLE"])), None)


def front_process() -> str:
    """맨 앞 창의 프로세스 이름. 예: SearchHost.exe(윈도우 검색)."""
    import ctypes

    user32, pid = ctypes.WinDLL("user32"), ctypes.c_ulong()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    return _run("tasklist", "/FI", f"PID eq {pid.value}", "/FO", "CSV", "/NH").split('"')[1]


def check_screen() -> int:
    """에이전트가 캡처·클릭하는 영역에 LDPlayer 창만 보이고, 에이전트가 쓰는 함수로 맨 앞에 올릴 수 있으면 0, 아니면 1."""
    import mss

    from action_executor import bring_game_to_front, ensure_game_fills
    from capture import make_absolute_region
    from config import MONITOR_INDEX, WINDOW_OFFSET

    with mss.MSS() as sct:
        region = make_absolute_region(sct, MONITOR_INDEX, WINDOW_OFFSET)
    try:
        ensure_game_fills(region)
    except RuntimeError as error:
        print(f"[BATCH] {error}")
        return 1
    try:
        bring_game_to_front()
    except RuntimeError as error:
        print(f"[BATCH] LDPlayer가 맨 앞으로 나오지 못합니다. 막는 창을 닫으세요({front_process()}): {error}")
        return 1
    return 0


def window_place() -> tuple | None:
    window = game_window()
    return window and (window.left, window.top, window.width, window.height)


def maximize_window() -> None:
    """LDPlayer 창을 서브 모니터로 옮겨 최대화합니다. 안 되면 wait_for_window가 사람을 기다립니다."""
    try:
        window = game_window()
        window.restore()
        window.moveTo(GAME_WINDOW_PLACE[0] + 100, GAME_WINDOW_PLACE[1] + 100)
        window.maximize()
    except Exception as error:  # noqa: BLE001 - 실패해도 사람이 맞추면 됩니다
        print(f"[BATCH] 자동 최대화 실패: {error}")
    time.sleep(2)


def park_mouse() -> None:
    """마우스를 게임 가운데로 옮깁니다(누르지 않음). 작업 표시줄에 있으면 설명 팝업이 게임을 가립니다."""
    import ctypes

    left, top, width, height = GAME_WINDOW_PLACE
    ctypes.WinDLL("user32").SetCursorPos(left + width // 2, top + height // 2)


def screen_problem() -> str:
    """창이 캡처 위치에 최대화돼 있고 그 영역에 게임만 보이면 "", 아니면 이유. 영역은 에이전트와 같은 좌표계로 재려고 따로 실행합니다."""
    place = window_place()
    if place != GAME_WINDOW_PLACE:
        return (
            "[BATCH] LDPlayer 창을 서브 모니터로 옮기고 최대화 버튼을 누르세요(F11 아님). "
            f"지금 위치: {place}, 필요한 위치: {GAME_WINDOW_PLACE}"
        )
    env = {**os.environ, "RUN_ID": "check_screen", "PYTHONUTF8": "1"}  # RUN_ID: config가 current_run.txt를 새로 만들지 않게
    result = subprocess.run(
        [sys.executable, __file__, "--check-screen"], env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    return "" if result.returncode == 0 else (result.stdout + result.stderr).strip() or "[BATCH] 화면 확인 실패"


def wait_for_window() -> None:
    """창을 최대화해 보고, 그래도 맞지 않으면 사람이 맞출 때까지 기다립니다. 제한 시간은 없습니다."""
    import winsound

    for _ in range(MAXIMIZE_TRIES):
        if window_place() == GAME_WINDOW_PLACE:
            break
        maximize_window()
    steady, last = 0, ""
    while steady < STEADY_CHECKS:
        problem = screen_problem()
        steady = 0 if problem else steady + 1
        if problem and not last:
            print("[BATCH] 창 기다림: 아래 문제가 풀리면 자동으로 시작합니다.")
            winsound.Beep(880, 700)
        if problem and problem != last:
            print(problem, flush=True)
        last = problem or last
        time.sleep(1)
    print("[BATCH] 창 확인됨", flush=True)


def restore_ldplayer(backup: Path) -> None:
    """LDPlayer를 끄고 백업으로 덮어쓴 뒤 다시 켭니다."""
    ldconsole("quit")
    wait_until(lambda: ldconsole("isrunning") != "running", "LDPlayer가 꺼지지 않습니다.")
    ldconsole("restore", "--file", str(backup))
    ldconsole("launch")
    wait_until(lambda: adb("shell", "getprop", "sys.boot_completed") == "1", "LDPlayer가 켜지지 않습니다.")
    wait_until(game_window, "LDPlayer 창이 보이지 않습니다.")


def suspend_chrome() -> None:
    """크롬을 멈춥니다. 백업을 복원하면 풀리므로 run마다 합니다. 되돌리기: adb shell pm unsuspend com.android.chrome"""
    adb("shell", "pm", "suspend", CHROME)
    if "suspended=true" not in adb("shell", "dumpsys", "package", CHROME):
        raise SystemExit("[BATCH] 크롬을 멈추지 못해 시작하지 않습니다.")
    print("[BATCH] 크롬 멈춤 확인됨", flush=True)


def reach_home(slug: str) -> None:
    """홈이 이어서 보일 때까지 아는 안내 창만 닫습니다. 모르는 화면이면 소리를 내고 사람을 기다립니다."""
    import winsound

    close = POPUP_CLOSE[slug]
    index = ScreenIndex.build(["home", *close], lambda name: cv2.imread(str(START_SCREENS / slug / f"{name}.jpg")))
    home, unknown, closed = 0, 0, 0
    while home < STEADY_CHECKS:
        name, distance = index.nearest(screenshot())
        if distance > SAME_SCREEN:
            name = None
        home = home + 1 if name == "home" else 0
        if name in close and closed < MAX_POPUPS:
            print(f"[BATCH] 안내 창 닫기: {name}", flush=True)
            adb("shell", "input", "tap", *map(str, close[name]))
            closed, unknown = closed + 1, 0
            time.sleep(2)
        elif name != "home":
            unknown += 1
            if unknown == 2 * STEADY_CHECKS:  # 창이 열리는 중일 수 있어 조금 지켜본 뒤 알립니다
                print("[BATCH] 창 기다림: 게임이 홈 화면이 아닙니다. 직접 홈으로 보내 주시면 자동으로 시작합니다.", flush=True)
                winsound.Beep(880, 700)
        time.sleep(1)
    print("[BATCH] 홈 확인됨", flush=True)


def prepare(game: GameEntry, backup: Path | None) -> None:
    """run을 시작할 상태로: (백업 복원 → 창 기다림) → 크롬 멈춤 → 게임을 껐다 켬 → 홈 화면이 뜰 때까지 대기 → (창 다시 확인) → (안내 창 닫기)."""
    if backup:
        restore_ldplayer(backup)
        wait_for_window()
    suspend_chrome()
    adb("shell", "am", "force-stop", game.package)
    ldconsole("runapp", "--packagename", game.package)
    time.sleep(GAME_LOAD_WAIT)
    if game.slug in START_TAP:
        adb("shell", "input", "tap", *map(str, START_TAP[game.slug]))
        time.sleep(START_TAP_WAIT)
    if backup:
        park_mouse()  # 떠 있던 팝업은 wait_for_window가 확인하는 약 5초 동안 사라집니다
        wait_for_window()
    if game.slug in POPUP_CLOSE:
        reach_home(game.slug)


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
    parser.add_argument("--check-screen", action="store_true", help="게임 자리에 LDPlayer 창만 보이는지 확인하고 끝냄")
    args = parser.parse_args(argv)
    if args.backup and not args.backup.is_file():
        parser.error(f"백업 파일이 없습니다: {args.backup}")
    return args


def main(argv=None) -> int:
    load_dotenv(AGENT_DIR / ".env")
    args = parse_args(argv)
    if args.check_screen:
        return check_screen()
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
