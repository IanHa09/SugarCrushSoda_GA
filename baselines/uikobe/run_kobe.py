"""UI-KOBE를 LDPlayer에서 autodrive와 같은 조건(같은 게임·캡처·입력·화면 대기·스텝 예산)으로 돌립니다.

SugarCrushSoda_GA 폴더에서 그 가상환경의 파이썬으로 실행합니다(baselines/uikobe/README.md).
    python baselines/uikobe/run_kobe.py --game "Candy Crush Soda Saga" --steps 5   # 누르지 않고 기록만 확인(개발용 게임)
    python baselines/uikobe/run_kobe.py --game "Dream Mania" --steps 150 --taps    # 실제 실험

결과: baselines/uikobe/runs/<게임>/uikobe_<시각>/ 에 journeys.jsonl·llm_usage.jsonl·frames/(채점용, eval/README.md 형식),
graph/(UI-KOBE 그래프), run.json(설정·결과 요약), kobe.log.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCGA = HERE.parents[1]
# 논문 설정(configs/explore.yaml) 그대로 둡니다.
SIMILARITY_THRESHOLD = 0.84
COVERAGE_CHECKPOINT_STEPS = 50
COVERAGE_CHECKPOINT_TOP_K = 15
ROLES = ("page_detail", "embedding", "instruction", "action")


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="UI-KOBE를 LDPlayer에서 실행(베이스라인 실험)")
    parser.add_argument("--game", help="knowledge/games.txt의 게임 제목. 비우면 autodrive처럼 adb로 감지")
    parser.add_argument("--steps", type=int, default=150, help="스텝 예산(탭·뒤로·재실행·경로 재생 각 1스텝)")
    parser.add_argument("--taps", action="store_true", help="실제로 누릅니다(.env의 DRY_RUN=false도 필요). 없으면 기록만")
    parser.add_argument("--models", choices=("autodrive", "paper"), default="autodrive",
                        help="autodrive: autodrive와 같은 모델 / paper: UI-KOBE .env의 UI_KOBE_* 모델")
    parser.add_argument("--coords", choices=("pixel", "norm1000"),
                        help="행동 모델 좌표 형식. 기본: 모델에 맞춤(models.py의 relative_coords)")
    parser.add_argument("--no-guard", action="store_true", help="안전 규칙(autodrive가 누르지 않는 버튼 막기)을 끕니다")
    parser.add_argument("--kobe", type=Path, default=SCGA.parent / "UI-KOBE", help="UI-KOBE 폴더")
    parser.add_argument("--out", type=Path, default=HERE / "runs", help="결과 폴더")
    return parser.parse_args(argv)


def model_config(preset: str, survey_model: str, tap_model: str) -> dict:
    if preset == "paper":
        # UI-KOBE의 .env 값을 그대로 씁니다(configs/explore.yaml과 같은 ${UI_KOBE_*} 참조).
        return {
            role: {key: f"${{UI_KOBE_{role.upper()}_{key.upper()}}}" for key in ("model", "base_url", "api_key")}
            for role in ROLES
        }
    # autodrive와 같은 모델: 화면 설명·계획은 조사 모델, 좌표 찾기는 탭 확인 모델.
    # 주소와 키는 모델 회사에 맞춥니다(candy_soda_agent/models.py).
    # 임베딩은 autodrive에 없어 UI-KOBE GraphManager의 기본값을 씁니다. 키는 OPENAI_API_KEY.
    from models import connection

    survey = {"model": survey_model, **connection(survey_model)}
    return {
        "page_detail": survey,
        "embedding": {"model": "text-embedding-3-small"},
        "instruction": survey,
        "action": {"model": tap_model, **connection(tap_model)},
    }


def main(argv=None) -> int:
    args = parse_args(argv)
    agent_dir = SCGA / "candy_soda_agent"
    kobe_dir = args.kobe.resolve()
    if not (kobe_dir / "ui_kobe").is_dir():
        print(f"[KOBE] UI-KOBE를 찾지 못했습니다: {kobe_dir} (--kobe로 지정)")
        return 2
    sys.path[:0] = [str(agent_dir), str(HERE.parent), str(kobe_dir)]

    from dotenv import load_dotenv

    load_dotenv(agent_dir / ".env")  # 캡처 위치·창 제목·adb·OPENAI_API_KEY(autodrive와 같은 설정)
    load_dotenv(kobe_dir / ".env")  # --models paper용(있을 때만)
    os.environ["RUN_ID"] = "ui_kobe"  # config가 autodrive의 current_run.txt를 새로 만들지 않게 합니다.

    from game_select import select_game

    game = select_game(["--game", args.game] if args.game else [])

    import mss

    from action_executor import check_adb
    from config import CAPTURE_MODE, DRY_RUN, SURVEY_MODEL, TAP_MODEL
    from game_knowledge import load_game_profile
    from ui_kobe.kobe import Kobe
    from llm_request import check_api
    from models import request_args, spec_for
    from ui_kobe.utils import make_client, resolve_env

    from adapter import AdbShim, BudgetExhausted, KobeController, Recorder, kobe_hooks, node_key
    from ld_device import LdDevice

    problems = []
    if CAPTURE_MODE == "board":
        problems.append("CAPTURE_MODE=window 또는 monitor가 필요합니다(.env).")
    adb_ok, adb_message = check_adb()
    if not adb_ok:
        problems.append(f"{adb_message} (UI-KOBE는 앱 패키지로 게임 밖을 알아채므로 adb가 꼭 필요합니다)")
    if not game.package:
        problems.append("games.txt에 이 게임의 패키지가 없습니다.")
    if args.taps and DRY_RUN:
        problems.append(".env가 DRY_RUN=true라 누를 수 없습니다. 실제 실험은 DRY_RUN=false로 바꾸세요.")
    if problems:
        for problem in problems:
            print(f"[KOBE] {problem}")
        return 2

    taps = args.taps
    vlm_config = {**model_config(args.models, SURVEY_MODEL, TAP_MODEL), "similarity_threshold": SIMILARITY_THRESHOLD}
    models = {role: resolve_env(vlm_config[role]["model"]) for role in ROLES}
    api_problem = check_api(*make_client(vlm_config["instruction"]))  # 잔액 부족이면 시작 전에 멈춥니다(12-17).
    if api_problem:
        print(f"[KOBE] {api_problem}")
        return 2
    coords = args.coords or ("norm1000" if spec_for(models["action"] or "").relative_coords else "pixel")
    profile = None if args.no_guard else load_game_profile(game.title)

    run_id = datetime.now().strftime("uikobe_%Y-%m-%d_%H-%M-%S")
    run_dir = args.out.resolve() / game.slug / run_id
    recorder = Recorder(run_dir, args.steps, game.package)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(run_dir / "kobe.log", encoding="utf-8")],
    )
    print(f"[KOBE] {game.title} / {args.steps}스텝 / {'실제 탭' if taps else '기록만(누르지 않음)'} / "
          f"모델 {models} / 좌표 {coords} / 안전 규칙 {'켬' if profile else '끔'}")
    print(f"[KOBE] 결과: {run_dir}")

    started = datetime.now().astimezone().isoformat()
    stop = "error"
    with mss.MSS() as sct:
        device = LdDevice(sct, allow_taps=taps, journeys=run_dir / "journeys.jsonl")
        controller = KobeController(device, recorder, dry_run=not taps)
        kobe = Kobe(
            controller,
            app_name=game.title,
            package_name=game.package,
            logger=logging.getLogger("ui_kobe"),
            vlm_config=vlm_config,
            graph_dir=run_dir / "graph",
            # 끝은 우리 스텝 예산이 정합니다(UI-KOBE 자체 스텝은 경로 재생·게임 밖 처리를 세지 않음).
            max_steps=args.steps * 10,
            coverage_checkpoint_steps=COVERAGE_CHECKPOINT_STEPS,
            coverage_checkpoint_top_k=COVERAGE_CHECKPOINT_TOP_K,
        )
        for role in ROLES:
            # SDK 기본 재시도(2번)로는 429에 run이 끊겨 autodrive와 같게 늘립니다. 늘려도 스텝 수는 같습니다.
            getattr(kobe, f"{role}_client").max_retries = spec_for(models[role] or "").max_retries
        shim = AdbShim(device.adb_command, recorder, dry_run=not taps, launch=device.launch)
        try:
            # 추론 설정과 제공사도 autodrive와 같게 보냅니다. paper는 원본 요청 그대로 둡니다.
            chat_args = request_args if args.models == "autodrive" else lambda model: {}
            with kobe_hooks(kobe, recorder, profile=profile, coords=coords, shim=shim, chat_args=chat_args):
                kobe.explore(max_steps=args.steps * 10)
            stop = "finished"
        except BudgetExhausted:
            stop = "budget"
        except KeyboardInterrupt:
            stop = "cancelled"
        finally:
            recorder.finish()
            summary = {
                "system": "UI-KOBE",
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
                "reread": recorder.reread_steps,
                "unread_audits": recorder.unread_audits,
                "models": models,
                "provider": spec_for(models["action"] or "").provider,
                "coords": coords,
                "similarity_threshold": SIMILARITY_THRESHOLD,
                "started": started,
                "ended": datetime.now().astimezone().isoformat(),
                "nodes": {node_key(n): d.get("page_description", "") for n, d in kobe.graph.graph.nodes(data=True)},
            }
            (run_dir / "run.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[KOBE] 끝({stop}): {recorder.steps}스텝, 막은 탭 {recorder.blocked_steps}번, 노드 {len(summary['nodes'])}개")
    print(f'[KOBE] 채점(SugarCrushSoda_GA 폴더에서): python eval/score.py {game.slug} "{run_dir}" --add-unlabeled')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
