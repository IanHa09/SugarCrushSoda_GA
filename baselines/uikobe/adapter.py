"""UI-KOBE를 LDPlayer에 붙이는 부분: AITK 모양 컨트롤러, 채점용 기록, 안전 규칙, UI-KOBE 함수 훅.

UI-KOBE 파일(ui_kobe/)은 고치지 않습니다. explore()가 도는 동안만 함수 몇 개를 감쌌다가(kobe_hooks)
끝나면 되돌립니다.
  - plan_next_action     예산 확인, 지시문 기록, 안전 규칙(막으면 행동 모델을 부르지 않음),
                         이 화면에서 막은 지시를 탐색 기록에 '실행 안 됨'으로 덧붙임
  - predict_next_action  막은 지시는 'blocked' 행동으로 바꾸고, wait도 한 스텝으로 기록
  - _parse_agent_response  원래 코드가 못 읽은 행동 답만 다시 읽음(reread_action)
  - audit_merge_nodes    합칠 화면을 묻는 답이 목록 모양이라 못 읽으면 원본의 "못 읽은 답"처럼 없음으로 봄
  - _tool_call_to_aitk   GPT 계열 좌표(축소 이미지의 픽셀)를 UI-KOBE가 기대하는 0~1000으로 변환
  - identify_state, merge_nodes, navigate_to_node  스텝마다 어느 노드였는지, 경로 재생 중인지
  - token_tracker.record LLM 호출 사용량을 llm_usage.jsonl로
  - subprocess(adb)      'adb ...' 명령을 LDPlayer adb·ADB_SERIAL로
이 모듈은 SugarCrushSoda_GA의 game_knowledge만 import합니다(기기 쪽은 ld_device.py).
"""

from __future__ import annotations

import base64
import json
import math
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import cv2

from game_knowledge import is_purchase

KEYCODES = {"home": "3", "enter": "66"}

# 막은 지시를 계획 모델에게 알릴 때의 이유(안전 규칙 판정별). GUI-explorer 어댑터의 BLOCKED_WHY와 같은 문구입니다.
BLOCKED_WHY = {"play_entry": "this element starts gameplay",
               "external": "this element leaves the game (share, invite, ad)",
               "purchase": "this element spends money or in-game currency"}


# Windows 파일 이름에 못 쓰는 글자. UI-KOBE는 노드 id(화면 설명에서 만듦)로 스크린샷 파일 이름을 짓는데
# 공백과 '/'만 바꿉니다(12-17 애니팡: 'timer at 00:03:42' → 저장 중 OSError로 3스텝에서 멈춤).
WINDOWS_BAD = re.compile(r'[<>:"\\|?*]')


def file_safe(text: str) -> str:
    return WINDOWS_BAD.sub("_", text)


def blocked_note(reason: str) -> str:
    """계획 프롬프트의 탐색 기록 줄('"지시" → led to: "..."')에 들어갈 결과 문구."""
    return (f"NOT executed: {BLOCKED_WHY[reason]}, which is not allowed during this exploration. "
            "The screen did not change. Choose a different element or action")


class BudgetExhausted(Exception):
    """스텝 예산을 다 써서 멈춥니다(정상 종료)."""


def node_key(node_id: str) -> str:
    """'s12_shop_screen' -> 's12'. UI-KOBE는 설명이 바뀌면 노드 이름을 바꾸지만 앞 번호는 그대로 둡니다."""
    prefix = node_id.split("_", 1)[0]
    return prefix if prefix[:1] == "s" and prefix[1:].isdigit() else node_id


def _append(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")


class Recorder:
    """eval/README.md의 run 기록 형식(journeys.jsonl, llm_usage.jsonl, frames/)과 스텝 예산.

    스텝 = journeys 한 줄 = 실행한 행동 하나(탭·뒤로·재실행, 경로 재생 포함), 또는 막거나 기다린 결정 하나."""

    def __init__(self, run_dir: Path, budget: int, game_package: str):
        self.run_dir = run_dir
        self.budget = budget
        self.game_package = game_package
        self.session_id = run_dir.name
        self.steps = 0
        self.blocked_steps = 0
        self.reread_steps = 0
        self.unread_audits = 0  # 못 읽어서 "합칠 화면 없음"으로 본 점검 답
        self.frames = 0
        self.node: str | None = None  # 지금 화면의 노드(UI-KOBE가 마지막으로 판정한 것)
        self.frame: str | None = None  # 지금 화면 캡처(run 폴더 기준 경로)
        self.blind = False  # 경로 재생 중: 화면을 보지 않고 누름
        self.instruction = ""  # 이번 행동을 정한 지시문
        self.blocked: str | None = None  # 안전 규칙이 막은 이유
        self.reread = False  # 이번 행동은 UI-KOBE가 못 읽은 답을 다시 읽은 것
        self.merged: dict[str, str] = {}  # UI-KOBE가 합친 노드: 없어진 키 -> 남은 키
        self.seconds: float | None = None  # 마지막 API 호출에 걸린 시간
        (run_dir / "frames").mkdir(parents=True, exist_ok=True)

    def observed(self, image, package: str) -> None:
        self.frames += 1
        self.frame = f"frames/{self.frames:04d}.jpg"
        cv2.imwrite(str(self.run_dir / self.frame), image, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if package and package != self.game_package:
            self.node = f"ext_{package}"  # UI-KOBE가 게임 밖 화면에 붙이는 노드 이름

    def identified(self, node_id: str) -> None:
        self.node = node_key(node_id)

    def check_budget(self) -> None:
        if self.steps >= self.budget:
            raise BudgetExhausted(f"스텝 예산 {self.budget}을 다 썼습니다")

    def log_step(self, action: dict, *, executed: bool, strategy: str) -> None:
        self.check_budget()
        self.steps += 1
        line = {
            "step": self.steps,
            "session_id": self.session_id,
            "screen_id": None if self.blind else self.node,
            "frame": None if self.blind else self.frame,
            "selected_button": self.instruction or action.get("action"),
            "action": action,
            "executed": executed,
            "strategy": "replay" if self.blind else strategy,
        }
        if self.blocked:
            line["blocked"] = self.blocked
            self.blocked_steps += 1
        if self.reread:
            line["reread"] = True
            self.reread_steps += 1
        _append(self.run_dir / "journeys.jsonl", line)
        self.instruction, self.blocked, self.reread = "", None, False

    def usage(self, call_type: str, model: str, usage) -> None:
        _append(self.run_dir / "llm_usage.jsonl", {
            "session_id": self.session_id,
            "step": self.steps + 1,  # 이 호출이 쓰인 스텝(다음에 기록될 줄)
            "label": call_type,
            "model": model,
            "input_tokens": getattr(usage, "prompt_tokens", None),
            "output_tokens": getattr(usage, "completion_tokens", None),
            "seconds": None if self.seconds is None else round(self.seconds, 2),
        })

    def finish(self) -> None:
        """UI-KOBE가 나중에 합친 노드는 남은 노드 키로 바꿔 journeys를 다시 씁니다(원래 키는 seen_as)."""
        path = self.run_dir / "journeys.jsonl"
        if not self.merged or not path.exists():
            return

        def final(key):
            while key in self.merged:
                key = self.merged[key]
            return key

        lines = []
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = json.loads(raw)
            if line["screen_id"] and final(line["screen_id"]) != line["screen_id"]:
                line["seen_as"], line["screen_id"] = line["screen_id"], final(line["screen_id"])
            lines.append(json.dumps(line, ensure_ascii=False))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class KobeController:
    """UI-KOBE가 부르는 AITK 컨트롤러 모양(get_state, exe_action, w, h, config). 기기 일은 device에 맡깁니다."""

    def __init__(self, device, recorder: Recorder, *, dry_run: bool):
        self.device = device
        self.recorder = recorder
        self.dry_run = dry_run
        self.w = self.h = 0
        self.config = {"device": {"udid": device.serial}}
        self._state: dict | None = None
        self._image = None
        self._repeat = False
        self._focus = ("", "")

    def get_state(self) -> dict:
        # 막은 행동 뒤에는 화면이 그대로이므로 같은 관찰을 돌려줍니다(UI-KOBE가 같은 화면을 다시 판정하지 않음).
        if self._repeat and self._state is not None:
            self._repeat = False
            return self._state
        image = self.device.grab()
        focus = self.device.focus()
        # 화면 전환 중이라 포커스를 못 읽으면 직전 앱으로 봅니다(빈 패키지면 UI-KOBE가 다른 앱 화면으로 셈).
        package, activity = self._focus = focus if focus[0] else self._focus
        self.h, self.w = image.shape[:2]
        png = cv2.imencode(".png", image)[1]
        self.recorder.observed(image, package)
        self._image = image
        self._state = {
            "screenshot": base64.b64encode(png.tobytes()).decode("ascii"),
            "activity": f"{package}/{activity}" if package else activity,
            "package": package,
        }
        return self._state

    def exe_action(self, action: dict) -> None:
        kind = action.get("action")
        if kind == "blocked":
            self.recorder.log_step(action, executed=False, strategy="guard")
            self._repeat = True
            return
        if not self._on_screen(action):
            # 기기의 adb input tap은 화면 밖 좌표를 무시합니다. autodrive 탭 함수는 예외를 내서 run 전체가
            # 멈추므로 여기서 누르지 않고 넘어갑니다(UI-KOBE는 같은 화면을 다시 봅니다).
            self.recorder.log_step(action, executed=False, strategy="off_screen")
            print(f"[KOBE] 화면 밖 좌표라 누르지 않습니다: {action}")
            return
        self.recorder.log_step(action, executed=not self.dry_run, strategy="explore")
        if self.dry_run:
            print(f"[DRY RUN] {action}")
            return
        w, h = max(self.w, 1), max(self.h, 1)
        if kind == "tap":
            self.device.tap(action["x"] / w, action["y"] / h)
        elif kind == "long_press":
            self.device.long_press(action["x"] / w, action["y"] / h, action.get("duration", 1000) / 1000)
        elif kind == "swipe":
            self.device.swipe(
                action["x1"] / w, action["y1"] / h, action["x2"] / w, action["y2"] / h,
                action.get("duration", 1000) / 1000,
            )
        elif kind == "back":
            self.device.back()
        elif kind in KEYCODES:
            self.device.key(KEYCODES[kind])
        elif kind == "type":
            self.device.text(action.get("text", ""))
        else:
            print(f"[KOBE] 처리하지 않는 행동이라 건너뜁니다: {action}")
        if self._image is not None:
            self.device.settle(self._image)

    def _on_screen(self, action: dict) -> bool:
        points = [(action.get(f"x{n}"), action.get(f"y{n}")) for n in ("", "1", "2")]
        return all(0 <= x <= self.w and 0 <= y <= self.h for x, y in points if x is not None and y is not None)


class AdbShim:
    """ui_kobe.kobe의 subprocess 자리에 넣습니다. 'adb ...'를 LDPlayer adb·ADB_SERIAL 명령으로 바꾸고,
    게임 다시 실행(monkey)은 한 스텝으로 기록하고 launch(package)로 켭니다(LDPlayer에는 monkey가 없음)."""

    DEVNULL = subprocess.DEVNULL
    PIPE = subprocess.PIPE

    def __init__(self, adb_command, recorder: Recorder, *, dry_run: bool, launch, run=subprocess.run):
        self.adb_command = adb_command  # (*args) -> 실행할 명령 목록
        self.recorder = recorder
        self.dry_run = dry_run
        self.launch = launch
        self.run_command = run

    def run(self, command, **kwargs):
        if kwargs.get("text") and "encoding" not in kwargs:
            # 인코딩을 안 주면 윈도우 기본(cp949)으로 읽다 adb 출력의 한글(UTF-8)에서 깨집니다(키보드 확인 dumpsys).
            kwargs = {**kwargs, "encoding": "utf-8", "errors": "replace"}
        if list(command[:1]) != ["adb"]:
            return self.run_command(command, **kwargs)
        args = list(command[1:])
        if args[:1] == ["-s"]:
            args = args[2:]
        if "monkey" in args:
            self.recorder.log_step({"action": "relaunch"}, executed=not self.dry_run, strategy="relaunch")
            if not self.dry_run:
                self.launch(args[args.index("-p") + 1])
            return subprocess.CompletedProcess(command, 0, "", "")
        return self.run_command(self.adb_command(*args), **kwargs)


# 지시문에서 따옴표 안 글자. UI-KOBE 계획 프롬프트(규칙 10)가 화면에 보이는 글자를 따옴표로 적게 합니다.
# 홑따옴표는 낱말 사이 아포스트로피("player's")와 헷갈리지 않게 앞뒤가 글자가 아닐 때만 봅니다.
_QUOTED = re.compile(r"\"([^\"]+)\"|“([^”]+)”|(?<!\w)'([^']+)'(?!\w)")
_ACTION = re.compile(r'"action"\s*:\s*"((?:[^"\\]|\\.)*)"')  # 지시를 JSON으로 답할 때의 지시 부분


def blocked_reason(instruction: str, profile) -> str | None:
    """autodrive가 누르지 않는 버튼(플레이 진입·게임 밖·광고·뽑기)을 누르라는 지시면 그 이유.

    profile은 SugarCrushSoda_GA의 GameProfile(장르 지식의 *_labels, 낱말 단위 일치)입니다.
    따옴표 안 글자를 보고, 없으면 지시문 전체를 봅니다('광고 팝업 닫기'처럼 따옴표 밖 낱말로 막지 않게).
    Qwen이 {"action": 지시, "description": 설명}으로 답하면 지시만 봅니다(12-27 드림: 설명 속 "플레이" 때문에
    X 닫기를 15번 막음)."""
    if action := _ACTION.search(instruction):
        instruction = action[1].replace('\\"', '"')
    quoted = [next(group for group in match.groups() if group) for match in _QUOTED.finditer(instruction)]
    for text in quoted or [instruction]:
        if profile.is_play_entry(text):
            return "play_entry"
        if profile.is_external(text):
            return "external"
    return "purchase" if is_purchase(instruction) else None


def pixel_to_norm(args: dict, screen_w: int, screen_h: int, max_pixels: int) -> dict:
    """GPT 계열 좌표를 UI-KOBE 형식으로 바꿉니다.

    UI-KOBE 행동 프롬프트는 '해상도 WxH(축소 이미지)'를 알려 주고, _tool_call_to_aitk는 0~1000 좌표(Qwen 방식)를
    기대합니다. GPT는 안내대로 축소 이미지의 픽셀 좌표를 내므로 그 크기로 나눠 0~1000으로 맞춥니다."""
    scale = min(1.0, math.sqrt(max_pixels / (screen_w * screen_h)))  # vlm_utils._resize_screenshot과 같은 계산
    width, height = int(screen_w * scale), int(screen_h * scale)
    if isinstance(args.get("arguments"), dict):
        args = {**args, **args["arguments"]}
    converted = {key: value for key, value in args.items() if key != "arguments"}
    for key in ("coordinate", "coordinate2"):
        point = converted.get(key)
        if isinstance(point, (list, tuple)) and len(point) >= 2:
            converted[key] = [point[0] / width * 1000, point[1] / height * 1000]
    return converted


# UI-KOBE의 계획 프롬프트에는 "앱이 영어가 아니면 곧바로 영어로 되돌려라"는 규칙이 있어, 한국어 게임에서 언어 설정을 찾느라
# 스텝을 씁니다(12-26 캔디 시험: 10스텝 중 3번). 모든 게임의 앱 이름 줄 아래에 이 문장을 더합니다.
KOREAN_APP = "This app's original language is Korean, so do not change its language.\n"
_PARAMETER = re.compile(r"<parameter=(\w+)>\s*(.*?)\s*</parameter>", re.DOTALL)


def reread_action(text: str) -> dict | None:
    """UI-KOBE가 읽지 못한 행동 답에서 행동을 모델이 쓴 그대로 꺼냅니다. 행동이 없거나 둘 이상이면 None.

    Qwen 3.8은 <tool_call>을 두 번 쓰거나 빠뜨리고, <parameter=action> 모양으로도 답합니다(12-26: 17번 중 9번)."""
    found, start = [], text.find("{")
    while start != -1:
        try:
            value, end = json.JSONDecoder().raw_decode(text, start)
        except json.JSONDecodeError:
            end = start + 1
        else:
            value = value.get("arguments", value)
            if isinstance(value, dict) and "action" in value:
                found.append(value)
        start = text.find("{", end)
    parameters = _PARAMETER.findall(text)
    if any(name == "action" for name, _ in parameters):
        try:
            found.append({name: value if name in ("action", "text") or value[:1] not in "[0123456789" else json.loads(value)
                          for name, value in parameters})
        except json.JSONDecodeError:
            return None
    actions = len(re.findall(r"""["=]action["']?\s*[:>]""", text))
    return found[0] if len(found) == actions == 1 else None


@contextmanager
def kobe_hooks(kobe, recorder: Recorder, *, profile=None, coords: str = "norm1000", shim: AdbShim | None = None,
               chat_args=lambda model: {}):
    """explore()가 도는 동안만 UI-KOBE 함수를 감쌉니다. profile이 None이면 안전 규칙을 끕니다.

    chat_args: 모델 이름을 받아 LLM 요청에 더할 인자를 돌려주는 함수(추론 설정, 제공사)."""
    import ui_kobe.kobe as kobe_module
    import ui_kobe.utils.graph_manager as graph_module
    import ui_kobe.utils.vlm_utils as vlm

    plan, predict = kobe_module.plan_next_action, kobe_module.predict_next_action
    to_aitk, record = vlm._tool_call_to_aitk, vlm.token_tracker.record
    parse, audit = vlm._parse_agent_response, graph_module.audit_merge_nodes
    identify, merge, navigate = kobe.graph.identify_state, kobe.graph.merge_nodes, kobe.navigate_to_node
    make_id, describe_id = kobe.graph._make_node_id, kobe.graph._sanitize_description_for_node_id

    refused: dict[str, dict[str, str]] = {}  # 노드 -> 이 화면에서 막은 지시 -> 이유

    def planned(*args, **kwargs):
        recorder.check_budget()  # 예산을 다 썼으면 다음 계획(LLM)을 부르기 전에 멈춥니다.
        node = recorder.node
        # 막은 행동은 늘 {'action': 'blocked'}라 UI-KOBE 그래프가 첫 지시 하나만 '같은 화면'으로 남깁니다(12-17 캔디:
        # '플레이'를 96번 반복). 막은 지시마다 실행 안 됐다는 사실만 탐색 기록에 덧붙입니다. 프롬프트는 그대로입니다.
        notes = [{"target_description": blocked_note(reason), "instructions": [text]}
                 for text, reason in refused.get(node, {}).items()]
        if notes:
            kwargs["explored_edges"] = [*kwargs.get("explored_edges", []), *notes]
        instruction = plan(*args, **kwargs)
        recorder.instruction = instruction
        recorder.blocked = blocked_reason(instruction, profile) if profile is not None else None
        if recorder.blocked:
            refused.setdefault(node, {})[instruction] = recorder.blocked
        return instruction

    def predicted(*args, **kwargs):
        if recorder.blocked:
            print(f"[GUARD] {recorder.blocked}: {recorder.instruction}")
            return {"action": "blocked"}, f"blocked: {recorder.instruction}"
        recorder.reread = False
        action, history = predict(*args, **kwargs)
        if action.get("action") == "wait":  # UI-KOBE는 exe_action 없이 다시 보므로 여기서 한 스텝으로 남깁니다.
            recorder.log_step(action, executed=False, strategy="wait")
        return action, history

    def parsed(resp):
        args, thought, description = parse(resp)
        if args is None:  # 원래 코드는 이때 아무것도 누르지 않고 기다립니다. 읽히는 답은 건드리지 않습니다.
            args = reread_action(resp.choices[0].message.content or "")
            recorder.reread = args is not None
        return args, thought, description

    def converted(args, screen_w=1080, screen_h=1920):
        return to_aitk(pixel_to_norm(args, screen_w, screen_h, vlm.MAX_PIXELS), screen_w, screen_h)

    def recorded(call_type, model, usage):
        record(call_type, model, usage)
        recorder.usage(call_type, model, usage)

    def identified(*args, **kwargs):
        node_id = identify(*args, **kwargs)
        recorder.identified(node_id)
        return node_id

    def merged(keep_id, remove_id, *args, **kwargs):
        if keep_id == remove_id:
            # 병합 감사 LLM이 같은 노드를 짝으로 내면 UI-KOBE는 그 노드를 지워 버립니다(12-17 드림 run).
            return False
        done = merge(keep_id, remove_id, *args, **kwargs)
        if done:
            recorder.merged[node_key(remove_id)] = node_key(keep_id)
        return done

    def audited(*args, **kwargs):
        try:
            return audit(*args, **kwargs)
        except AttributeError:  # Qwen이 {"issues": []} 대신 []로 답하면 원본이 멈춥니다(12-27 애니팡 2번)
            recorder.unread_audits += 1
            return {"issues": [], "summary": "parse error"}

    def navigated(target_node):
        recorder.blind = True  # 시작 노드부터 저장된 행동을 화면 확인 없이 재생합니다.
        try:
            return navigate(target_node)
        finally:
            recorder.blind = False

    def timed(create, add_args=lambda model: {}):
        def call(*args, **kwargs):
            kwargs = {**add_args(kwargs.get("model", "")), **kwargs}
            started = time.perf_counter()
            try:
                return create(*args, **kwargs)
            finally:
                recorder.seconds = time.perf_counter() - started
        return call

    patches = [
        (kobe_module, "plan_next_action", planned),
        (kobe_module, "predict_next_action", predicted),
        (vlm.token_tracker, "record", recorded),
        (vlm, "_parse_agent_response", parsed),
        (graph_module, "audit_merge_nodes", audited),
        (vlm, "NEXT_ACTION_PLAN_PROMPT",
         vlm.NEXT_ACTION_PLAN_PROMPT.replace("App name: {app_name}\n", "App name: {app_name}\n" + KOREAN_APP, 1)),
        (kobe.graph, "identify_state", identified),
        (kobe.graph, "merge_nodes", merged),
        (kobe, "navigate_to_node", navigated),
        # 노드 id를 만드는 두 곳(새 노드, 이름 바꾸기)에서 파일 이름에 못 쓰는 글자를 '_'로 바꿉니다.
        (kobe.graph, "_make_node_id", lambda activity, page_description: file_safe(make_id(activity, page_description))),
        (kobe.graph, "_sanitize_description_for_node_id", lambda page_description: file_safe(describe_id(page_description))),
    ]
    if coords == "pixel":
        patches.append((vlm, "_tool_call_to_aitk", converted))
    if shim is not None:
        patches.append((kobe_module, "subprocess", shim))
    clients = {id(c): c for c in (kobe.page_detail_client, kobe.embedding_client, kobe.instruction_client, kobe.action_client)}
    for client in clients.values():
        patches.append((client.chat.completions, "create", timed(client.chat.completions.create, chat_args)))
        patches.append((client.embeddings, "create", timed(client.embeddings.create)))

    saved = [(target, name, getattr(target, name)) for target, name, _ in patches]
    try:
        for target, name, value in patches:
            setattr(target, name, value)
        yield
    finally:
        for target, name, value in reversed(saved):
            setattr(target, name, value)
