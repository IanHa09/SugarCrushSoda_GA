"""VLM 단독 실험(E1): 그래프와 사전지식 없이 화면과 지시만 준 VLM을 다른 시스템과 같은 조건으로 돌립니다.

SugarCrushSoda_GA 폴더에서 그 가상환경의 파이썬으로 실행합니다. 모델은 autodrive와 같은 OPENAI_SURVEY_MODEL입니다.
    python baselines/vlm_only/run_vlm.py --game "Candy Crush Soda Saga" --steps 3     # 누르지 않고 기록만
    python eval/run_batch.py --only E1 --backup C:\\backup\\exp.ldbk                    # 실제 실험 12회

결과: baselines/vlm_only/runs/<게임>/vlm_<시각>/ 에 journeys.jsonl·llm_usage.jsonl·frames/·run.json(eval/README.md 형식).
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
AGENT_DIR = SCGA / "candy_soda_agent"
SAME_SCREEN = 0.10  # 채점용 화면 번호를 묶는 HOG 거리(GUI-explorer 기본값과 같음). 에이전트에게는 알리지 않습니다
MAX_OUTPUT_TOKENS = 500


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="VLM 단독 실행(E1)")
    parser.add_argument("--game", help="knowledge/games.txt의 게임 제목. 비우면 autodrive처럼 adb로 감지")
    parser.add_argument("--steps", type=int, default=100, help="스텝 예산")
    parser.add_argument("--taps", action="store_true", help="실제로 누릅니다(.env의 DRY_RUN=false도 필요). 없으면 기록만")
    parser.add_argument("--history", type=int, default=0, help="프롬프트에 넣을 최근 행동 수. 0이면 지시와 화면만 줍니다")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    sys.path[:0] = [str(AGENT_DIR), str(HERE.parent), str(HERE.parent / "gui_explorer"), str(HERE)]

    from dotenv import load_dotenv

    load_dotenv(AGENT_DIR / ".env")
    os.environ["RUN_ID"] = "vlm_only"  # config가 autodrive의 current_run.txt를 새로 만들지 않게 합니다.

    from game_select import select_game

    game = select_game(["--game", args.game] if args.game else [])

    import mss

    from action_executor import check_adb
    from adapter import BudgetExhausted, Recorder
    from config import CAPTURE_MODE, DRY_RUN, SURVEY_MODEL as model
    from game_knowledge import load_game_profile
    from ld_device import LdDevice
    from llm_request import MalformedAnswer, check_api, request_structured_vision, usage_sink
    from models import make_client, spec_for
    from vlm_agent import SYSTEM_PROMPT, Decision, explore

    adb_ok, adb_message = check_adb()
    client = make_client(model)
    problem = (
        "CAPTURE_MODE=window 또는 monitor가 필요합니다(.env)." if CAPTURE_MODE == "board"
        else adb_message if not adb_ok
        else "games.txt에 이 게임의 패키지가 없습니다." if not game.package
        else ".env가 DRY_RUN=true라 누를 수 없습니다." if args.taps and DRY_RUN
        else check_api(client, model)
    )
    if problem:
        print(f"[VLM] {problem}")
        return 2

    run_id = datetime.now().strftime("vlm_%Y-%m-%d_%H-%M-%S")
    run_dir = HERE / "runs" / game.slug / run_id
    recorder = Recorder(run_dir, args.steps, game.package, SAME_SCREEN)
    print(f"[VLM] {game.title} / {args.steps}스텝 / {'실제 탭' if args.taps else '기록만(누르지 않음)'} / 모델 {model}")
    print(f"[VLM] 결과: {run_dir}")

    def ask(prompt, image):
        try:
            return request_structured_vision(
                client, model=model, system_prompt=SYSTEM_PROMPT, prompt=prompt, full_image=image,
                board_image=None, board_note="", text_format=Decision, max_output_tokens=MAX_OUTPUT_TOKENS,
                timing_label="VLM", missing_response_message="답을 읽지 못했습니다.", full_image_detail="high",
            )
        except MalformedAnswer:
            return None

    def record_usage(usage):
        tokens = {"prompt_tokens": usage["input_tokens"], "completion_tokens": usage["output_tokens"]}
        recorder.usage(usage["model"], tokens, usage["seconds"])

    started = datetime.now().astimezone().isoformat()
    stop = "error"
    try:
        with mss.MSS() as sct, usage_sink(record_usage):
            ld = LdDevice(sct, allow_taps=args.taps, journeys=run_dir / "journeys.jsonl")
            explore(ld, ask, recorder, load_game_profile(game.title), model=model, dry_run=not args.taps,
                    history=args.history)
    except BudgetExhausted:
        stop = "budget"
    except KeyboardInterrupt:
        stop = "cancelled"
    finally:
        summary = {
            "system": "VLM-only",
            "run": run_id,
            "game": game.title,
            "package": game.package,
            "experiment": os.getenv("EXPERIMENT", ""),
            "steps": recorder.steps,
            "budget": args.steps,
            "stop": stop,
            "taps": args.taps,
            "guard": True,
            "blocked": recorder.blocked_steps,
            "model": model,
            "provider": spec_for(model).provider,
            "history": args.history,
            "same_screen": SAME_SCREEN,
            "screens": len(recorder.ids.index),
            "started": started,
            "ended": datetime.now().astimezone().isoformat(),
        }
        (run_dir / "run.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[VLM] 끝({stop}): {recorder.steps}스텝, 막은 탭 {recorder.blocked_steps}번, 화면 번호 {summary['screens']}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
