"""VLM 단독 에이전트: 지금 화면과 "안 가 본 화면을 찾아라"라는 지시만 보고 다음 행동을 고릅니다.

그래프, 사전지식, 버튼 확대 재확인이 없습니다. 기록(Recorder)과 막기 규칙(blocked_reason)은 GUI-explorer 어댑터의 것을,
캡처·탭·뒤로는 baselines/ld_device.py를 그대로 씁니다. LLM 호출은 ask 함수로 받습니다(run_vlm.py).
"""

from __future__ import annotations

import re
import time
from collections import deque
from typing import Literal

from pydantic import BaseModel

from adapter import BLOCKED_WHY, blocked_reason
from models import coord_rule, coord_size, to_pixels

LAUNCH_WAIT = 15  # 게임을 다시 켠 뒤 기다리는 시간(초). GUI-explorer 어댑터와 같습니다
SWIPE_SECONDS = 0.5

SYSTEM_PROMPT = "너는 모바일 게임의 화면을 둘러보는 에이전트다. 화면을 보고 다음 행동 하나를 고른다."


class Decision(BaseModel):
    reason: str = ""
    action: Literal["tap", "swipe", "back"]
    target: str = ""
    x: float | None = None
    y: float | None = None
    x2: float | None = None
    y2: float | None = None


def build_prompt(model: str, width: int, height: int, past=()) -> str:
    max_x, max_y = coord_size(model, width, height)
    prompt = f"""이 게임에서 아직 안 가 본 화면을 찾아라. 이미지는 지금 화면이다(가로 {width}px, 세로 {height}px).

행동:
- tap: (x, y)를 누른다.
- swipe: (x, y)에서 (x2, y2)로 민다.
- back: 안드로이드 뒤로 버튼을 누른다.

쓰지 않는 좌표는 null로 둔다. 좌표는 이미지 기준 {coord_rule(model)}이다(0 <= x <= {max_x}, 0 <= y <= {max_y}).
target에는 누를 곳에 보이는 글자만 그대로 적고, 글자가 없으면 무엇인지 짧게 적는다. reason에는 이유를 한 문장으로 적는다.

하지 않을 것: 레벨 플레이 시작, 구매와 재화 사용, 게임 밖으로 나가기(공유, 초대, 광고), 다른 사람에게 닿는 행동.
"""
    if past:
        prompt += "\n지금까지 한 행동(오래된 것부터):\n" + "\n".join(f"- {line}" for line in past) + "\n"
    return prompt


def points(decision: Decision, model: str, width: int, height: int) -> list[float] | None:
    """누를 좌표를 화면 비율(0~1)로. 빠졌거나 화면 밖이면 None."""
    pairs = {"tap": [(decision.x, decision.y)], "back": [],
             "swipe": [(decision.x, decision.y), (decision.x2, decision.y2)]}[decision.action]
    ratios = []
    for x, y in pairs:
        if x is None or y is None:
            return None
        pixel_x, pixel_y = to_pixels(model, x, y, width, height)
        ratios += [pixel_x / width, pixel_y / height]
    return ratios if all(0 <= ratio <= 1 for ratio in ratios) else None


def explore(ld, ask, recorder, profile, *, model: str, dry_run: bool, history: int = 0) -> None:
    """스텝 예산을 다 쓸 때까지(BudgetExhausted) 돕니다. ask(prompt, image)는 Decision, 답을 못 읽으면 None을 돌려줍니다."""
    game = recorder.game_package
    past: deque[str] = deque(maxlen=history)
    was_outside = False
    while True:
        recorder.check_budget()
        image = ld.grab()
        package = ld.focus()[0] or game

        if package != game:  # 게임 밖에서는 모델에게 묻지 않고 뒤로, 그래도 밖이면 다시 켬(UI-KOBE와 같은 순서)
            name = "relaunch" if was_outside else "back"
            recorder.log_step(name, executed=not dry_run, strategy="outside", image=image, package=package)
            if not dry_run:
                if was_outside:
                    ld.launch(game)
                    time.sleep(LAUNCH_WAIT)
                else:
                    ld.back()
                    ld.settle(image)
            was_outside = True
            continue
        was_outside = False

        height, width = image.shape[:2]
        decision = ask(build_prompt(model, width, height, past), image)
        if decision is None:
            recorder.log_step("invalid", executed=False, strategy="invalid", image=image, package=package)
            continue

        where = points(decision, model, width, height)
        name = decision.action if decision.action == "back" else f'{decision.action} "{decision.target}"'
        # target은 버튼 이름이라 전체를 봅니다. 따옴표가 있으면 blocked_reason이 그 안만 보므로 뗍니다.
        label = re.sub(r"[\"'“”‘’]", " ", decision.target)
        blocked = blocked_reason(label, profile) if decision.action != "back" else None
        strategy = "guard" if blocked else "off_screen" if where is None else "explore"
        acting = strategy == "explore"
        recorder.reason = decision.reason
        # 누르기 전에 기록합니다(LdDevice가 발송 버튼을 막으면 이 줄에 표시).
        recorder.log_step(name, executed=acting and not dry_run, strategy=strategy, image=image, package=package,
                          blocked=blocked)
        note = f" (실행 안 됨: {BLOCKED_WHY[blocked]})" if blocked else "" if acting else " (실행 안 됨: 좌표가 화면 밖)"
        past.append(name + note)
        print(f"[VLM] {recorder.steps}/{recorder.budget} {name}{note}")
        if not acting or dry_run:
            continue
        if decision.action == "tap":
            ld.tap(*where)
        elif decision.action == "swipe":
            ld.swipe(*where, SWIPE_SECONDS)
        else:
            ld.back()
        ld.settle(image)
