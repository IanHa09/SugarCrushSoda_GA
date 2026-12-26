"""GUI-explorer를 LDPlayer에서 autodrive와 같은 조건(같은 게임·캡처·입력·화면 대기·스텝 예산)으로 돌립니다.

SugarCrushSoda_GA 폴더에서 그 가상환경의 파이썬으로 실행합니다(baselines/gui_explorer/README.md).
    python baselines/gui_explorer/run_explorer.py --game "Candy Crush Soda Saga" --steps 3          # 누르지 않고 기록만
    python baselines/gui_explorer/run_explorer.py --game "Dream Mania" --steps 150 --taps           # 실제 실험

결과: baselines/gui_explorer/runs/<게임>/explorer_<시각>/ 에 journeys.jsonl·llm_usage.jsonl·frames/(채점용,
eval/README.md 형식), explorer/(GUI-explorer 원래 기록: 작업별 궤적 .pkl.zst, app_info.json), run.json.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCGA = HERE.parents[1]
# GUI-explorer README의 탐색 명령 값(-max_branching_factor 10 -max_exploration_steps 30 -max_exploration_depth 5).
BRANCHING, TASK_STEPS, DEPTH = 10, 30, 5


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="GUI-explorer를 LDPlayer에서 실행(베이스라인 실험)")
    parser.add_argument("--game", help="knowledge/games.txt의 게임 제목. 비우면 autodrive처럼 adb로 감지")
    parser.add_argument("--steps", type=int, default=150, help="스텝 예산(탭·뒤로·재실행·경로 재생 각 1스텝)")
    parser.add_argument("--taps", action="store_true", help="실제로 누릅니다(.env의 DRY_RUN=false도 필요). 없으면 기록만")
    parser.add_argument("--models", choices=("paper", "autodrive"), default="paper",
                        help="paper: GUI-explorer 기본값 gpt-4o / autodrive: autodrive 조사 모델(OPENAI_SURVEY_MODEL)")
    parser.add_argument("--grid", default="6x10", help="요소로 쓸 격자 칸 수(가로x세로)")
    parser.add_argument("--same-screen", type=float, default=0.10,
                        help="채점용 화면 번호: 이 HOG 거리 이하면 같은 번호(GUI-explorer 동작과는 상관없음)")
    parser.add_argument("--no-guard", action="store_true", help="안전 규칙(autodrive가 누르지 않는 버튼 막기)을 끕니다")
    parser.add_argument("--gex", type=Path, default=SCGA.parent / "GUI-explorer", help="GUI-explorer 폴더")
    parser.add_argument("--out", type=Path, default=HERE / "runs", help="결과 폴더")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    agent_dir = SCGA / "candy_soda_agent"
    if not (args.gex / "MLLM_Agent").is_dir():
        print(f"[GX] GUI-explorer를 찾지 못했습니다: {args.gex} (--gex로 지정)")
        return 2
    sys.path[:0] = [str(agent_dir), str(HERE.parent), str(HERE)]

    from dotenv import load_dotenv

    load_dotenv(agent_dir / ".env")  # 캡처 위치·창 제목·adb·OPENAI_API_KEY(autodrive와 같은 설정)
    os.environ["RUN_ID"] = "gui_explorer"  # config가 autodrive의 current_run.txt를 새로 만들지 않게 합니다.

    from game_select import select_game

    game = select_game(["--game", args.game] if args.game else [])

    import mss

    from action_executor import check_adb
    from config import CAPTURE_MODE, DRY_RUN, SURVEY_MODEL
    from game_knowledge import load_game_profile

    from adapter import BudgetExhausted, ExplorerDevice, Recorder, explorer_hooks, load_gui_explorer
    from ld_device import LdDevice

    problems = []
    if CAPTURE_MODE == "board":
        problems.append("CAPTURE_MODE=window 또는 monitor가 필요합니다(.env).")
    adb_ok, adb_message = check_adb()
    if not adb_ok:
        problems.append(f"{adb_message} (GUI-explorer는 APK·앱 재시작·앞 앱 확인에 adb가 꼭 필요합니다)")
    if not game.package:
        problems.append("games.txt에 이 게임의 패키지가 없습니다.")
    if args.taps and DRY_RUN:
        problems.append(".env가 DRY_RUN=true라 누를 수 없습니다. 실제 실험은 DRY_RUN=false로 바꾸세요.")
    if problems:
        for problem in problems:
            print(f"[GX] {problem}")
        return 2

    em, _gx = load_gui_explorer(args.gex.resolve())
    # GUI-explorer의 __init__이 자기 .env를 override로 읽으므로, import 뒤에 우리 설정을 다시 넣습니다.
    load_dotenv(agent_dir / ".env", override=True)
    model = "gpt-4o" if args.models == "paper" else SURVEY_MODEL
    os.environ.update({"OPENAI_API_MODEL": model, "TURN_ON_DEMO_MODE": "False", "LOW_RESOLUTION": "False"})
    # 원본은 오류 응답에 재시도 횟수를 줄이지 않고 기다림만 늘려 잔액 부족이면 사실상 멈춥니다(12-17 09:04 run).
    from llm_request import check_api
    from models import connection, make_client, spec_for

    # 원본은 OPENAI_API_KEY·OPENAI_BASE_URL만 읽으므로, 모델 회사의 키와 주소를 그 이름으로 넣습니다.
    api_problem = check_api(make_client(model), model)
    server = connection(model)
    os.environ["OPENAI_API_KEY"] = server["api_key"]
    if server["base_url"]:
        os.environ["OPENAI_BASE_URL"] = server["base_url"].rstrip("/")
    if api_problem:
        print(f"[GX] {api_problem}")
        return 2

    taps = args.taps
    grid = tuple(int(n) for n in args.grid.lower().split("x"))
    profile = None if args.no_guard else load_game_profile(game.title)
    run_id = datetime.now().strftime("explorer_%Y-%m-%d_%H-%M-%S")
    run_dir = args.out.resolve() / game.slug / run_id
    recorder = Recorder(run_dir, args.steps, game.package, args.same_screen)
    print(f"[GX] {game.title} / {args.steps}스텝 / {'실제 탭' if taps else '기록만(누르지 않음)'} / 모델 {model} / "
          f"격자 {grid[0]}x{grid[1]} / 안전 규칙 {'켬' if profile else '끔'}")
    print(f"[GX] 결과: {run_dir}")

    started = datetime.now().astimezone().isoformat()
    stop = "error"
    with mss.MSS() as sct:
        ld = LdDevice(sct, allow_taps=taps, journeys=run_dir / "journeys.jsonl")
        device = ExplorerDevice(ld, ld._adb, recorder, package=game.package, grid=grid, dry_run=not taps)
        try:
            with explorer_hooks(em, _gx, device, recorder, profile=profile):
                em.auto_exploration(
                    package_name=game.package,
                    exploration_output_root_dir=str(run_dir / "explorer"),
                    device_serial=ld.serial,
                    max_exploration_tasks=BRANCHING,
                    max_exploration_steps=TASK_STEPS,
                    max_exploration_depth=DEPTH,
                )
            stop = "finished"
        except BudgetExhausted:
            stop = "budget"
        except KeyboardInterrupt:
            stop = "cancelled"
        except SystemExit:  # auto_exploration은 APK를 못 받으면 sys.exit(1)
            stop = "apk_error"
        finally:
            for apk in (run_dir / "explorer").rglob("*.apk"):
                apk.unlink()  # 게임 APK(수백 MB)는 액티비티 목록만 읽고 지웁니다.
            summary = {
                "system": "GUI-explorer",
                "run": run_id,
                "game": game.title,
                "package": game.package,
                "experiment": os.getenv("EXPERIMENT", ""),
                "steps": recorder.steps,
                "budget": args.steps,
                "stop": stop,
                "taps": taps,
                "guard": profile is not None,
                "blocked": recorder.blocked_steps,
                "model": model,
                "provider": spec_for(model).provider,
                "grid": args.grid,
                "same_screen": args.same_screen,
                "explore": {"branching": BRANCHING, "task_steps": TASK_STEPS, "depth": DEPTH},
                "screens": len(recorder.ids.index),
                "started": started,
                "ended": datetime.now().astimezone().isoformat(),
            }
            (run_dir / "run.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[GX] 끝({stop}): {recorder.steps}스텝, 막은 탭 {recorder.blocked_steps}번, 화면 번호 {summary['screens']}개")
    print(f'[GX] 채점(SugarCrushSoda_GA 폴더에서): python eval/score.py {game.slug} "{run_dir}" --add-unlabeled')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
