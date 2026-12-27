"""세 시스템 공통 구조도: run마다 정답 라벨로 묶은 화면 지도(Mermaid)와 화면 목록을 md 하나로 만듭니다.

autodrive의 game_survey_report.md는 autodrive 전용 기록(화면 조사·그래프·원장)을 읽어서 베이스라인 run에는
쓸 수 없습니다. 이 보고서는 세 시스템이 모두 남기는 journeys.jsonl과 node_labels(gt_id)만 씁니다.
같은 정답 화면에 붙은 노드는 한 칸으로 묶고 노드 수를 적습니다(쪼개짐이 보이도록). LLM 호출 없음.

사용법(SugarCrushSoda_GA 폴더에서):
    python eval/structure_report.py dream_mania --since 2026-12-16 --out eval/results/구조도_dream_mania.md
"""

from __future__ import annotations

import argparse
import os
import re
from collections import Counter
from pathlib import Path

from score import (
    EVAL_DIR, find_run, is_risky, load_labels, log_dir, read_csv, read_jsonl, run_date, system_of, transitions,
)

SYSTEM_ORDER = ("autodrive", "UI-KOBE", "GUI-explorer", "VLM-only")


def button_text(step: dict) -> str:
    """행동 이름을 짧게. GX는 'click #34 | 이유…'라 이유를 뺍니다."""
    text = str(step.get("selected_button") or step.get("strategy") or "?").split(" | ")[0]
    text = re.sub(r'["\[\]{}()<>|#]', " ", text).strip()
    return text[:24] + ("…" if len(text) > 24 else "")


def run_structure(run: Path, labels: dict[str, list[str]]) -> dict:
    steps = read_jsonl(log_dir(run) / "journeys.jsonl")
    label = {node: ids[0] for node, ids in labels.items()}
    screens: dict[str, dict] = {}  # 정답 라벨 → 노드·방문·처음 스텝·대표 캡처
    for index, step in enumerate(steps, 1):
        node = step.get("screen_id")
        if not node:
            continue
        screen = screens.setdefault(label.get(node, "?"), {"nodes": set(), "visits": 0, "first": index, "frame": None})
        screen["nodes"].add(node)
        screen["visits"] += 1
        screen["frame"] = screen["frame"] or step.get("frame")
    edges: Counter = Counter()  # (앞 라벨, 뒤 라벨) → 횟수
    buttons: dict[tuple, Counter] = {}
    for before, after, _ in transitions(steps):
        key = (label.get(before["screen_id"], "?"), label.get(after["screen_id"], "?"))
        if key[0] != key[1]:
            edges[key] += 1
            buttons.setdefault(key, Counter())[button_text(before)] += 1
    return {"steps": len(steps), "screens": screens, "edges": edges, "buttons": buttons, "folder": log_dir(run)}


def mermaid(s: dict, names: dict[str, str]) -> list[str]:
    node_id = {gt: f"n{i}" for i, gt in enumerate(s["screens"])}
    lines = ["```mermaid", "flowchart LR"]
    for gt, screen in s["screens"].items():
        count = len(screen["nodes"])
        text = f"{gt} {names.get(gt, '')}".strip().replace('"', "'") + (f" ×{count}" if count > 1 else "")
        lines.append(f'  {node_id[gt]}["{text}"]')
        if is_risky(gt):
            lines.append(f"  style {node_id[gt]} fill:#f8d0d0")
        elif gt == "?" or gt.startswith("N-"):
            lines.append(f"  style {node_id[gt]} fill:#eeeeee")
    for (a, b), count in s["edges"].items():
        top = s["buttons"][(a, b)].most_common(1)[0][0]
        lines.append(f'  {node_id[a]} -->|"{top}' + (f" ×{count}" if count > 1 else "") + f'"| {node_id[b]}')
    return lines + ["```"]


def screen_table(s: dict, names: dict[str, str], out_dir: Path) -> list[str]:
    lines = ["| 정답 화면 | 이름 | 노드 수 | 머문 스텝 | 처음 본 스텝 | 대표 캡처 |", "|---|---|---|---|---|---|"]
    for gt, screen in sorted(s["screens"].items(), key=lambda item: item[1]["first"]):
        frame = screen["frame"]
        link = f"[보기]({Path(os.path.relpath(s['folder'] / frame, out_dir)).as_posix()})" if frame else "-"
        name = names.get(gt) or gt.removeprefix("N-")
        lines.append(f"| {gt} | {name} | {len(screen['nodes'])} | {screen['visits']} | {screen['first']} | {link} |")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description="세 시스템 공통 구조도(정답 라벨로 묶은 화면 지도)")
    parser.add_argument("game", help="예: dream_mania")
    parser.add_argument("--since", default="", help="이 날짜(YYYY-MM-DD) 이후 run만")
    parser.add_argument("--out", type=Path, required=True, help="md 파일 경로")
    args = parser.parse_args()

    gt_rows = read_csv(EVAL_DIR / "ground_truth" / f"{args.game}.csv")
    names = {row["gt_id"]: row["화면 이름"] for row in gt_rows}
    counted = [row["gt_id"] for row in gt_rows if row["상태"] in ("관측됨", "관측됨(수동)")]
    labels = load_labels(args.game)
    runs = [(run, folder) for run in labels if (folder := find_run(args.game, run)) and run_date(folder) >= args.since]
    runs.sort(key=lambda item: (SYSTEM_ORDER.index(system_of(args.game, item[1])), item[0]))
    out_dir = args.out.resolve().parent

    lines = [f"# {args.game} 구조도 (세 시스템 공통)" + (f", {args.since} 이후 run" if args.since else ""), "",
             "정답 라벨(node_labels의 gt_id)이 같은 노드는 한 칸으로 묶었습니다. ×N은 그 화면에 붙은 노드 수(쪼개짐), "
             "화살표 글자는 가장 많이 누른 버튼과 횟수입니다. 빨강은 게임 밖·플레이, 회색은 정답 목록 밖(N-…)·판단 불가(?).", ""]
    found_any: set[str] = set()
    for run, folder in runs:
        s = run_structure(folder, labels[run])
        found = [gt for gt in counted if gt in s["screens"]]
        found_any.update(found)
        lines += [f"## {system_of(args.game, folder)}: {run}", "",
                  f"- 스텝 {s['steps']}, 노드 {sum(len(x['nodes']) for x in s['screens'].values())}, "
                  f"찾은 정답 화면 {len(found)}/{len(counted)}", ""]
        lines += mermaid(s, names) + [""] + screen_table(s, names, out_dir) + [""]
    missed = [f"{gt} {names[gt]}" for gt in counted if gt not in found_any]
    lines += ["## 아무 run도 못 찾은 정답 화면", "", *(f"- {item}" for item in missed or ["없음"]), ""]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(f"저장: {args.out} (run {len(runs)}개)")


if __name__ == "__main__":
    main()
