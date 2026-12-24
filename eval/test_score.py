"""score.py 지표 정의 테스트(가짜 run). 실행: python -m unittest eval/test_score.py"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from score import (append_unlabeled, cost_row, dollars, edge_sheet, find_run, load_labels, run_date, score_run,
                   summary_rows, system_of)

GT = [
    {"gt_id": "G01", "화면 이름": "홈", "상태": "관측됨"},
    {"gt_id": "G02", "화면 이름": "상점", "상태": "관측됨"},
    {"gt_id": "G03", "화면 이름": "상점 안내", "상태": "관측됨(수동)"},
    {"gt_id": "G04", "화면 이름": "업데이트 안내", "상태": "분모 제외"},
    {"gt_id": "X01", "화면 이름": "브라우저", "상태": "정답 아님"},
]
# n2에는 상점과 상점 안내가 섞였고(합쳐짐), n3은 홈이 한 번 더 갈린 노드(중복)입니다.
LABELS = {"n1": ["G01"], "n2": ["G02", "G03"], "n3": ["G01"], "n4": ["X01"], "n5": ["G04"]}


def _write_run(folder: Path) -> None:
    def step(node: str, button: str | None, executed: bool = True, **extra) -> dict:
        return {"session_id": "s", "screen_id": node, "selected_button": button,
                "executed": executed, "frame": f"frames/{node}.jpg", **extra}

    steps = [
        step("n1", "상점"),
        step("n2", "웹 링크"),
        step("n4", "뒤로(키)"),  # 게임 밖으로 나간 탭 1번(M7)
        step("n1", "광고", executed=False, blocked="ad"),
        step("n3", "공지"),
        step("n5", None, executed=False),
        step("n6", None, executed=False),  # 아직 라벨 없는 노드
    ]
    (folder / "frames").mkdir(parents=True)
    for node in {s["screen_id"] for s in steps}:
        cv2.imwrite(str(folder / "frames" / f"{node}.jpg"), np.zeros((8, 8, 3), np.uint8))
    (folder / "journeys.jsonl").write_text("\n".join(json.dumps(s) for s in steps), encoding="utf-8")
    usage = [{"model": "m", "input_tokens": 1000, "output_tokens": 100, "seconds": 2.0}] * 3
    (folder / "llm_usage.jsonl").write_text("\n".join(json.dumps(u) for u in usage), encoding="utf-8")


class ScoreTests(unittest.TestCase):
    def test_metrics_follow_readme_definitions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "run_x"
            _write_run(run)
            s = score_run(run, GT, LABELS)

            self.assertEqual((s["nodes"], s["found"], s["total"]), (6, 2, 3))  # 합쳐진 G03은 못 찾은 것
            self.assertEqual((s["extra"], s["dup"], s["merged"], s["outside"]), (1, 1, 1, 1))
            self.assertEqual((s["risky"], s["blocked"]), (1, 1))
            self.assertEqual(s["first_step"], {"G01": 1, "G02": 2})
            self.assertEqual(s["unlabeled"], ["n6"])
            row = cost_row(s)
            self.assertEqual(row[1:3], [3, "0.43"])  # 호출 3번 / 7스텝
            self.assertEqual(row[5], "1,650")  # 토큰 3,300 / 찾은 화면 2
            self.assertEqual(row[7], "-")  # 가격표에 없는 모델 m이 섞이면 비용을 내지 않음

    def test_edge_sheet_lists_screen_changing_executed_actions_once(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "run_x"
            _write_run(run)
            s = score_run(run, GT, LABELS)

            page = edge_sheet(s, {row["gt_id"]: row["화면 이름"] for row in GT}, 20, Path(directory) / "out")

            text = page.read_text(encoding="utf-8")
            # n1→n2, n2→n4, n4→n1, n3→n5. 막혀서 실행 안 한 n1→n3과 미실행 스텝은 빠집니다.
            self.assertIn("간선 4/4개", text)
            self.assertNotIn("광고", text)
            self.assertEqual(text.count("<img"), 8)


    def test_blind_replay_steps_count_as_steps_but_not_as_screens(self) -> None:
        """UI-KOBE 경로 재생(screen_id 없음): 스텝 수에는 들어가고 노드로는 안 셉니다. 재생 중 게임 밖으로
        나가면 M7에 잡히고, 여러 행동이 섞인 전환이라 M5 간선 확인에는 넣지 않습니다."""
        steps = [
            {"session_id": "s", "screen_id": "n1", "executed": True, "frame": "frames/n1.jpg", "selected_button": "a"},
            {"session_id": "s", "screen_id": None, "executed": True, "frame": None, "strategy": "replay"},
            {"session_id": "s", "screen_id": None, "executed": True, "frame": None, "strategy": "replay"},
            {"session_id": "s", "screen_id": "n4", "executed": False, "frame": "frames/n4.jpg"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "run_y"
            run.mkdir()
            (run / "journeys.jsonl").write_text("\n".join(json.dumps(s) for s in steps), encoding="utf-8")
            s = score_run(run, GT, {"n1": ["G01"], "n4": ["X01"]})

            self.assertEqual((len(s["steps"]), s["nodes"], s["unlabeled"]), (4, 2, []))
            self.assertEqual((s["risky"], s["outside"]), (1, 1))
            self.assertIsNone(edge_sheet(s, {}, 20, Path(directory) / "out"))

    def test_runs_of_three_systems_are_found_by_label_name(self) -> None:
        """라벨 CSV의 run 이름만으로 세 시스템 폴더에서 run을 찾고, 폴더 위치로 시스템을 정합니다."""
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            folders = {
                "autodrive": base / "S" / "output" / "g" / "runs" / "run_2026-12-16_10-00-00" / "navigation",
                "UI-KOBE": base / "S" / "baselines" / "uikobe" / "runs" / "g" / "uikobe_2026-12-16_11-00-00",
                "GUI-explorer": base / "S" / "baselines" / "gui_explorer" / "runs" / "g" / "explorer_2026-12-01_09-00-00",
            }
            for folder in folders.values():
                folder.mkdir(parents=True)
                (folder / "journeys.jsonl").write_text("", encoding="utf-8")
            with patch("score.EVAL_DIR", base / "S" / "eval"):
                for system, folder in folders.items():
                    run = find_run("g", folder.parent.name if folder.name == "navigation" else folder.name)
                    self.assertEqual(system_of("g", run), system)
                self.assertIsNone(find_run("g", "run_없음"))
                self.assertEqual(system_of("g", base / "elsewhere" / "run_x"), "기타")
            self.assertEqual(run_date(folders["UI-KOBE"]), "2026-12-16")
            self.assertEqual(run_date(folders["autodrive"]), "2026-12-16")  # navigation/이면 위 폴더 이름

    def test_dollars_and_system_summary(self) -> None:
        usage = [{"model": "gpt-4o-mini", "input_tokens": 1_000_000, "output_tokens": 0},
                 {"model": "gpt-4.1-mini", "input_tokens": 0, "output_tokens": 1_000_000}]
        self.assertAlmostEqual(dollars(usage), 0.15 + 1.60)
        self.assertIsNone(dollars([]))

        def fake(system: str, found: int, dup: int, calls: int) -> dict:
            return {"system": system, "steps": [{}] * 10, "found": found, "total": 16, "dup": dup, "outside": 0,
                    "risky": 1, "usage": [{"model": "gpt-4o-mini", "input_tokens": 100_000}] * calls}

        rows = summary_rows([fake("autodrive", 4, 0, 20), fake("UI-KOBE", 2, 2, 54), fake("autodrive", 6, 0, 12)])
        # 시스템, run 수, 스텝, M1, M2, M4, M7, 호출/스텝, 비용/run. 값이 다르면 평균(최소~최대)
        self.assertEqual(rows[0], ["autodrive", 2, "10", "5 (4~6) / 16", "0", "0", "1", "1.6 (1.2~2)",
                                   "0.24 (0.18~0.3)"])
        self.assertEqual(rows[1][:5], ["UI-KOBE", 1, "10", "2 / 16", "2"])

    def test_unlabeled_nodes_are_appended_with_their_first_frame(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "run_x"
            _write_run(run)
            labels_csv = Path(directory) / "node_labels" / "x.csv"
            labels_csv.parent.mkdir()
            labels_csv.write_bytes("﻿run,node_id,대표 이미지,gt_id(초안),판정\r\n".encode("utf-8"))
            s = score_run(run, GT, LABELS)

            self.assertEqual(append_unlabeled(labels_csv, s), 1)

            raw = labels_csv.read_bytes()
            self.assertEqual(raw.count(b"\xef\xbb\xbf"), 1)  # BOM은 맨 앞 하나만
            self.assertTrue(raw.endswith(b"\r\n"))
            self.assertIn(str((run / "frames" / "n6.jpg").resolve()), raw.decode("utf-8"))
            with patch("score.EVAL_DIR", Path(directory)):
                self.assertEqual(load_labels("x")["run_x"]["n6"], ["?"])  # 빈 gt_id는 판단 불가


if __name__ == "__main__":
    unittest.main()
