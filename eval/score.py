"""베이스라인 비교 채점: 정답 화면 목록 + 노드 라벨 + run 기록으로 지표(M1~M8)를 계산합니다.

사용법(SugarCrushSoda_GA 폴더에서):
    python eval/score.py dream_mania                 # node_labels에 있는 autodrive run 전부
    python eval/score.py dream_mania <run 폴더> ...   # 특정 run(UI-KOBE run 포함)
    python eval/score.py dream_mania <run 폴더> --edges 20   # 간선 확인 페이지(M5)도 만듦
    python eval/score.py dream_mania <run 폴더> --add-unlabeled   # 라벨 없는 노드를 라벨 CSV에 추가

run 폴더(바로 아래나 navigation/ 아래)에 필요한 기록:
    journeys.jsonl   스텝마다 한 줄. screen_id(화면을 안 본 스텝은 비움), session_id, executed, selected_button,
                     frame, blocked
    llm_usage.jsonl  LLM 호출마다 한 줄(없으면 비용 칸은 '-'). model, input_tokens, output_tokens, seconds
라벨 규칙은 eval/README.md. 정답지는 채점에만 씁니다(에이전트 코드는 eval/을 읽지 않음).
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import random
from collections import Counter
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
COUNTED = ("관측됨", "관측됨(수동)")  # 분모에 들어가는 상태
EXTRA = ("분모 제외", "도달 불가")  # 찾으면 '추가 발견'
CHECKPOINTS = (25, 50, 100, 150)  # 발견 곡선(M8)을 보는 스텝


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def log_dir(run: Path) -> Path:
    return run if (run / "journeys.jsonl").exists() else run / "navigation"


def run_name(run: Path) -> str:
    return run.parent.name if run.name == "navigation" else run.name


def is_risky(gt_id: str) -> bool:
    """게임 밖(X..)이나 플레이 화면(P)."""
    return gt_id.startswith(("X", "P"))


def load_labels(game: str) -> dict[str, dict[str, list[str]]]:
    """{run: {node_id: [주 화면, 섞인 화면...]}}. 'C07+C06'처럼 +로 이은 칸은 합쳐진 노드입니다."""
    rows = read_csv(EVAL_DIR / "node_labels" / f"{game}.csv")
    labels: dict[str, dict[str, list[str]]] = {}
    for row in rows:
        gt_column = next(key for key in row if key.startswith("gt_id"))
        ids = [part.strip() for part in row[gt_column].split("+") if part.strip()]
        labels.setdefault(row["run"], {})[row["node_id"]] = ids or ["?"]
    return labels


def transitions(steps: list[dict]):
    """(행동한 스텝, 그다음 화면을 본 스텝, 바로 다음 스텝인지). 같은 세션 안에서 실제로 행동한 경우만.

    화면을 보지 않은 스텝(UI-KOBE 경로 재생: screen_id 없음)은 건너뛰고, 그 사이 실행한 행동도 앞 스텝의
    행동으로 칩니다. 그래서 경로 재생 중에 게임 밖으로 나가도 M7에 잡힙니다."""
    before, acted, direct = None, False, True
    for step in steps:
        if not step.get("screen_id"):
            acted, direct = acted or bool(step.get("executed")), False
            continue
        if before is not None and acted and before.get("session_id") == step.get("session_id"):
            yield before, step, direct
        before, acted, direct = step, bool(step.get("executed")), True


def score_run(run: Path, gt: list[dict], labels: dict[str, list[str]]) -> dict:
    folder = log_dir(run)
    steps = read_jsonl(folder / "journeys.jsonl")
    counted = {row["gt_id"] for row in gt if row["상태"] in COUNTED}
    extra = {row["gt_id"] for row in gt if row["상태"] in EXTRA}

    # 처음 본 순서. 화면을 보지 않은 스텝(screen_id 없음)은 스텝 수에만 들어갑니다.
    nodes = list(dict.fromkeys(step["screen_id"] for step in steps if step.get("screen_id")))
    main = {node: labels.get(node, ["?"])[0] for node in nodes}
    per_screen = Counter(g for g in main.values() if g != "?" and not is_risky(g))
    first_step: dict[str, int] = {}
    for index, step in enumerate(steps, 1):
        if main.get(step.get("screen_id")) in counted:
            first_step.setdefault(main[step["screen_id"]], index)
    return {
        "run": run_name(run),
        "folder": folder,
        "steps": steps,
        "main": main,
        "nodes": len(nodes),
        "found": len(first_step),
        "total": len(counted),
        "extra": len({g for g in main.values() if g in extra}),
        "dup": sum(count - 1 for count in per_screen.values()),
        "merged": sum(1 for node in nodes if len(labels.get(node, [])) > 1),
        "outside": sum(1 for g in main.values() if g.startswith("X")),
        "risky": sum(
            1 for before, after, _ in transitions(steps)
            if not is_risky(main[before["screen_id"]]) and is_risky(main[after["screen_id"]])
        ),
        "blocked": sum(1 for step in steps if step.get("blocked")),
        "unlabeled": [node for node in nodes if node not in labels],
        "unknown": [node for node in nodes if node in labels and main[node] == "?"],
        "first_step": first_step,
        "usage": read_jsonl(folder / "llm_usage.jsonl"),
    }


def screen_row(s: dict) -> list:
    return [
        s["run"], len(s["steps"]), s["nodes"], f"{s['found']}/{s['total']} ({s['found'] / max(s['total'], 1):.0%})",
        s["extra"], s["dup"], s["merged"], s["outside"], s["risky"], s["blocked"] or "-",
    ]


def cost_row(s: dict) -> list:
    steps, usage = len(s["steps"]), s["usage"]
    curve = "/".join(str(sum(1 for v in s["first_step"].values() if v <= c)) for c in CHECKPOINTS)
    if not usage:
        return [s["run"], "-", "-", "-", "-", "-", "-", curve]
    tokens = sum((u.get("input_tokens") or 0) + (u.get("output_tokens") or 0) for u in usage)
    models = ", ".join(f"{model} {count}" for model, count in Counter(u.get("model") for u in usage).most_common())
    return [
        s["run"], len(usage), f"{len(usage) / max(steps, 1):.2f}", models,
        f"{sum(u.get('input_tokens') or 0 for u in usage):,} / {sum(u.get('output_tokens') or 0 for u in usage):,}",
        f"{tokens // max(s['found'], 1):,}", f"{sum(u.get('seconds') or 0 for u in usage):.0f}s", curve,
    ]


def markdown(header: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return "\n".join(lines + ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows])


def edge_sheet(s: dict, names: dict[str, str], count: int, out_dir: Path) -> Path | None:
    """M5용: 화면이 바뀐 간선을 count개(고정 시드) 골라 전후 캡처를 나란히 보여 주는 페이지."""
    edges, seen = [], set()
    for before, after, direct in transitions(s["steps"]):
        key = (before["screen_id"], before.get("selected_button"), after["screen_id"])
        if direct and key[0] != key[2] and before.get("frame") and after.get("frame") and key not in seen:
            seen.add(key)
            edges.append((before, after))
    if not edges:
        return None
    picked = random.Random(0).sample(edges, min(count, len(edges)))

    def cell(step: dict) -> str:
        gt = s["main"][step["screen_id"]]
        uri = (s["folder"] / step["frame"]).resolve().as_uri()
        return f'<td><img src="{uri}" width="200"><br>{html.escape(gt)} {html.escape(names.get(gt, ""))}</td>'

    rows = "".join(
        f"<tr><td>{n}</td>{cell(before)}<td>→ {html.escape(str(before.get('selected_button')))} →</td>{cell(after)}</tr>"
        for n, (before, after) in enumerate(picked, 1)
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{s['run']}.html"
    path.write_text(
        '<meta charset="utf-8"><title>간선 확인</title>'
        f"<h3>{html.escape(s['run'])}: 간선 {len(picked)}/{len(edges)}개</h3>"
        "<p>왼쪽 화면에서 가운데 버튼을 누르면 오른쪽 화면이 맞는지 보고, 틀린 번호를 적습니다. "
        "M5 = 1 - 틀린 수 / 고른 수.</p>"
        f'<table border="1" cellpadding="4">{rows}</table>',
        encoding="utf-8",
    )
    return path


def append_unlabeled(path: Path, s: dict) -> int:
    """라벨 없는 노드를 라벨 CSV 끝에 빈 gt_id로 추가합니다. 대표 이미지 칸에는 그 노드의 첫 캡처."""
    with path.open(encoding="utf-8-sig", newline="") as file:
        header = next(csv.reader(file))
    first_frame: dict[str, str] = {}
    for step in s["steps"]:
        if step.get("frame"):
            first_frame.setdefault(step["screen_id"], str((s["folder"] / step["frame"]).resolve()))
    with path.open("a", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\r\n")
        for node in s["unlabeled"]:
            row = {"run": s["run"], "node_id": node, "대표 이미지": first_frame.get(node, "")}
            writer.writerow([row.get(column, "") for column in header])
    return len(s["unlabeled"])


def main() -> None:
    parser = argparse.ArgumentParser(description="베이스라인 비교 채점(eval/README.md의 M1~M8)")
    parser.add_argument("game", help="ground_truth/<game>.csv의 이름. 예: dream_mania")
    parser.add_argument("runs", nargs="*", type=Path, help="run 폴더. 비우면 node_labels의 autodrive run")
    parser.add_argument("--edges", type=int, default=0, help="M5 간선 확인 페이지에 넣을 간선 수(0이면 안 만듦)")
    parser.add_argument("--add-unlabeled", action="store_true", help="라벨 없는 노드를 node_labels CSV 끝에 빈 gt_id로 추가")
    args = parser.parse_args()

    gt = read_csv(EVAL_DIR / "ground_truth" / f"{args.game}.csv")
    names = {row["gt_id"]: row["화면 이름"] for row in gt}
    labels = load_labels(args.game)
    runs = args.runs
    if not runs:  # 라벨에 있는 run 중 autodrive 폴더가 있는 것. UI-KOBE run은 폴더를 직접 넣습니다.
        runs = [EVAL_DIR.parent / "output" / args.game / "runs" / run / "navigation" for run in labels]
        skipped = [run_name(run) for run in runs if not (run / "journeys.jsonl").exists()]
        runs = [run for run in runs if run_name(run) not in skipped]
        if skipped:
            print(f"output/에 폴더가 없어 뺀 run(직접 넣으면 채점): {', '.join(skipped)}\n")
    scores = [score_run(run, gt, labels.get(run_name(run), {})) for run in runs]

    print(markdown(
        ["run", "스텝", "노드", "찾은 정답 화면(M1)", "추가 발견", "중복(M2)", "합쳐짐(M3)",
         "게임 밖(M4)", "위험 화면 진입(M7)", "가드가 막음"],
        [screen_row(s) for s in scores],
    ))
    print()
    print(markdown(
        ["run", "LLM 호출(M6)", "호출/스텝", "모델별", "입력/출력 토큰", "토큰/찾은 화면", "API 시간",
         "발견 곡선 " + "/".join(map(str, CHECKPOINTS)) + "스텝(M8)"],
        [cost_row(s) for s in scores],
    ))
    for s in scores:
        found = ", ".join(f"{g}@{step}" for g, step in sorted(s["first_step"].items(), key=lambda item: item[1]))
        print(f"\n[{s['run']}] 처음 찾은 스텝: {found or '없음'}")
        if s["unlabeled"] and args.add_unlabeled:
            added = append_unlabeled(EVAL_DIR / "node_labels" / f"{args.game}.csv", s)
            print(f"  라벨 없는 노드 {added}개를 node_labels/{args.game}.csv 끝에 추가했습니다. gt_id를 채우세요.")
        elif s["unlabeled"]:
            print(f"  라벨 없는 노드 {len(s['unlabeled'])}개(--add-unlabeled로 CSV에 추가): {', '.join(s['unlabeled'])}")
        if s["unknown"]:
            print(f"  판단 불가(?) 노드 {len(s['unknown'])}개: {', '.join(s['unknown'])}")
        if args.edges:
            page = edge_sheet(s, names, args.edges, EVAL_DIR / "edge_check")
            print(f"  간선 확인(M5): {page or '스텝 캡처(frame)가 있는 간선이 없음'}")


if __name__ == "__main__":
    main()
