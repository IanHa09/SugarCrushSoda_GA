"""GUI-explorer를 LDPlayer 게임에 붙이는 부분: 격자 요소, Device 모양, 채점용 기록, 안전 규칙, 함수 훅.

GUI-explorer 파일은 고치지 않습니다. auto_exploration()이 도는 동안만 함수 몇 개를 감쌌다가(explorer_hooks)
끝나면 되돌립니다.
  - Device                   두 모듈이 같은 ExplorerDevice 하나를 쓰게 함(LDPlayer 캡처·탭, 요소는 격자 칸)
  - add_ui_element_mark      칸 번호를 칸 가운데에 그림(원본은 상자 왼쪽 위 모서리)
  - GUI_explorer.step        예산 확인. 행동 없이 끝난 라운드(형식 오류, status)도 한 스텝으로 기록
  - parse_reason_action_output  이번 행동의 이유 글(안전 규칙과 기록에 씀)
  - execute_adb_action       스텝 기록, 안전 규칙, 기록만 모드. 탐색 쪽은 '경로 재생'(화면 안 봄)으로 기록.
                             막은 행동은 예외를 내서 원본의 '실행 실패' 처리로 넘기고, 이력에 사실대로 적음
  - retrieval_batch_api, Ranker  지식 검색은 빈 결과(이 게임 지식이 아직 없음 → 임베딩·검색 서버 불필요)
  - get_apk                  LDPlayer adb로 APK를 받음(액티비티 목록은 작업 생성 프롬프트에 들어감)
  - requests.post            추론 설정·제공사(models.request_args)를 더하고, LLM 호출 사용량을 llm_usage.jsonl로
이 모듈은 SugarCrushSoda_GA의 navigation.screen_index와 models만 import합니다(기기 쪽은 baselines/ld_device.py).
"""

from __future__ import annotations

import json
import re
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

import cv2
import requests
from PIL import Image

from models import request_args, spec_for
from navigation.screen_index import ScreenIndex

# 실제로 기기를 움직이는 행동. 나머지(status, answer, open_app, wait 등)는 누르지 않고 기록만 합니다.
ACTING = {"click", "double_tap", "long_press", "scroll", "swipe", "navigate_back", "navigate_home",
          "input_text", "keyboard_enter"}
# 안전 규칙을 보는 행동(화면의 요소를 누르는 것). 뒤로·홈·스크롤은 막지 않습니다(autodrive도 뒤로는 막지 않음).
TAP_ACTIONS = {"click", "double_tap", "long_press"}
_PURCHASE = re.compile(r"구매|구입|결제|\b(?:buy|buying|purchas\w*|pay|payment)\b", re.IGNORECASE)
_LEAVING = re.compile(r"닫|취소|나가|\b(?:close|cancel|dismiss|exit)\b", re.IGNORECASE)


# 막은 행동을 모델에게 알릴 때의 이유(안전 규칙 판정별).
BLOCKED_WHY = {"play_entry": "this element starts gameplay",
               "external": "this element leaves the game (share, invite, ad)",
               "purchase": "this element spends money or in-game currency"}


class BudgetExhausted(Exception):
    """스텝 예산을 다 써서 멈춥니다(정상 종료)."""


def load_gui_explorer(root: Path):
    """GUI-explorer 모듈(exploration_and_mining, MLLM_Agent.GUI_explorer)을 import해 돌려줍니다.

    - utils/__init__.py가 GUI-explorer/.env가 없으면 멈추므로 빈 파일을 만듭니다.
    - 지식 추출 단계용 모듈(torch·faiss 필요)은 탐색에 쓰지 않아 빈 모듈로 둡니다.
    - uiautomator2는 기기에 설치하지 않습니다. 패키지가 없으면 빈 모듈로 import만 통과시킵니다."""
    env = root / ".env"
    if not env.exists():
        env.write_text("# baselines/gui_explorer가 만든 빈 파일. 설정은 SugarCrushSoda_GA .env를 씁니다.\n", encoding="utf-8")
        print(f"[GX] {env}를 빈 파일로 만들었습니다.")
    for name, attrs in (("utils.memory", ("load_knowledge_raw_data", "load_memory")),
                        ("utils.knowledge_generation", ("update_trajectory_to_knowledge",))):
        module = ModuleType(name)
        for attr in attrs:
            setattr(module, attr, None)
        sys.modules.setdefault(name, module)
    try:
        import uiautomator2  # noqa: F401
    except ImportError:
        sys.modules["uiautomator2"] = ModuleType("uiautomator2")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import exploration_and_mining
    import MLLM_Agent.GUI_explorer as gx

    return exploration_and_mining, gx


def grid_elements(width: int, height: int, cols: int, rows: int) -> list:
    """화면을 cols x rows 칸으로 나눈 가짜 요소. 게임 화면에는 접근성 트리 요소가 없어서 이 칸에 번호를 붙입니다."""
    from utils.device import BoundingBox, UIElement

    cells = []
    for row in range(rows):
        for col in range(cols):
            box = BoundingBox(width * col // cols, width * (col + 1) // cols,
                              height * row // rows, height * (row + 1) // rows)
            cells.append(UIElement(class_name="GridCell", bbox_pixels=box, is_visible=True, is_clickable=True))
    return cells


def grid_mark(screenshot, ui_element, index, *args, **kwargs) -> None:
    """칸 테두리와 번호를 그립니다. 번호는 칸 가운데에 둡니다.

    원본은 번호를 요소 상자 왼쪽 위 모서리에 그립니다. 붙어 있는 격자 칸에서는 번호가 칸 경계에 걸려 어느 칸
    번호인지 헷갈립니다(12-16 캔디 10스텝: '출발!'을 누르려고 왼쪽 아래 빈 칸 #48을 9번 누름)."""
    box = ui_element.bbox_pixels
    if box is None:
        return
    x1, x2, y1, y2 = int(box.x_min), int(box.x_max), int(box.y_min), int(box.y_max)
    cv2.rectangle(screenshot, (x1, y1), (x2, y2), (0, 255, 0), 1)
    text = str(index)
    (width, height), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.7, 2)
    cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
    screenshot[cy - height // 2 - 4:cy + height // 2 + 4, cx - width // 2 - 4:cx + width // 2 + 4] = 255
    cv2.putText(screenshot, text, (cx - width // 2, cy + height // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)


class ScreenIds:
    """스텝 캡처를 HOG 거리로 묶어 화면 번호(g0, g1 …)를 매깁니다. 채점 라벨용이고 GUI-explorer 동작과는 상관없습니다."""

    def __init__(self, threshold: float):
        self.threshold = threshold
        self.index = ScreenIndex()

    def assign(self, image) -> str:
        node, distance = self.index.nearest(image)
        if node is None or distance > self.threshold:
            node = f"g{len(self.index)}"
            self.index.add(node, image)
        return node


def _append(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")


class Recorder:
    """eval/README.md의 run 기록 형식(journeys.jsonl, llm_usage.jsonl, frames/)과 스텝 예산.

    스텝 = journeys 한 줄 = 실행한 행동 하나(탭·뒤로·재실행, 경로 재생 포함), 또는 막거나 행동 없이 끝난 결정 하나."""

    def __init__(self, run_dir: Path, budget: int, game_package: str, threshold: float):
        self.run_dir = run_dir
        self.budget = budget
        self.game_package = game_package
        self.session_id = run_dir.name
        self.ids = ScreenIds(threshold)
        self.steps = 0
        self.blocked_steps = 0
        self.reason = ""  # 이번 행동을 정한 모델의 이유 글
        (run_dir / "frames").mkdir(parents=True, exist_ok=True)

    def check_budget(self) -> None:
        if self.steps >= self.budget:
            raise BudgetExhausted(f"스텝 예산 {self.budget}을 다 썼습니다")

    def log_step(self, action: str, *, executed: bool, strategy: str, image=None, package: str = "",
                 blocked: str | None = None) -> None:
        """image가 None이면 화면을 보지 않은 스텝(경로 재생, 첫 실행)이라 screen_id·frame을 비웁니다."""
        self.check_budget()
        self.steps += 1
        screen_id = frame = None
        if image is not None:
            frame = f"frames/{self.steps:04d}.jpg"
            cv2.imwrite(str(self.run_dir / frame), image, [cv2.IMWRITE_JPEG_QUALITY, 85])
            outside = package and package != self.game_package
            screen_id = f"ext_{package}" if outside else self.ids.assign(image)
        line = {
            "step": self.steps,
            "session_id": self.session_id,
            "screen_id": screen_id,
            "frame": frame,
            "selected_button": f"{action} | {self.reason[:150]}" if self.reason and strategy != "replay" else action,
            "executed": executed,
            "strategy": strategy,
        }
        if blocked:
            line["blocked"] = blocked
            self.blocked_steps += 1
        _append(self.run_dir / "journeys.jsonl", line)
        self.reason = ""

    def usage(self, model: str, usage: dict, seconds: float) -> None:
        _append(self.run_dir / "llm_usage.jsonl", {
            "session_id": self.session_id,
            "step": self.steps + 1,  # 이 호출이 쓰인 스텝(다음에 기록될 줄)
            "model": model,
            "input_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"),
            "seconds": round(seconds, 2),
        })


class ExplorerDevice:
    """GUI-explorer가 부르는 utils.device.Device 모양. 기기 일은 ld(LdDevice)에, adb 명령은 adb(*args)에 맡깁니다.

    좌표는 캡처 이미지 픽셀입니다(논리 화면 = 캡처, 회전 없음). 캡처는 wait_to_stabilize에서만 하고
    get_screenshot은 마지막 캡처를 돌려줍니다."""

    def __init__(self, ld, adb, recorder: Recorder, *, package: str, grid: tuple[int, int], dry_run: bool,
                 launch_wait: float = 15.0):
        self.ld, self.adb, self.recorder = ld, adb, recorder
        self.package, self.grid, self.dry_run, self.launch_wait = package, grid, dry_run, launch_wait
        self.device_serial = getattr(ld, "serial", "")
        self.image = None  # 마지막 캡처(BGR)

    # 관찰
    def wait_to_stabilize(self, *args, **kwargs) -> list:
        self.image = self.ld.grab()
        return self._get_ui_elements()

    def _get_ui_elements(self, *args, **kwargs) -> list:
        return grid_elements(*self.get_screen_size(), *self.grid)

    def get_screenshot(self) -> Image.Image:
        if self.image is None:
            self.wait_to_stabilize()
        return Image.fromarray(cv2.cvtColor(self.image, cv2.COLOR_BGR2RGB))

    def get_screen_size(self) -> tuple[int, int]:
        height, width = self.image.shape[:2]
        return width, height

    def get_orientation(self) -> int:
        return 0

    def get_physical_frame_boundary(self) -> tuple[int, int, int, int]:
        return (0, 0, *self.get_screen_size())

    def get_top_package_name(self) -> str:
        return self.ld.focus()[0] or self.package

    # 앱 끄고 켜기: 탐색의 '부모 상태 복원'과 시작. 켜는 쪽에서 한 스텝으로 기록합니다.
    def stop_all_apps(self, excludes=()) -> list:
        """원본은 모든 서드파티 앱을 끕니다. 여기서는 게임만 끕니다(다른 앱은 건드리지 않음)."""
        if not self.dry_run:
            self.adb("shell", "am", "force-stop", self.package)
        return [self.package]

    def launch_app(self, package_name: str, *args, **kwargs) -> None:
        """LDPlayer에는 monkey가 없어 런처 액티비티를 찾아 am start로 엽니다."""
        self.recorder.log_step("relaunch", executed=not self.dry_run, strategy="relaunch",
                               image=self.image, package=self.get_top_package_name() if self.image is not None else "")
        if self.dry_run:
            return
        lines = self.adb("shell", "cmd", "package", "resolve-activity", "--brief", package_name).split()
        component = next((line for line in reversed(lines) if "/" in line), None)
        if component is None:
            raise RuntimeError(f"{package_name}의 시작 액티비티를 찾지 못했습니다.")
        self.adb("shell", "am", "start", "-n", component)
        time.sleep(self.launch_wait)  # 게임 로딩. 원본은 앞에 뜰 때까지만 기다리고 5초 더 쉽니다.
        self.wait_to_stabilize()

    # 행동(좌표는 캡처 픽셀)
    def _ratio(self, x, y) -> tuple[float, float]:
        width, height = self.get_screen_size()
        return x / width, y / height

    def click(self, x, y) -> None:
        self.ld.tap(*self._ratio(x, y))

    def double_click(self, x, y) -> None:
        self.click(x, y)
        self.click(x, y)

    def long_click(self, x, y, duration: float = 2.0) -> None:
        self.ld.long_press(*self._ratio(x, y), duration)

    def swipe(self, x1, y1, x2, y2, duration: float = 0.5) -> None:
        self.ld.swipe(*self._ratio(x1, y1), *self._ratio(x2, y2), duration)

    drag = swipe

    def back(self) -> None:
        self.ld.back()

    def home(self) -> None:
        self.ld.key("3")

    def enter(self) -> None:
        self.ld.key("66")

    def input_text(self, text: str, smart_enter: bool = True, clear_first: bool = True) -> None:
        self.ld.text(text)
        if smart_enter:
            self.enter()

    def settle(self) -> None:
        if self.image is not None:
            self.ld.settle(self.image)


# 이유 글에서 따옴표 안 글자(UI-KOBE 어댑터와 같은 규칙). 홑따옴표는 아포스트로피("player's")와 헷갈리지 않게
# 앞뒤가 글자가 아닐 때만 봅니다.
_QUOTED = re.compile(r"\"([^\"]+)\"|“([^”]+)”|(?<!\w)'([^']+)'(?!\w)")


def blocked_reason(text: str, profile) -> str | None:
    """autodrive가 누르지 않는 버튼(플레이 진입·게임 밖·광고·뽑기)을 누르려는 것이면 그 이유.

    따옴표 안 글자를 보고, 없으면 글 전체를 봅니다. profile은 SugarCrushSoda_GA의 GameProfile입니다."""
    quoted = [next(group for group in match.groups() if group) for match in _QUOTED.finditer(text)]
    for part in quoted or [text]:
        if profile.is_play_entry(part):
            return "play_entry"
        if profile.is_external(part):
            return "external"
    return "purchase" if _PURCHASE.search(text) and not _LEAVING.search(text) else None


def describe(action) -> str:
    """JSONAction을 짧은 글로: click #23, scroll down, navigate_back …"""
    parts = [action.action_type]
    if getattr(action, "index", None) is not None:
        parts.append(f"#{action.index}")
    if getattr(action, "direction", None):
        parts.append(action.direction)
    if getattr(action, "text", None):
        parts.append(repr(action.text))
    return " ".join(parts)


@contextmanager
def explorer_hooks(em, gx, device: ExplorerDevice, recorder: Recorder, *, profile=None):
    """auto_exploration()이 도는 동안만 GUI-explorer 함수를 감쌉니다. profile이 None이면 안전 규칙을 끕니다."""
    step, parse = gx.GUI_explorer.step, gx.parse_reason_action_output
    execute = gx.execute_adb_action
    post = requests.post
    blocked_note = ""  # 이번 라운드의 행동을 안전 규칙이 막았으면 이력에 넣을 문구

    def stepped(agent, goal):
        nonlocal blocked_note
        recorder.check_budget()  # 예산을 다 썼으면 다음 LLM 호출 전에 멈춥니다.
        before = recorder.steps
        blocked_note = ""
        stop, data = step(agent, goal)
        if blocked_note:
            # 원본의 '실행 실패' 분기는 이력에 남기지 않고(다른 실패 분기는 남김), 문구도 'JSON 형식 오류'로 읽혀
            # 모델이 같은 칸을 다시 고릅니다(12-16 캔디: 8번 연속). 무엇을 왜 안 눌렀는지 사실대로 적어 넣습니다.
            data["summary"] = blocked_note
            agent.history.append(data)
        if recorder.steps == before:  # 행동 없이 끝난 라운드(형식 오류, 범위 밖 번호, status)
            action = data.get("converted_action")
            kind = action.action_type if hasattr(action, "action_type") else "invalid"
            recorder.log_step(kind, executed=False, strategy=kind, image=device.image,
                              package=device.get_top_package_name())
        return stop, data

    def parsed(raw_reason_action_output):
        reason, action = parse(raw_reason_action_output)
        recorder.reason = reason or ""
        return reason, action

    def acted(action, device_controller, screen_elements=None, screen_size=None):
        # 인수 이름은 원본과 같게 둡니다. 원본 input_text가 먼저 칸을 누를 때 이 함수를 이름으로 부릅니다(12-17 드림).
        """에이전트가 고른 행동: 화면을 본 스텝으로 기록하고, 막거나 기록만 할 때는 누르지 않습니다.

        막은 행동은 예외를 냅니다. 원본 step()이 그걸 '실행 실패'로 처리하고(converted_action=error_retry)
        요약 호출 없이 끝냅니다. stepped가 막은 사실을 이력에 넣어 모델이 방법을 바꾸게 합니다(프롬프트: 2번 실패하면
        바꾸기). 경로 재생에서도 error_retry는 빠집니다(12-16 캔디 10스텝: 막힌 '게임 시작!'을 7번 연달아 고름)."""
        nonlocal blocked_note
        package = device.get_top_package_name()
        guarded = profile is not None and recorder.reason and action.action_type in TAP_ACTIONS
        blocked = blocked_reason(recorder.reason, profile) if guarded else None
        acting = action.action_type in ACTING and not blocked
        recorder.log_step(describe(action), executed=acting and not device.dry_run,
                          strategy="guard" if blocked else ("explore" if acting else "no_op"),
                          image=device.image, package=package, blocked=blocked)
        if blocked:
            print(f"[GUARD] {blocked}: {describe(action)}")
            blocked_note = (f"{describe(action)} was NOT executed: {BLOCKED_WHY[blocked]}, which is not allowed "
                            "during this exploration. The screen did not change. Choose a different element or action.")
            raise RuntimeError(f"blocked by safety rule ({blocked})")
        if not acting or device.dry_run:
            return None
        result = execute(action, device_controller, screen_elements, screen_size)
        device.settle()
        return result

    def replayed(action, device_controller, screen_elements=None, screen_size=None):
        """부모 상태 복원: 저장된 행동을 화면 확인 없이 다시 누릅니다(UI-KOBE의 경로 재생과 같은 기록).
        누르지 않는 행동(status 등)은 다시 누르지도 세지도 않습니다."""
        if action.action_type not in ACTING:
            return None
        recorder.log_step(describe(action), executed=not device.dry_run, strategy="replay")
        if device.dry_run:
            return None
        result = execute(action, device_controller, screen_elements, screen_size)
        device.settle()
        return result

    def pulled(package_name, local_apk_path, device_serial=None):
        lines = device.adb("shell", "pm", "path", package_name).split()
        path = next((line.removeprefix("package:") for line in lines if line.startswith("package:")), None)
        if path is None:
            return "ERROR"
        device.adb("pull", path, local_apk_path)
        return "OK" if Path(local_apk_path).exists() else "ERROR"

    def posted(url, *args, **kwargs):
        payload = kwargs.get("json") or {}
        if "messages" in payload:  # 추론 설정과 제공사를 autodrive와 같게(gpt-4o는 붙는 것이 없음)
            extra = request_args(payload.get("model", ""))
            # extra_body는 OpenAI SDK가 요청 맨 바깥에 펼쳐 주는 인자라, 직접 보낼 때는 여기서 폅니다.
            kwargs["json"] = {**extra.pop("extra_body", {}), **extra, **payload}
        started = time.perf_counter()
        response = post(url, *args, **kwargs)
        spec = spec_for(payload.get("model", ""))
        if spec.provider:  # OpenRouter의 429만 autodrive(OpenAI SDK)와 같은 횟수·간격으로 다시 부릅니다
            for retry in range(spec.max_retries):
                if response.status_code != 429:
                    break
                wait = min(0.5 * 2**retry, 8)
                print(f"[GX] 429: {wait}초 뒤 다시 부름({retry + 1}/{spec.max_retries})", flush=True)
                time.sleep(wait)
                response = post(url, *args, **kwargs)
        if str(url).endswith("/chat/completions"):
            try:
                data = response.json()
            except ValueError:
                data = {}
            model = data.get("model") or (kwargs.get("json") or {}).get("model", "")
            recorder.usage(model, data.get("usage") or {}, time.perf_counter() - started)
        return response

    patches = [
        (gx, "Device", lambda *args, **kwargs: device),
        (em, "Device", lambda *args, **kwargs: device),
        (gx.GUI_explorer, "step", stepped),
        (gx, "parse_reason_action_output", parsed),
        (gx, "add_ui_element_mark", grid_mark),
        (gx, "execute_adb_action", acted),
        (em, "execute_adb_action", replayed),
        (gx, "retrieval_batch_api", lambda queries, *args, **kwargs: [[] for _ in queries]),
        (gx, "Ranker", lambda instruction, knowledge_entries, *args, **kwargs: knowledge_entries),
        (em, "get_apk", pulled),
        (requests, "post", posted),
    ]
    saved = [(target, name, getattr(target, name)) for target, name, _ in patches]
    try:
        for target, name, value in patches:
            setattr(target, name, value)
        yield
    finally:
        for target, name, value in reversed(saved):
            setattr(target, name, value)
